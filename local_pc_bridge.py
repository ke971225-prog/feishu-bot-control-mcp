#!/usr/bin/env python3
"""
Lightweight Local PC Workspace Bridge for Cloud MCP.
Listens strictly on 127.0.0.1:18776 (reached via SSH reverse tunnel from your VPS).
Allowed roots are loaded from bridge_roots.json (see bridge_roots.example.json).
"""
import json
import os
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
SECRET_FILE = BASE_DIR / ".local_bridge_secret"
ROOTS_FILE = BASE_DIR / "bridge_roots.json"
PORT = int(os.environ.get("BRIDGE_PORT", "18776"))


def load_roots() -> dict:
    if ROOTS_FILE.exists():
        raw = json.loads(ROOTS_FILE.read_text(encoding="utf-8"))
        return {k: Path(v).resolve() for k, v in raw.items()}
    return {"workspace": BASE_DIR.resolve()}


ROOTS = load_roots()


def get_secret() -> str:
    return SECRET_FILE.read_text(encoding="utf-8").strip()


def resolve_safe(root_id: str, rel_path: str) -> Path:
    root = ROOTS[root_id]
    rel = (rel_path or "").strip().lstrip("/\\")
    target = (root / rel).resolve() if rel else root
    if target != root and root not in target.parents:
        raise PermissionError(f"Path escapes allowed workspace {root_id}: {rel_path}")
    return target


def handle_action(payload: dict) -> dict:
    action = payload.get("action")
    root_id = payload.get("root_id")
    if action == "ping":
        return {"ok": True, "roots": {k: str(v) for k, v in ROOTS.items() if v.exists()}}
    if root_id not in ROOTS:
        raise ValueError(f"Unknown local root_id: {root_id}")

    if action == "list_dir":
        p = resolve_safe(root_id, payload.get("path", ""))
        if not p.is_dir():
            raise FileNotFoundError(f"Not a directory: {p}")
        entries = []
        for item in sorted(p.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))[:200]:
            entries.append({
                "name": item.name,
                "type": "dir" if item.is_dir() else "file",
                "size": item.stat().st_size if item.is_file() else None,
            })
        return {"ok": True, "path": str(p), "count": len(entries), "entries": entries}

    if action == "read_file":
        p = resolve_safe(root_id, payload.get("path", ""))
        if not p.is_file():
            raise FileNotFoundError(f"File not found: {p}")
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        start = max(1, int(payload.get("start_line") or 1))
        end = min(len(lines), int(payload.get("end_line") or min(len(lines), start + 199)))
        snippet = "\n".join(f"{i}: {lines[i - 1]}" for i in range(start, end + 1))
        return {"ok": True, "path": str(p), "total_lines": len(lines), "start_line": start, "end_line": end, "content": snippet}

    if action == "write_file":
        p = resolve_safe(root_id, payload.get("path", ""))
        p.parent.mkdir(parents=True, exist_ok=True)
        content = payload.get("content", "")
        p.write_text(content, encoding="utf-8")
        return {"ok": True, "path": str(p), "bytes_written": len(content.encode("utf-8"))}

    if action == "run_command":
        cwd = resolve_safe(root_id, payload.get("path", ""))
        cmd = payload.get("command", "").strip()
        if not cmd:
            raise ValueError("Empty command")
        p = subprocess.run(
            ["powershell", "-NoProfile", "-Command", cmd],
            cwd=str(cwd), capture_output=True, text=True, timeout=60,
        )
        return {
            "ok": p.returncode == 0,
            "returncode": p.returncode,
            "stdout": p.stdout[:8000],
            "stderr": p.stderr[:4000],
        }

    raise ValueError(f"Unknown action: {action}")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _send(self, code: int, obj: dict):
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self):
        if self.headers.get("X-Bridge-Secret") != get_secret():
            return self._send(403, {"ok": False, "error": "Forbidden"})
        clen = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(clen) if clen > 0 else b"{}"
        try:
            payload = json.loads(body.decode("utf-8"))
            return self._send(200, handle_action(payload))
        except Exception as e:
            return self._send(400, {"ok": False, "error": str(e)})


if __name__ == "__main__":
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"[local_pc_bridge] Listening on 127.0.0.1:{PORT}", flush=True)
    srv.serve_forever()
