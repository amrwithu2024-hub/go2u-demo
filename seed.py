"""Seed the unified GO2U system: two entities, their branches, staff and shippers.

Idempotent: safe to run on every start.
"""
import os
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import server  # noqa: E402  (brings db(), hash_password(), init_db())
import go2u  # noqa: E402

DEMO_PASSWORD = os.environ.get("DEMO_PASSWORD", "123456")

ENTITIES = [
    # code, name_ar, currency, tz, prefix
    ("EG", "GO2U Express.EG", "EGP", "Africa/Cairo", "EG"),
    ("OM", "GO2U Express.OM", "OMR", "Asia/Muscat", "OM"),
]

BRANCHES = {
    "EG": [
        ("CAI-DISP", "مجمع الديسباتشر - القاهرة", "dispatch", "القاهرة"),
        ("CAI-HUB", "المركز الرئيسي - القاهرة", "hub", "القاهرة"),
        ("SOHAG", "مكتب سوهاج", "office", "سوهاج"),
    ],
    "OM": [
        ("MCT-DISP", "مجمع الديسباتشر - مسقط", "dispatch", "مسقط"),
        ("MCT-HUB", "المركز الرئيسي - مسقط", "hub", "مسقط"),
        ("SAL", "مكتب صلالة", "office", "صلالة"),
    ],
}

SHIPPERS = {
    "EG": [("1001", "شيبر النيل للتجارة", "+201000000001", "البنك الأهلي المصري", "1234567890")],
    "OM": [("1001", "شيبر مسقط للتجارة", "+96890000001", "بنك مسقط", "0123456789")],
}

# username, go_role, name_ar, branch code (None = no branch), shipper account
USERS = {
    "EG": [
        ("shipper_eg", "shipper", "شيبر النيل", None, "1001"),
        ("courier_eg", "courier", "سالم", "CAI-DISP", None),
        ("dispatcher_eg", "dispatcher", "هدى", "CAI-DISP", None),
        ("receiver_eg", "receiver", "أيمن", "CAI-DISP", None),
        ("sorter_eg", "sorter", "كريم", "CAI-DISP", None),
        ("driver_eg", "driver", "رامي", "CAI-HUB", None),
        ("receiver_hub_eg", "receiver", "نيرة", "CAI-HUB", None),
        ("sorter_hub_eg", "sorter", "طارق", "CAI-HUB", None),
        ("loader_eg", "loader", "سيد", "CAI-HUB", None),
        ("dest_clerk_eg", "dest_clerk", "منى", "SOHAG", None),
        ("sorter_dest_eg", "sorter", "هشام", "SOHAG", None),
        ("dispatcher_dest_eg", "dispatcher", "حسن", "SOHAG", None),
        ("courier_dest_eg", "courier", "محمود", "SOHAG", None),
        ("debrief_eg", "debrief", "إيمان", "SOHAG", None),
        ("cashier_eg", "cashier", "سمير", "SOHAG", None),
        ("treasury_eg", "treasury", "وليد", "SOHAG", None),
        ("accountant_eg", "accountant", "أشرف", "SOHAG", None),
    ],
    "OM": [
        ("shipper_om", "shipper", "شيبر مسقط", None, "1001"),
        ("courier_om", "courier", "سعيد", "MCT-DISP", None),
        ("dispatcher_om", "dispatcher", "فاطمة", "MCT-DISP", None),
        ("receiver_om", "receiver", "يوسف", "MCT-DISP", None),
        ("sorter_om", "sorter", "خالد", "MCT-DISP", None),
        ("driver_om", "driver", "مازن", "MCT-HUB", None),
        ("receiver_hub_om", "receiver", "علياء", "MCT-HUB", None),
        ("sorter_hub_om", "sorter", "نبيل", "MCT-HUB", None),
        ("loader_om", "loader", "جمعة", "MCT-HUB", None),
        ("dest_clerk_om", "dest_clerk", "ريم", "SAL", None),
        ("sorter_dest_om", "sorter", "فهد", "SAL", None),
        ("dispatcher_dest_om", "dispatcher", "بدر", "SAL", None),
        ("courier_dest_om", "courier", "مروان", "SAL", None),
        ("debrief_om", "debrief", "شيخة", "SAL", None),
        ("cashier_om", "cashier", "أحمد", "SAL", None),
        ("treasury_om", "treasury", "سالم", "SAL", None),
        ("accountant_om", "accountant", "قيس", "SAL", None),
    ],
}


