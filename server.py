#!/usr/bin/env python3
"""Withu Shipment System - dependency-free hosted web version.

Python 3 standard library only: ThreadingHTTPServer + sqlite3.
Run:  python3 server.py
Env:  PORT (default 8000), DATABASE_PATH (default ./data/withu.db),
      ADMIN_USERNAME (default "admin"), ADMIN_PASSWORD (first run only;
      if unset a random password is generated and printed once),
      COOKIE_SECURE=1 to force the Secure flag on the session cookie.
"""
import base64
import csv
import hashlib
import hmac
import io
import json
import os
import secrets
import sqlite3
import time
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs, unquote

import go2u
import go2u_api

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = Path(os.environ.get("STATIC_DIR") or (BASE_DIR / "static"))
DATABASE_PATH = os.environ.get("DATABASE_PATH", str(BASE_DIR / "data" / "withu.db"))
PORT = int(os.environ.get("PORT", "8000"))
SESSION_TTL = 7 * 24 * 3600
STATUSES = ["Draft", "Un-Assigned", "Assigned", "Relayed", "Completed",
            "Cancelled", "Pending Details", "Planned"]


# ---------------------------------------------------------------- database
def db():
    Path(DATABASE_PATH).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DATABASE_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 200_000)
    return "pbkdf2_sha256$200000${}${}".format(
        base64.b64encode(salt).decode(), base64.b64encode(dk).decode())


def verify_password(password: str, stored: str) -> bool:
    try:
        _algo, iterations, salt_b64, hash_b64 = stored.split("$")
        dk = hashlib.pbkdf2_hmac("sha256", password.encode(),
                                  base64.b64decode(salt_b64), int(iterations))
        return hmac.compare_digest(dk, base64.b64decode(hash_b64))
    except Exception:
        return False


