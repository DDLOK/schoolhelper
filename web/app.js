// UNBEATABLE web dashboard. All untrusted text (imported homework) is inserted with textContent only, never innerHTML.
// This mirrors app/services/agenda.py: keep the grouping and wording in sync.

const APP_NAME = "UNBEATABLE";            // keep in sync with APP_NAME in app/constants.py
const REPO_URL = "";                       // TODO: set to your GitHub repository URL to show the "Source code" link
const STORE_KEY = "unbeatable.assignments.v1";
const THEME_KEY = "unbeatable.theme";
const MAX_IMPORT = 2000;
const HOUR = 3600e3;

const PLATFORM_LABELS = { managebac: "ManageBac", imath: "iMath", manual: "Added by hand", other: "Other" };
const STATUS_LABELS = { not_started: "Not started", in_progress: "In progress", done: "Done", unknown: "Unknown" };

const $ = (sel, root = document) => root.querySelector(sel);
const el = (tag, props = {}, ...children) => {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === "class") node.className = v;
    else if (k === "text") node.textContent = v;
    else node.setAttribute(k, v);
  }
  for (const c of children) node.append(c);
  return node;
};

document.title = `${APP_NAME} — your homework, in one place`;
$("#brand-name").textContent = APP_NAME;
if (REPO_URL) $("#src-link").href = REPO_URL; else $("#src-link").hidden = true;

