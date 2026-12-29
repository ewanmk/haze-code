"use strict";
/* The composer's controls (+, mode, effort), the @ and / suggestions, and the search in the sidebar. */
const host = window.chrome && window.chrome.webview;             // only inside Haze Code.exe

/* one setting for this session, or the default for new ones when none is open */
async function setSetting(change) {
  if (S.snap) S.snap = await api(`/api/session/${S.sid}/settings`, change);
  else await save(change);
  renderControls();
}
const setting = k => S.snap ? S.snap[k] : S.data.settings[k];
const cap = s => s[0].toUpperCase() + s.slice(1);

function renderControls() {
  const m = currentModel(), mode = setting("mode"), canThink = !!(m && m.thinking);
  $("#modeName").textContent = cap(mode);
  $("#modeBtn").dataset.mode = mode;
  for (const b of $("#modeMenu").children) b.setAttribute("aria-checked", b.dataset.mode === mode);
  $("#thinkRow").setAttribute("aria-checked", canThink && !!setting("think"));
  $("#thinkRow").disabled = !canThink;
  $("#thinkRow").title = canThink ? "Let the model think before it answers" : "This model answers without thinking first";
  renderEffort();
}

/* ------------------------------------------------------------------ + */
const ACTIONS = {
  attach: () => $("#fileInput").click(), mcp: () => openSettings("mcp"), skills: () => openSettings("skills"),
  commands: () => toggleSearch(true, true),
};
$("#plusMenu").addEventListener("beforetoggle", async e => {
  if (e.newState !== "open") return;
  const x = await loadExtras(), on = x.mcp.filter(s => s.on).length, off = S.data.settings.skills_off;
  $("#plusMcp").textContent = on ? `${on} on` : "Add";
  const skills = x.skills.filter(s => !off.includes(s.name)).length;
  $("#plusSkills").textContent = skills ? `${skills} on` : "Add";
});
for (const b of $("#plusMenu").querySelectorAll("button")) b.onclick = () => {
  if (b.dataset.do === "think") { setSetting({ think: !setting("think") }); return; }     // a switch: the menu stays open
  $("#plusMenu").hidePopover(); ACTIONS[b.dataset.do]();
};

/* --------------------------------------------------------------- mode */
for (const b of $("#modeMenu").children) b.onclick = () => { $("#modeMenu").hidePopover(); setMode(b.dataset.mode); input.focus(); };
async function setMode(mode) {
  if (!S.snap && mode === "bypass") { setStatus("Open a session first: Bypass is set per session"); return; }
  await setSetting({ mode });
}
function cycleMode() { setMode(MODES[(MODES.indexOf(setting("mode")) + 1) % (S.snap ? 4 : 3)]); }

/* arrow keys inside the simple menus */
for (const menu of document.querySelectorAll(".menu")) {
  menu.addEventListener("toggle", e => { if (e.newState === "open") (menu.querySelector('[role="radio"][aria-checked="true"]') || menu.querySelector("button")).focus(); });
  menu.addEventListener("keydown", e => {
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp" || e.altKey) return;
    e.preventDefault();
    const all = [...menu.querySelectorAll("button:not(:disabled)")], i = all.indexOf(document.activeElement);
    all[(i + (e.key === "ArrowDown" ? 1 : -1) + all.length) % all.length].focus();
  });
}

/* ------------------------------------------------------------- effort */
const EFFORT_NOTE = {
  low: "Quick and direct", medium: "Thinks a little first",
  high: "Weighs options, checks its work", max: "No limit on thinking. Slowest",
};
const HEAT = [0, 0.22, 0.55, 1];
const range = $("#effortRange"), fire = new Art.PillFire($("#effort canvas"), $(".effort-pill"));
let holding = false;                             // the slider is being dragged

function renderEffort() {
  const level = setting("effort") || "medium", i = EFFORTS.indexOf(level);
  $("#effortName").textContent = cap(level);
  $("#effort").dataset.effort = level;
  $("#effort").title = `Effort: ${EFFORT_NOTE[level]} (Alt+Up, Alt+Down)`;
  if (!holding) glide(i);
  range.setAttribute("aria-valuetext", cap(level));
}

