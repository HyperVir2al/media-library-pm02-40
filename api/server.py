import argparse
import json
import os
import re
import sys
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import common.db
from common.db import DB_PATH, connect
from common.errors import ApiError
from api import service

HOST = "127.0.0.1"
PORT = 8150

ROUTES = [
    ("GET", r"^/api/status$", lambda c, m, q, b: service.status(c)),
    ("GET", r"^/api/refs$", lambda c, m, q, b: service.refs(c)),
    ("GET", r"^/api/files$", lambda c, m, q, b: service.list_files(c, q)),
    ("GET", r"^/api/summary$", lambda c, m, q, b: service.summary(c, q)),
    ("GET", r"^/api/duplicates$", lambda c, m, q, b: service.duplicates(c, q)),
    ("GET", r"^/api/cases$", lambda c, m, q, b: service.list_cases(c, q)),
    ("GET", r"^/api/cases/([^/]+)$", lambda c, m, q, b: service.case_details(c, m.group(1), q.get("role"))),
    ("GET", r"^/api/events$", lambda c, m, q, b: service.list_events(c, q)),
    ("GET", r"^/api/releases$", lambda c, m, q, b: service.releases(c, q)),
    ("GET", r"^/api/releases/([^/]+)$", lambda c, m, q, b: service.release(c, m.group(1))),
    ("GET", r"^/api/report$", lambda c, m, q, b: service.report(c, q)),
    ("GET", r"^/api/export.csv$", lambda c, m, q, b: service.export_csv(c, q)),
    ("POST", r"^/api/commands$", lambda c, m, q, b: service.run_command(c, b)),
    ("POST", r"^/api/import/preview$", lambda c, m, q, b: service.preview_import(c, b)),
]
TABLE = [(method, re.compile(pattern), handler) for method, pattern, handler in ROUTES]


class Handler(BaseHTTPRequestHandler):
    server_version = "MediaAPI/1.0"

    def reply(self, status, data, content_type="application/json; charset=utf-8"):
        if not isinstance(data, bytes):
            data = json.dumps(data, ensure_ascii=False).encode("utf-8")
        try:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
        except OSError:
            pass

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        self.dispatch("GET")

    def do_POST(self):
        self.dispatch("POST")

    def read_body(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        if not raw:
            return {}
        try:
            return json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise ApiError(400, "Тело запроса не является JSON")

    def dispatch(self, method):
        url = urlparse(self.path)
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        conn = connect()
        try:
            body = self.read_body() if method == "POST" else None
            for known, pattern, handler in TABLE:
                match = pattern.match(url.path)
                if known == method and match:
                    self.reply(*handler(conn, match, query, body))
                    break
            else:
                raise ApiError(404, "Маршрут не найден: " + url.path)
        except ApiError as err:
            self.reply(err.status, {"error": err.message, **err.details})
        except Exception:
            traceback.print_exc()
            self.reply(500, {"error": "Технический сбой на сервере"})
        finally:
            conn.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("port", nargs="?", type=int, default=PORT)
    parser.add_argument("--db", default=DB_PATH)
    args = parser.parse_args()
    common.db.DB_PATH = args.db
    if not os.path.exists(args.db):
        sys.exit("База не найдена. Создайте её командой: python db/init_db.py")
    server = ThreadingHTTPServer((HOST, args.port), Handler)
    print(f"Сервис запущен: http://{HOST}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
