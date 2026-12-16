"""GO2U layer on top of the Withu system.

The Withu screens, API and tables stay exactly as they are. This module adds:
  * the unified Egypt + Oman entity model,
  * the 22-step pickup-to-COD flow,
  * the extra screens (sorting, consol, receiving, runsheet, debriefing,
    cashier, bank deposit, COD settlement).

Everything the Withu screens show is kept in sync from here, so their five
screens display the live data without any change to their code.
"""
import json
import secrets
import sqlite3
import time
from datetime import datetime

# ------------------------------------------------------------------ labels
STATUS_AR = {
    "new": "أوردر جديد",
    "with_courier": "مع المندوب",
    "at_dispatch": "في مجمع الديسباتشر",
    "assigned": "مسند للمندوب",
    "picked": "اتستلمت من الشيبر",
    "at_branch": "في الفرع",
    "sorted": "اتفزرت",
    "to_hub": "في الطريق للمركز",
    "at_hub": "في المركز الرئيسي",
    "sorted_hub": "اتفزرت في المركز",
    "loaded": "اتحمّلت",
    "at_dest": "في مكتب الفرع المستلم",
    "sorted_dest": "اتفزرت في الفرع المستلم",
    "out_for_delivery": "مع المندوب (ران شيت)",
    "delivered": "تم التسليم",
    "not_delivered": "لم يتم التسليم",
    "returning": "راجع الفرع",
    "debriefed": "اتسلّمت في الدبريفينج",
    "cash_handed": "الكاش اتسلّم",
    "cashier_closed": "الكاشير قفل",
    "deposited": "اتودع في البنك",
    "cod_settled": "COD اتسوّى للشيبر",
}

ROLE_AR = {
    "owner": "المالك",
    "admin": "أدمن",
    "shipper": "شيبر",
    "courier": "مندوب",
    "dispatcher": "ديسباتشر",
    "receiver": "موظف استلام",
    "sorter": "سورتنج",
    "driver": "سواق",
    "loader": "لودينج",
    "dest_clerk": "موظف فرع مستلم",
    "debrief": "دبريفينج",
    "cashier": "كاشير",
    "treasury": "خزينة",
    "accountant": "محاسب",
}

# (step, Arabic title, who does it)
STEPS = [
    (1, "الشيبر يعمل أوردر استلام", "shipper"),
    (2, "المندوب يستلم الريفيرنس", "courier"),
    (3, "المندوب يودي الريفيرنس مجمع الديسباتشر", "courier"),
    (4, "الديسباتشر يحوّل الريفيرنس على مندوب", "dispatcher"),
    (5, "المندوب يستلم من الشيبر (بيكب)", "courier"),
    (6, "موظف يستلم الأوردر بيكب", "receiver"),
    (7, "سورتنج الفرع", "sorter"),
    (8, "سواق السيارة للمركز الرئيسي", "driver"),
    (9, "استلام في المركز الرئيسي", "receiver"),
    (10, "سورتنج في المركز الرئيسي", "sorter"),
    (11, "لودينج للشحنات في سيارة الفرع", "loader"),
    (12, "استلام في مكتب الفرع المستلم", "dest_clerk"),
    (13, "سورتنج في الفرع المستلم", "sorter"),
    (14, "ران شيت لمندوب الفرع", "dispatcher"),
    (15, "المندوب يسلّم ويحصّل الفلوس", "courier"),
    (16, "المندوب يشوف المسلَّم واللي ما اتسلّمش", "courier"),
    (17, "المندوب يرجع للدبريفينج", "courier"),
    (18, "موظف الدبريفينج يستلم من المندوب", "debrief"),
    (19, "المندوب يسلّم المبلغ للكاشير", "courier"),
    (20, "الكاشير يستلم ويقفل الريبورت", "cashier"),
    (21, "موظف يودّع المبلغ في البنك", "treasury"),
    (22, "المحاسب يراجع ويبعت COD للشيبر", "accountant"),
]
STEP_TITLE = {n: t for n, t, _ in STEPS}

