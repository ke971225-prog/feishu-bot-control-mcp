#!/usr/bin/env python3
r"""
One-time interactive Feishu OAuth 2.0 login script (obtains user_access_token + refresh_token).
Listens on http://127.0.0.1:18765/callback, opens browser for Feishu scan/approve,
and saves tokens to ./feishu_tokens.json.
"""
import http.server
import json
import os
import secrets
import time
import urllib.parse
import urllib.request
import webbrowser
try:
    import winreg
except ImportError:
    winreg = None
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
TOKEN_FILE = BASE_DIR / "feishu_tokens.json"
REDIRECT_URI = "http://127.0.0.1:18765/callback"
SCOPES = "im:message im:message.send_as_user im:message:readonly im:message.group_msg:get_as_user im:message.p2p_msg:get_as_user im:chat:readonly im:chat im:resource contact:user.base:readonly offline_access"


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


def exchange_code(app_id: str, app_secret: str, code: str) -> dict:
    # Feishu v2 OAuth token endpoint (supports refresh_token with offline_access)
    url = "https://open.feishu.cn/open-apis/authen/v2/oauth/token"
    payload = {
        "grant_type": "authorization_code",
        "client_id": app_id,
        "client_secret": app_secret,
        "code": code,
        "redirect_uri": REDIRECT_URI,
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if data.get("code", 0) != 0 and "access_token" not in data:
        raise RuntimeError(f"Token exchange failed: {data}")
    now = int(time.time())
    return {
        "access_token": data["access_token"],
        "refresh_token": data.get("refresh_token", ""),
        "expires_at": now + int(data.get("expires_in", 7200)) - 120,
        "refresh_expires_at": now + int(data.get("refresh_token_expires_in", 2592000)) - 300,
        "scope": data.get("scope", ""),
        "updated_at": now,
    }


def main():
    app_id = get_env("FEISHU_USER_APP_ID")
    app_secret = get_env("FEISHU_USER_APP_SECRET")
    state = secrets.token_urlsafe(16)
    result = {"done": False, "error": None}

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path != "/callback":
                self.send_response(404)
                self.end_headers()
                return
            qs = urllib.parse.parse_qs(parsed.query)
            code = (qs.get("code") or [""])[0]
            print(f"[CALLBACK] Received query keys={list(qs.keys())}, has_code={bool(code)}")
            if not code:
                result["error"] = f"Invalid callback (missing code): {qs}"
                print(f"[ERROR] {result['error']}")
                self.send_response(400)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(f"<h2>授权失败：{qs}</h2>".encode("utf-8"))
                result["done"] = True
                return
            try:
                tok = exchange_code(app_id, app_secret, code)
                TOKEN_FILE.write_text(json.dumps(tok, indent=2, ensure_ascii=False), encoding="utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write("<h2>✅ 飞书用户身份授权成功！已保存自动续期凭证，可以关闭此页面回到 Antigravity。</h2>".encode("utf-8"))
                print(f"[OK] Saved Feishu user tokens to {TOKEN_FILE}")
                print(f"     refresh_token present: {bool(tok.get('refresh_token'))}")
            except Exception as exc:
                result["error"] = str(exc)
                self.send_response(500)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(f"<h2>授权换取 Token 失败：{exc}</h2>".encode("utf-8"))
                print(f"[ERROR] {exc}")
            result["done"] = True

    auth_url = (
        "https://accounts.feishu.cn/open-apis/authen/v1/authorize?"
        + urllib.parse.urlencode({
            "client_id": app_id,
            "redirect_uri": REDIRECT_URI,
            "scope": SCOPES,
            "state": state,
        })
    )

    server = http.server.HTTPServer(("127.0.0.1", 18765), Handler)
    server.timeout = 1.0
    print("=== Feishu User OAuth Login ===")
    print("Opening browser for Feishu authorization...")
    print(f"If browser does not open, visit:\n{auth_url}\n")
    webbrowser.open(auth_url)

    deadline = time.time() + 300
    while not result["done"] and time.time() < deadline:
        server.handle_request()
    server.server_close()

    if result["error"]:
        raise SystemExit(1)
    if not result["done"]:
        print("[TIMEOUT] No callback received within 5 minutes.")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
