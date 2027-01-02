"use strict";
const $ = s => document.querySelector(s);
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
const MODES = ["plan", "ask", "auto-edit", "bypass"];
const EFFORTS = ["low", "medium", "high", "max"];
const SLASH = [
  ["/clear", "Start over in this session"], ["/compact", "Summarize the conversation to free context"],
  ["/effort low", "Quick and direct"], ["/effort max", "No thinking limit, checks everything"],
  ["/mode plan", "Read and plan only"], ["/mode ask", "Ask before edits and commands"],
  ["/mode auto-edit", "Edits run, commands ask"], ["/mode bypass", "Run every tool without asking"],
  ["/think off", "Answer without a thinking phase"], ["/cwd", "Change the shell's folder"], ["/help", "What you can type here"],
];

const S = {
  data: null, sid: localStorage.getItem("haze.sid"), snap: null, busy: false,
  items: new Map(), images: [], approvals: new Map(), history: [], histIdx: -1,
  drafts: {}, queue: {}, started: 0, stopped: false,
};

async function api(path, body) {
  const opt = { headers: { "X-Haze-Token": window.HAZE_TOKEN } };
  if (body !== undefined) { opt.method = "POST"; opt.body = JSON.stringify(body); opt.headers["Content-Type"] = "application/json"; }
  const r = await fetch(path, opt);
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}

/* ------------------------------------------------------------------ boot */
async function boot() {
  Art.start();
  S.data = await api("/api/state");
  Art.motion(S.data.settings.motion); applyLook();
  renderSessions(); renderEngine(); renderMachine();
  if (S.sid && S.data.sessions.some(s => s.id === S.sid)) await openSession(S.sid);
  else if (S.data.sessions.length) await openSession(S.data.sessions[0].id);
  else showEmpty();
  connect();
}

function connect() {
  const es = new EventSource("/api/events?token=" + encodeURIComponent(window.HAZE_TOKEN));
  let dropped = false;
  es.onmessage = e => { try { onEvent(JSON.parse(e.data)); } catch (err) { console.error(err); } };
  es.onerror = () => { dropped = true; setStatus("Reconnecting"); };
  es.onopen = async () => {
    if (!dropped) return;
    dropped = false; setStatus("");
    await refreshState();                       // events sent while disconnected are gone, so reload
    if (S.sid) await openSession(S.sid);
  };
  // after a restart the server has a new token and refuses the old one: reload to pick it up
  setInterval(async () => {
    if (!dropped) return;
    const r = await fetch("/api/state", { headers: { "X-Haze-Token": window.HAZE_TOKEN } }).catch(() => null);
    if (r && r.status === 401) location.reload();
  }, 2000);
}

async function refreshState() {
  S.data = await api("/api/state"); withUnsaved(S.data.settings);
  renderSessions(); if (S.snap) renderTitle(); renderEngine(); renderMachine();
  refreshSettings();
}

/* ---------------------------------------------------------------- events */
function onEvent(ev) {
  switch (ev.t) {
    case "engine": S.data.engine = ev; delete ev.t; renderEngine(); refreshSettings(); return;
    case "eye": return;
    case "browser": browserAsked(ev); return;
    case "download": S.data.downloads[ev.model] = ev.job; if (ev.job && ev.job.state === "done") refreshState(); else { refreshSettings(); renderEngine(); } return;
    case "sessions": refreshState(); return;
  }
  if (ev.t === "busy" && !ev.busy) finished(ev.s);
  if (ev.t === "approval") callForAttention("Needs you");
  if (ev.s && ev.s !== S.sid) return;
  switch (ev.t) {
    case "item": addItem(ev.item); break;
    case "item_update": updateItem(ev.item); break;
    case "item_remove": { const x = S.items.get(ev.id); if (x) { x.el.remove(); S.items.delete(ev.id); } break; }
    case "delta": onDelta(ev); break;
    case "approval": addApproval(ev); break;
    case "approval_done": { const a = S.approvals.get(ev.id); if (a) { a.remove(); S.approvals.delete(ev.id); sendState(); } break; }
    case "todo": renderPlan(ev.items, true); break;
    case "stats": showStats(ev); break;
    case "context": renderContext(ev); break;
    case "busy": setBusy(ev.busy); break;
    case "status": setStatus(ev.text); break;
    case "session": Object.assign(S.snap, ev); renderControls(); renderBuild(); break;
    case "reload": openSession(S.sid); break;
    case "reset": $("#thread").innerHTML = ""; S.items.clear(); S.lastStats = null; sessionIntro(); renderFigures(); break;
    case "console": appendConsole(ev); break;
  }
}

/* -------------------------------------------------------------- sessions */
function renderSessions() {
  const nav = $("#sessionList");
  if (nav.querySelector("input")) return;              // being renamed: don't pull the box away
  if (!$("#results").hidden) drawResults();
  nav.innerHTML = "";
  const day = new Date(); day.setHours(0, 0, 0, 0);
  const today = day / 1000;
  let group = "";
  for (const s of S.data.sessions) {
    const g = s.updated >= today ? "Today" : s.updated >= today - 86400 ? "Yesterday" : "Earlier";
    if (g !== group) nav.append(el("div", "side-label", group = g));
    const row = el("div", "sess" + (s.id === S.sid ? " on" : "") + (s.busy ? " busy" : ""));
    const open = el("button", "open"); open.title = s.title + "\nDouble-click to rename";
    open.append(el("span", "t", s.title), el("span", "d", baseName(s.root) + " \u00b7 " + ago(s.updated)));
    open.onclick = () => { if (s.id !== S.sid) openSession(s.id); };
    open.ondblclick = () => renameSession(s, row);
    const del = el("button", "del", "\u00d7"); del.title = "Delete session"; del.setAttribute("aria-label", "Delete " + s.title);
    del.onclick = () => {                              // the second click deletes
      if (del.classList.contains("sure")) return deleteSession(s.id);
      del.classList.add("sure"); del.textContent = "Delete?";
      setTimeout(() => { del.classList.remove("sure"); del.textContent = "\u00d7"; }, 2600);
    };
    row.append(open, del);
    nav.append(row);
  }
}

