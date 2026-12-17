"""HTTP glue for the GO2U layer: reads, the 22-step actions, and Withu sync."""
import base64
import json
import os
import secrets
from urllib.parse import parse_qs

import go2u
from go2u import (STATUS_AR, money, now, one, all_, need, may, is_owner, next_no,
                  move, log, sync_withu, ship_ids, build_state, profile,
                  active_entity, timeline, STEP_TITLE)


class Fail(Exception):
    pass


def _int(data, key, required=True):
    v = data.get(key)
    if v in (None, "", 0) and not required:
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        raise Fail("قيمة غير صحيحة: %s" % key)


def _pickup(conn, pid, eid):
    p = one(conn, "SELECT * FROM pickup_order WHERE id=? AND entity_id=?", (pid, eid))
    if not p:
        raise Fail("الأوردر مش موجود")
    return p


# ------------------------------------------------------------------ actions
def create_pickup(conn, user, ent, data):
    need(user, "shipper")
    me = profile(conn, user["id"])
    shipper_id = me["shipper_id"] or _int(data, "shipper_id", False)
    if not shipper_id:
        raise Fail("مفيش شيبر مربوط بالحساب")
    rows = [r for r in (data.get("rows") or []) if str(r.get("consignee_name", "")).strip()]
    if not rows:
        raise Fail("لازم شحنة واحدة على الأقل")
    branch = one(conn, "SELECT * FROM branch WHERE entity_id=? AND kind='dispatch'", (ent["id"],))
    ref = next_no(conn, ent, "pickup_order", "ref_no", "REF")
    cur = conn.execute(
        "INSERT INTO pickup_order(entity_id,ref_no,shipper_id,branch_id,parcels_expected,"
        "status,created_by,created_at) VALUES(?,?,?,?,?,'new',?,?)",
        (ent["id"], ref, shipper_id, branch["id"], len(rows), user["id"], now()))
    pid = cur.lastrowid
    created = []
    for r in rows:
        go = next_no(conn, ent, "shipment", "go_no", "GO", width=6)
        cod = float(r.get("cod_amount") or 0)
        # a zero-COD shipment is delivered against a 6-digit code, not cash
        code = ("%06d" % secrets.randbelow(1000000)) if cod == 0 else None
        sid = conn.execute(
            "INSERT INTO shipment(entity_id,go_no,pickup_order_id,shipper_id,consignee_name,"
            "consignee_phone,address,area,pieces,weight,cod_amount,delivery_code,status,"
            "current_branch_id,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,'new',?,?)",
            (ent["id"], go, pid, shipper_id, str(r["consignee_name"]).strip(),
             str(r.get("consignee_phone") or ""), str(r.get("address") or ""),
             str(r.get("area") or ""), int(r.get("pieces") or 1),
             float(r.get("weight") or 0), cod, code, branch["id"], now())).lastrowid
        log(conn, sid, 1, None, "new", user, branch["id"], "أوردر استلام %s" % ref)
        sync_withu(conn, sid)
        created.append(go)
    return {"message": "الأوردر %s اتعمل فيه %d شحنة" % (ref, len(created)), "ref_no": ref}


def take_ref(conn, user, ent, data):
    need(user, "courier")
    p = _pickup(conn, _int(data, "pickup_id"), ent["id"])
    if p["status"] != "new":
        raise Fail("الأوردر مش في حالة «أوردر جديد»")
    conn.execute("UPDATE pickup_order SET courier_id=?, status='with_courier' WHERE id=?",
                 (user["id"], p["id"]))
    move(conn, ship_ids(conn, "pickup_order_id=?", (p["id"],)), 2, "with_courier", user,
         p["branch_id"])
    return {"message": "الريفيرنس %s بقى معاك" % p["ref_no"]}


