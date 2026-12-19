// UNBEATABLE web dashboard. All untrusted text (imported homework) is inserted with textContent only, never innerHTML.
// This mirrors app/services/agenda.py: keep the grouping and wording in sync.

const APP_NAME = "UNBEATABLE";            // keep in sync with APP_NAME in app/constants.py
const REPO_URL = "";                       // TODO: set to your GitHub repository URL to show the "Source code" link
const STORE_KEY = "unbeatable.assignments.v1";
const THEME_KEY = "unbeatable.theme";
const META_KEY = "unbeatable.meta.v1";      // when each site was last imported
const ACCOUNTS_KEY = "unbeatable.accounts.v1";   // accounts the user added: name, username, login address (never passwords)
const PROFILE_KEY = "unbeatable.profile.v1";     // local sign-up: name + salted PBKDF2 hash (never the password)
const UNLOCK_KEY = "unbeatable.unlocked";        // sessionStorage: this tab is logged in
const PBKDF2_ITER = 210000;
const SITES = ["managebac", "imath"];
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


function loadJson(key) {
  try {
    const v = JSON.parse(localStorage.getItem(key) || "{}");
    return v && typeof v === "object" && !Array.isArray(v) ? v : {};
  } catch { return {}; }
}
function saveJson(key, value) {
  try { localStorage.setItem(key, JSON.stringify(value)); } catch { setMsg("Could not save in this browser (storage is blocked or full)."); }
}
let meta = Object.fromEntries(Object.entries(loadJson(META_KEY)).filter(([k, v]) => SITES.includes(k) && typeof v === "string" && !Number.isNaN(Date.parse(v))));
let accounts = loadAccounts();
function loadAccounts() {
  try {
    const raw = JSON.parse(localStorage.getItem(ACCOUNTS_KEY) || "[]");
    return Array.isArray(raw) ? raw.map(sanitizeAccount).filter(Boolean).slice(0, 50) : [];
  } catch { return []; }
}
function sanitizeAccount(raw) {
  if (!raw || typeof raw !== "object") return null;
  const site = ["managebac", "imath", "other"].includes(raw.site) ? raw.site : "other";
  const label = str(raw.label, 60).trim() || (site === "other" ? "Other site" : PLATFORM_LABELS[site]);
  const rawUrl = typeof raw.url === "string" ? raw.url.trim() : "";
  const sUrl = typeof raw.studentUrl === "string" ? raw.studentUrl.trim() : "";
  const two = site === "imath";                       // only iMath has a second (student) login
  return { id: str(raw.id, 40) || newId(), site, label, username: str(raw.username, 120).trim(), url: rawUrl ? httpsUrl(rawUrl) : "",
    studentUsername: two ? str(raw.studentUsername, 120).trim() : "", studentUrl: two && sUrl ? httpsUrl(sUrl) : "" };
}
function newId() { return Array.from(crypto.getRandomValues(new Uint8Array(8)), (b) => b.toString(16).padStart(2, "0")).join(""); }
function httpsUrl(v) {
  if (typeof v !== "string" || v.length > 500) return "";
  try { const u = new URL(v.trim()); return u.protocol === "https:" && u.hostname.includes(".") ? u.href : ""; } catch { return ""; }
}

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
  renderPages();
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


/* ------------------------------------------------------- sidebar, routes, accounts, logins */
const ICONS = {
  homework: '<path d="M4 6.5l1.5 1.5L8 5M4 12.5l1.5 1.5L8 11M4 18.5l1.5 1.5L8 17M11 6.5h9M11 12.5h9M11 18.5h9"/>',
  accounts: '<circle cx="12" cy="8" r="3.5"/><path d="M5 20c0-3.9 3.1-6 7-6s7 2.1 7 6"/>',
  logins: '<circle cx="8" cy="15" r="3.5"/><path d="M10.5 12.5L19 4M16 7l2.5 2.5M13.5 9.5l2 2"/>',
  more: '<circle cx="5" cy="12" r="1.3"/><circle cx="12" cy="12" r="1.3"/><circle cx="19" cy="12" r="1.3"/>',
};
const ROUTES = [["homework", "Homework"], ["accounts", "Accounts"], ["logins", "Logins"], ["more", "More"]];
const SVG_NS = "http://www.w3.org/2000/svg";
function icon(name) {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  svg.innerHTML = ICONS[name];          // constant strings from this file only, never user text
  return svg;
}
const nav = $("#nav");
for (const [route, label] of ROUTES) nav.append(el("a", { href: `#/${route}`, "data-route": route }, icon(route), document.createTextNode(label)));