function renameSession(s, row) {
  const box = el("input", "rename"); box.value = s.title; box.setAttribute("aria-label", "Session name");
  row.replaceChildren(box); box.focus(); box.select();
  let over = false;
  const done = async save => {
    if (over) return;
    over = true; box.remove();
    if (save && box.value.trim() && box.value !== s.title) await api(`/api/session/${s.id}/rename`, { title: box.value });
    await refreshState(); renderTitle();
  };
  box.onkeydown = e => { if (e.key === "Enter") done(true); if (e.key === "Escape") { e.stopPropagation(); done(false); } };
  box.onblur = () => done(true);
}

async function deleteSession(id) {
  await api(`/api/session/${id}/delete`, {});
  if (id !== S.sid) return;
  S.sid = null; localStorage.removeItem("haze.sid"); delete S.drafts[id]; delete S.queue[id];
  showEmpty();
}

async function openSession(id) {
  const snap = await api("/api/session/" + id);
  if (S.sid) S.drafts[S.sid] = input.value;
  S.sid = id; S.snap = snap; localStorage.setItem("haze.sid", id);
  $("#thread").innerHTML = ""; S.items.clear();
  $("#approvals").innerHTML = ""; S.approvals.clear();
  $("#consoleOut").textContent = "";
  S.lastStats = null; Art.set({ work: 1 });
  for (const it of snap.display) addItem(it, true);
  if (!snap.display.length) sessionIntro();
  for (const a of snap.approvals || []) addApproval(a);
  renderPlan(snap.todo); renderContext(snap.context); renderEngine(); renderSessions(); renderTitle(); renderQueue();
  input.value = S.drafts[id] || ""; autosize();
  setBusy(snap.busy);
  scrollDown(true);
  $("#input").focus();
}

async function newSession(root) {
  const snap = await api("/api/session", { root });
  await refreshState();
  await openSession(snap.id);
}

function showEmpty() {
  S.snap = null; S.lastStats = null;
  $("#thread").innerHTML = ""; S.items.clear();
  $("#approvals").innerHTML = ""; S.approvals.clear();
  renderPlan([]); renderEngine(); renderFigures(); setBusy(false); Art.set({ work: 0 });
  const n = $("#emptyTpl").content.cloneNode(true), add = n.querySelector('[data-act="model"]'), folder = n.querySelector('[data-act="folder"]');
  const none = !S.data.models.length;
  n.querySelector("[data-about]").textContent = none
    ? "First, give it a model: a file on this PC or a download."
    : "Pick a project folder. The model reads, edits and runs code in it.";
  add.hidden = !none; add.onclick = () => openSettings("models"); folder.classList.toggle("primary", !none);
  folder.onclick = openFolderDlg;
  fillRecent(n.querySelector("[data-recent]"));
  $("#thread").append(n);
  renderTitle(); renderControls(); renderQueue();
}

function renderTitle() {
  const s = S.sid && S.data.sessions.find(x => x.id === S.sid);
  $("#title").textContent = s && s.title !== "New session" ? s.title : "";
  $("#cwdText").textContent = S.snap ? baseName(S.snap.root) : "No folder";
  $("#cwdBtn").title = S.snap ? S.snap.root + "\nClick to work in another folder" : "Choose a folder";
}

const STARTERS = [
  "Explain what this project does and how it's laid out.",
  "Look for bugs in this project and fix the most serious one.",
  "Suggest three improvements, smallest first.",
];
function sessionIntro() {
  const m = currentModel(), warm = m && S.data.engine.state === "ready" && S.data.engine.model === m.id;
  const box = el("div", "session-intro"); box.dataset.intro = "1";
  box.append(el("span", "mark"), el("h2", null, baseName(S.snap.root)),
    el("p", null, !m ? "There's no model yet." : warm ? `${m.name} is ready.` : !m.downloaded ? `${m.name} isn't downloaded yet.` : `${m.name} loads with your first message.`));
  if (!m) { const b = el("button", "btn primary", "Add a model"); b.onclick = () => openSettings("models"); box.append(b); $("#thread").append(box); return; }
  const list = el("div", "starters");
  for (const t of STARTERS) { const b = el("button", null, t); b.onclick = () => { input.value = t; autosize(); input.focus(); }; list.append(b); }
  box.append(list);
  $("#thread").append(box);
}

/* ----------------------------------------------------------------- items */
function addItem(it, quiet) {
  const intro = $("#thread [data-intro]"); if (intro) intro.remove();
  const node = renderItem(it);
  S.items.set(it.id, { item: it, el: node });
  $("#thread").append(node);
  if (!quiet) scrollDown();
}