def to_dispatch(conn, user, ent, data):
    need(user, "courier")
    p = _pickup(conn, _int(data, "pickup_id"), ent["id"])
    if p["status"] != "with_courier" or p["courier_id"] != user["id"]:
        raise Fail("الريفيرنس مش معاك")
    conn.execute("UPDATE pickup_order SET status='at_dispatch' WHERE id=?", (p["id"],))
    move(conn, ship_ids(conn, "pickup_order_id=?", (p["id"],)), 3, "at_dispatch", user,
         p["branch_id"])
    return {"message": "الريفيرنس %s وصل مجمع الديسباتشر" % p["ref_no"]}


def assign(conn, user, ent, data):
    need(user, "dispatcher")
    p = _pickup(conn, _int(data, "pickup_id"), ent["id"])
    if p["status"] != "at_dispatch":
        raise Fail("الأوردر مش في مجمع الديسباتشر")
    courier = _int(data, "courier_id")
    c = one(conn, "SELECT * FROM users WHERE id=? AND entity_id=?", (courier, ent["id"]))
    if not c:
        raise Fail("المندوب مش موجود")
    conn.execute("UPDATE pickup_order SET courier_id=?, status='assigned' WHERE id=?",
                 (courier, p["id"]))
    move(conn, ship_ids(conn, "pickup_order_id=?", (p["id"],)), 4, "assigned", user,
         p["branch_id"], "اتحول على %s" % c["name_ar"])
    return {"message": "الريفيرنس %s اتحول على %s" % (p["ref_no"], c["name_ar"])}


def pickup_done(conn, user, ent, data):
    need(user, "courier")
    p = _pickup(conn, _int(data, "pickup_id"), ent["id"])
    if p["status"] != "assigned" or p["courier_id"] != user["id"]:
        raise Fail("الأوردر مش مسند لك")
    conn.execute("UPDATE pickup_order SET status='picked', pickup_at=? WHERE id=?",
                 (now(), p["id"]))
    move(conn, ship_ids(conn, "pickup_order_id=?", (p["id"],)), 5, "picked", user, p["branch_id"])
    return {"message": "تم بيكب الريفيرنس %s من الشيبر" % p["ref_no"]}


def receive_pickup(conn, user, ent, data):
    need(user, "receiver")
    me = profile(conn, user["id"])
    p = _pickup(conn, _int(data, "pickup_id"), ent["id"])
    if p["status"] != "picked":
        raise Fail("الأوردر لسه ما اتستلمش من الشيبر")
    conn.execute("UPDATE pickup_order SET status='at_branch', received_at=? WHERE id=?",
                 (now(), p["id"]))
    move(conn, ship_ids(conn, "pickup_order_id=?", (p["id"],)), 6, "at_branch", user,
         me["branch"]["id"])
    return {"message": "تم استلام الريفيرنس %s في الفرع" % p["ref_no"]}


def sort(conn, user, ent, data):
    need(user, "sorter")
    me = profile(conn, user["id"])
    ids = [_int({"id": i}, "id") for i in (data.get("shipment_ids") or [])]
    if not ids:
        raise Fail("اختار شحنة واحدة على الأقل")
    first = one(conn, "SELECT * FROM shipment WHERE id=?", (ids[0],))
    if not first:
        raise Fail("شحنة غير موجودة")
    step = {"at_branch": 7, "at_hub": 10, "at_dest": 13}.get(first["status"])
    if not step:
        raise Fail("الشحنة مش جاهزة للفرز")
    consol_id = None
    if step in (7, 10):
        dest = _int(data, "dest_branch_id")
        d = one(conn, "SELECT * FROM branch WHERE id=? AND entity_id=?", (dest, ent["id"]))
        if not d:
            raise Fail("اختار فرع الوجهة")
        no = next_no(conn, ent, "consol", "consol_no", "CNS")
        weight = conn.execute("SELECT COALESCE(SUM(weight),0) FROM shipment WHERE id IN (%s)"
                              % ",".join("?" * len(ids)), ids).fetchone()[0]
        consol_id = conn.execute(
            "INSERT INTO consol(entity_id,consol_no,from_branch_id,to_branch_id,weight,status,created_at)"
            " VALUES(?,?,?,?,?,'open',?)",
            (ent["id"], no, me["branch"]["id"], dest, weight, now())).lastrowid
        for sid in ids:
            conn.execute("UPDATE shipment SET consol_id=? WHERE id=?", (consol_id, sid))
    to = {7: "sorted", 10: "sorted_hub", 13: "sorted_dest"}[step]
    move(conn, ids, step, to, user, me["branch"]["id"])
    return {"message": "اتفرزت %d شحنة (خطوة %d)" % (len(ids), step)}