/* the thumb slides to its stop instead of jumping there */
function glide(to) {
  cancelAnimationFrame(glide.f);
  const from = +range.value;
  if (Math.abs(from - to) < .01 || matchMedia("(prefers-reduced-motion: reduce)").matches) { range.value = to; return; }
  const t0 = performance.now(), go = t => {
    const p = Math.min(1, (t - t0) / 220);
    range.value = from + (to - from) * (1 - Math.pow(1 - p, 3));
    if (p < 1) glide.f = requestAnimationFrame(go);
  };
  glide.f = requestAnimationFrame(go);
}
/* how hot any point on the slider is, also between two stops */
const heatAt = v => { const i = Math.min(2, Math.floor(v)); return HEAT[i] + (HEAT[i + 1] - HEAT[i]) * (v - i); };

function setEffort(i) {
  i = Math.max(0, Math.min(3, i));
  const was = EFFORTS.indexOf(setting("effort"));
  if (i === was) return;
  if (S.snap) S.snap.effort = EFFORTS[i]; else S.data.settings.effort = EFFORTS[i];
  renderEffort();
  if (!holding) fire.set(HEAT[i], HEAT[was]);
  clearTimeout(setEffort.t);                     // dragging across the levels saves once
  setEffort.t = setTimeout(() => setSetting({ effort: EFFORTS[i] }), 250);
  if (S.busy) return;
  setStatus(EFFORT_NOTE[EFFORTS[i]]);
  clearTimeout(setEffort.note); setEffort.note = setTimeout(() => { if (!S.busy) setStatus(""); }, 2500);
}
function nudgeEffort(d) { setEffort(EFFORTS.indexOf(setting("effort")) + d); }

range.addEventListener("pointerdown", () => { holding = true; cancelAnimationFrame(glide.f); fire.hold(true); fire.set(heatAt(+range.value)); });
range.addEventListener("input", () => {
  if (holding) fire.set(heatAt(+range.value));
  setEffort(Math.round(+range.value));
});
function letGo() { if (!holding) return; holding = false; fire.set(HEAT[Math.round(+range.value)]); fire.hold(false); renderEffort(); }
for (const ev of ["pointerup", "pointercancel", "change", "blur"]) range.addEventListener(ev, letGo);
range.addEventListener("keydown", e => {
  const d = { ArrowRight: 1, ArrowUp: 1, ArrowLeft: -1, ArrowDown: -1, Home: -3, End: 3 }[e.key];
  if (d && !e.altKey) { e.preventDefault(); nudgeEffort(d); }
});
let rolled = 0;
$("#effort").addEventListener("wheel", e => {    // scrolling over it turns it up and down
  e.preventDefault();
  rolled += e.deltaY;
  if (Math.abs(rolled) >= 60) { nudgeEffort(rolled < 0 ? 1 : -1); rolled = 0; }
}, { passive: false });