function updateItem(it) {
  const x = S.items.get(it.id);
  if (!x) return addItem(it);
  const node = renderItem(it, x.el);
  if (node !== x.el) { x.el.replaceWith(node); x.el = node; }
  x.item = it;
  if (it.kind === "assistant" && it.state === "done" && it.text && !it.sub && !x.waved) { x.waved = true; Art.wave(node, .85); }
  scrollDown();
}

function renderItem(it, old) {
  switch (it.kind) {
    case "user": return renderUser(it);
    case "assistant": return renderAssistant(it, old);
    case "tool": return renderTool(it, old);
    case "notice": return el("div", "notice", it.text);
    case "stage": return el("div", "stage", `${it.roles.map(roleName).join(" and ")} \u00b7 ${it.model}${it.text ? " " + it.text : ""}`);
    case "error": {
      const d = el("div", "error", it.text);
      if (it.open) { const b = el("button", "btn", "Open settings"); b.onclick = () => openSettings(it.open); d.append(b); }
      return d;
    }
  }
  return el("div", "notice", JSON.stringify(it));
}

/* ----------------------------------------- your messages: edit, rewind, branch */
const ICON = {
  edit: "M10.5 3 13 5.500 5.700 12.800 2.700 13.300 3.200 10.300Z", rewind: "M6 3.500 2.800 6.700 6 9.900M3 6.700h6.200a3.400 3.400 0 0 1 0 6.800H6.500",
  branch: "M4.500 4.500v7M4.500 8.500c0-1.500 1-2 3-2s4-.4 4-2M4.500 2.800v.1M4.500 13.200v.1M11.500 2.800v.1", copy: "M6 6h7v7H6zM10 6V3H3v7h3",
};
function iconButton(name, label, title, run) {
  const b = el("button"); b.title = title;
  b.innerHTML = `<svg viewBox="0 0 16 16" aria-hidden="true"><path d="${ICON[name]}"/></svg>`;
  b.append(label); b.onclick = () => run(b);
  return b;
}
function renderUser(it) {
  const turn = el("div", "turn"), d = el("div", "msg-user", it.text);
  if (it.images && it.images.length) { const w = el("div", "imgs"); for (const u of it.images) { const i = new Image(); i.src = u; w.append(i); } d.append(w); }
  const acts = el("div", "msg-acts");
  acts.append(iconButton("edit", "Edit", "Change this message and send it again", () => editMessage(it, turn)),
    iconButton("rewind", "Rewind", "Go back to just before this message", () => askRewind(it, turn)),
    iconButton("branch", "Branch", "Try something else from here in a new session. This one stays as it is", () => branchFrom(it)),
    iconButton("copy", "Copy", "Copy the text", b => { navigator.clipboard.writeText(it.text); b.lastChild.data = "Copied"; setTimeout(() => b.lastChild.data = "Copy", 1200); }));
  turn.append(d, acts);
  return turn;
}

/* what would be taken back along with a message: file edits that can be undone, and commands that can't */
function after(it) {
  const all = [...S.items.values()].map(x => x.item), rest = all.slice(all.findIndex(x => x.id === it.id) + 1);
  const edits = rest.filter(x => x.undo), files = new Set(edits.map(x => x.desc));
  return { files, ran: rest.some(x => x.kind === "tool" && x.name === "shell") };
}
const several = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;

async function rewind(it, files) {
  const back = await api(`/api/session/${S.sid}/rewind`, { item: it.id, files });
  await openSession(S.sid);
  if (back.stuck.length) addItem({ id: "stuck", kind: "error", text: "Some files couldn't be put back:\n" + back.stuck.join("\n") });
  refreshState();
  return back;
}
function idle() {
  if (S.busy) setStatus("Press Stop first");
  return !S.busy;
}

function askRewind(it, turn) {
  if (!idle()) return;
  closeAsk();
  const { files, ran } = after(it), box = el("div", "msg-ask");
  box.append(el("p", null, files.size
    ? `Go back to before this message? ${several(files.size, "file")} changed since then.`
    : "Go back to before this message? What came after it goes away."));
  if (ran) box.append(el("small", null, "Changes made by commands can't be undone here."));
  const acts = el("div", "acts"), go = async f => { const b = await rewind(it, f); giveBack(b); input.focus(); };
  const one = el("button", "btn primary", files.size ? "Chat and files" : "Rewind"), no = el("button", "btn", "Cancel");
  one.onclick = () => go(files.size > 0); acts.append(one);
  if (files.size) { const two = el("button", "btn", "Only the chat"); two.onclick = () => go(false); acts.append(two); }
  no.onclick = closeAsk; acts.append(no);
  box.append(acts); turn.append(box); turn.classList.add("asking"); one.focus();
  box.scrollIntoView({ block: "nearest" });
}
function closeAsk() {
  for (const b of document.querySelectorAll(".msg-ask")) { b.parentElement.classList.remove("asking", "editing"); b.remove(); }
}

