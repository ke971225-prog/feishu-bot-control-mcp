#!/usr/bin/env python3
"""
Zero-dependency stdio MCP Server: feishu-muse
Acts AS THE USER (via Feishu user_access_token + auto-refresh) to message any Muse Feishu bot
in private chats or groups, read back replies/ACKs, and download returned files/videos locally.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
try:
    import winreg
except ImportError:
    winreg = None
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
TOKEN_FILE = BASE_DIR / "feishu_tokens.json"
DEFAULT_SAVE_DIR = Path(os.environ.get("MUSE_DOWNLOAD_DIR", str(Path.home() / "Downloads" / "FeishuDownloads")))


CLOUD_URL_FILE = BASE_DIR / "cloud_mcp_url.txt"


def _load_dotenv_value(name: str) -> str:
    env_file = BASE_DIR / ".env"
    if not env_file.exists():
        return ""
    for line in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        if k.strip() == name:
            return v.strip().strip('"').strip("'")
    return ""


def get_env(name: str) -> str:
    val = os.environ.get(name, "").strip() or _load_dotenv_value(name)
    if not val and winreg is not None:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Environment") as k:
                val, _ = winreg.QueryValueEx(k, name)
                val = str(val).strip()
        except OSError:
            val = ""
    if not val:
        raise RuntimeError(f"Missing env var: {name}")
    return val


def get_user_access_token() -> str:
    if CLOUD_URL_FILE.exists():
        try:
            first_line = next(
                (ln.strip() for ln in CLOUD_URL_FILE.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.strip().startswith("#")),
                "",
            )
            if first_line:
                base_mcp = first_line[:-4] if first_line.endswith("/mcp") else first_line.rstrip("/")
                req = urllib.request.Request(base_mcp + "/token", headers={"User-Agent": "FeishuMuseLocal/1.0"})
                with urllib.request.urlopen(req, timeout=10) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                if data.get("ok") and data.get("access_token"):
                    return data["access_token"]
        except Exception:
            pass

    if not TOKEN_FILE.exists():
        raise RuntimeError(
            f"Not authorized yet. Run: python {BASE_DIR / 'feishu_oauth_login.py'}"
        )
    tok = json.loads(TOKEN_FILE.read_text(encoding="utf-8"))
    now = int(time.time())
    if now < int(tok.get("expires_at", 0)):
        return tok["access_token"]

    # Auto-refresh via v2 refresh_token
    refresh_token = tok.get("refresh_token", "")
    if not refresh_token:
        raise RuntimeError("Access token expired and no refresh_token available. Please re-run feishu_oauth_login.py.")
    app_id = get_env("FEISHU_USER_APP_ID")
    app_secret = get_env("FEISHU_USER_APP_SECRET")
    payload = {
        "grant_type": "refresh_token",
        "refresh_token": refresh_token,
        "client_id": app_id,
        "client_secret": app_secret,
    }
    req = urllib.request.Request(
        "https://open.feishu.cn/open-apis/authen/v2/oauth/token",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if "access_token" not in data:
        raise RuntimeError(f"Token refresh failed: {data}")
    tok = {
        "access_token": data["access_token"],
        "refresh_token": data.get("refresh_token", refresh_token),
        "expires_at": now + int(data.get("expires_in", 7200)) - 120,
        "refresh_expires_at": now + int(data.get("refresh_token_expires_in", 2592000)) - 300,
        "scope": data.get("scope", tok.get("scope", "")),
        "updated_at": now,
    }
    TOKEN_FILE.write_text(json.dumps(tok, indent=2, ensure_ascii=False), encoding="utf-8")
    return tok["access_token"]


def feishu_req(method: str, path: str, body=None, raw_response=False):
    token = get_user_access_token()
    url = "https://open.feishu.cn" + path
    headers = {"Authorization": f"Bearer {token}"}
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8", errors="replace")
        headers["Content-Type"] = "application/json; charset=utf-8"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            raw = resp.read()
            if raw_response:
                return resp.status, dict(resp.headers), raw
            parsed = json.loads(raw.decode("utf-8"))
            if parsed.get("code", 0) != 0:
                raise RuntimeError(f"Feishu API error {parsed.get('code')}: {parsed.get('msg')}")
            return parsed.get("data", parsed)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"HTTP {e.code}: {e.read().decode('utf-8', errors='replace')}")


TOOLS = [
    {
        "name": "feishu_list_chats",
        "description": "List Feishu chats (groups and private chats) visible to the user, with optional keyword filter to locate a specific Muse bot chat_id.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "keyword": {"type": "string", "description": "Optional substring filter on chat name (e.g. 'MyBot' or 'Muse')"},
                "page_size": {"type": "integer", "default": 50},
            },
        },
    },
    {
        "name": "feishu_send_message",
        "description": "Send a text message AS THE USER (human identity) to a Feishu chat_id (private chat with a Muse bot or a group chat).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "receive_id": {"type": "string", "description": "Target chat_id (oc_...) or open_id (ou_...)"},
                "receive_id_type": {"type": "string", "default": "chat_id", "enum": ["chat_id", "open_id", "user_id"]},
                "text": {"type": "string", "description": "Message text to send as the user"},
            },
            "required": ["receive_id", "text"],
        },
    },
    {
        "name": "feishu_read_messages",
        "description": "Read the latest messages in a Feishu chat_id to check Muse's ACK ('已收到'), progress, final reply, and file/image keys.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "chat_id": {"type": "string", "description": "Feishu chat_id (oc_...)"},
                "page_size": {"type": "integer", "default": 15},
            },
            "required": ["chat_id"],
        },
    },
    {
        "name": "feishu_download_attachment",
        "description": "Download an image/video/file sent by Muse in a Feishu message directly to local disk (default ~/Downloads/FeishuDownloads/feishu/ or MUSE_DOWNLOAD_DIR).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "message_id": {"type": "string", "description": "Feishu message_id (om_...)"},
                "file_key": {"type": "string", "description": "file_key or image_key from the message content"},
                "resource_type": {"type": "string", "default": "file", "enum": ["file", "image"]},
                "filename": {"type": "string", "description": "Target filename to save as (e.g. output.mp4)"},
                "save_dir": {"type": "string", "description": "Optional local directory override"},
            },
            "required": ["message_id", "file_key", "filename"],
        },
    },
    {
        "name": "feishu_send_file",
        "description": "Upload a local image, video, audio, or document (<= 30MB) and send it AS THE USER to a Feishu chat_id / open_id (Muse bot).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "receive_id": {"type": "string", "description": "Target chat_id (oc_...) or open_id (ou_...)"},
                "receive_id_type": {"type": "string", "default": "chat_id", "enum": ["chat_id", "open_id", "user_id"]},
                "file_path": {"type": "string", "description": "Absolute local path to image/video/audio/file"},
            },
            "required": ["receive_id", "file_path"],
        },
    },
    {
        "name": "feishu_get_muse_fleet",
        "description": "Return the local Muse Fleet Registry (each Muse bot's open_id, private_chat_id, groups, proven capabilities, active cron jobs, load_level, and recommended task routing) so agents can pick the best Muse bot automatically.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "keyword": {"type": "string", "description": "Optional filter keyword (e.g. '视频', '选品', 'Shopify', 'LOW')"},
            },
        },
    },
]


def call_tool(name: str, args: dict):
    if name == "feishu_list_chats":
        kw = (args.get("keyword") or "").strip().lower()
        ps = min(int(args.get("page_size") or 50), 100)
        items = []
        page_token = ""
        for _ in range(5):
            qs = urllib.parse.urlencode({"page_size": ps, **({"page_token": page_token} if page_token else {})})
            data = feishu_req("GET", f"/open-apis/im/v1/chats?{qs}")
            for it in data.get("items") or []:
                nm = it.get("name") or ""
                if not kw or kw in nm.lower() or kw in (it.get("description") or "").lower():
                    items.append({
                        "chat_id": it.get("chat_id"),
                        "name": nm,
                        "chat_mode": it.get("chat_mode"),
                        "description": it.get("description", ""),
                    })
            if not data.get("has_more"):
                break
            page_token = data.get("page_token", "")
        return {"ok": True, "count": len(items), "chats": items}

    if name == "feishu_send_message":
        rid_type = args.get("receive_id_type", "chat_id")
        payload = {
            "receive_id": args["receive_id"],
            "msg_type": "text",
            "content": json.dumps({"text": args["text"]}, ensure_ascii=False),
        }
        data = feishu_req("POST", f"/open-apis/im/v1/messages?receive_id_type={rid_type}", payload)
        return {
            "ok": True,
            "message_id": data.get("message_id"),
            "chat_id": data.get("chat_id"),
            "create_time": data.get("create_time"),
        }

    if name == "feishu_read_messages":
        ps = min(int(args.get("page_size") or 15), 50)
        qs = urllib.parse.urlencode({
            "container_id_type": "chat",
            "container_id": args["chat_id"],
            "sort_type": "ByCreateTimeDesc",
            "page_size": ps,
        })
        data = feishu_req("GET", f"/open-apis/im/v1/messages?{qs}")
        msgs = []
        for m in data.get("items") or []:
            body_raw = (m.get("body") or {}).get("content", "")
            try:
                body_parsed = json.loads(body_raw)
            except Exception:
                body_parsed = body_raw
            msgs.append({
                "message_id": m.get("message_id"),
                "msg_type": m.get("msg_type"),
                "sender_type": (m.get("sender") or {}).get("sender_type"),
                "sender_id": (m.get("sender") or {}).get("id"),
                "create_time": m.get("create_time"),
                "content": body_parsed,
            })
        return {"ok": True, "count": len(msgs), "messages": msgs}

    if name == "feishu_download_attachment":
        mid = args["message_id"]
        fkey = args["file_key"]
        rtype = args.get("resource_type", "file")
        _, _, raw = feishu_req(
            "GET",
            f"/open-apis/im/v1/messages/{mid}/resources/{fkey}?type={rtype}",
            raw_response=True,
        )
        out_dir = Path(args.get("save_dir") or (DEFAULT_SAVE_DIR / "feishu"))
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / args["filename"]
        out_path.write_bytes(raw)
        return {"ok": True, "saved_path": str(out_path), "size_bytes": len(raw)}

    if name == "feishu_send_file":
        fp = Path(args["file_path"])
        if not fp.exists():
            raise RuntimeError(f"File not found: {fp}")
        token = get_user_access_token()
        ext = fp.suffix.lower()
        is_image = ext in {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}
        boundary = f"----FeishuMuseBoundary{int(time.time()*1000)}"
        file_bytes = fp.read_bytes()
        if is_image:
            parts = [
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"image_type\"\r\n\r\nmessage\r\n".encode("utf-8"),
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"image\"; filename=\"{fp.name}\"\r\nContent-Type: application/octet-stream\r\n\r\n".encode("utf-8"),
                file_bytes,
                f"\r\n--{boundary}--\r\n".encode("utf-8"),
            ]
            up_url = "https://open.feishu.cn/open-apis/im/v1/images"
        else:
            ft_map = {".mp4": "mp4", ".opus": "opus", ".pdf": "pdf", ".doc": "doc", ".docx": "doc", ".xls": "xls", ".xlsx": "xls", ".ppt": "ppt", ".pptx": "ppt"}
            ftype = ft_map.get(ext, "stream")
            parts = [
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"file_type\"\r\n\r\n{ftype}\r\n".encode("utf-8"),
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"file_name\"\r\n\r\n{fp.name}\r\n".encode("utf-8"),
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{fp.name}\"\r\nContent-Type: application/octet-stream\r\n\r\n".encode("utf-8"),
                file_bytes,
                f"\r\n--{boundary}--\r\n".encode("utf-8"),
            ]
            up_url = "https://open.feishu.cn/open-apis/im/v1/files"
        req = urllib.request.Request(
            up_url,
            data=b"".join(parts),
            headers={"Authorization": f"Bearer {token}", "Content-Type": f"multipart/form-data; boundary={boundary}"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=120) as resp:
            up_data = json.loads(resp.read().decode("utf-8"))
        if up_data.get("code", 0) != 0:
            raise RuntimeError(f"Upload failed: {up_data}")
        rid_type = args.get("receive_id_type", "chat_id")
        if is_image:
            img_key = up_data["data"]["image_key"]
            payload = {"receive_id": args["receive_id"], "msg_type": "image", "content": json.dumps({"image_key": img_key})}
        else:
            file_key = up_data["data"]["file_key"]
            msg_type = "media" if ext == ".mp4" else ("audio" if ext == ".opus" else "file")
            payload = {"receive_id": args["receive_id"], "msg_type": msg_type, "content": json.dumps({"file_key": file_key})}
        sent = feishu_req("POST", f"/open-apis/im/v1/messages?receive_id_type={rid_type}", payload)
        return {"ok": True, "message_id": sent.get("message_id"), "chat_id": sent.get("chat_id"), "file": fp.name, "size_bytes": len(file_bytes)}

    if name == "feishu_get_muse_fleet":
        reg_file = BASE_DIR / "muse_fleet_registry.json"
        if not reg_file.exists():
            return {"ok": False, "error": "muse_fleet_registry.json not found"}
        reg = json.loads(reg_file.read_text(encoding="utf-8"))
        kw = (args.get("keyword") or "").strip().lower()
        if kw:
            bots = [b for b in reg.get("bots", []) if kw in json.dumps(b, ensure_ascii=False).lower()]
            return {"ok": True, "filter": kw, "groups": reg.get("groups", {}), "routing_notes": reg.get("routing_notes", ""), "bots": bots}
        return {"ok": True, **reg}

    raise RuntimeError(f"Unknown tool: {name}")


def send_msg(obj):
    raw = (json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8", errors="replace")
    sys.stdout.buffer.write(raw)
    sys.stdout.buffer.flush()


def main():
    while True:
        raw_line = sys.stdin.buffer.readline()
        if not raw_line:
            break
        line = raw_line.decode("utf-8", errors="replace").strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except Exception:
            continue
        req_id = req.get("id")
        method = req.get("method", "")
        params = req.get("params") or {}

        if method == "initialize":
            send_msg({
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "feishu-muse", "version": "1.0.0"},
                },
            })
        elif method == "notifications/initialized":
            continue
        elif method == "tools/list":
            send_msg({"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}})
        elif method == "tools/call":
            try:
                res = call_tool(params["name"], params.get("arguments") or {})
                send_msg({
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False, indent=2)}],
                        "isError": False,
                    },
                })
            except Exception as exc:
                send_msg({
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": f"Error: {exc}"}],
                        "isError": True,
                    },
                })
        elif req_id is not None:
            send_msg({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Method not found: {method}"}})


if __name__ == "__main__":
    main()