def consol_depart(conn, user, ent, data):
    need(user, "driver", "loader")
    cid = _int(data, "consol_id")
    c = one(conn, "SELECT * FROM consol WHERE id=? AND entity_id=?", (cid, ent["id"]))
    if not c or c["status"] != "open":
        raise Fail("الكونسول مش جاهز للقيام")
    driver = _int(data, "driver_id", False)
    no = next_no(conn, ent, "trip", "trip_no", "TRP")
    trip = conn.execute(
        "INSERT INTO trip(entity_id,trip_no,vehicle_plate,driver_user_id,from_branch_id,"
        "to_branch_id,departed_at,status) VALUES(?,?,?,?,?,?,?,'departed')",
        (ent["id"], no, str(data.get("vehicle_plate") or ""), driver,
         c["from_branch_id"], c["to_branch_id"], now())).lastrowid
    conn.execute("UPDATE consol SET status='departed', trip_id=? WHERE id=?", (trip, cid))
    frm = one(conn, "SELECT kind FROM branch WHERE id=?", (c["from_branch_id"],))
    step = 11 if frm["kind"] == "hub" else 8
    to = "loaded" if step == 11 else "to_hub"
    move(conn, ship_ids(conn, "consol_id=?", (cid,)), step, to, user, c["from_branch_id"],
         "رحلة %s" % no)
    return {"message": "الكونسول %s قام في رحلة %s" % (c["consol_no"], no)}


def consol_arrive(conn, user, ent, data):
    need(user, "receiver", "dest_clerk")
    me = profile(conn, user["id"])
    cid = _int(data, "consol_id")
    c = one(conn, "SELECT * FROM consol WHERE id=? AND entity_id=?", (cid, ent["id"]))
    if not c or c["status"] != "departed":
        raise Fail("الكونسول مش في الطريق")
    if c["to_branch_id"] != me["branch"]["id"]:
        raise Fail("الكونسول ده مش جاي لفرعك")
    conn.execute("UPDATE consol SET status='arrived' WHERE id=?", (cid,))
    step = 9 if me["branch"]["kind"] == "hub" else 12
    to = "at_hub" if step == 9 else "at_dest"
    move(conn, ship_ids(conn, "consol_id=?", (cid,)), step, to, user, me["branch"]["id"])
    return {"message": "تم استلام الكونسول %s (خطوة %d)" % (c["consol_no"], step)}


def runsheet(conn, user, ent, data):
    need(user, "dispatcher")
    me = profile(conn, user["id"])
    courier = _int(data, "courier_id")
    ids = [_int({"id": i}, "id") for i in (data.get("shipment_ids") or [])]
    if not ids:
        raise Fail("اختار شحنة واحدة على الأقل")
    no = next_no(conn, ent, "runsheet", "run_no", "RUN")
    cash = conn.execute("SELECT COALESCE(SUM(cod_amount),0) FROM shipment WHERE id IN (%s)"
                        % ",".join("?" * len(ids)), ids).fetchone()[0]
    rid = conn.execute(
        "INSERT INTO runsheet(entity_id,run_no,courier_id,branch_id,run_date,status,"
        "cash_expected,created_at) VALUES(?,?,?,?,?,'open',?,?)",
        (ent["id"], no, courier, me["branch"]["id"], now()[:10], cash, now())).lastrowid
    for sid in ids:
        conn.execute("UPDATE shipment SET courier_id=?, runsheet_id=? WHERE id=?", (courier, rid, sid))
    move(conn, ids, 14, "out_for_delivery", user, me["branch"]["id"], "ران شيت %s" % no)
    return {"message": "ران شيت %s اتعمل فيه %d شحنة" % (no, len(ids))}