function editMessage(it, turn) {
  if (!idle()) return;
  closeAsk();
  const { files } = after(it), box = el("form", "msg-ask"), text = el("textarea"), acts = el("div", "acts");
  text.value = it.text; text.setAttribute("aria-label", "Edit message"); text.spellcheck = false;
  const size = () => { text.style.height = "auto"; text.style.height = Math.min(text.scrollHeight, 320) + "px"; };
  const send = el("button", "btn primary", "Send"), no = el("button", "btn", "Cancel"); no.type = "button"; no.onclick = closeAsk;
  let undo = null;
  if (files.size) {
    const l = el("label", "check"); undo = el("input"); undo.type = "checkbox"; undo.checked = true;
    l.append(undo, `Put back ${several(files.size, "file")} changed since`); acts.append(l);
  }
  acts.append(no, send); box.append(text, acts);
  box.onsubmit = async e => {
    e.preventDefault();
    if (!text.value.trim() && !(it.images || []).length) return;
    const sid = S.sid, msg = { text: text.value.trim(), images: it.images || [] };
    send.disabled = true;
    await rewind(it, !!undo && undo.checked);
    await post(sid, msg);
  };
  text.oninput = size;
  text.onkeydown = e => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); box.requestSubmit(); }
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closeAsk(); }
  };
  turn.append(box); turn.classList.add("editing"); size(); text.focus();
}

async function branchFrom(it) {
  const snap = await api(`/api/session/${S.sid}/branch`, { item: it.id });
  await refreshState(); await openSession(snap.id);
  if (!input.value) giveBack({ text: it.text, images: it.images || [] });
  input.focus();
  Art.wave($("#composer"), .7);
}

function renderAssistant(it, old) {
  const d = old || el("div", "msg-ai" + (it.sub ? " sub" : ""));
  const wasOpen = old && old.querySelector("details[open]");
  d.innerHTML = "";
  if (it.reasoning) {
    const det = el("details", "think"); det.open = !!wasOpen;
    const sum = el("summary", null, it.state === "streaming" && !it.text ? "Thinking" : "Thought process");
    det.append(sum);
    if (it.state === "streaming" && !it.text) {
      const lines = it.reasoning.trim().split("\n");
      det.append(el("span", "live", lines[lines.length - 1]));
    }
    det.append(el("div", "body", it.reasoning.trim()));
    d.append(det);
  }
  const md = el("div", "md");
  md.innerHTML = renderMarkdown(it.text || "");
  if (it.state === "streaming" && (it.text || !it.reasoning)) md.classList.add("caret");
  d.append(md);
  if (it.state !== "streaming" && it.text && !it.sub) {
    const foot = el("div", "stats");
    const copy = el("button", "copy", "Copy"); copy.onclick = () => copyText(it.text, copy);
    foot.append(copy);
    if (it.stats && it.stats.tps) { const s = el("span", null, `${it.stats.tps} tok/s`); s.title = statLine(it.stats); foot.append(s); }
    d.append(foot);
  }
  return d;
}

function statLine(s) {
  const k = n => n >= 1000 ? (n / 1000).toFixed(1) + "k" : n;
  return `${s.tps} tok/s · ${k(s.prompt)} in` + (s.cached ? ` (${k(s.cached)} cached)` : "") + ` · ${k(s.out)} out · ${s.secs}s`;
}

let paint = 0;
function onDelta(ev) {
  const x = S.items.get(ev.id);
  if (!x) return;
  if (ev.text) x.item.text += ev.text;
  if (ev.reasoning) x.item.reasoning += ev.reasoning;
  // about 12 repaints a second reads as live, and leaves the machine to the model
  if (!paint) paint = setTimeout(() => {
    paint = 0;
    for (const y of S.items.values()) if (y.item.state === "streaming") renderAssistant(y.item, y.el);
    scrollDown();
  }, 80);
}

/* a question the model asked, once it is answered: until then its card is above the message box */
function renderAsked(it) {
  const d = el("div", "asked"); d.hidden = it.state === "running";
  d.append(el("span", null, it.desc), el("b", it.ok === false || it.summary === "Skipped" ? "none" : "", it.summary || "Not answered"));
  return d;
}

function renderTool(it, old) {
  if (it.name === "ask_user" && it.desc) return renderAsked(it);
  const open = old && old.dataset.done ? old.classList.contains("open") : !!it.diff;   // show edits as they land
  const d = el("div", "tool" + (it.state === "running" ? " running" : it.ok === false ? " fail" : "") + (it.sub ? " sub" : "") + (open ? " open" : ""));
  if (it.state === "done") d.dataset.done = "1";
  const h = el("button", "tool-head");
  h.append(el("span", "dot"), el("span", "tname", it.name));
  if (it.by === "user") h.append(el("span", "by", "you"));
  h.append(el("span", "tdesc", it.desc || ""));
  const sum = el("span", "tsum", (it.summary || "").split(" \u00b7 ").slice(1).join(" \u00b7 ") || (it.state === "running" ? "running" : ""));
  h.append(sum);
  h.onclick = () => d.classList.toggle("open"); h.title = it.desc || "";
  const body = el("div", "tool-body");
  if (it.diff) body.append(diffEl(it.diff));
  else if (it.output) body.append(el("pre", null, it.output));
  d.append(h, body);
  if (it.undone) { d.classList.add("undone"); d.classList.remove("open"); sum.textContent = "undone"; }
  if (it.undo) {
    const u = el("button", "undo", "Undo"); u.title = "Put this file back to how it was";
    u.onclick = () => api(`/api/session/${S.sid}/undo`, { item: it.id }).catch(e => setStatus(e.message));
    d.append(u);
  }
  return d;
}

function diffEl(text) {
  const pre = el("pre", "diff");
  for (const line of text.split("\n")) {
    const cls = line.startsWith("+++") || line.startsWith("---") || line.startsWith("@@") ? "h" : line.startsWith("+") ? "a" : line.startsWith("-") ? "d" : "";
    const s = el("span", cls, line || " ");
    if (!cls) s.style.display = "block";
    pre.append(s);
  }
  return pre;
}