NOT_DELIVERED_REASONS = ["لا يوجد أحد", "لا يرد", "عنوان غلط", "منطقة تانية",
                         "رفض الاستلام", "تأجيل التسليم"]

# Withu's own status list, for keeping their screens in sync
WITHU_STATUS = {
    "new": "Draft",
    "with_courier": "Un-Assigned",
    "at_dispatch": "Un-Assigned",
    "assigned": "Assigned",
    "picked": "Assigned",
    "at_branch": "Relayed",
    "sorted": "Relayed",
    "to_hub": "Relayed",
    "at_hub": "Relayed",
    "sorted_hub": "Relayed",
    "loaded": "Relayed",
    "at_dest": "Relayed",
    "sorted_dest": "Relayed",
    "out_for_delivery": "Relayed",
    "delivered": "Completed",
    "not_delivered": "Pending Details",
    "returning": "Pending Details",
    "debriefed": "Pending Details",
    "cash_handed": "Completed",
    "cashier_closed": "Completed",
    "deposited": "Completed",
    "cod_settled": "Completed",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS entity (
  id INTEGER PRIMARY KEY,
  code TEXT UNIQUE NOT NULL,
  name_ar TEXT NOT NULL,
  currency TEXT NOT NULL,
  tz TEXT NOT NULL,
  prefix TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS branch (
  id INTEGER PRIMARY KEY,
  entity_id INTEGER NOT NULL REFERENCES entity(id),
  code TEXT NOT NULL,
  name_ar TEXT NOT NULL,
  kind TEXT NOT NULL,
  city TEXT,
  UNIQUE(entity_id, code)
);
CREATE TABLE IF NOT EXISTS shipper (
  id INTEGER PRIMARY KEY,
  entity_id INTEGER NOT NULL REFERENCES entity(id),
  account_no TEXT NOT NULL,
  name_ar TEXT NOT NULL,
  phone TEXT,
  bank_name TEXT,
  bank_account TEXT,
  active INTEGER NOT NULL DEFAULT 1,
  UNIQUE(entity_id, account_no)
);
CREATE TABLE IF NOT EXISTS pickup_order (
  id INTEGER PRIMARY KEY,
  entity_id INTEGER NOT NULL REFERENCES entity(id),
  ref_no TEXT NOT NULL,
  shipper_id INTEGER NOT NULL REFERENCES shipper(id),
  branch_id INTEGER NOT NULL REFERENCES branch(id),
  courier_id INTEGER REFERENCES users(id),
  parcels_expected INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'new',
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL,
  pickup_at TEXT,
  received_at TEXT,
  notes TEXT,
  UNIQUE(entity_id, ref_no)
);
CREATE TABLE IF NOT EXISTS trip (
  id INTEGER PRIMARY KEY,
  entity_id INTEGER NOT NULL REFERENCES entity(id),
  trip_no TEXT NOT NULL,
  vehicle_plate TEXT,
  driver_user_id INTEGER REFERENCES users(id),
  from_branch_id INTEGER NOT NULL REFERENCES branch(id),
  to_branch_id INTEGER NOT NULL REFERENCES branch(id),
  departed_at TEXT,
  arrived_at TEXT,
  status TEXT NOT NULL DEFAULT 'open',
  UNIQUE(entity_id, trip_no)
);
CREATE TABLE IF NOT EXISTS consol (
  id INTEGER PRIMARY KEY,
  entity_id INTEGER NOT NULL REFERENCES entity(id),
  consol_no TEXT NOT NULL,
  from_branch_id INTEGER NOT NULL REFERENCES branch(id),
  to_branch_id INTEGER NOT NULL REFERENCES branch(id),
  trip_id INTEGER REFERENCES trip(id),
  seal_no TEXT,
  weight REAL NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'open',
  created_at TEXT NOT NULL,
  UNIQUE(entity_id, consol_no)
);
CREATE TABLE IF NOT EXISTS runsheet (
  id INTEGER PRIMARY KEY,
  entity_id INTEGER NOT NULL REFERENCES entity(id),
  run_no TEXT NOT NULL,
  courier_id INTEGER NOT NULL REFERENCES users(id),
  branch_id INTEGER NOT NULL REFERENCES branch(id),
  run_date TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'open',
  cash_expected REAL NOT NULL DEFAULT 0,
  cash_collected REAL NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  closed_at TEXT,
  UNIQUE(entity_id, run_no)
);
CREATE TABLE IF NOT EXISTS shipment (
  id INTEGER PRIMARY KEY,
  entity_id INTEGER NOT NULL REFERENCES entity(id),
  go_no TEXT NOT NULL,
  pickup_order_id INTEGER REFERENCES pickup_order(id),
  shipper_id INTEGER NOT NULL REFERENCES shipper(id),
  consignee_name TEXT NOT NULL,
  consignee_phone TEXT,
  address TEXT,
  area TEXT,
  pieces INTEGER NOT NULL DEFAULT 1,
  weight REAL NOT NULL DEFAULT 0,
  cod_amount REAL NOT NULL DEFAULT 0,
  delivery_code TEXT,
  status TEXT NOT NULL DEFAULT 'new',
  current_branch_id INTEGER REFERENCES branch(id),
  courier_id INTEGER REFERENCES users(id),
  runsheet_id INTEGER REFERENCES runsheet(id),
  consol_id INTEGER REFERENCES consol(id),
  non_delivery_reason TEXT,
  delivered_at TEXT,
  proof_path TEXT,
  created_at TEXT NOT NULL,
  UNIQUE(entity_id, go_no)
);
CREATE TABLE IF NOT EXISTS debriefing (
  id INTEGER PRIMARY KEY,
  entity_id INTEGER NOT NULL REFERENCES entity(id),
  dbf_no TEXT NOT NULL,
  courier_id INTEGER NOT NULL REFERENCES users(id),
  branch_id INTEGER NOT NULL REFERENCES branch(id),
  runsheet_id INTEGER REFERENCES runsheet(id),
  received_count INTEGER NOT NULL DEFAULT 0,
  undelivered_count INTEGER NOT NULL DEFAULT 0,
  cash_amount REAL NOT NULL DEFAULT 0,
  clerk_user_id INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL,
  closed_at TEXT,
  UNIQUE(entity_id, dbf_no)
);
CREATE TABLE IF NOT EXISTS cash_receipt (
  id INTEGER PRIMARY KEY,
  entity_id INTEGER NOT NULL REFERENCES entity(id),
  csh_no TEXT NOT NULL,
  debriefing_id INTEGER REFERENCES debriefing(id),
  courier_id INTEGER REFERENCES users(id),
  cashier_user_id INTEGER REFERENCES users(id),
  amount REAL NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'open',
  created_at TEXT NOT NULL,
  closed_at TEXT,
  UNIQUE(entity_id, csh_no)
);
CREATE TABLE IF NOT EXISTS bank_deposit (
  id INTEGER PRIMARY KEY,
  entity_id INTEGER NOT NULL REFERENCES entity(id),
  dep_no TEXT NOT NULL,
  cash_receipt_id INTEGER REFERENCES cash_receipt(id),
  amount REAL NOT NULL DEFAULT 0,
  bank_name TEXT,
  slip_path TEXT,
  user_id INTEGER REFERENCES users(id),
  deposited_at TEXT,
  UNIQUE(entity_id, dep_no)
);
CREATE TABLE IF NOT EXISTS cod_settlement (
  id INTEGER PRIMARY KEY,
  entity_id INTEGER NOT NULL REFERENCES entity(id),
  stl_no TEXT NOT NULL,
  shipper_id INTEGER NOT NULL REFERENCES shipper(id),
  period_from TEXT,
  period_to TEXT,
  amount REAL NOT NULL DEFAULT 0,
  accountant_user_id INTEGER REFERENCES users(id),
  status TEXT NOT NULL DEFAULT 'open',
  created_at TEXT NOT NULL,
  sent_at TEXT,
  UNIQUE(entity_id, stl_no)
);
CREATE TABLE IF NOT EXISTS shipment_event (
  id INTEGER PRIMARY KEY,
  shipment_id INTEGER NOT NULL REFERENCES shipment(id),
  step_no INTEGER NOT NULL,
  from_status TEXT,
  to_status TEXT NOT NULL,
  actor_user_id INTEGER REFERENCES users(id),
  branch_id INTEGER REFERENCES branch(id),
  note TEXT,
  at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS cash_ledger (
  id INTEGER PRIMARY KEY,
  entity_id INTEGER NOT NULL REFERENCES entity(id),
  holder_user_id INTEGER REFERENCES users(id),
  kind TEXT NOT NULL,
  amount REAL NOT NULL,
  ref_table TEXT,
  ref_id INTEGER,
  at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS go2u_pref (
  user_id INTEGER PRIMARY KEY,
  entity_code TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_ship_status ON shipment(entity_id, status);
CREATE INDEX IF NOT EXISTS ix_ship_pickup ON shipment(pickup_order_id);
CREATE INDEX IF NOT EXISTS ix_ev_ship ON shipment_event(shipment_id, step_no);
"""


# ------------------------------------------------------------------ helpers
def now():
    return datetime.now().replace(microsecond=0).isoformat(sep=" ")


def init(conn):
    conn.executescript(SCHEMA)
    have = {r[1] for r in conn.execute("PRAGMA table_info(users)")}
    for name, ddl in [("entity_id", "INTEGER"), ("go_role", "TEXT"),
                      ("name_ar", "TEXT"), ("branch_id", "INTEGER"),
                      ("shipper_id", "INTEGER"), ("active", "INTEGER DEFAULT 1")]:
        if name not in have:
            conn.execute("ALTER TABLE users ADD COLUMN %s %s" % (name, ddl))
    conn.commit()


def row(cur):
    return dict(cur) if cur is not None else None


def one(conn, sql, args=()):
    return row(conn.execute(sql, args).fetchone())


def all_(conn, sql, args=()):
    return [dict(r) for r in conn.execute(sql, args).fetchall()]


def money(amount, currency):
    return "%s %s" % (format(float(amount or 0), ",.2f"), currency)


def is_owner(user):
    return user.get("go_role") in ("owner", "admin") or user.get("role") == "admin"


def may(user, *roles):
    return is_owner(user) or user.get("go_role") in roles


def need(user, *roles):
    if not may(user, *roles):
        raise PermissionError("الدور ده مش مسموح له بالفعل")


def next_no(conn, entity, table, column, kind, width=4):
    prefix = "%s-%s-" % (kind, entity["prefix"])
    got = conn.execute(
        "SELECT %s FROM %s WHERE entity_id=? AND %s LIKE ? ORDER BY id DESC LIMIT 1"
        % (column, table, column), (entity["id"], prefix + "%")).fetchone()
    n = 1
    if got:
        digits = "".join(ch for ch in got[0][len(prefix):] if ch.isdigit())
        n = int(digits or 0) + 1
    return "%s%0*d" % (prefix, width, n)


def log(conn, shipment_id, step, from_status, to_status, actor, branch_id=None, note=None):
    conn.execute(
        "INSERT INTO shipment_event(shipment_id,step_no,from_status,to_status,"
        "actor_user_id,branch_id,note,at) VALUES(?,?,?,?,?,?,?,?)",
        (shipment_id, step, from_status, to_status, actor["id"], branch_id, note, now()))


def sync_withu(conn, shipment_id):
    """Keep the Withu screens showing the same shipment and status."""
    s = one(conn, "SELECT * FROM shipment WHERE id=?", (shipment_id,))
    if not s:
        return
    shipper = one(conn, "SELECT * FROM shipper WHERE id=?", (s["shipper_id"],))
    courier = one(conn, "SELECT name_ar FROM users WHERE id=?", (s["courier_id"],)) if s["courier_id"] else None
    order = one(conn, "SELECT ref_no FROM pickup_order WHERE id=?",
                (s["pickup_order_id"],)) if s["pickup_order_id"] else None
    payload = {
        "hawb": s["go_no"], "reference": (order["ref_no"] if order else s["go_no"]),
        "shipperName": shipper["name_ar"] if shipper else "",
        "shipperAccount": shipper["account_no"] if shipper else "",
        "consigneeName": s["consignee_name"], "consigneePhone": s["consignee_phone"],
        "origin": "", "dest": s["area"] or "", "pcs": s["pieces"], "wgt": s["weight"],
        "type": "OND", "codAmt": s["cod_amount"],
        "pickupDate": (s["created_at"] or "")[:10],
        "remarks": "GO2U", "statusAr": STATUS_AR.get(s["status"], s["status"]),
    }
    st = WITHU_STATUS.get(s["status"], "Draft")
    ent_code = one(conn, "SELECT code FROM entity WHERE id=?", (s["entity_id"],))["code"]
    existing = conn.execute("SELECT created_at FROM shipments WHERE hawb=?", (s["go_no"],)).fetchone()
    ts = int(time.time())
    conn.execute(
        "INSERT INTO shipments(hawb,shipper_name,consignee_name,courier,status,"
        "pickup_date,payload,created_at,updated_at,entity_code)"
        " VALUES(?,?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(hawb) DO UPDATE SET shipper_name=excluded.shipper_name,"
        "consignee_name=excluded.consignee_name,courier=excluded.courier,"
        "status=excluded.status,pickup_date=excluded.pickup_date,"
        "payload=excluded.payload,updated_at=excluded.updated_at,"
        "entity_code=excluded.entity_code",
        (s["go_no"], payload["shipperName"], s["consignee_name"],
         courier["name_ar"] if courier else "", st, payload["pickupDate"],
         json.dumps(payload, ensure_ascii=False),
         existing["created_at"] if existing else ts, ts, ent_code))


def move(conn, shipment_ids, step, to_status, actor, branch_id=None, note=None):
    moved = 0
    for sid in shipment_ids:
        s = one(conn, "SELECT * FROM shipment WHERE id=?", (sid,))
        if not s:
            raise ValueError("شحنة غير موجودة: %s" % sid)
        conn.execute("UPDATE shipment SET status=?, current_branch_id=COALESCE(?,current_branch_id) "
                     "WHERE id=?", (to_status, branch_id, sid))
        log(conn, sid, step, s["status"], to_status, actor, branch_id, note)
        sync_withu(conn, sid)
        moved += 1
    return moved


def ship_ids(conn, where, args=()):
    return [r[0] for r in conn.execute("SELECT id FROM shipment WHERE " + where + " ORDER BY id", args)]


# ------------------------------------------------------------------ context
def profile(conn, user_id):
    u = one(conn, "SELECT * FROM users WHERE id=?", (user_id,))
    if not u:
        return None
    b = one(conn, "SELECT * FROM branch WHERE id=?", (u["branch_id"],)) if u.get("branch_id") else None
    out = {
        "id": u["id"], "username": u["username"], "role": u.get("go_role") or u["role"],
        "role_ar": ROLE_AR.get(u.get("go_role") or u["role"], u.get("go_role") or u["role"]),
        "name_ar": u.get("name_ar") or u["username"],
        "entity_id": u.get("entity_id"),
        "branch": ({"id": b["id"], "name_ar": b["name_ar"], "kind": b["kind"]} if b else None),
        "shipper_id": u.get("shipper_id"),
        "owner": is_owner(u),
    }
    return out


def active_entity(conn, user):
    entities = all_(conn, "SELECT * FROM entity ORDER BY id")
    if not entities:
        return None, []
    if user["entity_id"]:
        allowed = [e for e in entities if e["id"] == user["entity_id"]]
    else:
        allowed = entities
    pref = one(conn, "SELECT entity_code FROM go2u_pref WHERE user_id=?", (user["id"],))
    chosen = None
    if pref:
        chosen = next((e for e in allowed if e["code"] == pref["entity_code"]), None)
    if not chosen:
        chosen = allowed[0]
    return chosen, allowed


def active_entity_code(conn, user):
    ent, _ = active_entity(conn, user)
    return ent["code"] if ent else None


def scope(conn, user, params):
    """Pin a Withu query to the entity the session is working in."""
    code = active_entity_code(conn, user)
    out = dict(params)
    if code:
        out["entity"] = [code]
    return out


# ------------------------------------------------------------------ state
def build_state(conn, user):
    ent, allowed = active_entity(conn, user)
    if not ent:
        return {"error": "مفيش كيانات"}
    eid = ent["id"]
    cur = ent["currency"]
    me = profile(conn, user["id"])
    branch = me["branch"]

    dashboard = []
    for code, label in STATUS_AR.items():
        n = conn.execute("SELECT COUNT(*) FROM shipment WHERE entity_id=? AND status=?",
                         (eid, code)).fetchone()[0]
        dashboard.append({"code": code, "label": label, "count": n})

    pickups = all_(
        conn, "SELECT p.*, s.name_ar AS shipper_name, s.account_no, b.name_ar AS branch_name,"
              " u.name_ar AS courier_name FROM pickup_order p"
              " JOIN shipper s ON s.id=p.shipper_id JOIN branch b ON b.id=p.branch_id"
              " LEFT JOIN users u ON u.id=p.courier_id WHERE p.entity_id=?"
              " ORDER BY p.id DESC LIMIT 20", (eid,))
    for p in pickups:
        p["status_ar"] = STATUS_AR.get(p["status"], p["status"])
        p["shipments"] = all_(
            conn, "SELECT * FROM shipment WHERE pickup_order_id=? ORDER BY id", (p["id"],))
        for s in p["shipments"]:
            s["status_ar"] = STATUS_AR.get(s["status"], s["status"])
            s["cod_txt"] = money(s["cod_amount"], cur)

    sortable = []
    if branch:
        sortable = all_(
            conn, "SELECT * FROM shipment WHERE entity_id=? AND current_branch_id=?"
                  " AND status IN ('at_branch','at_hub','at_dest') ORDER BY id",
            (eid, branch["id"]))
        for s in sortable:
            s["status_ar"] = STATUS_AR.get(s["status"], s["status"])
            s["cod_txt"] = money(s["cod_amount"], cur)

    consols = all_(
        conn, "SELECT c.*, fb.name_ar AS from_name, fb.kind AS from_kind, tb.name_ar AS to_name,"
              " t.trip_no, t.vehicle_plate, u.name_ar AS driver_name FROM consol c"
              " JOIN branch fb ON fb.id=c.from_branch_id JOIN branch tb ON tb.id=c.to_branch_id"
              " LEFT JOIN trip t ON t.id=c.trip_id LEFT JOIN users u ON u.id=t.driver_user_id"
              " WHERE c.entity_id=? AND c.status IN ('open','departed') ORDER BY c.id DESC", (eid,))
    for c in consols:
        c["count"] = conn.execute("SELECT COUNT(*) FROM shipment WHERE consol_id=?", (c["id"],)).fetchone()[0]
        if c["status"] == "open":
            c["next_step"] = 11 if c["from_kind"] == "hub" else 8
        else:
            c["next_step"] = 12 if c["to_name"] and c["from_kind"] == "hub" else 9
        c["next_label"] = STEP_TITLE.get(c["next_step"], "")

    arrivals = []
    if branch:
        arrivals = all_(
            conn, "SELECT c.*, fb.name_ar AS from_name, fb.kind AS from_kind, tb.name_ar AS to_name"
                  " FROM consol c JOIN branch fb ON fb.id=c.from_branch_id"
                  " JOIN branch tb ON tb.id=c.to_branch_id"
                  " WHERE c.entity_id=? AND c.status='departed' AND c.to_branch_id=?"
                  " ORDER BY c.id DESC", (eid, branch["id"]))
        for c in arrivals:
            c["count"] = conn.execute("SELECT COUNT(*) FROM shipment WHERE consol_id=?", (c["id"],)).fetchone()[0]
            c["next_step"] = 9 if branch["kind"] == "hub" else 12
            c["next_label"] = STEP_TITLE.get(c["next_step"], "")

    runsheet_candidates = []
    runsheets = []
    if branch:
        runsheet_candidates = all_(
            conn, "SELECT * FROM shipment WHERE entity_id=? AND current_branch_id=?"
                  " AND status='sorted_dest' ORDER BY id", (eid, branch["id"]))
        for s in runsheet_candidates:
            s["cod_txt"] = money(s["cod_amount"], cur)
        runsheets = all_(
            conn, "SELECT r.*, u.name_ar AS courier_name FROM runsheet r"
                  " JOIN users u ON u.id=r.courier_id WHERE r.entity_id=?"
                  " ORDER BY r.id DESC LIMIT 10", (eid,))
        for r in runsheets:
            r["count"] = conn.execute("SELECT COUNT(*) FROM shipment WHERE runsheet_id=?", (r["id"],)).fetchone()[0]
            r["cash_txt"] = money(r["cash_expected"], cur)

    couriers = all_(conn, "SELECT id, name_ar FROM users WHERE entity_id=? AND go_role='courier'"
                          " ORDER BY name_ar", (eid,))
    drivers = all_(conn, "SELECT id, name_ar FROM users WHERE entity_id=?"
                         " AND go_role IN ('driver','loader') ORDER BY name_ar", (eid,))

    tasks = {"refs": [], "deliveries": [], "back": [], "cash": []}
    if me["role"] == "courier":
        tasks["refs"] = all_(
            conn, "SELECT p.*, s.name_ar AS shipper_name, b.name_ar AS branch_name FROM pickup_order p"
                  " JOIN shipper s ON s.id=p.shipper_id JOIN branch b ON b.id=p.branch_id"
                  " WHERE p.entity_id=? AND ((p.status='new' AND p.branch_id=?)"
                  " OR (p.courier_id=? AND p.status IN ('with_courier','assigned')))"
                  " ORDER BY p.id DESC", (eid, branch["id"] if branch else 0, me["id"]))
        for p in tasks["refs"]:
            p["status_ar"] = STATUS_AR.get(p["status"], p["status"])
            p["parcels"] = conn.execute("SELECT COUNT(*) FROM shipment WHERE pickup_order_id=?",
                                        (p["id"],)).fetchone()[0]
        tasks["deliveries"] = all_(
            conn, "SELECT * FROM shipment WHERE entity_id=? AND courier_id=? AND status='out_for_delivery'"
                  " ORDER BY id", (eid, me["id"]))
        for s in tasks["deliveries"]:
            s["cod_txt"] = money(s["cod_amount"], cur)
        tasks["back"] = all_(
            conn, "SELECT * FROM shipment WHERE entity_id=? AND courier_id=?"
                  " AND status IN ('delivered','not_delivered') ORDER BY id", (eid, me["id"]))
        for s in tasks["back"]:
            s["status_ar"] = STATUS_AR.get(s["status"], s["status"])
        tasks["cash"] = all_(
            conn, "SELECT d.* FROM debriefing d WHERE d.entity_id=? AND d.courier_id=?"
                  " AND NOT EXISTS (SELECT 1 FROM cash_receipt c WHERE c.debriefing_id=d.id)"
                  " ORDER BY d.id DESC", (eid, me["id"]))
        for d in tasks["cash"]:
            d["cash_txt"] = money(d["cash_amount"], cur)

    debrief_queue = all_(
        conn, "SELECT courier_id, COUNT(*) AS n, SUM(CASE WHEN status='delivered' THEN cod_amount ELSE 0 END) AS cash,"
              " u.name_ar AS courier_name FROM shipment s JOIN users u ON u.id=s.courier_id"
              " WHERE s.entity_id=? AND s.status='returning' GROUP BY courier_id", (eid,))
    for d in debrief_queue:
        d["cash_txt"] = money(d["cash"], cur)

    cashier_queue = all_(
        conn, "SELECT c.*, u.name_ar AS courier_name, d.dbf_no FROM cash_receipt c"
              " LEFT JOIN users u ON u.id=c.courier_id LEFT JOIN debriefing d ON d.id=c.debriefing_id"
              " WHERE c.entity_id=? AND c.status='open' ORDER BY c.id DESC", (eid,))
    for c in cashier_queue:
        c["amount_txt"] = money(c["amount"], cur)

    bank_queue = all_(
        conn, "SELECT c.*, u.name_ar AS courier_name FROM cash_receipt c"
              " LEFT JOIN users u ON u.id=c.courier_id WHERE c.entity_id=? AND c.status='closed'"
              " AND NOT EXISTS (SELECT 1 FROM bank_deposit b WHERE b.cash_receipt_id=c.id)"
              " ORDER BY c.id DESC", (eid,))
    for c in bank_queue:
        c["amount_txt"] = money(c["amount"], cur)

    shippers = all_(conn, "SELECT * FROM shipper WHERE entity_id=? ORDER BY account_no", (eid,))
    due = all_(
        conn, "SELECT shipper_id, COUNT(*) AS n, SUM(cod_amount) AS amount FROM shipment"
              " WHERE entity_id=? AND status='deposited' AND delivered_at IS NOT NULL"
              " GROUP BY shipper_id", (eid,))
    for d in due:
        d["amount_txt"] = money(d["amount"], cur)
        d["shipper"] = next((s["name_ar"] for s in shippers if s["id"] == d["shipper_id"]), "")
    settlements = all_(
        conn, "SELECT c.*, s.name_ar AS shipper_name FROM cod_settlement c"
              " JOIN shipper s ON s.id=c.shipper_id WHERE c.entity_id=? ORDER BY c.id DESC LIMIT 10", (eid,))
    for s in settlements:
        s["amount_txt"] = money(s["amount"], cur)

    events = all_(
        conn, "SELECT e.*, s.go_no, u.name_ar AS actor_name FROM shipment_event e"
              " JOIN shipment s ON s.id=e.shipment_id LEFT JOIN users u ON u.id=e.actor_user_id"
              " WHERE s.entity_id=? ORDER BY e.id DESC LIMIT 12", (eid,))
    for e in events:
        e["step_title"] = STEP_TITLE.get(e["step_no"], "")
        e["status_ar"] = STATUS_AR.get(e["to_status"], e["to_status"])

    return {
        "entity": {"code": ent["code"], "name_ar": ent["name_ar"], "currency": cur, "prefix": ent["prefix"]},
        "entities": [{"code": e["code"], "name_ar": e["name_ar"]} for e in allowed],
        "user": me,
        "dashboard": dashboard,
        "pickups": pickups,
        "sortable": sortable,
        "consols": consols,
        "arrivals": arrivals,
        "runsheet_candidates": runsheet_candidates,
        "runsheets": runsheets,
        "couriers": couriers,
        "drivers": drivers,
        "tasks": tasks,
        "debrief_queue": debrief_queue,
        "cashier_queue": cashier_queue,
        "bank_queue": bank_queue,
        "shippers": shippers,
        "due": due,
        "settlements": settlements,
        "events": events,
        "reasons": NOT_DELIVERED_REASONS,
        "steps": [{"n": n, "title": t, "role": r} for n, t, r in STEPS],
        "statuses": STATUS_AR,
        "branches": all_(conn, "SELECT * FROM branch WHERE entity_id=? ORDER BY id", (eid,)),
    }


def timeline(conn, shipment_id):
    s = one(conn, "SELECT * FROM shipment WHERE id=?", (shipment_id,))
    if not s:
        return None
    ent = one(conn, "SELECT * FROM entity WHERE id=?", (s["entity_id"],))
    rows = all_(
        conn, "SELECT e.*, u.name_ar AS actor_name, b.name_ar AS branch_name FROM shipment_event e"
              " LEFT JOIN users u ON u.id=e.actor_user_id LEFT JOIN branch b ON b.id=e.branch_id"
              " WHERE e.shipment_id=? ORDER BY e.step_no, e.id", (shipment_id,))
    for r in rows:
        r["step_title"] = STEP_TITLE.get(r["step_no"], "")
        r["status_ar"] = STATUS_AR.get(r["to_status"], r["to_status"])
    s["status_ar"] = STATUS_AR.get(s["status"], s["status"])
    s["cod_txt"] = money(s["cod_amount"], ent["currency"])
    return {"shipment": s, "events": rows, "currency": ent["currency"]}
