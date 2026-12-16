"use strict";
const STATUSES = ["Draft","Un-Assigned","Assigned","Relayed","Completed",
                  "Cancelled","Pending Details","Planned"];
const $ = (id) => document.getElementById(id);
let currentUser = null;
let selectedDispatchHawb = null;
let refreshTimer = null;

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  let data = {};
  try { data = await res.json(); } catch (e) { /* empty */ }
  if (!res.ok) throw new Error(data.error || ("HTTP " + res.status));
  return data;
}

/* ---------------- tables ---------------- */
const COLUMNS = [
  ["HAWB","hawb"],["Reference","reference"],["Shipper","shipperName"],
  ["Consignee","consigneeName"],["Origin","origin"],["Dest.","dest"],
  ["Pcs","pcs"],["Wgt","wgt"],["Type","type"],["Status","status"],
  ["Pickup Date","pickupDate"],["COD Amt.","codAmt"],
];
function renderTable(table, shipments, onSelect) {
  table.textContent = "";
  const thead = document.createElement("thead");
  const hrow = document.createElement("tr");
  for (const [label] of COLUMNS) {
    const th = document.createElement("th"); th.textContent = label; hrow.appendChild(th);
  }
  thead.appendChild(hrow); table.appendChild(thead);
  const tbody = document.createElement("tbody");
  for (const s of shipments) {
    const tr = document.createElement("tr");
    tr.dataset.hawb = s.hawb || "";
    for (const [, key] of COLUMNS) {
      const td = document.createElement("td");
      td.textContent = key === "reference" ? (s.reference || s.hawb || "") : (s[key] ?? "");
      tr.appendChild(td);
    }
    tr.addEventListener("click", () => {
      for (const r of tbody.rows) r.classList.remove("selected");
      tr.classList.add("selected");
      if (onSelect) onSelect(s);
    });
    tr.addEventListener("dblclick", () => loadIntoHawb(s));
    tbody.appendChild(tr);
  }
  table.appendChild(tbody);
  return shipments.length;
}

function queryString(params) {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v) q.set(k, v);
  const s = q.toString();
  return s ? "?" + s : "";
}
async function searchInto(tableId, params, onSelect) {
  const data = await api("/api/shipments" + queryString(params));
  return renderTable($(tableId), data.shipments, onSelect);
}
function exportCsv(params) {
  window.location.href = "/api/export.csv" + queryString(params);
}

/* ---------------- screens ---------------- */
function showScreen(name) {
  for (const btn of document.querySelectorAll("#tabs button"))
    btn.classList.toggle("active", btn.dataset.screen === name);
  for (const sec of document.querySelectorAll(".screen"))
    sec.hidden = sec.id !== "screen-" + name;
  if (name === "dispatch") refreshDispatch();
  if (name === "users") refreshUsers();
}
document.querySelectorAll("#tabs button").forEach((btn) =>
  btn.addEventListener("click", () => showScreen(btn.dataset.screen)));
document.querySelectorAll("[data-goto]").forEach((btn) =>
  btn.addEventListener("click", () => showScreen(btn.dataset.goto)));

function fillStatusSelect(id, firstLabel) {
  const sel = $(id);
  if (!sel) return;
  sel.textContent = "";
  const first = document.createElement("option"); first.textContent = firstLabel;
  sel.appendChild(first);
  for (const s of STATUSES) {
    const o = document.createElement("option"); o.textContent = s; sel.appendChild(o);
  }
}

/* portal */
function portalParams() {
  const status = $("pStatus").value;
  return { hawb: $("pHawb").value.trim(), name: $("pName").value.trim(),
           status: status === "(All Statuses)" ? $("pStatus2").value : status,
           date_from: $("pFrom").value, date_to: $("pTo").value };
}
$("pSearch").addEventListener("click", () =>
  searchInto("pTable", portalParams()).catch(alertErr));
$("pExport").addEventListener("click", () => exportCsv(portalParams()));