def deliver(conn, user, ent, data):
    need(user, "courier")
    sid = _int(data, "shipment_id")
    s = one(conn, "SELECT * FROM shipment WHERE id=? AND entity_id=?", (sid, ent["id"]))
    if not s or s["status"] != "out_for_delivery" or s["courier_id"] != user["id"]:
        raise Fail("الشحنة مش معاك للتسليم")
    if s["cod_amount"] and s["cod_amount"] > 0:
        try:
            amount = float(data.get("amount") or 0)
        except (TypeError, ValueError):
            raise Fail("المبلغ غير صحيح")
        if abs(amount - s["cod_amount"]) > 0.009:
            raise Fail("المبلغ لازم يكون %s" % money(s["cod_amount"], ent["currency"]))
    else:
        code = str(data.get("code") or "").strip()
        if code != (s["delivery_code"] or ""):
            raise Fail("كود التسليم غلط")
    conn.execute("UPDATE shipment SET status='delivered', delivered_at=? WHERE id=?", (now(), sid))
    log(conn, sid, 15, s["status"], "delivered", user, s["current_branch_id"],
        "تحصيل %s" % money(s["cod_amount"], ent["currency"]))
    sync_withu(conn, sid)
    if s["runsheet_id"]:
        conn.execute("UPDATE runsheet SET cash_collected = cash_collected + ? WHERE id=?",
                     (s["cod_amount"], s["runsheet_id"]))
    close_list_if_done(conn, user, ent)
    return {"message": "الشحنة %s اتسلّمت" % s["go_no"]}


def not_delivered(conn, user, ent, data):
    need(user, "courier")
    sid = _int(data, "shipment_id")
    s = one(conn, "SELECT * FROM shipment WHERE id=? AND entity_id=?", (sid, ent["id"]))
    if not s or s["status"] != "out_for_delivery" or s["courier_id"] != user["id"]:
        raise Fail("الشحنة مش معاك")
    reason = str(data.get("reason") or "").strip()
    if not reason:
        raise Fail("اختار سبب عدم التسليم")
    conn.execute("UPDATE shipment SET status='not_delivered', non_delivery_reason=? WHERE id=?",
                 (reason, sid))
    log(conn, sid, 15, s["status"], "not_delivered", user, s["current_branch_id"], reason)
    sync_withu(conn, sid)
    close_list_if_done(conn, user, ent)
    return {"message": "الشحنة %s: %s" % (s["go_no"], reason)}


def close_list_if_done(conn, user, ent):
    """Step 16: the courier has gone through the delivered / not-delivered list."""
    left = conn.execute("SELECT COUNT(*) FROM shipment WHERE entity_id=? AND courier_id=?"
                        " AND status='out_for_delivery'", (ent["id"], user["id"])).fetchone()[0]
    if left:
        return
    ids = ship_ids(conn, "entity_id=? AND courier_id=? AND status IN ('delivered','not_delivered')"
                        " AND id NOT IN (SELECT shipment_id FROM shipment_event WHERE step_no=16)",
                   (ent["id"], user["id"]))
    for sid in ids:
        s = one(conn, "SELECT status FROM shipment WHERE id=?", (sid,))
        log(conn, sid, 16, s["status"], s["status"], user, None, "مراجعة قايمة التسليم")


def return_batch(conn, user, ent, data):
    need(user, "courier")
    ids = ship_ids(conn, "entity_id=? AND courier_id=? AND status IN ('delivered','not_delivered')",
                   (ent["id"], user["id"]))
    if not ids:
        raise Fail("مفيش شحنات ترجعها")
    move(conn, ids, 17, "returning", user, None)
    return {"message": "%d شحنة رجعت للدبريفينج" % len(ids)}


