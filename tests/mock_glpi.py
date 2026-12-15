#!/usr/bin/env python3

#
# Copyright (C) 2026 Genius Dynamics
# SPDX-License-Identifier: GPL-3.0-or-later
#

# Minimal in-memory GLPI REST API server for the QEMU integration test:
#   mock_glpi.py serve PORT STATE_FILE APP_TOKEN USER_TOKEN
# It validates App-Token, user_token/session-token and stores items in
# STATE_FILE so the test can assert what the hub created.

import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

LOCK = threading.Lock()


def load_state(path):
    try:
        with open(path, encoding="utf-8") as fp:
            return json.load(fp)
    except (OSError, ValueError):
        return {"items": {}, "next_id": 1, "requests": []}


def save_state(path, state):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fp:
        json.dump(state, fp)
    os.replace(tmp, path)


def serve(port, state_path, app_token, user_token):
    state = load_state(state_path)
    sessions = set()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def _send(self, status, body):
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _auth(self, init=False):
            headers = {k.lower(): v for k, v in self.headers.items()}
            if headers.get("app-token") != app_token:
                self._send(401, {"message": "invalid App-Token"})
                return False
            if init:
                if headers.get("authorization") != f"user_token {user_token}":
                    self._send(401, {"message": "invalid user_token"})
                    return False
            elif headers.get("session-token") not in sessions:
                self._send(401, {"message": "invalid session"})
                return False
            return True

        def do_GET(self):
            parsed = urlsplit(self.path)
            path = parsed.path.lstrip("/")
            if path == "health":
                self._send(200, {"ok": True})
                return
            with LOCK:
                state["requests"].append({"method": "GET", "path": parsed.path})
                save_state(state_path, state)
            if path == "apirest.php/initSession":
                if not self._auth(init=True):
                    return
                sessions.add("ci-session")
                self._send(200, {"session_token": "ci-session"})
                return
            if not self._auth():
                return
            if path == "apirest.php/killSession":
                sessions.discard("ci-session")
                self._send(200, {})
                return
            if path.startswith("apirest.php/"):
                itemtype = path.split("/")[1]
                query = parse_qs(parsed.query)
                needle = ""
                for key, values in query.items():
                    if key == "searchText[name]":
                        needle = (values[0] if values else "").lower()
                with LOCK:
                    items = [
                        dict(item)
                        for item in state["items"].get(itemtype, [])
                        if needle in str(item.get("name") or "").lower()
                    ]
                items.sort(key=lambda item: item["id"])
                self._send(200, items)
                return
            self._send(404, {"message": "not found"})

        def do_POST(self):
            if not self._auth():
                return
            path = urlsplit(self.path).path.lstrip("/")
            length = int(self.headers.get("Content-Length") or 0)
            payload = json.loads(self.rfile.read(length) or b"{}")
            if not path.startswith("apirest.php/"):
                self._send(404, {"message": "not found"})
                return
            itemtype = path.split("/")[1]
            with LOCK:
                state["requests"].append({"method": "POST", "path": path, "payload": payload})
                item = dict(payload.get("input") or {})
                item["id"] = state["next_id"]
                state["next_id"] += 1
                if itemtype in ("Domain", "Certificate") and item.get("date_expiration"):
                    item["date_expiration"] = f"{item['date_expiration']} 00:00:00"
                state["items"].setdefault(itemtype, []).append(item)
                save_state(state_path, state)
            self._send(201, {"id": item["id"], "message": ""})

        def do_PUT(self):
            if not self._auth():
                return
            path = urlsplit(self.path).path.lstrip("/")
            length = int(self.headers.get("Content-Length") or 0)
            payload = json.loads(self.rfile.read(length) or b"{}")
            parts = path.split("/")
            if len(parts) != 3 or parts[0] != "apirest.php":
                self._send(404, {"message": "not found"})
                return
            itemtype, item_id = parts[1], int(parts[2])
            changes = dict(payload.get("input") or {})
            with LOCK:
                state["requests"].append({"method": "PUT", "path": path, "payload": payload})
                for item in state["items"].get(itemtype, []):
                    if item.get("id") == item_id:
                        item.update(changes)
                        if itemtype in ("Domain", "Certificate") and item.get("date_expiration"):
                            date = str(item["date_expiration"])[:10]
                            item["date_expiration"] = f"{date} 00:00:00"
                        break
                save_state(state_path, state)
            self._send(200, [{str(item_id): True, "message": ""}])

    ThreadingHTTPServer(("127.0.0.1", int(port)), Handler).serve_forever()


if __name__ == "__main__":
    if len(sys.argv) < 6 or sys.argv[1] != "serve":
        print("usage: mock_glpi.py serve PORT STATE_FILE APP_TOKEN USER_TOKEN", file=sys.stderr)
        sys.exit(2)
    serve(sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5])
