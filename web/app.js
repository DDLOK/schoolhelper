// UNBEATABLE web UI. All untrusted text (problems, imported assignments, engine output) is inserted with
// textContent / createTextNode only, never innerHTML.

const APP_NAME = "UNBEATABLE";            // keep in sync with APP_NAME in app/constants.py
const REPO_URL = "";                       // TODO: set to your GitHub repository URL to show the "Source code" link
const SOLVE_TIMEOUT_MS = 30000;
const STORE_KEY = "unbeatable.assignments.v1";
const THEME_KEY = "unbeatable.theme";
const MAX_IMPORT = 2000;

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

document.title = `${APP_NAME} — maths helper and assignment dashboard`;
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

/* ------------------------------------------------------------------- tabs */
for (const tab of document.querySelectorAll(".tab")) {
  tab.addEventListener("click", () => {
    for (const t of document.querySelectorAll(".tab")) t.setAttribute("aria-selected", String(t === tab));
    for (const p of document.querySelectorAll(".panel")) p.hidden = p.id !== `tab-${tab.dataset.tab}`;
    if (tab.dataset.tab === "dashboard") renderDashboard();
  });
}

/* ------------------------------------------------------- engine (worker) */
const statusEl = $("#engine-status");
let worker = null;
let engineReady = false;
let nextId = 1;
const pending = new Map();

function startWorker() {
  engineReady = false;
  worker = new Worker(new URL("./worker.js", import.meta.url), { type: "module" });
  worker.onmessage = (event) => {
    const msg = event.data;
    if (msg.type === "status") statusEl.textContent = msg.text;
    else if (msg.type === "ready") {
      engineReady = true;
      statusEl.textContent = `Maths engine ready (SymPy ${msg.sympy}). Runs in your browser; nothing is sent anywhere.`;
      setBusy(false);
    } else if (msg.type === "fatal") {
      statusEl.textContent = msg.text;
      for (const { reject } of pending.values()) reject(new Error(msg.text));
      pending.clear();
    } else if (msg.type === "result" || msg.type === "error") {
      const p = pending.get(msg.id);
      if (!p) return;
      pending.delete(msg.id);
      clearTimeout(p.timer);
      if (msg.type === "result") p.resolve(JSON.parse(msg.json)); else p.reject(new Error(msg.text));
    }
  };
  worker.onerror = () => { statusEl.textContent = "The maths engine crashed. Reload the page to try again."; };
}

function call(fn, args, timeoutMs = SOLVE_TIMEOUT_MS) {
  return new Promise((resolve, reject) => {
    const id = nextId++;
    // The timer includes first-start loading; start counting only once the engine is ready.
    const arm = () => setTimeout(() => {
      pending.delete(id);
      worker.terminate();
      pending.forEach(({ reject: r }) => r(new Error("cancelled")));
      pending.clear();
      startWorker();
      reject(new Error(`That took longer than ${Math.round(timeoutMs / 1000)} seconds, so I stopped. It is probably too hard for the built-in solver.`));
    }, timeoutMs);
    const entry = { resolve, reject, timer: null };
    pending.set(id, entry);
    if (engineReady) entry.timer = arm();
    else {
      const wait = setInterval(() => { if (engineReady) { clearInterval(wait); entry.timer = arm(); } }, 300);
    }
    worker.postMessage({ id, fn, args });
  });
}

const buttons = ["#solve-btn", "#check-btn", "#practice-btn"].map((s) => $(s));
function setBusy(busy, label) {
  for (const b of buttons) { b.disabled = busy; }
  if (label) statusEl.textContent = label;
}
async function run(button, outEl, fn, args, render) {
  outEl.replaceChildren(el("p", { class: "muted", text: "Working…" }));
  button.disabled = true;
  try {
    render(outEl, await call(fn, args));
  } catch (err) {
    outEl.replaceChildren(el("div", { class: "card verdict-bad", text: err.message }));
  } finally {
    button.disabled = false;
  }
}

/* -------------------------------------------------------------- rendering */
function renderSolution(out, sol) {
  const nodes = [];
  if (sol.understood_as) nodes.push(el("p", {}, el("b", { text: "I read the problem as: " }), document.createTextNode(sol.understood_as)));
  if (sol.status !== "ok") {
    nodes.push(el("div", { class: "card verdict-warn", text: sol.message || "I could not solve this." }));
    return out.replaceChildren(...nodes);
  }
  let n = 0;
  for (const s of sol.steps) {
    const box = el("div", { class: "step" });
    if (s.text) { n += 1; box.append(el("b", { text: `Step ${n}. ` }), document.createTextNode(s.text)); }
    if (s.math) box.append(el("pre", { text: s.math }));
    nodes.push(box);
  }
  nodes.push(el("div", { class: "card verdict-ok" }, el("div", { class: "answer", text: `Answer: ${sol.final}` })));
  for (const note of sol.notes) nodes.push(el("p", { class: "muted", text: `Note: ${note}` }));
  out.replaceChildren(...nodes);
}