def debrief(conn, user, ent, data):
    need(user, "debrief")
    me = profile(conn, user["id"])
    courier = _int(data, "courier_id")
    ids = ship_ids(conn, "entity_id=? AND courier_id=? AND status='returning'",
                   (ent["id"], courier))
    if not ids:
        raise Fail("مفيش شحنات راجعة من المندوب ده")
    delivered = conn.execute("SELECT COUNT(*), COALESCE(SUM(cod_amount),0) FROM shipment"
                             " WHERE id IN (%s) AND status='returning' AND delivered_at IS NOT NULL"
                             % ",".join("?" * len(ids)), ids).fetchone()
    undelivered = conn.execute("SELECT COUNT(*) FROM shipment WHERE id IN (%s)"
                               " AND non_delivery_reason IS NOT NULL"
                               % ",".join("?" * len(ids)), ids).fetchone()[0]
    no = next_no(conn, ent, "debriefing", "dbf_no", "DBF")
    did = conn.execute(
        "INSERT INTO debriefing(entity_id,dbf_no,courier_id,branch_id,received_count,"
        "undelivered_count,cash_amount,clerk_user_id,created_at,closed_at)"
        " VALUES(?,?,?,?,?,?,?,?,?,?)",
        (ent["id"], no, courier, me["branch"]["id"], len(ids), undelivered,
         delivered[1], user["id"], now(), now())).lastrowid
    conn.execute("UPDATE runsheet SET status='closed', closed_at=? WHERE id IN"
                 " (SELECT DISTINCT runsheet_id FROM shipment WHERE id IN (%s) AND runsheet_id IS NOT NULL)"
                 % ",".join("?" * len(ids)), [now()] + ids)
    move(conn, ids, 18, "debriefed", user, me["branch"]["id"], "دبريفينج %s" % no)
    return {"message": "دبريفينج %s: %d شحنة، كاش %s" % (no, len(ids), money(delivered[1], ent["currency"]))}


def hand_cash(conn, user, ent, data):
    need(user, "courier")
    did = _int(data, "debriefing_id")
    d = one(conn, "SELECT * FROM debriefing WHERE id=? AND entity_id=? AND courier_id=?",
            (did, ent["id"], user["id"]))
    if not d:
        raise Fail("الدبريفينج مش بتاعك")
    if one(conn, "SELECT id FROM cash_receipt WHERE debriefing_id=?", (did,)):
        raise Fail("الكاش اتسلّم قبل كده")
    no = next_no(conn, ent, "cash_receipt", "csh_no", "CSH")
    conn.execute("INSERT INTO cash_receipt(entity_id,csh_no,debriefing_id,courier_id,amount,"
                 "status,created_at) VALUES(?,?,?,?,?,'open',?)",
                 (ent["id"], no, did, user["id"], d["cash_amount"], now()))
    conn.execute("INSERT INTO cash_ledger(entity_id,holder_user_id,kind,amount,ref_table,ref_id,at)"
                 " VALUES(?,?,'handover',?,?,?,?)",
                 (ent["id"], user["id"], d["cash_amount"], "cash_receipt", no, now()))
    move(conn, ship_ids(conn, "entity_id=? AND courier_id=? AND status='debriefed'"
                              " AND delivered_at IS NOT NULL",
                        (ent["id"], user["id"])), 19, "cash_handed", user, d["branch_id"])
    return {"message": "الكاش %s اتسلّم للكاشير (إيصال %s)" % (
        money(d["cash_amount"], ent["currency"]), no)}


def close_cash(conn, user, ent, data):
    need(user, "cashier")
    cid = _int(data, "cash_receipt_id")
    c = one(conn, "SELECT * FROM cash_receipt WHERE id=? AND entity_id=?", (cid, ent["id"]))
    if not c or c["status"] != "open":
        raise Fail("الإيصال مش مفتوح")
    conn.execute("UPDATE cash_receipt SET status='closed', cashier_user_id=?, closed_at=?"
                 " WHERE id=?", (user["id"], now(), cid))
    move(conn, ship_ids(conn, "entity_id=? AND courier_id=? AND status='cash_handed'",
                        (ent["id"], c["courier_id"])), 20, "cashier_closed", user, None,
         "إيصال %s" % c["csh_no"])
    return {"message": "الكاشير قفل الإيصال %s بمبلغ %s" % (
        c["csh_no"], money(c["amount"], ent["currency"]))}