/* -------------------------------------------------- @ and / suggestions */
const sug = { items: [], at: 0, n: 0 };
async function suggest() {
  const v = input.value, before = v.slice(0, input.selectionStart), turn = ++sug.n;
  const at = before.match(/(?:^|\s)@([\w./\\-]*)$/);
  if (v.startsWith("/") && !v.includes("\n")) {
    const skills = (await loadExtras()).skills.filter(s => !S.data.settings.skills_off.includes(s.name)).map(s => ["/" + s.name, s.description || "Skill"]);
    if (turn !== sug.n) return;
    const list = [...SLASH, ...skills].filter(([c]) => c.startsWith(v) && c !== v.trim());
    return showSuggest(list.map(([c, d]) => ({ name: c, about: d, pick: () => { input.value = c + (c === "/cwd" || c.startsWith("/") && skills.some(s => s[0] === c) ? " " : ""); } })));
  }
  if (!at || !S.sid) return showSuggest([]);
  const { files } = await api(`/api/session/${S.sid}/files?q=${encodeURIComponent(at[1])}`);
  if (turn !== sug.n) return;                    // the user has typed on
  showSuggest(files.map(f => ({ name: baseName(f), about: f, pick: () => {
    const start = before.length - at[1].length - 1;
    input.value = v.slice(0, start) + f + " " + v.slice(before.length);
    input.selectionStart = input.selectionEnd = start + f.length + 1;
  } })));
}
function showSuggest(items) {
  const box = $("#suggest");
  sug.items = items; sug.at = 0; box.hidden = !items.length; box.innerHTML = "";
  items.forEach((it, i) => {
    const b = el("button", i ? "" : "on"); b.type = "button"; b.append(el("b", null, it.name), el("span", null, it.about));
    b.onmousedown = e => { e.preventDefault(); takeSuggest(i); };
    box.append(b);
  });
}
function takeSuggest(i) { sug.items[i].pick(); showSuggest([]); autosize(); input.focus(); }
function suggestKey(e) {
  const box = $("#suggest");
  if (box.hidden) return false;
  if (e.key === "ArrowDown" || e.key === "ArrowUp") {
    sug.at = (sug.at + (e.key === "ArrowDown" ? 1 : -1) + sug.items.length) % sug.items.length;
    [...box.children].forEach((b, i) => b.classList.toggle("on", i === sug.at));
    box.children[sug.at].scrollIntoView({ block: "nearest" });
  } else if (e.key === "Tab" || (e.key === "Enter" && !e.shiftKey)) takeSuggest(sug.at);
  else if (e.key === "Escape") showSuggest([]);
  else return false;
  e.preventDefault();
  return true;
}
input.addEventListener("blur", () => showSuggest([]));

/* -------------------------------------------------------------- search */
/* The search button grows into the wide box while "New session" shrinks to a plus sign. Results take the place
   of the session list: sessions whose title or messages match, then commands. */
const find = { open: false, all: false, items: [], at: 0, turn: 0, hits: [] };
const box = $("#searchInput"), results = $("#results");
function commands() {
  const say = text => () => post(S.sid, { text, images: [] });
  const list = [
    ["New session", "Ctrl N", () => $("#newSession").click()],
    ["Open another folder", "", openFolderDlg],
    ["Settings", "Ctrl ,", () => openSettings()],
    ["Models and API keys", "", () => openSettings("models")],
    ["System prompt", "", () => openSettings("instructions")],
    ["Hooks", "", () => openSettings("hooks")],
    ["Browser", "", () => showTab("browser")],
    ["Console", "", () => showTab("console")],
    ["Show the plan", "", () => showTab("plan")],
    ["Engine log", "", () => showTab("engine")],
  ];
  if (S.snap) list.push(
    ["Show folder in Explorer", "", () => api(`/api/session/${S.sid}/open-folder`, {})],
    ["Rename this session", "", () => { const s = S.data.sessions.find(x => x.id === S.sid); renameSession(s, $(".sess.on")); }]);
  if (S.snap && !S.busy) list.push(["Summarize to free context", "/compact", say("/compact")], ["Clear this session", "/clear", say("/clear")]);
  if (S.data.engine.state === "ready") list.push(["Unload the model", "frees the GPU", () => api("/api/engine/unload", {})]);
  for (const m of MODES) list.push([`Mode: ${cap(m)}`, m === setting("mode") ? "current" : "", () => setMode(m)]);
  EFFORTS.forEach((x, i) => list.push([`Effort: ${cap(x)}`, x === setting("effort") ? "current" : "", () => setEffort(i)]));
  for (const m of S.data.models) if (m.downloaded) list.push([`Model: ${m.name}`, m.id === setting("model") ? "current" : "", () => useModel(m)]);
  return list.map(([name, note, run]) => ({ name, note, run, group: "Commands" }));
}