function scrollDown(force) {
  const sc = $("#scroll");
  if (force || S.pinned !== false) sc.scrollTop = sc.scrollHeight;
  if (force) { S.pinned = true; $("#toEnd").hidden = true; }
}
/* follow the reply unless the user scrolled up to read */
$("#scroll").addEventListener("scroll", () => {
  const sc = $("#scroll");
  S.pinned = sc.scrollHeight - sc.scrollTop - sc.clientHeight < 90;
  $("#toEnd").hidden = S.pinned;
}, { passive: true });
$("#toEnd").onclick = () => scrollDown(true);
new ResizeObserver(() => {                              // the message box floats over the thread: leave room for it
  $("#main").style.setProperty("--foot", $(".composer-wrap").offsetHeight + "px");
  scrollDown();
}).observe($(".composer-wrap"));

/* ------------------------------------------------------------- approvals */
function addApproval(a) {
  if (S.approvals.has(a.id)) return;
  if (a.question) return addQuestion(a);
  const box = el("div", "approval");
  const isShell = a.name === "shell";          // a command is always shown whole, never cut to one line
  const what = el("div", "what"); what.append(el("b", null, a.name), el("span", null, isShell ? "wants to run" : a.desc));
  box.append(what);
  if (isShell) box.append(el("pre", "diff cmd", a.preview));
  else if (a.preview && a.preview !== a.desc) box.append(diffEl(a.preview));
  const acts = el("div", "acts");
  const allow = el("button", "btn primary", "Allow");
  const always = el("button", "btn", "Always allow " + (a.kind || a.name).replace(/^mcp__(.+?)__/, "$1: "));
  const note = el("input"); note.placeholder = "Or tell it what to do instead";
  const deny = el("button", "btn", "Deny");
  const send = d => api(`/api/session/${S.sid}/approve`, { id: a.id, decision: d, note: note.value });
  allow.onclick = () => send("allow"); always.onclick = () => send("always"); deny.onclick = () => send("deny");
  note.onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); send("deny"); } };
  acts.append(allow, always, note, deny);
  box.append(acts);
  S.approvals.set(a.id, box);
  $("#approvals").append(box);
  if (!midMessage()) allow.focus();
  scrollDown(true);
}
/* never take the keyboard away in the middle of a message: the next space would press the button */
const midMessage = () => document.activeElement === input && !!input.value;

/* A question from the model. A click answers it, and so does typing in the message box. */
function addQuestion(a) {
  const box = el("div", "approval question"), list = el("div", "options"), acts = el("div", "acts"), picked = new Set();
  box.setAttribute("role", "group"); box.setAttribute("aria-label", a.question);
  const reply = (decision, note) => { api(`/api/session/${S.sid}/approve`, { id: a.id, decision, note }).catch(e => setStatus(e.message)); input.focus(); };
  box.answer = text => reply("answer", a.options.filter(o => picked.has(o)).map(o => o.label).concat(text || []).join("; "));
  const done = el("button", "btn small primary", "Done"), skip = el("button", "btn small", "Skip");
  done.disabled = true; done.onclick = () => box.answer(); skip.title = "Let it decide"; skip.onclick = () => reply("skip", "");
  a.options.forEach((o, i) => {
    const b = el("button"), words = el("span"); words.append(el("b", null, o.label));
    if (o.about) words.append(el("small", null, o.about));
    b.append(el("kbd", null, i + 1), words);
    if (a.multiple) b.setAttribute("aria-pressed", "false");
    b.onclick = () => {
      if (!a.multiple) return reply("answer", o.label);
      picked.has(o) ? picked.delete(o) : picked.add(o);
      b.setAttribute("aria-pressed", picked.has(o)); done.disabled = !picked.size;
    };
    list.append(b);
  });
  box.onkeydown = e => {
    const all = [...list.children], at = all.indexOf(document.activeElement), n = Number(e.key);
    if (e.ctrlKey || e.altKey || e.metaKey) return;
    if ((e.key === "ArrowDown" || e.key === "ArrowUp") && all.length) { e.preventDefault(); all[Math.max(0, Math.min(all.length - 1, at + (e.key === "ArrowDown" ? 1 : -1)))].focus(); }
    else if (n >= 1 && n <= all.length) { e.preventDefault(); all[n - 1].click(); }
    else if (e.key.length === 1 && e.key !== " ") input.focus();                 // started typing an answer
  };
  acts.append(skip); if (a.multiple) acts.append(done);
  box.append(el("p", null, a.question), list, acts);
  S.approvals.set(a.id, box);
  $("#approvals").append(box);
  sendState();
  if (!midMessage()) (list.firstChild || input).focus();
  scrollDown(true);
}
const openQuestion = () => [...S.approvals.values()].find(b => b.answer);

/* -------------------------------------------------------------- composer */
const input = $("#input");
function autosize() { input.style.height = "auto"; input.style.height = Math.min(input.scrollHeight, 260) + "px"; sendState(); }
/* what the button does and what the empty box says */
function sendState() {
  const q = openQuestion(), stops = S.busy && !(q && input.value.trim()), btn = $("#sendBtn");
  btn.textContent = stops ? "Stop" : "Send";
  btn.classList.toggle("stop", !!stops);
  input.placeholder = q ? "Type your own answer" : S.busy ? "Type ahead: it's sent when this finishes" : "Ask for a change, a fix or an explanation";
}
input.addEventListener("input", () => { autosize(); suggest(); });
addEventListener("resize", autosize);      // the text wraps differently at the new width
input.addEventListener("keydown", e => {
  if (suggestKey(e)) return;
  if (e.key === "Tab" && e.shiftKey) { e.preventDefault(); cycleMode(); return; }
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); return; }
  if (e.key === "ArrowUp" && !e.altKey && !input.value && S.history.length) { e.preventDefault(); S.histIdx = Math.min(S.histIdx + 1, S.history.length - 1); input.value = S.history[S.history.length - 1 - S.histIdx]; autosize(); }
});