def deposit(conn, user, ent, data):
    need(user, "treasury")
    cid = _int(data, "cash_receipt_id")
    c = one(conn, "SELECT * FROM cash_receipt WHERE id=? AND entity_id=?", (cid, ent["id"]))
    if not c or c["status"] != "closed":
        raise Fail("الإيصال مش مقفول")
    bank = str(data.get("bank_name") or "").strip()
    if not bank:
        raise Fail("اكتب اسم البنك")
    no = next_no(conn, ent, "bank_deposit", "dep_no", "DEP")
    slip = str(data.get("slip_path") or "")
    if slip.startswith("data:image"):
        head, _, payload = slip.partition(",")
        ext = ".png" if "png" in head else ".jpg"
        folder = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "slips")
        os.makedirs(folder, exist_ok=True)
        name = "%s%s" % (no, ext)
        with open(os.path.join(folder, name), "wb") as fh:
            fh.write(base64.b64decode(payload))
        slip = "/static/slips/" + name
    conn.execute("INSERT INTO bank_deposit(entity_id,dep_no,cash_receipt_id,amount,bank_name,"
                 "slip_path,user_id,deposited_at) VALUES(?,?,?,?,?,?,?,?)",
                 (ent["id"], no, cid, c["amount"], bank, slip, user["id"], now()))
    conn.execute("INSERT INTO cash_ledger(entity_id,holder_user_id,kind,amount,ref_table,ref_id,at)"
                 " VALUES(?,?,'deposit',?,?,?,?)",
                 (ent["id"], user["id"], c["amount"], "bank_deposit", no, now()))
    move(conn, ship_ids(conn, "entity_id=? AND courier_id=? AND status='cashier_closed'",
                        (ent["id"], c["courier_id"])), 21, "deposited", user, None,
         "إيداع %s" % no)
    return {"message": "إيداع %s بمبلغ %s في %s" % (no, money(c["amount"], ent["currency"]), bank)}


def settle(conn, user, ent, data):
    need(user, "accountant")
    shipper_id = _int(data, "shipper_id")
    ids = ship_ids(conn, "entity_id=? AND shipper_id=? AND status='deposited'"
                        " AND delivered_at IS NOT NULL", (ent["id"], shipper_id))
    if not ids:
        raise Fail("مفيش شحنات مسلَّمة جاهزة للتسوية للشيبر ده")
    amount = conn.execute("SELECT COALESCE(SUM(cod_amount),0) FROM shipment WHERE id IN (%s)"
                          % ",".join("?" * len(ids)), ids).fetchone()[0]
    no = next_no(conn, ent, "cod_settlement", "stl_no", "STL")
    conn.execute("INSERT INTO cod_settlement(entity_id,stl_no,shipper_id,period_from,period_to,"
                 "amount,accountant_user_id,status,created_at,sent_at)"
                 " VALUES(?,?,?,?,?,?,?,'sent',?,?)",
                 (ent["id"], no, shipper_id, str(data.get("period_from") or ""),
                  str(data.get("period_to") or ""), amount, user["id"], now(), now()))
    move(conn, ids, 22, "cod_settled", user, None, "تسوية %s" % no)
    sh = one(conn, "SELECT name_ar FROM shipper WHERE id=?", (shipper_id,))
    return {"message": "تسوية %s: %s للشيبر %s" % (no, money(amount, ent["currency"]),
                                                  sh["name_ar"] if sh else "")}


def switch_entity(conn, user, ent, data):
    code = str(data.get("code") or "")
    allowed = [e["code"] for e in all_(conn, "SELECT code FROM entity")]
    if user["entity_id"]:
        allowed = [one(conn, "SELECT code FROM entity WHERE id=?", (user["entity_id"],))["code"]]
    if code not in allowed:
        raise Fail("الكيان ده مش متاح للحساب")
    conn.execute("INSERT INTO go2u_pref(user_id,entity_code) VALUES(?,?)"
                 " ON CONFLICT(user_id) DO UPDATE SET entity_code=excluded.entity_code",
                 (user["id"], code))
    return {"message": "الكيان بقى %s" % code}