function toggleSearch(on = !find.open, all = false) {
  find.open = on; find.all = all; find.hits = [];
  $("#sideTop").classList.toggle("searching", on); $("#app").classList.toggle("finding", on);
  $("#searchBtn").setAttribute("aria-label", on ? "Close search" : "Search");
  box.tabIndex = on ? 0 : -1; box.value = "";
  if (on) box.focus(); else { box.blur(); if (S.snap) input.focus(); }
  look();
}
let typing = 0;
function look() {
  clearTimeout(typing);
  const q = box.value.trim(), turn = ++find.turn;
  if (!q) find.hits = [];
  else {
    const words = q.toLowerCase().split(/\s+/);                    // titles at once, then what was said in them
    find.hits = S.data.sessions.filter(s => words.every(w => (s.title + " " + baseName(s.root)).toLowerCase().includes(w)));
    typing = setTimeout(async () => {
      const r = await api("/api/search?q=" + encodeURIComponent(q));
      if (turn === find.turn) { find.hits = r.sessions; drawResults(); }
    }, 110);
  }
  find.at = 0; drawResults();
}
function drawResults() {
  const q = box.value.trim(), words = q.toLowerCase().split(/\s+/).filter(Boolean), show = find.open && (!!q || find.all);
  results.hidden = !show; $("#sessionList").hidden = show;
  if (!show) return;
  const does = commands().filter(x => words.every(w => (x.name + " " + x.note).toLowerCase().includes(w)));
  find.items = [...find.hits.map(s => ({ name: s.title, note: s.hit || baseName(s.root) + " \u00b7 " + ago(s.updated), run: () => openSession(s.id), group: "Sessions" })), ...does];
  find.at = Math.min(find.at, Math.max(0, find.items.length - 1));
  results.innerHTML = "";
  let group = "";
  find.items.forEach((x, i) => {
    if (x.group !== group) results.append(el("div", "side-label", group = x.group));
    const b = el("button", (i === find.at ? "on" : "") + (x.group === "Sessions" ? " two" : "")); b.setAttribute("role", "option");
    b.append(marked(x.name, words), marked(x.note, words, "small"));
    b.onclick = () => { toggleSearch(false); x.run(); };
    x.el = b; results.append(b);
  });
  if (!find.items.length) results.append(el("p", "empty-note", "Nothing matches. Try fewer letters."));
}
/* the matching letters stand out */
function marked(text, words, tag = "span") {
  const e = el(tag), rx = words.length && new RegExp("(" + words.map(w => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|") + ")", "ig");
  if (!rx) { e.textContent = text; return e; }
  text.split(rx).forEach((part, i) => e.append(i % 2 ? el("mark", null, part) : part));
  return e;
}
box.oninput = () => { find.all = false; look(); };
box.addEventListener("keydown", e => {
  if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); toggleSearch(false); return; }
  if (e.key === "Enter" && !results.hidden && find.items[find.at]) { e.preventDefault(); find.items[find.at].el.click(); }
  if (e.key !== "ArrowDown" && e.key !== "ArrowUp" || !find.items.length) return;
  e.preventDefault();
  find.items[find.at].el.classList.remove("on");
  find.at = (find.at + (e.key === "ArrowDown" ? 1 : -1) + find.items.length) % find.items.length;
  find.items[find.at].el.classList.add("on"); find.items[find.at].el.scrollIntoView({ block: "nearest" });
});
$("#searchBtn").onmousedown = e => e.preventDefault();             // so the box doesn't lose focus and close first
$("#searchBtn").onclick = () => toggleSearch();
document.addEventListener("pointerdown", e => { if (find.open && !e.target.closest(".side")) toggleSearch(false); });

/* clicking outside a dialog closes it */
for (const d of document.querySelectorAll("dialog")) d.addEventListener("mousedown", e => { if (e.target === d) { const r = d.getBoundingClientRect(); if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) d.close(); } });

/* -------------------------------------------------------- header bar */
if (host) {
  document.documentElement.classList.add("framed");
  addEventListener("mousedown", e => {
    if (e.button || e.clientY > 5 || document.documentElement.classList.contains("maxed")) return;
    e.preventDefault(); host.postMessage("top");                 // resize from the top edge
  }, true);
  for (const b of document.querySelectorAll("[data-win]")) b.onclick = () => host.postMessage(b.dataset.win);
}