def main():
    server.init_db()
    conn = server.db()
    go2u.init(conn)

    entity_ids = {}
    for code, name, currency, tz, prefix in ENTITIES:
        row = conn.execute("SELECT id FROM entity WHERE code=?", (code,)).fetchone()
        if row:
            entity_ids[code] = row["id"]
        else:
            entity_ids[code] = conn.execute(
                "INSERT INTO entity(code,name_ar,currency,tz,prefix) VALUES(?,?,?,?,?)",
                (code, name, currency, tz, prefix)).lastrowid

    branch_ids = {}
    for code, rows in BRANCHES.items():
        eid = entity_ids[code]
        for bcode, bname, kind, city in rows:
            row = conn.execute("SELECT id FROM branch WHERE entity_id=? AND code=?",
                               (eid, bcode)).fetchone()
            if row:
                branch_ids[(code, bcode)] = row["id"]
            else:
                branch_ids[(code, bcode)] = conn.execute(
                    "INSERT INTO branch(entity_id,code,name_ar,kind,city) VALUES(?,?,?,?,?)",
                    (eid, bcode, bname, kind, city)).lastrowid

    shipper_ids = {}
    for code, rows in SHIPPERS.items():
        eid = entity_ids[code]
        for account, name, phone, bank, bank_acc in rows:
            row = conn.execute("SELECT id FROM shipper WHERE entity_id=? AND account_no=?",
                               (eid, account)).fetchone()
            if row:
                shipper_ids[(code, account)] = row["id"]
            else:
                shipper_ids[(code, account)] = conn.execute(
                    "INSERT INTO shipper(entity_id,account_no,name_ar,phone,bank_name,bank_account)"
                    " VALUES(?,?,?,?,?,?)", (eid, account, name, phone, bank, bank_acc)).lastrowid

    pw_hash = server.hash_password(DEMO_PASSWORD)
    created = 0
    for code, rows in USERS.items():
        eid = entity_ids[code]
        for username, role, name_ar, bcode, shipper_acc in rows:
            if conn.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone():
                continue
            conn.execute(
                "INSERT INTO users(username,password_hash,role,created_at,entity_id,go_role,"
                "name_ar,branch_id,shipper_id,active) VALUES(?,?,'user',?,?,?,?,?,?,1)",
                (username, pw_hash, int(server.time.time()), eid, role, name_ar,
                 branch_ids.get((code, bcode)) if bcode else None,
                 shipper_ids.get((code, shipper_acc)) if shipper_acc else None))
            created += 1

    # the first admin becomes the owner: sees both entities and can switch
    admin = conn.execute("SELECT id, go_role FROM users WHERE role='admin' ORDER BY id LIMIT 1").fetchone()
    if admin:
        conn.execute("UPDATE users SET go_role='owner', name_ar=COALESCE(name_ar,'عمرو'),"
                     " entity_id=NULL WHERE id=?", (admin["id"],))
    conn.commit()

    # keep the Withu tables in step with the GO2U shipments (reference = REF no.)
    resynced = 0
    for row in conn.execute("SELECT id FROM shipment").fetchall():
        go2u.sync_withu(conn, row["id"])
        resynced += 1
    conn.commit()
    print("seed: %d new users, entities=%s, resynced %d shipments"
          % (created, entity_ids, resynced))
    conn.close()


if __name__ == "__main__":
    main()
