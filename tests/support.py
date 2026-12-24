import json
import os
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import common.db
from api.server import Handler


def make_db(path, mode=None, seed=42):
    subprocess.run([sys.executable, "db/init_db.py", "--db", path], cwd=ROOT, check=True, capture_output=True)
    if mode:
        subprocess.run([sys.executable, "db/generate.py", mode, "--seed", str(seed), "--db", path], cwd=ROOT, check=True, capture_output=True)


class Api:
    def __init__(self, db_path):
        common.db.DB_PATH = db_path
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def call(self, method, path, body=None):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                raw = r.read().decode("utf-8")
                if "json" in r.headers.get("Content-Type", ""):
                    return r.status, json.loads(raw)
                return r.status, raw
        except urllib.error.HTTPError as e:
            raw = e.read().decode("utf-8")
            try:
                return e.code, json.loads(raw)
            except ValueError:
                return e.code, raw

    def command(self, code, kind, author, body):
        return self.call("POST", "/api/commands", {"commandId": code, "kind": kind, "author": author, "body": body})


def run_cycle(api, prefix, file_code="F1"):
    steps = [
        ("create_case", "U1", {"project": "PR1", "items": [{"file": file_code, "folder": "Y", "name": "a.jpg", "bytes": 1024}]}, 200, "sent", 1),
        ("review", "U2", {"caseId": "PL-0001", "version": 1, "action": "return", "reason": "Уточните папку"}, 200, "returned", 2),
        ("revise_case", "U1", {"caseId": "PL-0001", "version": 2, "items": [{"file": file_code, "folder": "Z", "name": "a.jpg", "bytes": 1024}]}, 200, "sent", 3),
        ("review", "U2", {"caseId": "PL-0001", "version": 3, "action": "approve"}, 200, "approved", 4),
        ("decide", "U4", {"caseId": "PL-0001", "version": 4, "action": "accept", "manifest": [file_code], "flat": True}, 200, "accepted", 5),
        ("apply", "U2", {"caseId": "PL-0001", "version": 5}, 200, "applied", 6),
    ]
    for n, (kind, author, body, want, state, version) in enumerate(steps):
        status, data = api.command(f"{prefix}-{n}", kind, author, body)
        assert status == want and data["status"] == state and data["version"] == version, (kind, status, data)


def read_csv(name):
    path = os.path.join(ROOT, "data", name)
    with open(path, encoding="utf-8", newline="") as f:
        return f.read()
