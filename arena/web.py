"""Daily Red web server: python -m arena.web [--host 127.0.0.1] [--port 8080]

Serves the browser UI from ``web/`` and a small JSON API backed by ``arena.daily_api``:

    GET  /api/daily/{YYYY-MM-DD}        draft pool, boss team, odds for that day
    POST /api/battle                    {"date": "...", "draft": [6 species]} -> battle state
    GET  /api/battle/{id}               current battle state
    POST /api/battle/{id}/action        {"type": "move", "id": "..."} | {"type": "switch", "index": n}
                                        -> {"events": [...], "state": {...}}

Standard library only, so it runs anywhere the engine does.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
from functools import partial
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Optional, Tuple

from arena.daily_api import BattleNotFound, DailyRedService

logger = logging.getLogger(__name__)

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
MAX_BODY_BYTES = 16 * 1024

_DAILY = re.compile(r"^/api/daily/([^/]+)$")
_BATTLE = re.compile(r"^/api/battle/([0-9a-f]{32})$")
_ACTION = re.compile(r"^/api/battle/([0-9a-f]{32})/action$")


class DailyRedHandler(SimpleHTTPRequestHandler):
    """Static files from ``web/`` plus the ``/api`` routes."""

    def __init__(self, *args: Any, service: DailyRedService, **kwargs: Any):
        self.service = service
        super().__init__(*args, directory=str(WEB_DIR), **kwargs)

    # ---- Routing ------------------------------------------------------

    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]
        if not path.startswith("/api/"):
            super().do_GET()
            return
        if m := _DAILY.match(path):
            self._handle(lambda: self.service.get_daily(m.group(1)))
        elif m := _BATTLE.match(path):
            self._handle(lambda: self.service.get_battle(m.group(1)))
        else:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

    def do_POST(self) -> None:
        path = self.path.split("?", 1)[0]
        body, error = self._read_json()
        if error:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": error})
            return
        if path == "/api/battle":
            self._handle(lambda: self.service.start_battle(body.get("date"), body.get("draft")), HTTPStatus.CREATED)
        elif m := _ACTION.match(path):
            self._handle(lambda: self.service.act(m.group(1), body))
        else:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

    # ---- Helpers ------------------------------------------------------

    def _handle(self, fn, status: HTTPStatus = HTTPStatus.OK) -> None:
        try:
            self._send_json(status, fn())
        except BattleNotFound:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Battle not found (it may have expired)."})
        except ValueError as e:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(e)})
        except Exception:
            logger.exception("Unhandled error for %s %s", self.command, self.path)
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "Internal server error."})

    def _read_json(self) -> Tuple[dict, Optional[str]]:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return {}, "Invalid Content-Length."
        if length > MAX_BODY_BYTES:
            return {}, "Request body too large."
        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw or b"{}")
        except (json.JSONDecodeError, UnicodeDecodeError):
            return {}, "Body must be valid JSON."
        if not isinstance(body, dict):
            return {}, "Body must be a JSON object."
        return body, None

    def _send_json(self, status: HTTPStatus, payload: Any) -> None:
        data = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)


def make_server(host: str = "127.0.0.1", port: int = 8080, service: Optional[DailyRedService] = None) -> ThreadingHTTPServer:
    handler = partial(DailyRedHandler, service=service or DailyRedService())
    return ThreadingHTTPServer((host, port), handler)


def main() -> None:
    parser = argparse.ArgumentParser(description="Serve the Daily Red web app and its engine API.")
    parser.add_argument("--host", default="127.0.0.1", help="Interface to bind (default: 127.0.0.1).")
    parser.add_argument("--port", type=int, default=8080, help="Port to listen on (default: 8080).")
    args = parser.parse_args()

    server = make_server(args.host, args.port)
    print(f"🔴 Daily Red running at http://{args.host}:{args.port}/  (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