# ---------------------------------------------------------------- roles
# Server-side role gate: the UI only *shows* a role its own screens, but the
# API must refuse anything outside that role too. "owner"/"admin" may do all.
ACTION_ROLES = {
    "create_pickup": {"shipper"},
    "take_ref": {"courier"},
    "to_dispatch": {"courier"},
    "assign": {"dispatcher"},
    "pickup_done": {"courier"},
    "receive_pickup": {"receiver"},
    "sort": {"sorter"},
    "consol_depart": {"driver", "loader"},
    "consol_arrive": {"receiver"},
    "runsheet": {"dispatcher"},
    "deliver": {"courier"},
    "not_delivered": {"courier"},
    "return_batch": {"courier"},
    "debrief": {"debrief"},
    "hand_cash": {"courier"},
    "close_cash": {"cashier"},
    "deposit": {"treasury", "accountant"},
    "settle": {"accountant"},
}
FREE_ACTIONS = {"switch_entity"}


def _go_role(user):
    try:
        return (user["go_role"] or user["role"] or "").strip()
    except Exception:
        return ""


def check_role(user, action):
    role = _go_role(user)
    if role in ("owner", "admin"):
        return
    if action in FREE_ACTIONS:
        return
    allowed = ACTION_ROLES.get(action)
    if allowed is None:
        raise PermissionError("الإجراء ده مش متاح للحساب")
    if role not in allowed:
        raise PermissionError("الإجراء ده مش من صلاحيات دورك")


ACTIONS = {
    "create_pickup": create_pickup,
    "take_ref": take_ref,
    "to_dispatch": to_dispatch,
    "assign": assign,
    "pickup_done": pickup_done,
    "receive_pickup": receive_pickup,
    "sort": sort,
    "consol_depart": consol_depart,
    "consol_arrive": consol_arrive,
    "runsheet": runsheet,
    "deliver": deliver,
    "not_delivered": not_delivered,
    "return_batch": return_batch,
    "debrief": debrief,
    "hand_cash": hand_cash,
    "close_cash": close_cash,
    "deposit": deposit,
    "settle": settle,
    "switch_entity": switch_entity,
}


# ------------------------------------------------------------------ HTTP
def handle_get(handler, conn, path, params):
    user = handler.require_user(conn)
    if not user:
        return
    if path == "/api/go/state":
        handler.send_json(build_state(conn, user))
    elif path == "/api/go/shipment":
        sid = params.get("id", [""])[0]
        data = timeline(conn, int(sid)) if sid.isdigit() else None
        if not data:
            handler.send_json({"error": "مش موجود"}, 404)
        else:
            handler.send_json(data)
    elif path == "/api/go/entities":
        handler.send_json({"entities": all_(conn, "SELECT * FROM entity")})
    else:
        handler.send_json({"error": "not found"}, 404)


def handle_post(handler, conn, path, data):
    user = handler.require_user(conn)
    if not user:
        return
    if path != "/api/go/action":
        handler.send_json({"error": "not found"}, 404)
        return
    action = str(data.get("action") or "")
    fn = ACTIONS.get(action)
    if not fn:
        handler.send_json({"error": "action غير معروف"}, 400)
        return
    try:
        check_role(user, action)
    except PermissionError as exc:
        handler.send_json({"error": str(exc)}, 403)
        return
    ent, _ = active_entity(conn, user)
    try:
        result = fn(conn, user, ent, data)
        conn.commit()
    except Fail as exc:
        conn.rollback()
        handler.send_json({"error": str(exc)}, 400)
        return
    except PermissionError as exc:
        conn.rollback()
        handler.send_json({"error": str(exc)}, 403)
        return
    except Exception as exc:  # noqa: BLE001
        conn.rollback()
        handler.send_json({"error": "خطأ: %s" % exc}, 500)
        return
    handler.send_json({"ok": True, "message": result.get("message", ""),
                       "state": build_state(conn, user)})