async function send() {
  const text = input.value.trim();
  if (!text && !S.images.length) return;
  if (!S.snap) { openFolderDlg(); return; }
  const msg = { text, images: S.images.slice() };
  S.history.push(text); S.histIdx = -1;
  input.value = ""; autosize(); S.images = []; renderAttachments(); $("#suggest").hidden = true;
  const q = openQuestion();
  if (S.busy && q && text && !msg.images.length) return q.answer(text);
  if (S.busy) {                                        // the model is working: this goes out when it's done
    const q = S.queue[S.sid];
    S.queue[S.sid] = q ? { text: q.text + "\n" + text, images: q.images.concat(msg.images) } : msg;
    renderQueue();
    return;
  }
  await post(S.sid, msg);
}

async function post(sid, msg) {
  if (sid === S.sid) { setBusy(true); S.pinned = true; Art.wave($("#composer")); }
  try { await api(`/api/session/${sid}/message`, msg); }
  catch (e) { if (sid === S.sid) { setBusy(false); setStatus(e.message); giveBack(msg); } }
}
function giveBack(msg) {
  input.value = [msg.text, input.value].filter(Boolean).join("\n"); autosize();
  S.images = msg.images.concat(S.images); renderAttachments();
}

function renderQueue() {
  const q = S.queue[S.sid], box = $("#queued");
  box.hidden = !q; box.innerHTML = "";
  if (!q) return;
  const back = el("button", null, "Edit"); back.onclick = () => { delete S.queue[S.sid]; renderQueue(); giveBack(q); input.focus(); };
  box.append(el("b", null, "Next"), el("span", null, q.text || "Image"), back);
}

function stop() {
  if (!S.sid) return;
  const q = S.queue[S.sid];
  if (q) { delete S.queue[S.sid]; renderQueue(); giveBack(q); }     // stopping means stop, not "do the next thing"
  api(`/api/session/${S.sid}/stop`, {});
  setStatus("Stopping");
}

/* a run ended, in this session or another one */
function finished(sid) {
  const q = S.queue[sid];
  if (q) { delete S.queue[sid]; if (sid === S.sid) renderQueue(); setTimeout(() => post(sid, q), 150); }
  else callForAttention("Done");
}
function callForAttention(word) {
  if (document.hasFocus()) return;
  document.title = word + " \u00b7 Haze Code";
  api("/api/flash", {}).catch(() => { });
}
addEventListener("focus", () => { document.title = "Haze Code"; });

function setBusy(b) {
  if (b && !S.busy) S.started = Date.now();
  S.busy = b; Art.set({ think: b ? 1 : 0 });
  sendState();
  setStatus(b ? "Working" : "");
  const it = S.data && S.data.sessions.find(s => s.id === S.sid); if (it) it.busy = b;
  renderBuild();
}
setInterval(() => { if (S.busy) showStatus(); }, 1000);
function showStatus() {
  const secs = Math.round((Date.now() - S.started) / 1000);
  $("#status").textContent = S.status + (S.busy && secs >= 3 ? " \u00b7 " + (secs < 60 ? secs + "s" : Math.floor(secs / 60) + "m " + secs % 60 + "s") : "");
}

function setStatus(t) { S.status = (t || "").replace(/\.{3}$/, ""); showStatus(); }
function showStats(s) { S.lastStats = s; renderFigures(); }
function renderContext(c) { if (S.snap && c) { S.snap.context = c; renderFigures(); } }

/* the two big numbers in the model card */
function renderFigures() {
  const c = S.snap && S.snap.context, f = $("#figCtx");
  $("#figures").hidden = !S.lastStats && !(c && S.items.size);
  $("#figSpeed").textContent = S.lastStats ? Math.round(S.lastStats.tps) : "\u2013";
  f.textContent = c ? Math.min(100, c.pct) + "%" : "\u2013";
  f.classList.toggle("warn", !!c && c.pct >= 60);
  f.parentElement.title = c ? `${c.used.toLocaleString()} of ${c.limit.toLocaleString()} tokens` : "";
}

$("#sendBtn").onclick = () => $("#sendBtn").classList.contains("stop") ? stop() : send();