function currentRoute() {
  const r = location.hash.replace(/^#\/?/, "");
  return ROUTES.some(([name]) => name === r) ? r : "homework";
}
function showRoute() {
  const route = currentRoute();
  for (const [name] of ROUTES) $(`#page-${name}`).hidden = name !== route;
  for (const a of nav.children) { if (a.dataset.route === route) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current"); }
  setMsg("");
  renderPages();
}
addEventListener("hashchange", showRoute);

function siteStats(site, now = Date.now()) {
  const mine = items.filter((i) => i.platform === site);
  const open = mine.filter((i) => i.status !== "done");
  return {
    total: mine.length, open: open.length,
    soon: open.filter((i) => urgencyOf(i, now) === "24h").length,
    late: open.filter((i) => urgencyOf(i, now) === "overdue").length,
    at: meta[site] || "",
  };
}
function agoText(iso, now = Date.now()) {
  if (!iso) return "never imported";
  const mins = Math.max(0, Math.round((now - Date.parse(iso)) / 60000));
  if (mins < 2) return "imported just now";
  if (mins < 90) return `imported ${mins} min ago`;
  const h = Math.round(mins / 60);
  if (h < 48) return `imported ${h} h ago`;
  return `imported ${Math.round(h / 24)} days ago`;
}
function siteState(st, now = Date.now()) {
  if (!st.at && !st.total) return "off";
  return st.at && now - Date.parse(st.at) > 24 * HOUR ? "warn" : "ok";
}

function renderRail() {
  const now = Date.now();
  const profile = loadJson(PROFILE_KEY);
  $("#who").textContent = profile.name ? `Signed in as ${profile.name}` : "";
  $("#rail-accounts").replaceChildren(...SITES.map((site) => {
    const st = siteStats(site, now), state = siteState(st, now);
    const text = state === "off" ? "Nothing imported yet" : `${st.open} open, ${agoText(st.at, now)}`;
    return el("a", { class: "acct", href: "#/accounts" },
      el("b", {}, el("span", { class: `dot ${state}` }), document.createTextNode(PLATFORM_LABELS[site])),
      el("small", { text }));
  }));
}

const hostOf = (u) => { try { return new URL(u).host; } catch { return ""; } };
function accountBits(acct) {
  const two = acct.site === "imath";
  return [acct.username ? `${two ? "Portal: " : ""}${acct.username}` : "", acct.studentUsername ? `Student: ${acct.studentUsername}` : "",
    acct.url ? hostOf(acct.url) : ""].filter(Boolean).join("   ");
}
function loginLinks(acct) {            // [[href, button text], ...]; iMath: portal first, then student
  const out = [];
  if (acct.url) out.push([acct.url, acct.site === "imath" ? "Open portal login" : "Open login page"]);
  if (acct.studentUrl) out.push([acct.studentUrl, "Open student login"]);
  return out;
}
function renderAccounts() {
  const now = Date.now();
  const cards = accounts.map((acct) => {
    const known = SITES.includes(acct.site);
    const st = known ? siteStats(acct.site, now) : null, state = st ? siteState(st, now) : "off";
    const bits = accountBits(acct);
    const actions = el("div", { class: "actions" });
    for (const [href, text] of loginLinks(acct)) actions.append(el("a", { class: "btn primary", href, rel: "noopener noreferrer", target: "_blank", text }));
    if (known) {
      actions.append(el("a", { class: "btn", href: "#/more", text: "Import a file" }));
      const rm = el("button", { type: "button", class: "btn danger", text: `Remove ${PLATFORM_LABELS[acct.site]} homework` });
      rm.disabled = !st.total;
      rm.addEventListener("click", () => {
        if (!confirm(`Remove the ${st.total} ${PLATFORM_LABELS[acct.site]} items from this browser? Your desktop app is not affected.`)) return;
        items = items.filter((i) => i.platform !== acct.site);
        delete meta[acct.site];
        saveItems(); saveJson(META_KEY, meta);
        render();
        setMsg(`${PLATFORM_LABELS[acct.site]} homework was removed from this browser.`);
      });
      actions.append(rm);
    }
    const edit = el("button", { type: "button", class: "btn", text: "Edit" });
    edit.addEventListener("click", () => openAccountDialog(acct));
    const del = el("button", { type: "button", class: "btn danger", text: "Remove account" });
    del.addEventListener("click", () => {
      if (!confirm(`Remove the account “${acct.label}” from this browser? Homework already imported stays.`)) return;
      accounts = accounts.filter((x) => x.id !== acct.id);
      saveJson(ACCOUNTS_KEY, accounts);
      renderPages();
      setMsg("Account removed.");
    });
    actions.append(edit, del);
    const children = [el("h2", {}, el("span", { class: `dot ${state}` }), document.createTextNode(acct.label)),
      el("p", { class: "muted", text: bits || "No username or login address saved." })];
    if (st) {
      const stat = (n, label, cls = "") => el("div", { class: cls }, el("b", { text: String(n) }), el("span", { text: label }));
      children.push(el("p", { class: "muted small", text: agoText(st.at, now)[0].toUpperCase() + agoText(st.at, now).slice(1) + "." }),
        el("div", { class: "stats" }, stat(st.open, "open"), stat(st.soon, "due in 24 h"), stat(st.late, "overdue", st.late ? "late" : ""), stat(st.total, "in total")));
    }
    children.push(actions);
    return el("div", { class: "card" }, ...children);
  });
  if (!cards.length) cards.push(el("div", { class: "card" }, el("h2", { text: "No accounts yet" }),
    el("p", { class: "muted", text: "Add your ManageBac, iMath or any other site to keep its name, username and login page here." })));
  const manual = items.filter((i) => i.platform === "manual").length;
  if (manual) cards.push(el("p", { class: "muted", text: `Plus ${manual} ${manual === 1 ? "item" : "items"} you added by hand.` }));
  $("#accounts").replaceChildren(...cards);
}

function renderLogins() {
  const rows = accounts.map((acct) => {
    const links = loginLinks(acct);
    const actions = el("div", { class: "actions" }, ...links.map(([href, text], i) => el("a", { class: i ? "btn" : "btn primary", href, rel: "noopener noreferrer", target: "_blank", text })));
    if (!links.length) { const b = el("button", { type: "button", class: "btn", text: "Add a login address" }); b.addEventListener("click", () => openAccountDialog(acct)); actions.append(b); }
    return el("div", { class: "card" }, el("h2", { text: acct.label }),
      el("p", { class: "muted", text: accountBits(acct) || "No login address saved for this account." }), actions);
  });
  if (!rows.length) rows.push(el("div", { class: "card" }, el("h2", { text: "No accounts yet" }),
    el("p", { class: "muted", text: "Add an account first, then open its login page from here." }),
    (() => { const b = el("button", { type: "button", class: "btn primary", text: "Add account" }); b.addEventListener("click", () => openAccountDialog()); return el("div", { class: "actions" }, b); })()));
  $("#logins").replaceChildren(...rows);
}

/* ------------------------------------------------------------- add / edit account */
const dlg = $("#acct-dialog");
let editingId = "";
function openAccountDialog(acct) {
  editingId = acct ? acct.id : "";
  $("#acct-title").textContent = acct ? "Edit account" : "Add account";
  $("#a-site").value = acct ? acct.site : "managebac";
  $("#a-name").value = acct ? acct.label : "";
  $("#a-user").value = acct ? acct.username : "";
  $("#a-url").value = acct ? acct.url : "";
  $("#a-suser").value = acct ? acct.studentUsername : "";
  $("#a-surl").value = acct ? acct.studentUrl : "";
  $("#a-error").textContent = "";
  syncDialogSite();
  dlg.showModal();
  $("#a-name").focus();
}
function syncDialogSite() {
  const two = $("#a-site").value === "imath";
  $("#a-student").hidden = !two;
  $("#a-user-label").textContent = two ? "Portal username (optional)" : "Username or e-mail (optional)";
  $("#a-url-label").textContent = two ? "Portal login page address" : "Login page address";
}
$("#a-site").addEventListener("change", syncDialogSite);
$("#a-cancel").addEventListener("click", () => dlg.close());
$("#acct-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const rawUrl = $("#a-url").value.trim();
  const rawStudentUrl = $("#a-surl").value.trim();
  if ((rawUrl && !httpsUrl(rawUrl)) || (rawStudentUrl && !httpsUrl(rawStudentUrl))) { $("#a-error").textContent = "A login address needs to be a full https:// address, like https://yourschool.example/login."; return; }
  const acct = sanitizeAccount({ id: editingId, site: $("#a-site").value, label: $("#a-name").value, username: $("#a-user").value, url: rawUrl,
    studentUsername: $("#a-suser").value, studentUrl: rawStudentUrl });
  if (editingId) accounts = accounts.map((x) => (x.id === editingId ? acct : x)); else accounts.push(acct);
  saveJson(ACCOUNTS_KEY, accounts);
  dlg.close();
  renderPages();
  setMsg(editingId ? "Account saved." : "Account added.");
});
for (const id of ["#add-account", "#add-account-rail"]) $(id).addEventListener("click", () => openAccountDialog());

function renderPages() {
  renderRail();
  const route = currentRoute();
  if (route === "accounts") renderAccounts();
  if (route === "logins") renderLogins();
}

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
    for (const pf of platforms) meta[pf] = new Date().toISOString();
    saveJson(META_KEY, meta);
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
  if (confirm("Delete all homework, import times and accounts from this browser? Your profile stays.")) {
    items = []; meta = {}; accounts = [];
    saveItems(); saveJson(META_KEY, meta); saveJson(ACCOUNTS_KEY, accounts);
    setMsg("Everything was deleted from this browser.");
    render();
  }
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
  setMsg("Added. It is on the Homework page.");
});

