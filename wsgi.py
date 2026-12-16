"""WSGI entry point for Withu (e.g. PythonAnywhere free tier).

Exposes `application`. Reuses the exact same Handler logic as server.py
by feeding it a WSGI request and capturing its response, so both entry
points share one core implementation.

PythonAnywhere: in the WSGI configuration file, add the project folder to
sys.path, set the environment variables below, then:
    from wsgi import application
See README.md for the full step-by-step.
"""
import io
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Defaults suitable for a persistent home directory (PythonAnywhere).
# Override by setting these env vars BEFORE importing this module.
os.environ.setdefault(
    "DATABASE_PATH",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "withu.db"))

from server import Handler, init_db  # noqa: E402

init_db()


class _Headers:
    def __init__(self, environ):
        self._map = {}
        for key, value in environ.items():
            if key.startswith("HTTP_"):
                self._map[key[5:].replace("_", "-").title()] = value
        if environ.get("CONTENT_TYPE"):
            self._map["Content-Type"] = environ["CONTENT_TYPE"]
        if environ.get("CONTENT_LENGTH"):
            self._map["Content-Length"] = environ["CONTENT_LENGTH"]
        if environ.get("HTTP_X_FORWARDED_PROTO"):
            self._map["X-Forwarded-Proto"] = environ["HTTP_X_FORWARDED_PROTO"]
        elif environ.get("wsgi.url_scheme"):
            self._map["X-Forwarded-Proto"] = environ["wsgi.url_scheme"]

    def get(self, name, default=None):
        return self._map.get(name.title(), default)


class _WSGIHandler(Handler):
    """Handler with socket I/O replaced by in-memory buffers."""

    def __init__(self, environ, body):
        self._status = 200
        self._headers = []
        self.headers = _Headers(environ)
        path = environ.get("PATH_INFO", "/") or "/"
        query = environ.get("QUERY_STRING", "")
        self.path = path + ("?" + query if query else "")
        self.command = environ.get("REQUEST_METHOD", "GET")
        self.rfile = io.BytesIO(body)
        self.wfile = io.BytesIO()
        self.client_address = (environ.get("REMOTE_ADDR", "-"), 0)

    def send_response(self, code, message=None):
        self._status = code

    def send_header(self, key, value):
        self._headers.append((key, value))

    def end_headers(self):
        pass

    def log_message(self, fmt, *args):
        print(fmt % args, file=sys.stderr)

    def address_string(self):
        return self.client_address[0]


_STATUS_TEXT = {200: "OK", 201: "Created", 400: "Bad Request",
                401: "Unauthorized", 403: "Forbidden", 404: "Not Found",
                409: "Conflict", 500: "Internal Server Error"}


def application(environ, start_response):
    try:
        length = int(environ.get("CONTENT_LENGTH") or 0)
    except ValueError:
        length = 0
    body = environ["wsgi.input"].read(length) if length else b""
    handler = _WSGIHandler(environ, body)
    method = environ.get("REQUEST_METHOD", "GET").upper()
    try:
        if method == "GET":
            handler.do_GET()
        elif method == "POST":
            handler.do_POST()
        elif method == "DELETE":
            handler.do_DELETE()
        else:
            handler.send_json({"error": "method not allowed"}, 400)
    except Exception as exc:  # keep the WSGI app alive on unexpected errors
        print(f"Withu WSGI error: {exc!r}", file=sys.stderr)
        handler._status = 500
        handler._headers = [("Content-Type", "application/json; charset=utf-8")]
        handler.wfile = io.BytesIO(b'{"error": "internal server error"}')
    status_line = f"{handler._status} {_STATUS_TEXT.get(handler._status, '')}".strip()
    start_response(status_line, handler._headers)
    return [handler.wfile.getvalue()]