/* attachments */
function addImageFile(file) {
  if (!file.type.startsWith("image/")) return;
  const r = new FileReader();
  r.onload = async () => { S.images.push(await shrink(r.result)); renderAttachments(); };
  r.readAsDataURL(file);
}
/* a 4K screenshot costs the model several times more context than it can use */
async function shrink(url, max = 1280) {
  const im = new Image(); im.src = url;
  try { await im.decode(); } catch (e) { return url; }
  const k = max / Math.max(im.width, im.height);
  if (k >= 1) return url;
  const c = el("canvas"); c.width = im.width * k; c.height = im.height * k;
  const g = c.getContext("2d"); g.imageSmoothingQuality = "high"; g.fillStyle = "#fff"; g.fillRect(0, 0, c.width, c.height);
  g.drawImage(im, 0, 0, c.width, c.height);
  return c.toDataURL("image/jpeg", 0.9);
}
function renderAttachments() {
  const box = $("#attachments"); box.innerHTML = "";
  S.images.forEach((u, i) => {
    const a = el("div", "att"); const img = new Image(); img.src = u;
    const x = el("button", null, "\u00d7"); x.title = "Remove"; x.onclick = () => { S.images.splice(i, 1); renderAttachments(); };
    a.append(img, x); box.append(a);
  });
}
$("#fileInput").onchange = e => { [...e.target.files].forEach(addImageFile); e.target.value = ""; };
input.addEventListener("paste", e => { for (const it of e.clipboardData.items) if (it.kind === "file") { addImageFile(it.getAsFile()); e.preventDefault(); } });
document.addEventListener("dragover", e => { e.preventDefault(); document.body.classList.add("dragging"); });
document.addEventListener("dragleave", e => { if (!e.relatedTarget) document.body.classList.remove("dragging"); });
document.addEventListener("drop", e => { e.preventDefault(); document.body.classList.remove("dragging"); [...e.dataTransfer.files].forEach(addImageFile); });

/* ----------------------------------------------------------- side panel */
$("#panelClose").onclick = () => togglePanel(false);
function togglePanel(force) {
  const p = $("#panel");
  p.hidden = typeof force === "boolean" ? !force : !p.hidden;
  p.classList.toggle("wide", !!$("#panel .tab-browser.on"));
  $("#panelBtn").setAttribute("aria-pressed", !p.hidden);
  if (!p.hidden && $("#panel .tab-console.on")) $("#consoleInput").focus();
  placePane();
}
$("#panelBtn").onclick = () => togglePanel();
/* drag the panel's edge to resize it; the browser and the narrower tabs remember their own width */
for (const kind of ["wide", "slim"]) { const w = localStorage.getItem("haze.panel." + kind); if (w) document.documentElement.style.setProperty("--" + kind, w); }
$("#panelGrip").onpointerdown = e => {
  const grip = e.target, kind = $("#panel").classList.contains("wide") ? "wide" : "slim";
  grip.setPointerCapture(e.pointerId); document.body.classList.add("resizing");
  grip.onpointermove = m => document.documentElement.style.setProperty("--" + kind, Math.max(300, Math.min(innerWidth - 640, innerWidth - m.clientX)) + "px");
  grip.onpointerup = () => { grip.onpointermove = grip.onpointerup = null; document.body.classList.remove("resizing"); localStorage.setItem("haze.panel." + kind, document.documentElement.style.getPropertyValue("--" + kind)); };
};
for (const t of document.querySelectorAll(".tabs [data-tab]")) t.onclick = () => showTab(t.dataset.tab);
function showTab(name) {
  for (const t of document.querySelectorAll(".tabs [data-tab]")) t.classList.toggle("on", t.dataset.tab === name);
  for (const t of document.querySelectorAll(".tab")) t.classList.toggle("on", t.dataset.tab === name);
  togglePanel(true);
  if (name === "engine") pollLog();
}
function appendConsole(ev) {
  const out = $("#consoleOut");
  const span = el("span", ev.cmd ? "cmd" : ev.status ? "st" : "", ev.text);
  out.append(span);
  while (out.childNodes.length > 4000) out.firstChild.remove();
  if (out.scrollHeight - out.scrollTop - out.clientHeight < 120) out.scrollTop = out.scrollHeight;
}
$("#consoleForm").onsubmit = e => {
  e.preventDefault();
  const v = $("#consoleInput").value.trim(); if (!v || !S.sid) return;
  $("#consoleInput").value = "";
  api(`/api/session/${S.sid}/console`, { command: v });
};
function renderPlan(items, reveal) {
  const ol = $("#planList"); ol.innerHTML = "";
  for (const i of items || []) ol.append(el("li", i.status, i.text));
  if (reveal && items.length && $("#panel").hidden) showTab("plan");
}
/* under a finished plan: one button that builds it */
function renderBuild() {
  const old = $("#buildPlan"); if (old) old.remove();
  if (!S.snap || !S.snap.plan || S.busy || S.snap.mode !== "plan") return;
  const d = el("div", "build-plan"), b = el("button", "btn primary", "Build this plan"); d.id = "buildPlan"; b.type = "button";
  b.onclick = () => { b.disabled = true; api(`/api/session/${S.sid}/build`, {}).catch(e => { b.disabled = false; setStatus(e.message); }); };
  d.append(b, el("small", null, "Or type what should change")); $("#thread").append(d); scrollDown();
}
let logTimer = 0;
async function pollLog() {
  clearTimeout(logTimer);
  if ($("#panel").hidden || !document.querySelector('.tab[data-tab="engine"].on')) return;
  try { const j = await api("/api/engine/log?n=80"); $("#engineLog").textContent = j.log || "(no log yet)"; } catch (e) { }
  logTimer = setTimeout(pollLog, 3000);
}
function renderMachine() { $("#machine").textContent = S.data.machine; }

