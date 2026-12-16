/* GO2U flow screens. Loads after app.js and hangs off the same session. */
"use strict";
(function () {
  const $ = (id) => document.getElementById(id);
  let S = null;
  let busy = false;

  const esc = (v) =>
    String(v === null || v === undefined ? "" : v).replace(/[&<>"]/g, (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const cur = () => (S && S.entity ? S.entity.currency : "");
  const money = (n) =>
    Number(n || 0).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) +
    " " + cur();
  const role = () => (S && S.user ? S.user.role : "");
  const owner = () => !!(S && S.user && S.user.owner);
  const branchKind = () => (S && S.user && S.user.branch ? S.user.branch.kind : null);

  async function api(path, options) {
    const res = await fetch(path, Object.assign({ headers: { "Content-Type": "application/json" } },
      options || {}));
    let data = {};
    try { data = await res.json(); } catch (e) { /* empty */ }
    if (!res.ok) throw new Error(data.error || "HTTP " + res.status);
    return data;
  }

  let flashTimer = null;
  function flash(msg, isErr) {
    const box = $("goFlash");
    if (!box) return;
    box.textContent = msg || "";
    box.className = "go-flash" + (isErr ? " err" : "");
    box.hidden = !msg;
    clearTimeout(flashTimer);
    if (msg) flashTimer = setTimeout(() => { box.hidden = true; }, 6000);
  }

  async function act(action, payload) {
    if (busy) return;
    busy = true;
    try {
      const body = Object.assign({ action: action }, payload || {});
      const r = await api("/api/go/action", { method: "POST", body: JSON.stringify(body) });
      S = r.state;
      render();
      flash(r.message || "تم");
    } catch (e) {
      flash(e.message || String(e), true);
    } finally {
      busy = false;
    }
  }

  async function boot() {
    try {
      S = await api("/api/go/state");
      $("goNav").hidden = false;
      render();
      if (window.showScreen) window.showScreen("go-home");
    } catch (e) {
      $("goNav").hidden = true;
    }
  }

  /* ---------------------------------------------------------------- render */
  function render() {
    if (!S || S.error) return;
    const sw = $("entitySwitch");
    if (sw) {
      sw.hidden = S.entities.length < 2;
      sw.innerHTML = S.entities
        .map((e) => `<option value="${e.code}"${e.code === S.entity.code ? " selected" : ""}>${esc(e.name_ar)}</option>`)
        .join("");
    }
    if ($("whoami")) {
      const label = S.user.role === "shipper" ? "بوابة الشيبر" : S.user.role_ar;
      $("whoami").textContent = S.user.name_ar + " · " + label +
        (S.user.branch ? " · " + S.user.branch.name_ar : "");
    }
    // their HAWB screen prints a fixed currency: follow the active entity
    document.querySelectorAll("#hawbForm input").forEach((el) => {
      if (el.value === "EGP" || el.value === "USD") el.value = S.entity.currency;
    });
    renderHome();
    renderPickupNew();
    renderPickups();
    renderCourier();
    renderDispatch();
    renderSorting();
    renderConsol();
    renderReceive();
    renderRunsheet();
    renderDebrief();
    renderCashier();
    renderBank();
    renderSettle();
  }

  const btn = (label, onclick, cls) =>
    `<button class="btn ${cls || "blue"}" onclick="${onclick}">${esc(label)}</button>`;

  function shipTable(list, opts) {
    opts = opts || {};
    if (!list.length) return `<div class="go-note">مفيش شحنات.</div>`;
    const head = `<tr><th>${opts.check ? "" : "#"}</th><th>رقم الشحنة</th><th>المستلم</th>
      <th>المنطقة</th><th>COD</th><th>الحالة</th><th>الوقت</th></tr>`;
    const rows = list.map((s, i) => `<tr>
      <td>${opts.check ? `<input type="checkbox" class="go-pick" value="${s.id}">` : i + 1}</td>
      <td><a href="#" onclick="goTimeline(${s.id});return false;">${esc(s.go_no)}</a></td>
      <td>${esc(s.consignee_name)}<div class="who">${esc(s.consignee_phone || "")}</div></td>
      <td>${esc(s.area || "")}</td>
      <td class="num">${s.cod_txt || money(s.cod_amount)}${s.delivery_code && !s.delivered_at
        ? `<div class="who">كود ${esc(s.delivery_code)}</div>` : ""}</td>
      <td>${esc(s.status_ar || "")}${s.non_delivery_reason ? `<div class="who">${esc(s.non_delivery_reason)}</div>` : ""}</td>
      <td>${esc(s.created_at ? s.created_at.slice(11) : "")}</td>
    </tr>`).join("");
    return `<div class="table-wrap"><table class="results"><thead>${head}</thead><tbody>${rows}</tbody></table></div>`;
  }

  /* 1) home */
  function renderHome() {
    const chips = S.dashboard.filter((d) => d.count > 0)
      .map((d) => `<div class="go-kpi"><b>${d.count}</b><span>${esc(d.label)}</span></div>`).join("");
    const ev = S.events.map((e) => `<tr>
        <td>${e.step_no}</td><td>${esc(e.step_title)}</td><td>${esc(e.go_no)}</td>
        <td>${esc(e.status_ar)}</td><td>${esc(e.actor_name || "")}</td><td>${esc(e.at)}</td></tr>`).join("");
    $("go-home-body").innerHTML =
      `<div class="go-note">الكيان: <b>${esc(S.entity.name_ar)}</b> · العملة: <b>${esc(S.entity.currency)}</b> ·
        أنت: <b>${esc(S.user.name_ar)}</b> (${esc(S.user.role_ar)})${S.user.branch ? " · الفرع: <b>" + esc(S.user.branch.name_ar) + "</b>" : ""}</div>
       <div class="go-grid">${chips || `<div class="go-note">مفيش شحنات في الكيان ده لحد دلوقتي.</div>`}</div>
       <h4 class="go-h" style="margin-top:14px">آخر الحركات</h4>
       <div class="table-wrap"><table class="results"><thead><tr><th>خطوة</th><th>الحركة</th>
         <th>الشحنة</th><th>الحالة</th><th>اللي عملها</th><th>الوقت</th></tr></thead>
         <tbody>${ev || `<tr><td colspan="6">مفيش حركات.</td></tr>`}</tbody></table></div>`;
  }

  /* 2) new pickup order (step 1) */
  function pickupRow() {
    return `<tr class="go-row-inputs">
      <td><input data-k="consignee_name" placeholder="اسم المستلم"></td>
      <td><input data-k="consignee_phone" placeholder="التليفون"></td>
      <td><input data-k="area" placeholder="المنطقة"></td>
      <td><input data-k="address" placeholder="العنوان"></td>
      <td><input data-k="cod_amount" value="0" size="6"></td>
      <td><input data-k="pieces" value="1" size="3"></td>
      <td><input data-k="weight" value="1" size="3"></td>
    </tr>`;
  }
  function renderPickupNew() {
    const can = role() === "shipper";
    const shipper = S.shippers.find((s) => s.id === S.user.shipper_id);
    const head = `<div class="go-note">الخطوة 1: الشيبر يعمل <b>أوردر استلام</b> ويطلع له <b>ريفيرنس</b>،
      وجوّه الأوردر الشحنات.</div>`;
    if (!can) {
      $("go-pickup-new-body").innerHTML = head +
        `<div class="go-warn">الشاشة دي للشيبر. ادخل بحساب الشيبر عشان تعمل أوردر استلام.</div>`;
      return;
    }
    $("go-pickup-new-body").innerHTML = head +
      `<div class="go-card">
        <div class="go-card-head"><span class="go-ref">أوردر استلام جديد</span>
          <span class="go-chip go-info">الشيبر: ${esc(shipper ? shipper.name_ar + " · حساب " + shipper.account_no : S.user.name_ar)}</span>
          <span class="go-chip">العملة: ${esc(S.entity.currency)}</span></div>
        <div class="table-wrap"><table class="results" id="goRowsTable">
          <thead><tr><th>المستلم</th><th>التليفون</th><th>المنطقة</th><th>العنوان</th>
          <th>COD</th><th>قطع</th><th>وزن</th></tr></thead>
          <tbody id="goRows">${pickupRow()}${pickupRow()}</tbody></table></div>
        <div class="go-actions">
          ${btn("+ شحنة", "goAddRow()", "")}
          ${btn("حفظ الأوردر (خطوة 1)", "goSubmitPickup()", "green")}
        </div></div>`;
  }
  window.goAddRow = function () {
    const tb = $("goRows");
    tb.insertAdjacentHTML("beforeend", pickupRow());
  };
  window.goSubmitPickup = function () {
    const rows = [];
    document.querySelectorAll("#goRows tr").forEach((tr) => {
      const row = {};
      tr.querySelectorAll("input[data-k]").forEach((i) => { row[i.dataset.k] = i.value.trim(); });
      if (row.consignee_name) rows.push(row);
    });
    if (!rows.length) { flash("اكتب شحنة واحدة على الأقل", true); return; }
    act("create_pickup", { rows: rows });
  };

  /* 3) pickup orders */
  function pickupActions(p) {
    const me = S.user, out = [];
    if (role() === "courier" && p.status === "new" && me.branch && p.branch_id === me.branch.id)
      out.push(btn("استلم الريفيرنس (خطوة 2)", `goAct('take_ref',{pickup_id:${p.id}})`));
    if (role() === "courier" && p.courier_id === me.id && p.status === "with_courier")
      out.push(btn("تسليم لمجمع الديسباتشر (خطوة 3)", `goAct('to_dispatch',{pickup_id:${p.id}})`));
    if (role() === "courier" && p.courier_id === me.id && p.status === "assigned")
      out.push(btn("تم البيكب من الشيبر (خطوة 5)", `goAct('pickup_done',{pickup_id:${p.id}})`, "green"));
    if (role() === "dispatcher" && p.status === "at_dispatch") {
      out.push(`<select id="courier-${p.id}">${S.couriers.map((c) =>
        `<option value="${c.id}">${esc(c.name_ar)}</option>`).join("")}</select>`);
      out.push(btn("حوّل على المندوب (خطوة 4)", `goAssign(${p.id})`, "green"));
    }
    if (role() === "receiver" && p.status === "picked")
      out.push(btn("استلام الأوردر بيكب (خطوة 6)", `goAct('receive_pickup',{pickup_id:${p.id}})`, "green"));
    return out.length ? `<div class="go-actions">${out.join("")}</div>` : "";
  }
  function renderPickups() {
    if (!S.pickups.length) {
      $("go-pickups-body").innerHTML = `<div class="go-note">مفيش أوردرات استلام في الكيان ده.</div>`;
      return;
    }
    $("go-pickups-body").innerHTML = S.pickups.map((p) => `
      <div class="go-card">
        <div class="go-card-head">
          <span class="go-ref">${esc(p.ref_no)}</span>
          <span class="go-chip ${p.status === "at_dispatch" || p.status === "assigned" ? "go-info" : ""}">${esc(p.status_ar)}</span>
          <span class="go-chip">الشيبر: ${esc(p.shipper_name)} (${esc(p.account_no)})</span>
          <span class="go-chip">الفرع: ${esc(p.branch_name)}</span>
          <span class="go-chip">المندوب: ${esc(p.courier_name || "—")}</span>
          <span class="go-chip">${p.shipments.length} شحنة</span>
          <span class="go-chip">${esc(p.created_at)}</span>
        </div>
        ${shipTable(p.shipments)}
        ${pickupActions(p)}
      </div>`).join("");
  }

  /* 4) courier app */
  function renderCourier() {
    if (role() !== "courier" && !owner()) {
      $("go-courier-body").innerHTML = `<div class="go-warn">الشاشة دي للمندوب. ادخل بحساب مندوب.</div>`;
      return;
    }
    const t = S.tasks;
    const refs = t.refs.map((p) => {
      let a = "";
      if (p.status === "new") a = btn("استلم الريفيرنس (خطوة 2)", `goAct('take_ref',{pickup_id:${p.id}})`);
      if (p.status === "with_courier") a = btn("تسليم لمجمع الديسباتشر (خطوة 3)", `goAct('to_dispatch',{pickup_id:${p.id}})`);
      if (p.status === "assigned") a = btn("تم البيكب من الشيبر (خطوة 5)", `goAct('pickup_done',{pickup_id:${p.id}})`, "green");
      return `<div class="go-card"><div class="go-card-head">
        <span class="go-ref">${esc(p.ref_no)}</span>
        <span class="go-chip go-info">${esc(p.status_ar)}</span>
        <span class="go-chip">${esc(p.shipper_name)}</span>
        <span class="go-chip">${p.parcels} شحنة</span></div>
        <div class="go-actions">${a}</div></div>`;
    }).join("");

    const deliveries = t.deliveries.map((s) => `
      <div class="go-card">
        <div class="go-card-head"><span class="go-ref">${esc(s.go_no)}</span>
          <span class="go-chip">${esc(s.consignee_name)}</span>
          <span class="go-chip">${esc(s.area || "")}</span>
          <span class="go-chip go-info">${esc(s.cod_txt)}</span></div>
        <div class="go-actions">
          ${s.cod_amount > 0
            ? `<label>المبلغ المحصَّل</label><input id="amt-${s.id}" size="8" value="${s.cod_amount}">`
            : `<label>كود التسليم</label><input id="code-${s.id}" size="8" placeholder="6 أرقام">`}
          ${btn("تم التسليم (خطوة 15)", `goDeliver(${s.id})`, "green")}
          <select id="reason-${s.id}">${S.reasons.map((r) => `<option>${esc(r)}</option>`).join("")}</select>
          ${btn("لم يتم التسليم", `goNotDelivered(${s.id})`, "")}
        </div></div>`).join("");

    const back = t.back.length
      ? `<div class="go-card"><div class="go-card-head"><span class="go-ref">اللي رجع معاك</span></div>
         ${shipTable(t.back)}
         <div class="go-actions">${btn("رجعت للدبريفينج (خطوة 17)", "goAct('return_batch',{})", "green")}</div></div>`
      : "";

    const cash = t.cash.map((d) => `<div class="go-card"><div class="go-card-head">
        <span class="go-ref">${esc(d.dbf_no)}</span>
        <span class="go-chip go-info">كاش ${esc(d.cash_txt)}</span></div>
        <div class="go-actions">${btn("تسليم المبلغ للكاشير (خطوة 19)",
          `goAct('hand_cash',{debriefing_id:${d.id}})`, "green")}</div></div>`).join("");

    $("go-courier-body").innerHTML =
      `<div class="go-note">مهام المندوب ${esc(S.user.name_ar)}${S.user.branch ? " · " + esc(S.user.branch.name_ar) : ""}</div>
       <h4 class="go-h">الريفيرنسات</h4>${refs || `<div class="go-note">مفيش ريفيرنسات.</div>`}
       <h4 class="go-h">شحنات للتسليم</h4>${deliveries || `<div class="go-note">مفيش شحنات للتسليم.</div>`}
       <h4 class="go-h">المسلَّم واللي ما اتسلّمش (خطوة 16)</h4>${back || `<div class="go-note">مفيش.</div>`}
       <h4 class="go-h">الكاش</h4>${cash || `<div class="go-note">مفيش كاش مستحق.</div>`}`;
  }

  /* 5) dispatcher */
  function renderDispatch() {
    const at = S.pickups.filter((p) => p.status === "at_dispatch");
    const body = at.map((p) => `<div class="go-card"><div class="go-card-head">
        <span class="go-ref">${esc(p.ref_no)}</span>
        <span class="go-chip go-info">${esc(p.status_ar)}</span>
        <span class="go-chip">${esc(p.shipper_name)}</span>
        <span class="go-chip">${p.shipments.length} شحنة</span></div>
        ${role() === "dispatcher" || owner()
          ? `<div class="go-actions">
              <label>المندوب</label>
              <select id="courier-${p.id}">${S.couriers.map((c) => `<option value="${c.id}">${esc(c.name_ar)}</option>`).join("")}</select>
              ${btn("حوّل الريفيرنس على المندوب (خطوة 4)", `goAssign(${p.id})`, "green")}</div>`
          : `<div class="go-warn">التحويل للديسباتشر.</div>`}
      </div>`).join("");
    $("go-dispatch-body").innerHTML =
      `<div class="go-note">الديسباتشر يستلم الريفيرنسات الواصلة مجمع الديسباتشر ويحوّلها على المناديب.</div>` +
      (body || `<div class="go-note">مفيش ريفيرنسات في مجمع الديسباتشر دلوقتي.</div>`);
  }

  /* 6) sorting */
  function renderSorting() {
    const list = S.sortable;
    const dests = S.branches.filter((b) => !S.user.branch || b.id !== S.user.branch.id);
    const stepLabel = list.length ? (list[0].status === "at_hub" ? "خطوة 10" : list[0].status === "at_dest" ? "خطوة 13" : "خطوة 7") : "";
    $("go-sorting-body").innerHTML =
      `<div class="go-note">الشحنات الجاهزة للفرز في فرعك${stepLabel ? " · " + stepLabel : ""}.</div>` +
      (list.length
        ? shipTable(list, { check: true }) +
          `<div class="go-actions">
             <label>الوجهة</label>
             <select id="goDest">${dests.map((b) => `<option value="${b.id}">${esc(b.name_ar)}</option>`).join("")}</select>
             ${btn("فرز المحدد", "goSort()", "green")}</div>`
        : `<div class="go-note">مفيش شحنات جاهزة للفرز في فرعك.</div>`);
  }
  window.goSort = function () {
    const ids = Array.from(document.querySelectorAll(".go-pick:checked")).map((i) => Number(i.value));
    if (!ids.length) { flash("اختار شحنة واحدة على الأقل", true); return; }
    const dest = $("goDest") ? Number($("goDest").value) : null;
    act("sort", { shipment_ids: ids, dest_branch_id: dest });
  };

  /* 7) consol + loading */
  function renderConsol() {
    const cards = S.consols.map((c) => `<div class="go-card">
      <div class="go-card-head"><span class="go-ref">${esc(c.consol_no)}</span>
        <span class="go-chip ${c.status === "open" ? "go-warn" : "go-info"}">${c.status === "open" ? "مفتوح" : "في الطريق"}</span>
        <span class="go-chip">${esc(c.from_name)} → ${esc(c.to_name)}</span>
        <span class="go-chip">${c.count} شحنة</span>
        <span class="go-chip">وزن ${esc(c.weight)}</span>
        ${c.trip_no ? `<span class="go-chip go-info">رحلة ${esc(c.trip_no)} · ${esc(c.vehicle_plate || "")}</span>` : ""}
      </div>
      ${c.status === "open" ? `<div class="go-actions">
          <label>رقم العربية</label><input id="veh-${c.id}" size="10" placeholder="مثال 1234 أ ب">
          <label>السواق</label>
          <select id="drv-${c.id}">${(S.drivers || []).map((u) => `<option value="${u.id}">${esc(u.name_ar)}</option>`).join("")}</select>
          ${btn("قيام الرحلة (" + c.next_label + ")", `goConsol(${c.id})`, "green")}
        </div>` : `<div class="go-note">الكونسول قام، مستني الاستلام في ${esc(c.to_name)} (${esc(c.next_label)}).</div>`}
    </div>`).join("");
    $("go-consol-body").innerHTML =
      `<div class="go-note">الشحنات المفروزة بتتلم في كونسول، والكونسول بيسافر بسيارة من فرع لفرع.</div>` +
      (cards || `<div class="go-note">مفيش كونسولات مفتوحة. اعمل فرز الأول.</div>`);
  }
  window.goConsol = function (id) {
    act("consol_depart", {
      consol_id: id,
      vehicle_plate: $("veh-" + id) ? $("veh-" + id).value.trim() : "",
      driver_id: $("drv-" + id) ? Number($("drv-" + id).value) : null,
    });
  };

  /* 8) receiving */
  function renderReceive() {
    const kind = branchKind();
    const step = kind === "hub" ? 9 : 12;
    const cards = S.arrivals.map((c) => `<div class="go-card">
      <div class="go-card-head"><span class="go-ref">${esc(c.consol_no)}</span>
        <span class="go-chip go-info">${esc(c.from_name)} → ${esc(c.to_name)}</span>
        <span class="go-chip">${c.count} شحنة</span></div>
      <div class="go-actions">${btn("استلام في " + (kind === "hub" ? "المركز الرئيسي" : "مكتب الفرع") + " (خطوة " + step + ")",
        `goAct('consol_arrive',{consol_id:${c.id}})`, "green")}</div></div>`).join("");
    $("go-receive-body").innerHTML =
      `<div class="go-note">استلام الكونسولات الواصلة لفرعك${S.user.branch ? " · " + esc(S.user.branch.name_ar) : ""}
        ${kind === "hub" ? " · خطوة 9" : " · خطوة 12"}.</div>` +
      (cards || `<div class="go-note">مفيش كونسولات واصلة لفرعك.</div>`);
  }

  /* 9) runsheet */
  function renderRunsheet() {
    const cands = S.runsheet_candidates;
    const sheets = S.runsheets.map((r) => `<tr><td>${esc(r.run_no)}</td><td>${esc(r.courier_name)}</td>
      <td>${esc(r.run_date)}</td><td>${r.count}</td><td>${esc(r.cash_txt)}</td>
      <td>${r.status === "open" ? "مفتوح" : "مقفول"}</td></tr>`).join("");
    $("go-runsheet-body").innerHTML =
      `<div class="go-note">الران شيت: كشف المندوب بالشحنات المفروزة في فرعه (خطوة 14).</div>` +
      (cands.length
        ? shipTable(cands, { check: true }) +
          `<div class="go-actions"><label>المندوب</label>
            <select id="goRunCourier">${S.couriers.map((c) => `<option value="${c.id}">${esc(c.name_ar)}</option>`).join("")}</select>
            ${btn("اعمل ران شيت للمحدد (خطوة 14)", "goRunsheet()", "green")}</div>`
        : `<div class="go-note">مفيش شحنات مفروزة جاهزة للران شيت في فرعك.</div>`) +
      `<h4 class="go-h" style="margin-top:14px">الران شيتات</h4>
       <div class="table-wrap"><table class="results"><thead><tr><th>الرقم</th><th>المندوب</th>
         <th>التاريخ</th><th>شحنات</th><th>الكاش المتوقع</th><th>الحالة</th></tr></thead>
         <tbody>${sheets || `<tr><td colspan="6">مفيش.</td></tr>`}</tbody></table></div>`;
  }
  window.goRunsheet = function () {
    const ids = Array.from(document.querySelectorAll(".go-pick:checked")).map((i) => Number(i.value));
    if (!ids.length) { flash("اختار شحنة واحدة على الأقل", true); return; }
    act("runsheet", { shipment_ids: ids, courier_id: Number($("goRunCourier").value) });
  };

  /* 10) debriefing */
  function renderDebrief() {
    const cards = S.debrief_queue.map((d) => `<div class="go-card">
      <div class="go-card-head"><span class="go-ref">${esc(d.courier_name)}</span>
        <span class="go-chip">${d.n} شحنة راجعة</span>
        <span class="go-chip go-info">كاش ${esc(d.cash_txt)}</span></div>
      <div class="go-actions">${btn("استلام من المندوب (خطوة 18)",
        `goAct('debrief',{courier_id:${d.courier_id}})`, "green")}</div></div>`).join("");
    $("go-debrief-body").innerHTML =
      `<div class="go-note">الدبريفينج: الفرع يستلم من المندوب الشحنات الراجعة والكاش (خطوة 18).</div>` +
      (cards || `<div class="go-note">مفيش مناديب مستنيين دبريفينج.</div>`);
  }

  /* 11) cashier */
  function renderCashier() {
    const cards = S.cashier_queue.map((c) => `<div class="go-card">
      <div class="go-card-head"><span class="go-ref">${esc(c.csh_no)}</span>
        <span class="go-chip">المندوب: ${esc(c.courier_name || "")}</span>
        <span class="go-chip">دبريفينج ${esc(c.dbf_no || "")}</span>
        <span class="go-chip go-info">${esc(c.amount_txt)}</span></div>
      <div class="go-actions">${btn("استلمت وأقفل الريبورت (خطوة 20)",
        `goAct('close_cash',{cash_receipt_id:${c.id}})`, "green")}</div></div>`).join("");
    $("go-cashier-body").innerHTML =
      `<div class="go-note">الكاشير يستلم الكاش من المندوب ويقفل الريبورت (خطوة 20).</div>` +
      (cards || `<div class="go-note">مفيش إيصالات كاش مفتوحة.</div>`);
  }

  /* 12) bank deposit */
  function renderBank() {
    const cards = S.bank_queue.map((c) => `<div class="go-card">
      <div class="go-card-head"><span class="go-ref">${esc(c.csh_no)}</span>
        <span class="go-chip">المندوب: ${esc(c.courier_name || "")}</span>
        <span class="go-chip go-info">${esc(c.amount_txt)}</span></div>
      <div class="go-actions">
        <label>البنك</label><input id="bank-${c.id}" size="14" placeholder="اسم البنك">
        <label>صورة الإيداع</label><input type="file" id="slip-${c.id}" accept="image/*">
        ${btn("تسجيل الإيداع (خطوة 21)", `goDeposit(${c.id})`, "green")}
      </div></div>`).join("");
    $("go-bank-body").innerHTML =
      `<div class="go-note">الخزينة تودّع الكاش في البنك وترفع صورة الإيداع (خطوة 21).</div>` +
      (cards || `<div class="go-note">مفيش إيصالات جاهزة للإيداع.</div>`);
  }
  window.goDeposit = function (id) {
    const bank = $("bank-" + id) ? $("bank-" + id).value.trim() : "";
    const input = $("slip-" + id);
    const done = (dataUrl) => act("deposit", { cash_receipt_id: id, bank_name: bank, slip_path: dataUrl || "" });
    if (input && input.files && input.files[0]) {
      const fr = new FileReader();
      fr.onload = () => done(fr.result);
      fr.readAsDataURL(input.files[0]);
    } else {
      done("");
    }
  };

  /* 13) COD settlement */
  function renderSettle() {
    const due = S.due.map((d) => `<tr><td>${esc(d.shipper)}</td><td>${d.n}</td>
      <td class="num">${esc(d.amount_txt)}</td></tr>`).join("");
    const hist = S.settlements.map((s) => `<tr><td>${esc(s.stl_no)}</td><td>${esc(s.shipper_name)}</td>
      <td class="num">${esc(s.amount_txt)}</td><td>${esc(s.sent_at || "")}</td></tr>`).join("");
    $("go-settle-body").innerHTML =
      `<div class="go-note">المحاسب يراجع المبالغ المسلَّمة والموجودة في البنك ويبعت COD للشيبر (خطوة 22).</div>
       <div class="table-wrap"><table class="results"><thead><tr><th>الشيبر</th><th>شحنات</th>
         <th>COD مستحق</th></tr></thead><tbody>${due || `<tr><td colspan="3">مفيش مبالغ جاهزة.</td></tr>`}</tbody></table></div>
       <div class="go-actions"><label>الشيبر</label>
         <select id="goSettleShipper">${S.shippers.map((s) => `<option value="${s.id}">${esc(s.name_ar)} (${esc(s.account_no)})</option>`).join("")}</select>
         ${btn("ابعت COD للشيبر (خطوة 22)", "goSettle()", "green")}</div>
       <h4 class="go-h" style="margin-top:14px">التسويات</h4>
       <div class="table-wrap"><table class="results"><thead><tr><th>الرقم</th><th>الشيبر</th>
         <th>المبلغ</th><th>التاريخ</th></tr></thead><tbody>${hist || `<tr><td colspan="4">مفيش.</td></tr>`}</tbody></table></div>`;
  }
  window.goSettle = function () {
    act("settle", { shipper_id: Number($("goSettleShipper").value) });
  };

  /* timeline modal */
  window.goTimeline = async function (id) {
    try {
      const data = await api("/api/go/shipment?id=" + id);
      const done = {};
      data.events.forEach((e) => { done[e.step_no] = e; });
      const steps = [];
      for (let n = 1; n <= 22; n++) {
        const e = done[n];
        const title = ((S.steps || []).find((x) => x.n === n) || {}).title || "";
        steps.push(`<div class="go-step ${e ? "done" : "todo"}">
          <div class="n">${n}</div>
          <div class="t"><div>${esc(e ? e.step_title : title)}</div>
            <div class="who">${e ? esc(e.status_ar) + " · " + esc(e.actor_name || "") +
              (e.branch_name ? " · " + esc(e.branch_name) : "") + " · " + esc(e.at) : "لسه"}</div></div></div>`);
      }
      const s = data.shipment;
      $("goModalTitle").textContent = "الشحنة " + s.go_no + " · " + s.consignee_name + " · " + s.cod_txt;
      $("goModalBody").innerHTML =
        `<div class="go-note">الحالة الحالية: <b>${esc(s.status_ar)}</b> ·
          ${esc(s.area || "")} · ${esc(s.address || "")} · ${esc(s.consignee_phone || "")}</div>` +
        steps.join("");
      $("goModal").hidden = false;
    } catch (e) {
      flash(e.message, true);
    }
  };
  window.goAct = act;
  window.goAssign = function (pid) {
    const sel = $("courier-" + pid);
    act("assign", { pickup_id: pid, courier_id: sel ? Number(sel.value) : null });
  };
  window.goDeliver = function (id) {
    act("deliver", {
      shipment_id: id,
      amount: $("amt-" + id) ? $("amt-" + id).value : null,
      code: $("code-" + id) ? $("code-" + id).value : null,
    });
  };
  window.goNotDelivered = function (id) {
    act("not_delivered", { shipment_id: id, reason: $("reason-" + id).value });
  };

  /* the Withu Users table shows the login role (admin/user); show the real job */
  window.refreshUsers = async function () {
    if (!S || !S.user || !S.user.owner) return;
    let data;
    try { data = await api("/api/users"); } catch (e) { return; }
    const table = $("uTable");
    table.textContent = "";
    const head = document.createElement("tr");
    ["ID", "المستخدم", "الدور", "الاسم", "الفرع", ""].forEach((label) => {
      const th = document.createElement("th"); th.textContent = label; head.appendChild(th);
    });
    table.appendChild(head);
    data.users.forEach((u) => {
      const tr = document.createElement("tr");
      [u.id, u.username, u.go_role_ar || u.role, u.name_ar || "", u.branch_name || "—"]
        .forEach((v) => { const td = document.createElement("td"); td.textContent = v; tr.appendChild(td); });
      const td = document.createElement("td");
      if (u.id !== S.user.id) {
        const del = document.createElement("button");
        del.className = "btn"; del.textContent = "Delete";
        del.addEventListener("click", async () => {
          if (!confirm("Delete user " + u.username + "?")) return;
          try { await api("/api/users/" + u.id, { method: "DELETE" }); window.refreshUsers(); }
          catch (e) { flash(e.message, true); }
        });
        td.appendChild(del);
      }
      tr.appendChild(td);
      table.appendChild(tr);
    });
  };

  /* wiring */
  document.addEventListener("DOMContentLoaded", () => {});
  $("goModalClose").addEventListener("click", () => { $("goModal").hidden = true; });
  $("entitySwitch").addEventListener("change", (e) => act("switch_entity", { code: e.target.value }));
  document.querySelectorAll("#goNav button").forEach((b) =>
    b.addEventListener("click", () => {
      document.querySelectorAll("#goNav button").forEach((x) => x.classList.remove("active"));
      b.classList.add("active");
      window.showScreen(b.dataset.screen);
    }));

  const origEnterApp = window.enterApp;
  window.enterApp = function (user) {
    if (origEnterApp) origEnterApp(user);
    boot();
  };
  const origEnterLogin = window.enterLogin;
  window.enterLogin = function () {
    if (origEnterLogin) origEnterLogin();
    S = null;
    $("goNav").hidden = true;
  };
  if (window.currentUser) boot();
})();