/* courier */
function courierParams() {
  return { courier: $("cCourier").value.trim(),
           date_from: $("cFrom").value, date_to: $("cTo").value };
}
$("cSearch").addEventListener("click", async () => {
  try {
    const n = await searchInto("cTable", courierParams());
    $("cNoRecords").hidden = n > 0;
  } catch (e) { alertErr(e); }
});
$("cExport").addEventListener("click", () => exportCsv(courierParams()));

/* detailed search */
function searchParams() {
  return { hawb: $("sHawb").value.trim(),
           name: $("sShipper").value.trim() || $("sConsignee").value.trim(),
           status: $("sStatus").value,
           date_from: $("sFrom").value, date_to: $("sTo").value };
}
$("sSearch").addEventListener("click", () =>
  searchInto("sTable", searchParams()).catch(alertErr));
for (const id of ["sExport","sAdvExport","sDownload"])
  $(id).addEventListener("click", () => exportCsv(searchParams()));

/* ---------------- HAWB form ---------------- */
const PARTY_FIELDS = [
  ["Account","Account",true],["Country","Country",false],["Phone","Phone",false],
  ["Phone 2","Phone2",false],["Mobile","Mobile",false],["Name","Name",false],
  ["Contact","Contact",false],["Address","Address",false],["City","City",false],
  ["Zip","Zip",true],["Ref.","Ref",false],["Ref2.","Ref2",false],
];
function buildParty(containerId, prefix) {
  const box = $(containerId);
  for (const [label, key, dots] of PARTY_FIELDS) {
    const lab = document.createElement("label"); lab.textContent = label;
    box.appendChild(lab);
    const wrap = document.createElement("span"); wrap.className = "row";
    const input = document.createElement("input");
    input.dataset.f = prefix + key;
    if (key === "Name") input.dataset.f = prefix + "Name";
    wrap.appendChild(input);
    if (dots) {
      const b = document.createElement("button");
      b.type = "button"; b.className = "btn"; b.textContent = "...";
      wrap.appendChild(b);
    }
    box.appendChild(wrap);
  }
}
buildParty("shipperFields", "shipper");
buildParty("consigneeFields", "consignee");