def init_db():
    conn = db()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'user' CHECK(role IN ('admin','user')),
            created_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS sessions (
            token_hash TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            expires_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS shipments (
            hawb TEXT PRIMARY KEY,
            shipper_name TEXT NOT NULL DEFAULT '',
            consignee_name TEXT NOT NULL DEFAULT '',
            courier TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'Draft',
            pickup_date TEXT NOT NULL DEFAULT '',
            payload TEXT NOT NULL DEFAULT '{}',
            created_at INTEGER NOT NULL,
            updated_at INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_shipments_status ON shipments(status);
        CREATE INDEX IF NOT EXISTS idx_shipments_pickup ON shipments(pickup_date);
    """)
    have = {r[1] for r in conn.execute("PRAGMA table_info(shipments)")}
    if "entity_code" not in have:
        conn.execute("ALTER TABLE shipments ADD COLUMN entity_code TEXT")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_shipments_entity ON shipments(entity_code)")
    count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    if count == 0:
        username = os.environ.get("ADMIN_USERNAME", "admin").strip() or "admin"
        password = os.environ.get("ADMIN_PASSWORD", "")
        generated = False
        if not password:
            password = secrets.token_urlsafe(18)
            generated = True
        conn.execute(
            "INSERT INTO users(username, password_hash, role, created_at) VALUES(?,?,?,?)",
            (username, hash_password(password), "admin", int(time.time())))
        print("=" * 64, flush=True)
        print(f"Withu: created first admin user '{username}'.", flush=True)
        if generated:
            print("Withu: ADMIN_PASSWORD was not set, generated password (shown once):",
                  flush=True)
            print(f"Withu:   {password}", flush=True)
            print("Withu: log in and change it, or set ADMIN_PASSWORD before first run.",
                  flush=True)
        print("=" * 64, flush=True)
    go2u.init(conn)
    conn.commit()
    conn.close()


# ---------------------------------------------------------------- helpers
def row_to_shipment(row):
    try:
        payload = json.loads(row["payload"] or "{}")
    except json.JSONDecodeError:
        payload = {}
    payload.update({
        "hawb": row["hawb"],
        "shipperName": row["shipper_name"],
        "consigneeName": row["consignee_name"],
        "courier": row["courier"],
        "status": row["status"],
        "pickupDate": row["pickup_date"],
        "createdAt": row["created_at"],
        "updatedAt": row["updated_at"],
    })
    return payload


def search_shipments(conn, params):
    def one(name):
        values = params.get(name, [""])
        return (values[0] or "").strip()

    clauses, args = [], []
    hawb = one("hawb") or one("reference") or one("q")
    if hawb:
        clauses.append("hawb LIKE ?")
        args.append(f"%{hawb}%")
    name = one("name") or one("customer") or one("shipper")
    if name:
        clauses.append("(shipper_name LIKE ? OR consignee_name LIKE ?)")
        args.extend([f"%{name}%", f"%{name}%"])
    courier = one("courier")
    if courier:
        clauses.append("courier LIKE ?")
        args.append(f"%{courier}%")
    entity = one("entity")
    if entity:
        clauses.append("entity_code = ?")
        args.append(entity)
    status = one("status")
    if status and status not in ("<ALL>", "-ALL-", "ALL", "- Shipment Status -"):
        clauses.append("status = ?")
        args.append(status)
    date_from, date_to = one("date_from"), one("date_to")
    if date_from:
        clauses.append("pickup_date >= ?")
        args.append(date_from)
    if date_to:
        clauses.append("pickup_date <= ?")
        args.append(date_to)
    sql = "SELECT * FROM shipments"
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY pickup_date DESC, created_at DESC LIMIT 500"
    return [row_to_shipment(r) for r in conn.execute(sql, args).fetchall()]


class Handler(BaseHTTPRequestHandler):
    server_version = "Withu/1.0"

    # -- plumbing ---------------------------------------------------------
    def log_message(self, fmt, *args):
        print(f"{self.address_string()} - {fmt % args}", flush=True)

    def send_json(self, obj, status=200, extra_headers=None):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        for key, value in (extra_headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length > 1_000_000:
            raise ValueError("request too large")
        if length == 0:
            return {}
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def session_user(self, conn):
        raw = self.headers.get("Cookie", "")
        jar = cookies.SimpleCookie()
        try:
            jar.load(raw)
        except cookies.CookieError:
            return None
        morsel = jar.get("withu_session")
        if not morsel:
            return None
        token_hash = hashlib.sha256(morsel.value.encode()).hexdigest()
        row = conn.execute(
            """SELECT u.* FROM sessions s
               JOIN users u ON u.id = s.user_id
               WHERE s.token_hash = ? AND s.expires_at > ?""",
            (token_hash, int(time.time()))).fetchone()
        return dict(row) if row else None

    def cookie_header(self, value, max_age):
        secure = (os.environ.get("COOKIE_SECURE") == "1"
                  or self.headers.get("X-Forwarded-Proto") == "https")
        parts = [f"withu_session={value}", "Path=/", "HttpOnly",
                 "SameSite=Lax", f"Max-Age={max_age}"]
        if secure:
            parts.append("Secure")
        return "; ".join(parts)

    def require_user(self, conn, admin=False):
        user = self.session_user(conn)
        if not user:
            self.send_json({"error": "not logged in"}, 401)
            return None
        if admin and user["role"] != "admin":
            self.send_json({"error": "admin only"}, 403)
            return None
        return user

    # -- GET --------------------------------------------------------------
    def do_GET(self):
        parsed = urlparse(self.path)
        path, params = parsed.path, parse_qs(parsed.query)

        if path == "/healthz":
            body = b"ok\n"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if path == "/" or path.startswith("/static/"):
            self.serve_static("index.html" if path == "/" else path[len("/static/"):])
            return

        conn = db()
        try:
            if path == "/api/me":
                user = self.require_user(conn)
                if user:
                    self.send_json({"user": user})
            elif path == "/api/shipments":
                user = self.require_user(conn)
                if user:
                    self.send_json({"shipments": search_shipments(
                        conn, go2u.scope(conn, user, params))})
            elif path.startswith("/api/shipments/"):
                if self.require_user(conn):
                    hawb = unquote(path[len("/api/shipments/"):])
                    row = conn.execute("SELECT * FROM shipments WHERE hawb = ?",
                                       (hawb,)).fetchone()
                    if row:
                        self.send_json({"shipment": row_to_shipment(row)})
                    else:
                        self.send_json({"error": "not found"}, 404)
            elif path == "/api/dispatch/counters":
                user = self.require_user(conn)
                if user:
                    code = go2u.active_entity_code(conn, user)
                    counters = {s: 0 for s in STATUSES}
                    for row in conn.execute(
                            "SELECT status, COUNT(*) c FROM shipments"
                            " WHERE (? IS NULL OR entity_code = ?) GROUP BY status",
                            (code, code)):
                        counters[row["status"]] = row["c"]
                    counters["Total"] = sum(counters[s] for s in STATUSES)
                    self.send_json({"counters": counters})
            elif path == "/api/export.csv":
                user = self.require_user(conn)
                if user:
                    self.export_csv(search_shipments(conn, go2u.scope(conn, user, params)))
            elif path == "/api/users":
                if self.require_user(conn, admin=True):
                    users = [dict(r) for r in conn.execute(
                        "SELECT u.id, u.username, u.role, u.created_at, u.go_role,"
                        " u.name_ar, u.entity_id, b.name_ar AS branch_name"
                        " FROM users u LEFT JOIN branch b ON b.id = u.branch_id"
                        " ORDER BY u.id")]
                    for u in users:
                        u["go_role_ar"] = go2u.ROLE_AR.get(u.get("go_role") or "", u.get("go_role") or "")
                    self.send_json({"users": users})
            elif path.startswith("/api/go/"):
                if self.require_user(conn):
                    go2u_api.handle_get(self, conn, path, params)
            else:
                self.send_json({"error": "not found"}, 404)
        finally:
            conn.close()

    def serve_static(self, name):
        target = (STATIC_DIR / name).resolve()
        if STATIC_DIR.resolve() not in target.parents and target != STATIC_DIR.resolve():
            self.send_json({"error": "not found"}, 404)
            return
        if not target.is_file():
            self.send_json({"error": "not found"}, 404)
            return
        types = {".html": "text/html; charset=utf-8",
                 ".js": "application/javascript; charset=utf-8",
                 ".css": "text/css; charset=utf-8"}
        body = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", types.get(target.suffix, "application/octet-stream"))
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def export_csv(self, shipments):
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(["HAWB", "Reference", "Shipper", "Consignee", "Courier",
                         "Status", "Pickup Date", "COD Amt.", "Origin", "Dest.",
                         "Pcs", "Wgt", "Remarks"])
        for s in shipments:
            writer.writerow([s.get("hawb", ""), s.get("reference", s.get("hawb", "")),
                             s.get("shipperName", ""), s.get("consigneeName", ""),
                             s.get("courier", ""), s.get("status", ""),
                             s.get("pickupDate", ""), s.get("codAmt", ""),
                             s.get("origin", ""), s.get("dest", ""), s.get("pcs", ""),
                             s.get("wgt", ""), s.get("remarks", "")])
        body = ("﻿" + output.getvalue()).encode("utf-8")  # BOM for Excel/Arabic
        self.send_response(200)
        self.send_header("Content-Type", "text/csv; charset=utf-8")
        self.send_header("Content-Disposition",
                         'attachment; filename="withu-shipments.csv"')
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    # -- POST / DELETE ------------------------------------------------------
    def do_POST(self):
        path = urlparse(self.path).path
        try:
            data = self.read_json()
        except (ValueError, json.JSONDecodeError):
            self.send_json({"error": "invalid JSON"}, 400)
            return
        conn = db()
        try:
            if path == "/api/login":
                self.login(conn, data)
            elif path == "/api/logout":
                self.logout(conn)
            elif path == "/api/shipments":
                if self.require_user(conn):
                    self.save_shipment(conn, data)
            elif path.startswith("/api/shipments/") and path.endswith("/status"):
                if self.require_user(conn):
                    hawb = unquote(path[len("/api/shipments/"):-len("/status")])
                    status = str(data.get("status", "")).strip()
                    if status not in STATUSES:
                        self.send_json({"error": "invalid status"}, 400)
                        return
                    cur = conn.execute(
                        "UPDATE shipments SET status = ?, updated_at = ? WHERE hawb = ?",
                        (status, int(time.time()), hawb))
                    conn.commit()
                    if cur.rowcount == 0:
                        self.send_json({"error": "not found"}, 404)
                    else:
                        self.send_json({"ok": True, "hawb": hawb, "status": status})
            elif path == "/api/users":
                if self.require_user(conn, admin=True):
                    self.create_user(conn, data)
            elif path == "/api/go/action":
                go2u_api.handle_post(self, conn, path, data)
            elif path == "/api/change-password":
                user = self.require_user(conn)
                if user:
                    self.change_password(conn, user, data)
            else:
                self.send_json({"error": "not found"}, 404)
        finally:
            conn.close()

    def do_DELETE(self):
        path = urlparse(self.path).path
        conn = db()
        try:
            if path.startswith("/api/shipments/"):
                if self.require_user(conn):
                    hawb = unquote(path[len("/api/shipments/"):])
                    cur = conn.execute("DELETE FROM shipments WHERE hawb = ?", (hawb,))
                    conn.commit()
                    self.send_json({"ok": cur.rowcount > 0},
                                   200 if cur.rowcount else 404)
            elif path.startswith("/api/users/"):
                user = self.require_user(conn, admin=True)
                if user:
                    try:
                        user_id = int(path[len("/api/users/"):])
                    except ValueError:
                        self.send_json({"error": "invalid id"}, 400)
                        return
                    if user_id == user["id"]:
                        self.send_json({"error": "cannot delete yourself"}, 400)
                        return
                    cur = conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
                    conn.commit()
                    self.send_json({"ok": cur.rowcount > 0},
                                   200 if cur.rowcount else 404)
            else:
                self.send_json({"error": "not found"}, 404)
        finally:
            conn.close()

    # -- actions ------------------------------------------------------------
    def login(self, conn, data):
        username = str(data.get("username", "")).strip()
        password = str(data.get("password", ""))
        row = conn.execute("SELECT * FROM users WHERE username = ?",
                           (username,)).fetchone()
        if not row or not verify_password(password, row["password_hash"]):
            time.sleep(0.4)  # slow down guessing a little
            self.send_json({"error": "invalid username or password"}, 401)
            return
        token = secrets.token_urlsafe(32)
        conn.execute("INSERT INTO sessions(token_hash, user_id, expires_at) VALUES(?,?,?)",
                     (hashlib.sha256(token.encode()).hexdigest(), row["id"],
                      int(time.time()) + SESSION_TTL))
        conn.commit()
        self.send_json(
            {"user": {"id": row["id"], "username": row["username"], "role": row["role"]}},
            extra_headers={"Set-Cookie": self.cookie_header(token, SESSION_TTL)})

    def logout(self, conn):
        jar = cookies.SimpleCookie()
        try:
            jar.load(self.headers.get("Cookie", ""))
        except cookies.CookieError:
            pass
        morsel = jar.get("withu_session")
        if morsel:
            conn.execute("DELETE FROM sessions WHERE token_hash = ?",
                         (hashlib.sha256(morsel.value.encode()).hexdigest(),))
            conn.commit()
        self.send_json({"ok": True},
                       extra_headers={"Set-Cookie": self.cookie_header("", 0)})

    def save_shipment(self, conn, data):
        if not isinstance(data, dict):
            self.send_json({"error": "invalid shipment"}, 400)
            return
        hawb = str(data.get("hawb", "")).strip()
        if not hawb:
            hawb = "WU" + str(int(time.time()))[-8:] + secrets.token_hex(2).upper()
            data["hawb"] = hawb
        status = str(data.get("status", "Draft")).strip() or "Draft"
        if status not in STATUSES:
            status = "Draft"
        data["status"] = status
        now = int(time.time())
        existing = conn.execute("SELECT created_at FROM shipments WHERE hawb = ?",
                                (hawb,)).fetchone()
        conn.execute(
            """INSERT INTO shipments(hawb, shipper_name, consignee_name, courier,
                   status, pickup_date, payload, created_at, updated_at)
               VALUES(?,?,?,?,?,?,?,?,?)
               ON CONFLICT(hawb) DO UPDATE SET
                   shipper_name=excluded.shipper_name,
                   consignee_name=excluded.consignee_name,
                   courier=excluded.courier, status=excluded.status,
                   pickup_date=excluded.pickup_date, payload=excluded.payload,
                   updated_at=excluded.updated_at""",
            (hawb, str(data.get("shipperName", ""))[:200],
             str(data.get("consigneeName", ""))[:200],
             str(data.get("courier") or data.get("pickupBy", ""))[:200],
             status, str(data.get("pickupDate", ""))[:32],
             json.dumps(data, ensure_ascii=False),
             existing["created_at"] if existing else now, now))
        conn.commit()
        self.send_json({"ok": True, "hawb": hawb, "status": status})

    def create_user(self, conn, data):
        username = str(data.get("username", "")).strip()
        password = str(data.get("password", ""))
        role = data.get("role") if data.get("role") in ("admin", "user") else "user"
        if len(username) < 3 or len(password) < 8:
            self.send_json({"error": "username >= 3 chars, password >= 8 chars"}, 400)
            return
        try:
            cur = conn.execute(
                "INSERT INTO users(username, password_hash, role, created_at) VALUES(?,?,?,?)",
                (username, hash_password(password), role, int(time.time())))
            conn.commit()
        except sqlite3.IntegrityError:
            self.send_json({"error": "username already exists"}, 409)
            return
        self.send_json({"ok": True, "id": cur.lastrowid, "username": username,
                        "role": role}, 201)

    def change_password(self, conn, user, data):
        row = conn.execute("SELECT password_hash FROM users WHERE id = ?",
                           (user["id"],)).fetchone()
        if not row or not verify_password(str(data.get("current", "")),
                                          row["password_hash"]):
            self.send_json({"error": "current password is wrong"}, 401)
            return
        new_password = str(data.get("new", ""))
        if len(new_password) < 8:
            self.send_json({"error": "new password >= 8 chars"}, 400)
            return
        conn.execute("UPDATE users SET password_hash = ? WHERE id = ?",
                     (hash_password(new_password), user["id"]))
        conn.commit()
        self.send_json({"ok": True})


def main():
    init_db()
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print(f"Withu Shipment System listening on 0.0.0.0:{PORT} "
          f"(database: {DATABASE_PATH})", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
