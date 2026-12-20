from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from .agent import handle
from .llm import BedrockModel

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "web"
SESSION = {"id": None}


class Handler(BaseHTTPRequestHandler):
    def _json(self, status: int, body: dict) -> None:
        payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def _read(self) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        if length == 0:
            return {}
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path == "/api/state":
            if not SESSION["id"]:
                self._json(200, empty_state())
                return
            self._json(200, handle({"action": "status", "session_id": SESSION["id"]}))
            return
        file_path = WEB / ("index.html" if path == "/" else path.lstrip("/"))
        if not file_path.exists() or not file_path.is_file():
            self.send_error(404)
            return
        data = file_path.read_bytes()
        content_type = "text/html; charset=utf-8"
        if file_path.suffix == ".css":
            content_type = "text/css; charset=utf-8"
        elif file_path.suffix == ".js":
            content_type = "text/javascript; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        body = self._read()
        try:
            model = BedrockModel()
            if path == "/api/simulate":
                state = handle({"action": "simulate", "domain": body.get("domain", "renewal_quotes")}, model)
            elif path == "/api/start":
                state = handle(
                    {
                        "action": "start",
                        "domain": body.get("domain", "renewal_quotes"),
                        "mode": body.get("mode", "live"),
                    },
                    model,
                )
            elif path == "/api/step":
                state = handle(
                    {"action": "answer", "session_id": SESSION["id"], "answer": body.get("answer")},
                    model,
                )
            elif path == "/api/approve":
                state = handle({"action": "approve", "session_id": SESSION["id"]}, model)
            else:
                self.send_error(404)
                return
        except Exception as exc:  # noqa: BLE001 - surface runtime errors to the local UI
            self._json(500, {"error": str(exc)})
            return
        SESSION["id"] = state.get("sessionId", SESSION["id"])
        self._json(200, state)


def empty_state() -> dict:
    return {
        "mode": "live",
        "nextAction": "reread_evidence",
        "quotes": [],
        "candidates": [],
        "units": [],
        "conflicts": [],
        "turns": [],
        "currentTurnId": None,
        "recovery": [],
        "applyResult": None,
        "publishedUnitIds": [],
        "modelAssisted": False,
    }


def main() -> None:
    server = ThreadingHTTPServer(("127.0.0.1", 8787), Handler)
    print("harness listening on http://127.0.0.1:8787")
    server.serve_forever()


if __name__ == "__main__":
    main()