/* ---------------------------------------------------------------- engine */
const chosenId = () => S.snap ? S.snap.model : S.data.settings.model;
const currentStack = () => S.data.stacks.find(s => s.id === chosenId());
/* the chosen model. Of a stack: the one that is on the graphics card now, or else the builder */
function currentModel() {
  const k = currentStack(), ids = k ? Object.values(k.roles) : [], on = S.data.engine.model;
  const id = !k ? chosenId() : ids.includes(on) ? on : k.roles.build;
  return S.data.models.find(m => m.id === id);
}
const roleName = r => (S.data.roles.find(x => x.id === r) || { name: r }).name;
function downloadState(m) {
  const all = S.data.downloads, job = [all[m.id], all.engine].find(j => j && j.state === "running");
  return job ? `Downloading \u00b7 ${job.total ? Math.min(99, Math.floor(100 * job.done / job.total)) : 0}%` : "Not downloaded";
}
function renderEngine() {
  const e = S.data.engine, m = currentModel();
  const words = { idle: "Not loaded", loading: `Loading${e.elapsed ? " \u00b7 " + e.elapsed + "s" : ""}`, ready: "Ready", error: "Failed to load" };
  const state = m && e.model && e.model !== m.id ? "idle" : e.state;
  $("#engineLed").className = "led " + (m ? state : "");
  $("#engineState").textContent = !m ? "No model yet" : m.downloaded ? words[state] || state : downloadState(m);
  const k = currentStack();
  $("#engineName").textContent = k ? k.name : m ? m.name : "Add a model";
  $("#engineMeta").textContent = !m ? "" : [k ? m.name : "", m.params, m.quant, state === "ready" && e.vision ? "sees images" : ""].filter(Boolean).join(" \u00b7 ");
  // with this much taken, part of the model has to run from normal RAM
  if (state === "ready" && e.others_mib > 2600) $("#engineMeta").textContent = `Slower right now: other apps hold ${(e.others_mib / 1024).toFixed(1)} GB of the GPU. Close some and reload it.`;
  renderControls();
}
$("#engineCard").onclick = () => openSettings("models");
setInterval(() => { if (S.data && S.data.engine.state === "loading") { S.data.engine.elapsed = (S.data.engine.elapsed || 0) + 1; renderEngine(); } }, 1000);

/* --------------------------------------------------------------- folders */
$("#cwdBtn").onclick = openFolderDlg;
function openFolderDlg() {
  $("#folderInput").value = S.snap ? S.snap.root : "";
  fillRecent($("#recentDirs"));
  $("#folderDlg").showModal();
  $("#folderInput").focus();
}
function fillRecent(box) {
  box.innerHTML = "";
  for (const d of S.data.settings.recent_dirs || []) {
    const b = el("button", null, d); b.title = d;
    b.onclick = () => { $("#folderDlg").close(); newSession(d); };
    box.append(b);
  }
}
$("#pickFolder").onclick = async () => { const j = await api("/api/pick-folder", {}); if (j.path) $("#folderInput").value = j.path; };
$("#folderForm").onsubmit = async e => {
  e.preventDefault();
  const p = $("#folderInput").value.trim(); if (!p) return;
  try { await newSession(p); $("#folderDlg").close(); } catch (err) { $("#folderInput").setCustomValidity(err.message); $("#folderInput").reportValidity(); setTimeout(() => $("#folderInput").setCustomValidity(""), 2000); }
};
$("#newSession").onclick = () => S.snap ? newSession(S.snap.root) : openFolderDlg();
for (const x of document.querySelectorAll("[data-close]")) x.onclick = () => x.closest("dialog").close();

/* ---------------------------------------------------------------- global */
document.addEventListener("click", e => {
  const b = e.target.closest("[data-copy]");
  if (b) { copyText(b.closest(".code").querySelector("code").textContent, b); return; }
  const a = e.target.closest('a[target="_blank"]');              // links belong in the user's own browser
  if (!a) return;
  e.preventDefault();
  if (host && /^https?:\/\/(localhost|127\.0\.0\.1)[:/]/.test(a.href)) goTo(a.href);        // what is being built opens next to the chat
  else api("/api/open-url", { url: a.href }).catch(err => setStatus(err.message));
});
function copyText(text, btn) { navigator.clipboard.writeText(text); btn.textContent = "Copied"; setTimeout(() => btn.textContent = "Copy", 1200); }
document.addEventListener("keydown", e => {
  if (e.ctrlKey && e.key === "`") { e.preventDefault(); togglePanel(); }
  if (e.ctrlKey && (e.key === "n" || e.key === "N")) { e.preventDefault(); $("#newSession").click(); }
  if (e.ctrlKey && (e.key === "k" || e.key === "K")) { e.preventDefault(); toggleSearch(); }
  if (e.ctrlKey && e.key === ",") { e.preventDefault(); openSettings(); }
  if (e.ctrlKey && "=+-0".includes(e.key)) { e.preventDefault(); resize(e.key === "0" ? 0 : e.key === "-" ? -1 : 1); }
  if (e.altKey && (e.key === "ArrowUp" || e.key === "ArrowDown")) { e.preventDefault(); nudgeEffort(e.key === "ArrowUp" ? 1 : -1); }
  if (e.key === "Escape" && S.busy && !e.defaultPrevented && !document.querySelector("dialog[open], :popover-open")) stop();
});

function esc(s) { return String(s).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c])); }
function baseName(p) { return (p || "").split(/[\\/]/).filter(Boolean).pop() || p; }
function ago(t) {
  const s = Date.now() / 1000 - t;
  if (s < 60) return "now"; if (s < 3600) return Math.floor(s / 60) + "m"; if (s < 86400) return Math.floor(s / 3600) + "h";
  return Math.floor(s / 86400) + "d";
}

window.addEventListener("unhandledrejection", e => setStatus(e.reason && e.reason.message || "Something went wrong"));