/* ------------------------------------------------------- sign up / log in (a local lock) */
const gate = $("#gate"), shell = $("#shell");
const b64 = (bytes) => btoa(String.fromCharCode(...bytes));
const unb64 = (text) => Uint8Array.from(atob(text), (c) => c.charCodeAt(0));
async function hashPassword(password, salt, iter = PBKDF2_ITER) {
  const key = await crypto.subtle.importKey("raw", new TextEncoder().encode(password), "PBKDF2", false, ["deriveBits"]);
  return new Uint8Array(await crypto.subtle.deriveBits({ name: "PBKDF2", hash: "SHA-256", salt, iterations: iter }, key, 256));
}
function sameBytes(a, b) { let d = a.length ^ b.length; for (let i = 0; i < a.length; i++) d |= a[i] ^ b[i]; return d === 0; }
let gateMode = "signup", failures = 0;
function showGate(mode) {
  gateMode = mode;
  shell.hidden = true; gate.hidden = false;
  const signup = mode === "signup", profile = loadJson(PROFILE_KEY);
  $("#gate-title").textContent = signup ? "Create your profile" : "Log in";
  $("#gate-text").textContent = signup ? "Sign up once to protect this browser's UNBEATABLE. Pick a password of at least 8 characters; nothing leaves this device."
    : `Welcome back${profile.name ? `, ${profile.name}` : ""}.`;
  $("#g-name").hidden = !signup; $("#g-pass2").hidden = !signup; $("#g-reset").hidden = signup;
  $("#g-submit").textContent = signup ? "Sign up" : "Log in";
  $("#g-pass").autocomplete = signup ? "new-password" : "current-password";
  $("#g-error").textContent = window.isSecureContext && crypto.subtle ? "" : "Sign-up needs a secure page (https:// or localhost).";
  $("#g-pass").value = ""; $("#g-pass2").value = "";
  (signup ? $("#g-name") : $("#g-pass")).focus();
}
function startApp() {
  try { sessionStorage.setItem(UNLOCK_KEY, "1"); } catch { /* ignore */ }
  gate.hidden = true; shell.hidden = false;
  showRoute();
  render();
}
$("#gate-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const err = $("#g-error"), pass = $("#g-pass").value;
  if (!(window.isSecureContext && crypto.subtle)) return;
  if (gateMode === "signup") {
    const name = $("#g-name").value.trim();
    if (!name) { err.textContent = "Please enter your name."; return; }
    if (pass.length < 8) { err.textContent = "Use at least 8 characters for the password."; return; }
    if (pass !== $("#g-pass2").value) { err.textContent = "The two passwords are not the same."; return; }
    const salt = crypto.getRandomValues(new Uint8Array(16));
    const hash = await hashPassword(pass, salt);
    saveJson(PROFILE_KEY, { name: name.slice(0, 60), salt: b64(salt), hash: b64(hash), iter: PBKDF2_ITER });
    return startApp();
  }
  const profile = loadJson(PROFILE_KEY);
  try {
    const ok = sameBytes(await hashPassword(pass, unb64(profile.salt), profile.iter || PBKDF2_ITER), unb64(profile.hash));
    if (ok) { failures = 0; return startApp(); }
  } catch { /* damaged profile: fall through to the same message */ }
  failures += 1;
  err.textContent = "That password is not right.";
  $("#g-submit").disabled = true;                                    // slow down guessing: 1 s, 2 s, ... up to 8 s
  setTimeout(() => { $("#g-submit").disabled = false; }, Math.min(8000, 1000 * failures));
  $("#g-pass").value = ""; $("#g-pass").focus();
});
$("#g-reset").addEventListener("click", () => {
  if (!confirm("Reset this browser? This deletes your profile, accounts and all homework stored here. Your desktop app is not affected.")) return;
  for (const k of [PROFILE_KEY, ACCOUNTS_KEY, META_KEY, STORE_KEY]) { try { localStorage.removeItem(k); } catch { /* ignore */ } }
  items = []; meta = {}; accounts = []; failures = 0;
  showGate("signup");
});
$("#logout").addEventListener("click", () => {
  try { sessionStorage.removeItem(UNLOCK_KEY); } catch { /* ignore */ }
  showGate("login");
});

(function boot() {
  const hasProfile = typeof loadJson(PROFILE_KEY).hash === "string";
  let unlocked = false;
  try { unlocked = sessionStorage.getItem(UNLOCK_KEY) === "1"; } catch { /* ignore */ }
  if (hasProfile && unlocked) startApp(); else showGate(hasProfile ? "login" : "signup");
})();