function collectHawb() {
  const data = {};
  document.querySelectorAll("#hawbForm [data-f]").forEach((el) => {
    data[el.dataset.f] = el.type === "checkbox" ? el.checked : el.value.trim();
  });
  data.courier = data.pickupBy || "";
  data.reference = data.shipperRef || data.hawb;
  return data;
}
function fillHawb(data) {
  document.querySelectorAll("#hawbForm [data-f]").forEach((el) => {
    const v = data[el.dataset.f];
    if (v === undefined) return;
    if (el.type === "checkbox") el.checked = !!v; else el.value = v;
  });
  $("hSelectedCount").textContent = data.hawb ? "1" : "0";
}
function loadIntoHawb(shipment) {
  fillHawb(shipment);
  showScreen("hawb");
  $("hMessage").textContent = "Loaded HAWB " + (shipment.hawb || "");
}
function clearHawb(keepShipper) {
  const sticky = keepShipper ? collectHawb() : null;
  document.querySelectorAll("#hawbForm [data-f]").forEach((el) => {
    if (el.type === "checkbox") el.checked = false; else el.value = "";
  });
  document.querySelector('[data-f="origin"]').value = "CAI";
  document.querySelector('[data-f="goodsValue"]').value = "0";
  document.querySelector('[data-f="goodsCurrency"]').value = "USD";
  for (const f of ["shieldValue","collectAmt","codAmt","cashAddAmt","chargWt"])
    document.querySelector(`[data-f="${f}"]`).value = "0.00";
  document.querySelector('[data-f="desc"]').value = "Documents";
  document.querySelector('[data-f="pickupTime"]').value = "14:14";
  $("hPickupDate").value = new Date().toISOString().slice(0, 10);
  $("hStatus").value = "Draft";
  $("hSelectedCount").textContent = "0";
  if (sticky) {
    document.querySelectorAll("#hawbForm [data-f]").forEach((el) => {
      if (el.dataset.f.startsWith("shipper") && sticky[el.dataset.f] !== undefined)
        el.value = sticky[el.dataset.f];
    });
  }
}
async function saveHawb() {
  const data = collectHawb();
  const res = await api("/api/shipments", {
    method: "POST", body: JSON.stringify(data),
  });
  $("hHawb").value = res.hawb;
  $("hSelectedCount").textContent = "1";
  $("hMessage").textContent = "Saved HAWB " + res.hawb + " (" + res.status + ")";
  return res;
}
$("hawbForm").addEventListener("submit", (e) => {
  e.preventDefault();
  saveHawb().catch((err) => { $("hMessage").textContent = err.message; });
});
$("hSubmitPrint").addEventListener("click", async () => {
  try { await saveHawb(); window.print(); }
  catch (err) { $("hMessage").textContent = err.message; }
});
$("hNew").addEventListener("click", () => {
  clearHawb(localStorage.getItem("withuSticky") === "1");
  $("hMessage").textContent = "";
});
$("hClrSticky").addEventListener("click", () => {
  localStorage.removeItem("withuSticky");
  $("hMessage").textContent = "Sticky fields cleared.";
});
document.addEventListener("keydown", (e) => {
  if (e.key === "F9") {
    e.preventDefault();
    localStorage.setItem("withuSticky", "1");
    $("hMessage").textContent = "Sticky fields ON: shipper data kept on New.";
  }
});
$("hEdit").addEventListener("click", async () => {
  const hawb = $("hHawb").value.trim();
  if (!hawb) { $("hMessage").textContent = "Enter a HAWB first."; return; }
  try {
    const data = await api("/api/shipments/" + encodeURIComponent(hawb));
    fillHawb(data.shipment);
    $("hMessage").textContent = "Loaded HAWB " + hawb;
  } catch (err) { $("hMessage").textContent = err.message; }
});
$("hDelete").addEventListener("click", async () => {
  const hawb = $("hHawb").value.trim();
  if (!hawb || !confirm("Delete HAWB " + hawb + "?")) return;
  try {
    await api("/api/shipments/" + encodeURIComponent(hawb), { method: "DELETE" });
    clearHawb(false);
    $("hMessage").textContent = "Deleted HAWB " + hawb;
  } catch (err) { $("hMessage").textContent = err.message; }
});

/* ---------------- dispatch ---------------- */
function dispatchParams() {
  return { name: $("dName").value.trim(), courier: $("dCourier").value.trim(),
           status: $("dStatus").value,
           date_from: $("dDate").value, date_to: $("dDate").value };
}
async function refreshDispatch() {
  try {
    const { counters } = await api("/api/dispatch/counters");
    const parts = [
      ["Draft","c-draft"],["Un-Assigned","c-unassigned"],["Assigned","c-assigned"],
      ["Relayed","c-relayed"],["Completed","c-completed"],["Cancelled","c-cancelled"],
      ["Pending Details","c-pending"],["Planned","c-planned"],["Total","c-total"],
    ];
    const box = $("dCounterText");
    box.textContent = "";
    parts.forEach(([label, cls], i) => {
      if (i) box.appendChild(document.createTextNode(" | "));
      const span = document.createElement("span");
      span.className = cls;
      span.textContent = `${label} : ${counters[label] ?? 0}`;
      box.appendChild(span);
    });
    await searchInto("dTable", dispatchParams(),
                     (s) => { selectedDispatchHawb = s.hawb; });
  } catch (e) { alertErr(e); }
}
$("dSearch").addEventListener("click", refreshDispatch);
$("dReports").addEventListener("click", () => exportCsv(dispatchParams()));
document.querySelectorAll("#screen-dispatch [data-status]").forEach((btn) =>
  btn.addEventListener("click", async () => {
    if (!selectedDispatchHawb) { alert("Select a shipment row first."); return; }
    try {
      await api("/api/shipments/" + encodeURIComponent(selectedDispatchHawb) + "/status", {
        method: "POST", body: JSON.stringify({ status: btn.dataset.status }),
      });
      refreshDispatch();
    } catch (e) { alertErr(e); }
  }));