function renderCheck(out, res) {
  const cls = ["correct", "correct_rounded"].includes(res.verdict) ? "verdict-ok" : res.verdict === "partial" ? "verdict-warn" : "verdict-bad";
  const card = el("div", { class: `card ${cls}` }, el("h3", { text: res.headline }));
  for (const d of res.details) card.append(el("p", { text: d }));
  if (res.step_feedback.length) {
    card.append(el("p", {}, el("b", { text: "Your working" })));
    for (const line of res.step_feedback) card.append(el("p", { text: line }));
  }
  out.replaceChildren(card);
}

function renderPractice(out, res) {
  if (!res.ok) return out.replaceChildren(el("div", { class: "card verdict-warn", text: res.message }));
  const nodes = [el("p", { class: "muted", text: "Same type, different numbers. Solve them yourself, then check your answer on the “Check answer” tab." })];
  res.items.forEach((item, i) => {
    nodes.push(el("div", { class: "card" },
      el("div", {}, el("b", { text: `${i + 1}. ` }), document.createTextNode(item.text)),
      el("details", {}, el("summary", { text: "Show answer" }), el("p", { text: item.answer || "?" }))));
  });
  out.replaceChildren(...nodes);
}

/* ---------------------------------------------------------------- actions */
$("#solve-btn").addEventListener("click", () => {
  const text = $("#solve-input").value.trim();
  if (!text) return $("#solve-out").replaceChildren(el("p", { class: "muted", text: "Type a problem first." }));
  run($("#solve-btn"), $("#solve-out"), "solve", [text], renderSolution);
});
$("#check-btn").addEventListener("click", () => {
  const problem = $("#check-problem").value.trim();
  const answer = $("#check-answer").value.trim();
  if (!problem || !answer) return $("#check-out").replaceChildren(el("p", { class: "muted", text: "Enter the problem and your answer." }));
  run($("#check-btn"), $("#check-out"), "check", [problem, answer, $("#check-working").value], renderCheck);
});
$("#practice-btn").addEventListener("click", () => {
  const text = $("#practice-input").value.trim();
  if (!text) return $("#practice-out").replaceChildren(el("p", { class: "muted", text: "Type a problem first." }));
  run($("#practice-btn"), $("#practice-out"), "practice", [text, 3, Math.floor(Math.random() * 1e6)], renderPractice);
});
for (const id of ["#solve-input", "#practice-input"]) {
  $(id).addEventListener("keydown", (e) => {
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) $(id === "#solve-input" ? "#solve-btn" : "#practice-btn").click();
  });
}
$("#check-answer").addEventListener("keydown", (e) => { if (e.key === "Enter") $("#check-btn").click(); });

/* -------------------------------------------------------------- dashboard */
const PLATFORM_LABELS = { managebac: "ManageBac", imath: "iMath", manual: "Added by hand", other: "Other" };
const STATUS_LABELS = { not_started: "Not started", in_progress: "In progress", done: "Done", unknown: "Unknown" };
const URGENCY = {
  done: ["Done", "u-done"], overdue: ["Overdue", "u-overdue"], "24h": ["Due within 24 h", "u-24h"],
  week: ["Due this week", "u-week"], later: ["Later", ""], none: ["No due date", ""],
};
let items = loadItems();