/* ------------------------------------------------------------------ theme */
function applyTheme(theme) { document.documentElement.dataset.theme = theme; }
let savedTheme = null;
try { savedTheme = localStorage.getItem(THEME_KEY); } catch { /* storage blocked */ }
applyTheme(savedTheme || (matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark"));
$("#theme-toggle").addEventListener("click", () => {
  const next = document.documentElement.dataset.theme === "light" ? "dark" : "light";
  applyTheme(next);
  try { localStorage.setItem(THEME_KEY, next); } catch { /* ignore */ }
});

/* ------------------------------------------------------------------- data */
let items = loadItems();
let platformFilter = "";
const expanded = new Set();

function loadItems() {
  try {
    const parsed = JSON.parse(localStorage.getItem(STORE_KEY) || "[]");
    return Array.isArray(parsed) ? parsed.map(sanitizeItem).filter(Boolean) : [];
  } catch { return []; }
}
function saveItems() {
  try { localStorage.setItem(STORE_KEY, JSON.stringify(items)); }
  catch { setMsg("Could not save in this browser (storage is blocked or full)."); }
}
function str(v, max) { return typeof v === "string" ? v.slice(0, max) : ""; }
function sanitizeItem(raw) {
  if (!raw || typeof raw !== "object") return null;
  const title = str(raw.title, 300).trim();
  if (!title) return null;
  const due = raw.due_at ?? raw.due ?? null;
  const dueDate = typeof due === "string" && !Number.isNaN(Date.parse(due)) ? new Date(due).toISOString() : null;
  const platform = raw.platform in PLATFORM_LABELS ? raw.platform : "other";
  const status = raw.status in STATUS_LABELS ? raw.status : "unknown";
  const url = typeof raw.url === "string" && /^https?:\/\//i.test(raw.url) ? raw.url.slice(0, 500) : "";
  return { platform, external_id: str(raw.external_id, 120), title, subject: str(raw.subject, 100).trim(), due_at: dueDate, status, url };
}
const keyOf = (item) => `${item.platform}:${item.external_id || item.title}:${item.due_at || ""}`;

/* --------------------------------------------------------------- agenda logic */
function urgencyOf(item, now = Date.now()) {
  if (item.status === "done") return "done";
  if (!item.due_at) return "none";
  const delta = Date.parse(item.due_at) - now;
  if (delta < 0) return "overdue";
  if (delta <= 24 * HOUR) return "24h";
  if (delta <= 7 * 24 * HOUR) return "week";
  return "later";
}
const sameDay = (a, b) => a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate();
function dayTitle(iso, now) {
  const d = new Date(iso), today = new Date(now), tomorrow = new Date(now + 24 * HOUR);
  if (sameDay(d, today)) return "Today";
  if (sameDay(d, tomorrow)) return "Tomorrow";
  return d.toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" });
}
function groupItems(list, showDone, now = Date.now()) {
  const sorted = [...list].sort((a, b) => (a.due_at ? Date.parse(a.due_at) : Infinity) - (b.due_at ? Date.parse(b.due_at) : Infinity)
    || a.title.localeCompare(b.title));
  const groups = [], byDay = new Map();
  const bucket = { overdue: [], later: [], none: [], done: [] };
  for (const item of sorted) {
    const u = urgencyOf(item, now);
    if (u === "24h" || u === "week") {
      const t = dayTitle(item.due_at, now);
      if (!byDay.has(t)) byDay.set(t, []);
      byDay.get(t).push(item);
    } else bucket[u].push(item);
  }
  if (bucket.overdue.length) groups.push({ key: "overdue", title: "Overdue", items: bucket.overdue });
  for (const [title, rows] of byDay) groups.push({ key: "day", title, items: rows });
  if (bucket.later.length) groups.push({ key: "later", title: "Later", items: bucket.later });
  if (bucket.none.length) groups.push({ key: "none", title: "No due date", items: bucket.none });
  if (showDone && bucket.done.length) groups.push({ key: "done", title: "Done", items: bucket.done.reverse() });
  return groups;
}
function summary(list, now = Date.now()) {
  if (!list.length) return "No homework yet";
  const n = { overdue: 0, "24h": 0, week: 0, later: 0, none: 0, done: 0 };
  for (const item of list) n[urgencyOf(item, now)] += 1;
  const parts = [];
  if (n["24h"]) parts.push(`${n["24h"]} due in the next 24 hours`);
  if (n.overdue) parts.push(`${n.overdue} overdue`);
  if (parts.length) return parts.join(", ");
  if (n.week) return `Nothing due today. ${n.week} due this week`;
  const open = list.filter((i) => i.status !== "done").length;
  return open === 0 ? "All caught up" : `Nothing due soon. ${open} open`;
}
function relativeDue(item, now = Date.now()) {
  if (item.status === "done") return "Done";
  if (!item.due_at) return "";
  const delta = Date.parse(item.due_at) - now, secs = Math.abs(delta) / 1000;
  let amount;
  if (secs < 3600) amount = `${Math.max(1, Math.floor(secs / 60))} min`;
  else if (secs < 48 * 3600) amount = `${Math.floor(secs / 3600)} h`;
  else { const d = Math.floor(secs / 86400); amount = `${d} day${d === 1 ? "" : "s"}`; }
  return delta < 0 ? `${amount} overdue` : `${amount} left`;
}
const dueClock = (item) => item.due_at ? new Date(item.due_at).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", hour12: false }) : "—";

/* ----------------------------------------------------------------- rendering */
function setMsg(text) { $("#dash-msg").textContent = text; }

function renderSeg() {
  const seg = $("#seg");
  const present = [...new Set(items.map((i) => i.platform))];
  if (platformFilter && !present.includes(platformFilter)) platformFilter = "";
  const options = [["", "All"], ...present.map((p) => [p, PLATFORM_LABELS[p]])];
  seg.replaceChildren(...options.map(([value, label]) => {
    const b = el("button", { type: "button", text: label, "aria-pressed": String(platformFilter === value) });
    b.addEventListener("click", () => { platformFilter = value; render(); });
    return b;
  }));
  seg.hidden = present.length < 2;
}

function renderRow(item, now) {
  const u = urgencyOf(item, now), key = keyOf(item);
  const open = expanded.has(key);
  const head = el("button", { class: "head", type: "button", "aria-expanded": String(open) },
    el("span", { class: "clock", text: dueClock(item) }),
    el("span", {}, el("span", { class: "title", text: item.title }), el("br"),
      el("span", { class: "meta", text: [item.subject, PLATFORM_LABELS[item.platform], STATUS_LABELS[item.status]].filter(Boolean).join("   ") })),
    el("span", { class: "rel", text: relativeDue(item, now) }));
  const detail = el("div", { class: "detail" });
  detail.hidden = !open;
  if (item.url) detail.append(el("a", { href: item.url, rel: "noopener noreferrer", target: "_blank", text: `Open on ${PLATFORM_LABELS[item.platform] || "the website"}` }));
  const toggle = el("button", { type: "button", text: item.status === "done" ? "Mark as not done" : "Mark as done" });
  toggle.addEventListener("click", () => { item.status = item.status === "done" ? "not_started" : "done"; saveItems(); render(); });
  const del = el("button", { type: "button", class: "danger", text: "Delete" });
  del.addEventListener("click", () => { items.splice(items.indexOf(item), 1); expanded.delete(key); saveItems(); render(); });
  detail.append(toggle, del);
  head.addEventListener("click", () => {
    const now_open = detail.hidden;
    detail.hidden = !now_open;
    head.setAttribute("aria-expanded", String(now_open));
    if (now_open) expanded.add(key); else expanded.delete(key);
  });
  return el("article", { class: "row", "data-u": u }, head, detail);
}

function render() {
  const now = Date.now();
  $("#headline").textContent = summary(items, now);
  $("#sub").textContent = items.length ? `${items.filter((i) => i.status !== "done").length} open, ${items.length} in total` : "";
  renderSeg();
  const fs = $("#f-subject"), cur = fs.value;
  fs.replaceChildren(new Option("All subjects", ""), ...[...new Set(items.map((i) => i.subject).filter(Boolean))].sort().map((s) => new Option(s, s)));
  fs.value = [...fs.options].some((o) => o.value === cur) ? cur : "";
  const q = $("#f-search").value.trim().toLowerCase();
  const visible = items.filter((item) => (!platformFilter || item.platform === platformFilter) && (!fs.value || item.subject === fs.value)
    && (!q || `${item.title} ${item.subject}`.toLowerCase().includes(q)));
  const groups = groupItems(visible, $("#f-done").checked, now);
  const agenda = $("#agenda");
  if (!groups.length) {
    const text = !items.length ? "Nothing here yet.\nOpen “Add homework or move your list” below to add some."
      : !visible.length ? "No homework matches these filters." : "All caught up. Nothing left to do.";
    agenda.replaceChildren(el("p", { class: "empty", text }));
  } else {
    agenda.replaceChildren(...groups.flatMap((g) => [
      el("h2", { class: `group ${g.key}` }, document.createTextNode(g.title),
        ...(["overdue", "later", "none", "done"].includes(g.key) ? [el("small", { text: String(g.items.length) })] : [])),
      ...g.items.map((item) => renderRow(item, now)),
    ]));
  }
}

for (const id of ["#f-subject", "#f-done"]) $(id).addEventListener("change", render);
$("#f-search").addEventListener("input", render);
setInterval(render, 60_000);

/* ---------------------------------------------------------- import / export / add */
$("#import-file").addEventListener("change", async (event) => {
  const file = event.target.files[0];
  event.target.value = "";
  if (!file) return;
  if (file.size > 5 * 1024 * 1024) return setMsg("That file is too large to be an UNBEATABLE export.");
  try {
    const data = JSON.parse(await file.text());
    const list = Array.isArray(data) ? data : data.assignments;
    if (!Array.isArray(list)) throw new Error("no assignments list");
    const incoming = list.slice(0, MAX_IMPORT).map(sanitizeItem).filter(Boolean);
    const platforms = new Set(incoming.map((i) => i.platform));
    // Like a sync: replace what we already have for those platforms, keep everything else.
    items = [...items.filter((i) => !platforms.has(i.platform)), ...incoming];
    saveItems();
    render();
    setMsg(`Imported ${incoming.length} homework ${incoming.length === 1 ? "item" : "items"}.`);
  } catch {
    setMsg("That file is not a valid UNBEATABLE export.");
  }
});
$("#export-btn").addEventListener("click", () => {
  const blob = new Blob([JSON.stringify({ app: APP_NAME, version: 1, assignments: items }, null, 2)], { type: "application/json" });
  const a = el("a", { href: URL.createObjectURL(blob), download: "unbeatable-homework.json" });
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
});
$("#clear-btn").addEventListener("click", () => {
  if (items.length && confirm("Delete all homework stored in this browser?")) { items = []; saveItems(); render(); }
});
$("#add-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const f = new FormData(event.target);
  const due = f.get("due");
  const item = sanitizeItem({ platform: "manual", title: String(f.get("title")), subject: String(f.get("subject")), status: "not_started", due_at: due ? new Date(String(due)).toISOString() : null });
  if (!item) return;
  items.push(item);
  saveItems();
  event.target.reset();
  render();
});

render();