$("dRefresh").addEventListener("change", () => {
  clearInterval(refreshTimer);
  const secs = parseInt($("dRefresh").value, 10);
  if (secs) refreshTimer = setInterval(refreshDispatch, secs * 1000);
});

/* ---------------- users (admin) ---------------- */
async function refreshUsers() {
  if (!currentUser || currentUser.role !== "admin") return;
  try {
    const { users } = await api("/api/users");
    const table = $("uTable");
    table.textContent = "";
    const head = document.createElement("tr");
    for (const label of ["ID","Username","Role",""]) {
      const th = document.createElement("th"); th.textContent = label; head.appendChild(th);
    }
    table.appendChild(head);
    for (const u of users) {
      const tr = document.createElement("tr");
      for (const v of [u.id, u.username, u.role]) {
        const td = document.createElement("td"); td.textContent = v; tr.appendChild(td);
      }
      const td = document.createElement("td");
      if (u.id !== currentUser.id) {
        const del = document.createElement("button");
        del.className = "btn"; del.textContent = "Delete";
        del.addEventListener("click", async () => {
          if (!confirm("Delete user " + u.username + "?")) return;
          try {
            await api("/api/users/" + u.id, { method: "DELETE" });
            refreshUsers();
          } catch (e) { alertErr(e); }
        });
        td.appendChild(del);
      }
      tr.appendChild(td);
      table.appendChild(tr);
    }
  } catch (e) { alertErr(e); }
}
$("userForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    await api("/api/users", { method: "POST", body: JSON.stringify({
      username: $("uUsername").value.trim(),
      password: $("uPassword").value,
      role: $("uRole").value,
    })});
    $("uMessage").textContent = "User created.";
    $("uUsername").value = ""; $("uPassword").value = "";
    refreshUsers();
  } catch (err) { $("uMessage").textContent = err.message; }
});

/* ---------------- auth ---------------- */
function alertErr(e) { alert(e.message || String(e)); }
function enterApp(user) {
  currentUser = user;
  $("loginView").hidden = true;
  $("appView").hidden = false;
  $("whoami").textContent = user.username + " (" + user.role + ")";
  $("usersTab").hidden = user.role !== "admin";
  showScreen("portal");
  searchInto("pTable", {}).catch(() => {});
}
function enterLogin() {
  currentUser = null;
  $("appView").hidden = true;
  $("loginView").hidden = false;
}
$("loginForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("loginError").textContent = "";
  try {
    const data = await api("/api/login", { method: "POST", body: JSON.stringify({
      username: $("loginUsername").value.trim(),
      password: $("loginPassword").value,
    })});
    $("loginPassword").value = "";
    enterApp(data.user);
  } catch (err) { $("loginError").textContent = err.message; }
});
$("logoutBtn").addEventListener("click", async () => {
  try { await api("/api/logout", { method: "POST", body: "{}" }); } catch (e) {}
  enterLogin();
});
$("changePasswordBtn").addEventListener("click", async () => {
  const current = prompt("Current password:");
  if (!current) return;
  const next = prompt("New password (8+ chars):");
  if (!next) return;
  try {
    await api("/api/change-password", { method: "POST",
      body: JSON.stringify({ current, new: next }) });
    alert("Password changed.");
  } catch (e) { alertErr(e); }
});

/* init */
fillStatusSelect("pStatus", "(All Statuses)");
fillStatusSelect("pStatus2", "<ALL>");
fillStatusSelect("sStatus", "- Shipment Status -");
fillStatusSelect("dStatus", "-ALL-");
fillStatusSelect("hStatus", "Draft");
$("hStatus").remove(1); // drop the duplicate "Draft" from STATUSES
$("hStatus").value = "Draft";
clearHawb(false);
api("/api/me").then((d) => enterApp(d.user)).catch(enterLogin);