function loadItems() {
  try {
    const parsed = JSON.parse(localStorage.getItem(STORE_KEY) || "[]");
    return Array.isArray(parsed) ? parsed.map(sanitizeItem).filter(Boolean) : [];
  } catch { return []; }
}
function saveItems() {
  try { localStorage.setItem(STORE_KEY, JSON.stringify(items)); }
  catch { setDashMsg("Could not save in this browser (storage is blocked or full)."); }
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
function urgencyOf(item, now = Date.now()) {
  if (item.status === "done") return "done";
  if (!item.due_at) return "none";
  const delta = Date.parse(item.due_at) - now;
  if (delta < 0) return "overdue";
  if (delta <= 24 * 3600e3) return "24h";
  if (delta <= 7 * 24 * 3600e3) return "week";
  return "later";
}
function formatDue(iso) {
  return iso ? new Date(iso).toLocaleString(undefined, { weekday: "short", day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" }) : "—";
}
function setDashMsg(text) { $("#dash-msg").textContent = text; }

function renderDashboard() {
  const fp = $("#f-platform"), fs = $("#f-subject");
  const curP = fp.value, curS = fs.value;
  fp.replaceChildren(new Option("All platforms", ""), ...[...new Set(items.map((i) => i.platform))].map((p) => new Option(PLATFORM_LABELS[p], p)));
  fs.replaceChildren(new Option("All subjects", ""), ...[...new Set(items.map((i) => i.subject).filter(Boolean))].sort().map((s) => new Option(s, s)));
  fp.value = [...fp.options].some((o) => o.value === curP) ? curP : "";
  fs.value = [...fs.options].some((o) => o.value === curS) ? curS : "";
  const q = $("#f-search").value.trim().toLowerCase();
  const rows = items
    .map((item, index) => ({ item, index }))
    .filter(({ item }) => (!fp.value || item.platform === fp.value) && (!fs.value || item.subject === fs.value)
      && (!q || `${item.title} ${item.subject}`.toLowerCase().includes(q)))
    .sort((a, b) => (a.item.due_at ? Date.parse(a.item.due_at) : Infinity) - (b.item.due_at ? Date.parse(b.item.due_at) : Infinity));
  const body = $("#dash-table tbody");
  body.replaceChildren(...rows.map(({ item, index }) => {
    const [label, cls] = URGENCY[urgencyOf(item)];
    const title = item.url ? el("a", { href: item.url, rel: "noopener noreferrer", target: "_blank", text: item.title }) : document.createTextNode(item.title);
    const del = el("button", { class: "ghost", type: "button", "aria-label": `Delete ${item.title}`, text: "✕" });
    del.addEventListener("click", () => { items.splice(index, 1); saveItems(); renderDashboard(); });
    return el("tr", { class: cls },
      el("td", { text: PLATFORM_LABELS[item.platform] }), el("td", {}, title), el("td", { text: item.subject || "—" }),
      el("td", { text: formatDue(item.due_at) }), el("td", { text: STATUS_LABELS[item.status] }), el("td", { text: label }), el("td", {}, del));
  }));
  if (!items.length) setDashMsg("No assignments yet. Import a file exported from the desktop app, or add one by hand.");
  else if (!rows.length) setDashMsg("Nothing matches the current filters.");
  else setDashMsg(`${rows.length} of ${items.length} assignments shown.`);
}
for (const id of ["#f-platform", "#f-subject"]) $(id).addEventListener("change", renderDashboard);
$("#f-search").addEventListener("input", renderDashboard);

$("#import-file").addEventListener("change", async (event) => {
  const file = event.target.files[0];
  event.target.value = "";
  if (!file) return;
  if (file.size > 5 * 1024 * 1024) return setDashMsg("That file is too large to be an UNBEATABLE export.");
  try {
    const data = JSON.parse(await file.text());
    const list = Array.isArray(data) ? data : data.assignments;
    if (!Array.isArray(list)) throw new Error("no assignments list");
    const incoming = list.slice(0, MAX_IMPORT).map(sanitizeItem).filter(Boolean);
    const platforms = new Set(incoming.map((i) => i.platform));
    // Like a sync: replace what we already have for those platforms, keep everything else.
    items = [...items.filter((i) => !platforms.has(i.platform)), ...incoming];
    saveItems();
    renderDashboard();
    setDashMsg(`Imported ${incoming.length} assignments.`);
  } catch {
    setDashMsg("That file is not a valid UNBEATABLE export.");
  }
});
$("#export-btn").addEventListener("click", () => {
  const blob = new Blob([JSON.stringify({ app: APP_NAME, version: 1, assignments: items }, null, 2)], { type: "application/json" });
  const a = el("a", { href: URL.createObjectURL(blob), download: "unbeatable-assignments.json" });
  a.click();
  URL.revokeObjectURL(a.href);
});
$("#clear-btn").addEventListener("click", () => {
  if (items.length && confirm("Delete all assignments stored in this browser?")) { items = []; saveItems(); renderDashboard(); }
});
$("#add-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const f = new FormData(event.target);
  const due = f.get("due");
  const item = sanitizeItem({ platform: "manual", title: String(f.get("title")), subject: String(f.get("subject")), status: String(f.get("status")), due_at: due ? new Date(String(due)).toISOString() : null });
  if (!item) return;
  items.push(item);
  saveItems();
  event.target.reset();
  renderDashboard();
});

setBusy(true);
startWorker();
renderDashboard();
