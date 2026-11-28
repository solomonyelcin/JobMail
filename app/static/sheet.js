"use strict";
// Job applications sheet: a filterable, sortable grid of every application, downloadable as Excel.
// All text is inserted with textContent.
Object.assign(ICONS, { grid: "M3 4h18v16H3z|M3 10h18|M3 15h18|M9 4v16|M15 4v16" });
document.querySelectorAll('[data-icon="grid"]').forEach((n) => n.replaceChildren(icon("grid")));
const SH_COLS = [
  { k: "sno", t: "#", cls: "nowrap" }, { k: "company", t: "Company", cls: "co" }, { k: "role", t: "Designation" },
  { k: "jd", t: "Job description", cls: "jd", nosort: true }, { k: "applied_on", t: "Applied on", cls: "nowrap", date: true },
  { k: "status", t: "Status", cls: "nowrap" }, { k: "location", t: "Location" }, { k: "work_mode", t: "Mode", cls: "nowrap" },
  { k: "source", t: "Source" }, { k: "next_date", t: "Next date", cls: "nowrap", date: true },
  { k: "last_activity", t: "Last update", cls: "nowrap", date: true }, { k: "fit", t: "Fit", cls: "nowrap" }, { k: "emails", t: "Emails", cls: "nowrap" }, { k: "x", t: "", nosort: true, cls: "nowrap" },
];
Object.assign(S, { sheetRows: [], sheetSort: { k: "applied_on", desc: true }, sheetReq: 0 });

function sheetParams() {
  const p = new URLSearchParams();
  const set = (k, v) => { if (v) p.set(k, v); };
  set("q", $("shQ").value.trim()); set("status", $("shStatus").value); set("from", $("shFrom").value); set("to", $("shTo").value);
  set("mode", $("shMode").value); if ($("shJd").checked) p.set("jd", "1");
  return p;
}
async function loadSheet() {
  if (!$("shStatus").options.length) fillSelect($("shStatus"), S.statuses, "All statuses");
  const req = ++S.sheetReq;
  try {
    const { items } = await api("GET", "/api/sheet?" + sheetParams());
    if (req !== S.sheetReq) return;
    S.sheetRows = items; renderSheet();
  } catch (_) { toast("Could not load the sheet", "error"); }
}
function renderSheet() {
  const { k, desc } = S.sheetSort;
  const rows = S.sheetRows.slice().sort((a, b) => {
    const x = a[k] ?? "", y = b[k] ?? "";
    const r = typeof x === "number" && typeof y === "number" ? x - y : String(x).localeCompare(String(y), undefined, { numeric: true, sensitivity: "base" });
    return desc ? -r : r;
  });
  const head = $("sheetTable").tHead; head.replaceChildren();
  const tr = el("tr");
  SH_COLS.forEach((c) => {
    const th = el("th", (S.sheetSort.k === c.k ? "sorted" + (S.sheetSort.desc ? " desc" : "") : ""), c.t);
    if (!c.nosort) th.addEventListener("click", () => { S.sheetSort = { k: c.k, desc: S.sheetSort.k === c.k ? !S.sheetSort.desc : !!c.date }; renderSheet(); });
    tr.append(th);
  });
  head.append(tr);
  const body = $("sheetTable").tBodies[0]; body.replaceChildren();
  rows.forEach((r, i) => {
    const row = el("tr");
    SH_COLS.forEach((c) => {
      const td = el("td", c.cls || "");
      if (c.k === "sno") td.textContent = String(i + 1);
      else if (c.k === "status") td.append(el("span", "badge " + r.status, r.status));
      else if (c.k === "jd") {
        if (r.jd) { const t = el("div", "jd-text", r.jd); td.append(t); td.addEventListener("click", (e) => { e.stopPropagation(); t.classList.toggle("open"); }); }
        else td.append(el("span", "sub", "Not in the emails"));
      } else if (c.k === "applied_on") { td.append(el("div", "", fmtDate(r.applied_on + "T12:00:00")), el("div", "sub", r.date_basis)); }
      else if (c.date) td.textContent = r[c.k] ? fmtDate(r[c.k] + "T12:00:00") : "";
      else if (c.k === "x") {
        const b = el("button", "btn small", "Not a job"); b.title = "This is not a job application: remove it and ignore its emails";
        b.addEventListener("click", async (e) => {
          e.stopPropagation();
          if (!confirm(`Remove "${r.company}" from your applications and ignore its emails?`)) return;
          try { await api("DELETE", "/api/applications/" + r.id + "?ignore=1"); toast("Removed", "ok"); loadSheet(); loadStats(); } catch (_) { toast("Could not remove it", "error"); }
        });
        td.append(b);
      } else if (c.k === "fit") td.textContent = r.fit == null ? "" : String(r.fit);
      else td.textContent = r[c.k] == null ? "" : String(r[c.k]);
      row.append(td);
    });
    row.addEventListener("click", () => openDrawer(r.id));
    body.append(row);
  });
  $("sheetCount").textContent = `${rows.length} application${rows.length === 1 ? "" : "s"}`;
  const cs = $("cSheet"); if (cs) cs.textContent = rows.length && !sheetFiltered() ? String(rows.length) : "";
  const empty = $("sheetEmpty"); empty.replaceChildren();
  if (!rows.length) empty.append(emptyState("grid", "No applications match", sheetFiltered() ? "Try clearing a filter." : "Press Sync, or use Profile > Rescan last 6 months."));
  $("sheetTable").classList.toggle("hidden", !rows.length);
}
const sheetFiltered = () => [...sheetParams().keys()].length > 0;
const sheetReload = debounce(loadSheet, 250);
["shQ", "shFrom", "shTo"].forEach((id) => $(id).addEventListener("input", sheetReload));
["shStatus", "shMode", "shJd"].forEach((id) => $(id).addEventListener("change", loadSheet));
$("shReset").addEventListener("click", () => { $("shQ").value = ""; $("q").value = ""; $("shStatus").value = ""; $("shFrom").value = ""; $("shTo").value = ""; $("shMode").value = ""; $("shJd").checked = false; loadSheet(); });
$("sheetDownload").addEventListener("click", () => { location.href = "/api/sheet.xlsx?" + sheetParams(); toast("Preparing your Excel file…"); });
