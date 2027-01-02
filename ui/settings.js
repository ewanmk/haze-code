"use strict";
/* The settings dialog: general options, appearance, models and API keys, instructions, MCP servers, skills and hooks. */
const Set_ = { tab: "general", x: null, at: 0, add: "", hf: {}, online: {}, skill: null, hook: null, note: "" };

async function loadExtras(fresh) {
  if (fresh || !Set_.x || Date.now() - Set_.at > 4000) {
    Set_.x = await api("/api/extras?root=" + encodeURIComponent(S.snap ? S.snap.root : "")); Set_.at = Date.now();
  }
  return Set_.x;
}
async function openSettings(tab) {
  await loadExtras(true);
  Set_.add = ""; Set_.skill = Set_.hook = null; Set_.note = "";
  if (!$("#settings").open) $("#settings").showModal();
  showSettings(tab || Set_.tab);
  $('#setNav [aria-selected="true"]').focus();
}
$("#settingsBtn").onclick = () => openSettings();
for (const b of $("#setNav").querySelectorAll("button")) b.onclick = () => { Set_.add = ""; Set_.skill = Set_.hook = null; Set_.note = ""; showSettings(b.dataset.set); };

function showSettings(tab) {
  Set_.tab = tab;
  for (const b of $("#setNav").querySelectorAll("button")) b.setAttribute("aria-selected", b.dataset.set === tab);
  const body = $("#setBody"), top = body.dataset.tab === tab ? body.scrollTop : 0;
  body.dataset.tab = tab;
  body.replaceChildren(...PAGES[tab]().filter(Boolean));
  body.scrollTop = top;
}
/* something changed on the server: redraw the model list, but never under someone's fingers */
function refreshSettings() {
  if (!$("#settings").open || Set_.tab !== "models") return;
  const list = $("#modelList"), engine = $("#engineRow");
  if (list && !list.contains(document.activeElement?.closest("input, textarea"))) list.replaceWith(modelList());
  if (engine) engine.replaceWith(engineRow() || el("div"));
}

/* ------------------------------------------------------------- pieces */
const h = (text, about) => { const d = el("div", "set-h"); d.append(el("h3", null, text)); if (about) d.append(el("p", null, about)); return d; };
function button(text, run, cls = "btn") {
  const b = el("button", cls, text); b.type = "button";
  b.onclick = async () => { b.disabled = true; try { await run(b); } catch (e) { complain(e.message); } finally { b.disabled = false; } };
  return b;
}
/* removing things takes two clicks */
function sureButton(text, sure, run) {
  let armed = 0;
  const b = button(text, async () => { if (!armed) { b.textContent = sure; b.classList.add("danger"); armed = setTimeout(() => { armed = 0; b.textContent = text; b.classList.remove("danger"); }, 3000); return; } clearTimeout(armed); await run(); }, "btn small");
  return b;
}
function row(name, about, control) {
  const d = el("div", "set-row"), l = el("div"); l.append(el("b", null, name)); if (about) l.append(el("small", null, about));
  d.append(l, control); return d;
}
function toggle(on, label, run) {
  const b = el("button", "switch-btn"); b.setAttribute("role", "switch"); b.setAttribute("aria-label", label); b.setAttribute("aria-checked", on); b.append(el("i", "switch"));
  b.onclick = () => { on = !on; b.setAttribute("aria-checked", on); run(on); };
  return b;
}
function select(options, value, run) {
  const s = el("select"); for (const [v, t] of options) { const o = el("option", null, t); o.value = v; s.append(o); }
  s.value = value; s.onchange = () => run(s.value); return s;
}
function field(tag, value, hint, cls) { const f = el(tag, cls); f.value = value || ""; f.placeholder = hint || ""; f.spellcheck = false; f.autocomplete = "off"; f.setAttribute("aria-label", hint || ""); return f; }
function complain(text) {
  const old = $("#setBody .set-error"); if (old) old.remove();
  if (!text) return;
  const e = el("p", "set-error", text); e.setAttribute("role", "alert"); $("#setBody").prepend(e); $("#setBody").scrollTop = 0;
}
/* A change counts at once and is stored in the background, one after the other. Whatever is still on its way is laid
   over each answer, so an answer that was sent before the latest click can't undo it. */
const unsaved = [];
let saving = Promise.resolve();
const withUnsaved = settings => Object.assign(settings, ...unsaved);
function save(change) {
  unsaved.push(change); withUnsaved(S.data.settings);
  const sent = saving.then(async () => {
    let got;
    try { got = await api("/api/settings", change); }
    catch (e) { got = (await api("/api/state")).settings; throw e; }        // refused: back to what is stored
    finally { unsaved.splice(unsaved.indexOf(change), 1); if (got) { S.data.settings = withUnsaved(got); applyLook(); } }
  });
  saving = sent.catch(() => {});
  return sent;
}
const line = (...kids) => { const d = el("div", "acts"); d.append(...kids.filter(Boolean)); return d; };

/* a few options side by side, as cards */
function choices(label, list, value, run, picture) {
  const d = el("div", "choices"); d.setAttribute("role", "radiogroup"); d.setAttribute("aria-label", label);
  const mark = v => { for (const b of d.children) { const on = b.dataset.id === v; b.setAttribute("aria-checked", on); b.tabIndex = on ? 0 : -1; } };
  for (const [id, name, about] of list) {
    const b = el("button"); b.type = "button"; b.dataset.id = id; b.setAttribute("role", "radio");
    if (picture) b.append(picture(id));
    b.append(el("b", null, name), el("small", null, about)); b.onclick = () => { mark(id); run(id); }; d.append(b);
  }
  d.onkeydown = e => {
    const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key]; if (!step) return;
    e.preventDefault(); const all = [...d.children], to = all[(all.indexOf(document.activeElement) + step + all.length) % all.length]; to.focus(); to.click();
  };
  mark(value); return d;
}

/* --------------------------------------------------------- appearance */
const THEMES = [["dark", "Dark", "Sunset glows on near-black"], ["light", "Light", "Blue and purple dots on white"],
  ["contrast-dark", "High contrast dark", "White on black, no gradients"], ["contrast-light", "High contrast light", "Black on white, no gradients"]];
const FONTS = [["dyslexic", "OpenDyslexic"], ["windows", "Windows default"], ["verdana", "Verdana"], ["georgia", "Georgia"], ["mono", "Cascadia Mono"]];
const SCALES = [80, 90, 100, 110, 125, 150, 175];
const VOICES = [["default", "Default", "\u201cFixed. The tests pass now.\u201d"],
  ["professional", "Extra professional", "\u201cThe defect has been resolved, and all tests pass.\u201d"],
  ["playful", "Playful", "\u201cBug squashed! The tests are doing a happy dance.\u201d"],
  ["witty", "Witty", "\u201cThe bug has been shown the door. It did not take it well.\u201d"]];

/* Theme, font and size. In Haze Code's own window the window does the zooming, so the browser pane stays in place. */
function applyLook() {
  const s = S.data.settings, root = document.documentElement;
  if (root.dataset.theme !== s.theme) { root.dataset.theme = s.theme; Art.look(s.theme); }
  root.dataset.font = s.font;
  const bg = getComputedStyle(root).getPropertyValue("--bg").trim(), full = bg.length === 4 ? "#" + [...bg.slice(1)].map(c => c + c).join("") : bg;
  $('meta[name="theme-color"]').content = full;
  if (host) host.postMessage(["look", s.scale, full].join("\t")); else root.style.zoom = s.scale / 100;
}
function resize(step) {
  const s = S.data.settings, at = SCALES.indexOf(s.scale), to = step ? SCALES[Math.max(0, Math.min(SCALES.length - 1, (at < 0 ? 2 : at) + step))] : 100;
  if (to === s.scale) return;
  save({ scale: to }); applyLook();
  if ($("#settings").open && Set_.tab === "appearance") showSettings("appearance");
  if (!S.busy) { setStatus(`Size ${to}%`); setTimeout(() => { if (!S.busy) setStatus(""); }, 1500); }
}

/* -------------------------------------------------------------- pages */
const PAGES = {
  general() {
    const s = S.data.settings, steps = field("input", s.max_steps, "Steps"); steps.type = "number"; steps.min = 5; steps.max = 500;
    steps.onchange = async () => { await save({ max_steps: Math.round(+steps.value) || 60 }); steps.value = S.data.settings.max_steps; };
    return [h("General"),
      row("Permission for new sessions", "What a model may do without asking. Bypass can only be switched on inside a session.",
        select([["plan", "Plan"], ["ask", "Ask"], ["auto-edit", "Auto-edit"]], s.mode, v => save({ mode: v }))),
      row("Effort for new sessions", "How long a model thinks and how carefully it checks its work.",
        select(EFFORTS.map(e => [e, cap(e)]), s.effort, v => save({ effort: v }))),
      row("Steps per request", "It stops and checks in with you after this many.", steps),
    ];
  },
  appearance() {
    const s = S.data.settings, look = change => { save(change); applyLook(); };
    return [h("Theme"), choices("Theme", THEMES, s.theme, v => look({ theme: v }), id => { const d = el("div", "shot"); d.dataset.shot = id; return d; }),
      row("Font", "For everything except code.", select(FONTS, s.font, v => look({ font: v }))),
      row("Size", "Ctrl and plus or minus changes it from anywhere. Ctrl and 0 sets it back.", select(SCALES.map(n => [n, n + "%"]), s.scale, v => look({ scale: +v }))),
      row("Moving glows and flames", "They drift slowly while a model works. Turn this off for a still picture.", toggle(s.motion, "Moving glows and flames", v => { save({ motion: v }); Art.motion(v); })),
      h("Personality", "How the agent talks to you. Its code and its facts stay the same. Open sessions pick it up with your next message."),
      choices("Personality", VOICES, s.personality, v => save({ personality: v }))];
  },
  models: () => [h("Models"), engineRow(), fastRow(), modelList(), addModel()],
  instructions() {
    const s = S.data.settings, x = Set_.x, own = field("textarea", s.instructions, "For example: use TypeScript, keep answers short, never touch the config folder", "short");
    const sys = field("textarea", s.system_prompt || x.prompt, "System prompt", "mono"), state = el("span", "saved", s.system_prompt ? "Yours is in use" : "The built-in one is in use");
    return [h("Your instructions", "Every new session gets these, on top of the system prompt."), own,
      line(button("Save", async b => { await save({ instructions: own.value }); done(b); }, "btn primary")),
      h("System prompt", "What every model is told before your first message. A session keeps the one it started with, so changes show up in new sessions."), sys,
      el("p", "hint", "These are filled in for you: " + x.placeholders.map(p => `{${p}}`).join(" ") + ". Project notes (HAZE.md, AGENTS.md or CLAUDE.md) and your skills are added at the end."),
      line(button("Save", async b => { await save({ system_prompt: sys.value }); done(b); state.textContent = S.data.settings.system_prompt ? "Yours is in use" : "The built-in one is in use"; }, "btn primary"),
        sureButton("Back to the built-in one", "Replace yours?", async () => { await save({ system_prompt: "" }); showSettings("instructions"); }), state)];
  },
  mcp() {
    const x = Set_.x, list = el("div", "cards");
    for (const m of x.mcp) {
      const c = el("div", "card"), top = el("div", "card-top"), off = S.data.settings.mcp_off;
      top.append(el("span", "led " + ({ ready: "ready", error: "error" }[m.state] || "")), el("b", null, m.name),
        el("small", null, m.state === "ready" ? several(m.tools.length, "tool") : m.state === "error" ? "Didn't start" : m.on ? "Starts with your next message" : "Off"),
        toggle(m.on, m.name, async on => { await save({ mcp_off: on ? off.filter(n => n !== m.name) : [...off, m.name] }); x.mcp = (await api("/api/mcp/connect", {})).mcp; showSettings("mcp"); }));
      c.append(top, el("code", null, m.what));
      if (m.error) c.append(el("p", "why", m.error));
      if (m.tools.length) c.append(el("p", "hint", m.tools.join(", ")));
      c.append(line(m.state === "error" && button("Try again", async () => { x.mcp = (await api("/api/mcp/retry", { name: m.name })).mcp; showSettings("mcp"); }, "btn small"),
        sureButton("Remove", "Remove it?", async () => { x.mcp = (await api("/api/mcp/remove", { name: m.name })).mcp; showSettings("mcp"); })));
      list.append(c);
    }
    const text = field("textarea", "", '{ "mcpServers": { "name": { "command": "npx", "args": ["-y", "package-name"] } } }', "mono short");
    return [h("MCP servers", "They give models more tools: a database, your browser, an app you use. Every use asks you first, unless you allow a tool for good."), list,
      h("Add a server", "Paste the JSON from the server's instructions. A web server looks like { \"url\": \"https://...\" }."), text,
      el("p", "hint", "A server is a program that runs on your PC with your permissions. Only add ones you trust."),
      line(button("Add", async b => { b.textContent = "Starting it"; try { x.mcp = (await api("/api/mcp/add", { text: text.value })).mcp; showSettings("mcp"); } finally { b.textContent = "Add"; } }, "btn primary"))];
  },
  skills() {
    const x = Set_.x, root = S.snap ? S.snap.root : "", list = el("div", "cards"), again = r => { x.skills = r.skills; Set_.skill = null; showSettings("skills"); };
    if (Set_.skill) return skillForm(Set_.skill, again);
    for (const k of x.skills) {
      const off = S.data.settings.skills_off, c = el("div", "card"), top = el("div", "card-top");
      top.append(el("b", null, k.name), el("small", null, k.where === "project" ? "from this project" : ""),
        toggle(!off.includes(k.name), k.name, on => save({ skills_off: on ? S.data.settings.skills_off.filter(n => n !== k.name) : [...S.data.settings.skills_off, k.name] })));
      c.append(top, el("p", null, k.description || "No description, so models won't know when to use it."));
      if (k.where === "yours") c.append(line(button("Edit", async () => { Set_.skill = await api("/api/skills/read", { name: k.name, root }); showSettings("skills"); }, "btn small"),
        sureButton("Delete", "Delete it?", async () => again(await api("/api/skills/delete", { name: k.name, root })))));
      list.append(c);
    }
    if (!x.skills.length) list.append(el("p", "hint", "None yet. A skill can be as small as a checklist for how you like your websites built."));
    return [h("Skills", "Instructions for one kind of job. A model sees the names and opens one when it fits. You can also call one yourself: type / and its name."), list,
      line(button("New skill", () => { Set_.skill = { name: "", description: "", body: "" }; showSettings("skills"); }, "btn primary"),
        button("Import a folder", async () => again(await api("/api/skills/import", { root }))), button("Open skills folder", () => api("/api/skills/open", {})))];
  },
  hooks() {
    const x = Set_.x, list = el("div", "cards"), ways = el("div", "ways two"), send = async (what, h) => { x.hooks = (await api("/api/hooks/" + what, h)).hooks; Set_.hook = null; showSettings("hooks"); };
    if (Set_.hook) return hookForm(Set_.hook, k => send("save", k));
    for (const k of x.hooks) {
      const c = el("div", "card"), top = el("div", "card-top"), kind = HOOKS[k.when];
      top.append(el("b", null, kind.name), el("small", null, k.root ? "only in " + folderName(k.root) : "every project"), toggle(k.on, kind.name, on => send("save", { ...k, on }).catch(e => { showSettings("hooks"); complain(e.message); })));
      c.append(top);
      if (k.match) c.append(el("p", null, (k.command ? "For " : "Blocks ") + k.match));
      if (k.command) c.append(el("code", null, k.command));
      c.append(line(button("Edit", () => { Set_.hook = k; showSettings("hooks"); }, "btn small"), sureButton("Remove", "Remove it?", () => send("delete", { id: k.id }))));
      list.append(c);
    }
    for (const [when, kind] of Object.entries(HOOKS)) {
      const b = el("button"); b.append(el("b", null, kind.name), el("small", null, kind.about));
      b.onclick = () => { Set_.hook = { when, match: "", command: "", root: S.snap ? S.snap.root : "", on: true }; showSettings("hooks"); }; ways.append(b);
    }
    return [h("Hooks", "Commands of yours that run by themselves while a model works. You see each run in the chat."), x.hooks_error && el("p", "set-error", x.hooks_error), x.hooks.length && list,
      h("Add a hook"), ways, el("p", "hint", "A hook never asks first, not even in Ask mode. If it runs a project's own files, such as its tests, it also runs what a model wrote in them.")];
  },
};
function done(b) { const t = b.textContent; b.textContent = "Saved"; setTimeout(() => b.textContent = t, 1400); }

function skillForm(k, again) {
  const name = field("input", k.name, "Name, for example web-design"), when = field("input", k.description, "When should a model use it?"), body = field("textarea", k.body, "What it should know or do", "mono");
  name.disabled = !!k.name;
  return [h(k.name ? "Edit " + k.name : "New skill"), name, when, body,
    line(button("Save", async () => again(await api("/api/skills/save", { name: name.value, description: when.value, body: body.value, root: S.snap ? S.snap.root : "" })), "btn primary"),
      button("Cancel", () => { Set_.skill = null; showSettings("skills"); }))];
}

/* --------------------------------------------------------------- hooks */
const HOOKS = {
  "after-edit": { name: "After an edit", about: "Check or tidy the file that just changed", match: "Files", which: "Leave it empty for every file.", some: "*.py, src/*.js", command: "For example: python -m py_compile $env:HAZE_FILE",
    how: "$env:HAZE_FILE is the file that changed. If the command fails, the model sees why and can fix it." },
  "before-edit": { name: "Before an edit", about: "Keep some files as they are", match: "Files", which: "Names, endings or folders, with commas between them.", some: ".env, *.lock", command: "Leave this empty to block every edit to those files",
    how: "With a command, only a command that fails blocks the edit. $env:HAZE_FILE is the file. This covers a model's edits, but a command it runs could still change the file." },
  "before-command": { name: "Before a command", about: "Stop commands you don't want", match: "Commands with these words", which: "Put commas between them.", some: "git push, npm publish", command: "Leave this empty to block every command with those words",
    how: "With a command of your own, only one that fails blocks the model's. $env:HAZE_COMMAND is what it wants to run. This catches mistakes. It isn't a lock, because the same thing can be written in other ways." },
  finish: { name: "When it finishes", about: "Run your tests, for example", command: "For example: npm test",
    how: "It runs after a request that edited files or ran commands. If it fails, the model gets the output and up to 3 tries to fix it." },
};
const folderName = p => p.split(/[\\/]/).filter(Boolean).pop() || p;

function hookForm(k, run) {
  const kind = HOOKS[k.when], match = field("input", k.match, kind.some), command = field("textarea", k.command, kind.command, "mono short"), here = S.snap ? S.snap.root : "";
  const places = [["", "Every project"]]; for (const p of new Set([here, k.root])) if (p) places.push([p, "Only in " + folderName(p)]);
  const where = select(places, k.root, () => {}); where.setAttribute("aria-label", "Where"); match.setAttribute("aria-label", kind.match || "");
  return [h(kind.name, kind.about + "."), kind.match && row(kind.match, kind.which, match), row("Where", "", where), command, el("p", "hint", kind.how + " Commands are PowerShell and start in the project folder."),
    line(button("Save", () => run({ ...k, match: match.value, command: command.value, root: where.value }), "btn primary"), button("Cancel", () => { Set_.hook = null; showSettings("hooks"); }))];
}

/* ------------------------------------------------------------- models */
async function useModel(m) {
  await setSetting({ model: m.id });
  if (S.snap) S.data.settings.model = m.id;
  if (m.provider !== "api" && m.downloaded) await api("/api/engine/load", { model: m.id });
  renderEngine(); refreshSettings();
  const intro = $("#thread [data-intro]"); if (intro) { intro.remove(); sessionIntro(); }
  if (!S.snap) showEmpty();
}

function progress(job, key) {
  const d = el("div", "progress"), pct = job.total ? Math.min(100, Math.round(100 * job.done / job.total)) : 0, bar = el("div", "meter"), i = el("i"); i.style.width = pct + "%"; bar.append(i);
  d.append(bar, el("small", null, `${pct}% of ${(job.total / 1e9).toFixed(1)} GB` + (job.speed ? ` \u00b7 ${(job.speed / 1e6).toFixed(0)} MB/s` : "")),
    button("Cancel", async () => { await api("/api/download/cancel", { model: key }); await refreshState(); }, "link"));
  return d;
}

/* llama.cpp: only needed for models that run on this PC, so it is offered once there is one (or none at all yet) */
function engineRow() {
  const job = S.data.downloads.engine, local = S.data.models.some(m => m.provider !== "api");
  if (S.data.engine_installed && !(job && job.state === "running") || !local && S.data.models.length && !job) return null;
  const c = el("div", "card notice-card"); c.id = "engineRow";
  c.append(el("b", null, "Engine for local models"), el("p", null, "Models on this PC run on llama.cpp. It's downloaded once from its official page on GitHub. You don't need it for models with an API key."));
  if (job && job.state === "running") c.append(progress(job, "engine"));
  else c.append(line(button(`Download ${Set_.x.engine_mb} MB`, async () => { await api("/api/engine/install", {}); }, "btn primary")));
  if (job && job.error) c.append(el("p", "why", job.error));
  return c;
}

/* Basalt: a second engine that only RTX 50 cards can use, offered with the model made for it */
function fastRow() {
  const f = S.data.fast;
  if (!f) return null;
  const c = el("div", "card notice-card");
  c.append(el("b", null, "Your graphics card can run Qwen4 35B several times faster"),
    el("p", null, `Basalt is an engine made for RTX 50 cards. Haze Code downloads it from its page on GitHub, and ${f.name} from Hugging Face. Your other models stay as they are.`),
    line(button(`Download ${f.size_gb} GB`, async () => { await api("/api/engine/fast", {}); await refreshState(); showSettings("models"); }, "btn primary")));
  return c;
}

function modelList() {
  const list = el("div", "cards"), e = S.data.engine, chosen = currentModel(); list.id = "modelList";
  for (const m of S.data.models) {
    const c = el("div", "card" + (chosen && chosen.id === m.id ? " on" : "")), top = el("div", "card-top"), api_ = m.provider === "api", live = e.model === m.id, job = S.data.downloads[m.id];
    const waits = !m.downloaded && !job && S.data.waiting.includes(m.id);           // ticked in the installer, not its turn yet
    const k = n => n >= 1e6 ? n / 1e6 + "M" : Math.round(n / 1024) + "k";
    top.append(el("b", null, m.name), chosen && chosen.id === m.id ? el("span", "tag live", "In use") : "");
    const act = el("div", "acts end");
    if (!m.downloaded && !waits && !(job && job.state === "running")) act.append(m.repo ? button(`Download ${m.size_gb} GB`, () => api("/api/download", { model: m.id }), "btn small") : el("small", "why", "The file has moved or was deleted"));
    if (m.downloaded && (!chosen || chosen.id !== m.id)) act.append(button("Use", () => useModel(m), "btn small primary"));
    if (live && e.state === "ready") act.append(button("Unload", () => api("/api/engine/unload", {}), "btn small"));
    if (live && e.state === "loading") act.append(el("small", null, "Loading"));
    act.append(button("Edit", () => { Set_.edit = Set_.edit === m.id ? "" : m.id; refreshList(); }, "btn small"));
    top.append(act);
    c.append(top, el("small", "spec", [api_ ? (m.on_this_pc ? m.service + ", on this PC" : m.service + ", online") : m.params, m.quant, m.size_gb ? m.size_gb + " GB" : "", k(m.ctx) + " context",
      m.vision ? "sees images" : "", m.speed ? `about ${m.speed} tokens a second here` : ""].filter(Boolean).join(" \u00b7 ")));
    if (m.blurb) c.append(el("p", null, m.blurb));
    if (api_ && !m.has_key) c.append(el("p", "why", `${m.service} needs a ${m.service === "Claude plan" ? "token" : "key"}. Connect it again under Add a model.`));
    if (m.tools === false) c.append(el("p", "why", "This model wasn't made for using tools, so it may struggle to edit files and run commands."));
    if (job && job.state === "running") c.append(progress(job, m.id));
    if (waits) c.append(line(el("small", null, "Downloads next"), button("Cancel", async () => { await api("/api/download/cancel", { model: m.id }); await refreshState(); }, "link")));
    if (job && job.state === "error") c.append(el("p", "why", job.error));
    if (live && e.state === "error") c.append(el("p", "why", "It didn't load. The Engine tab in the side panel has the details."));
    if (Set_.edit === m.id) c.append(modelForm(m));
    list.append(c);
  }
  return list;
}
const refreshList = () => { const l = $("#modelList"); if (l) l.replaceWith(modelList()); };

function modelForm(m) {
  const f = el("div", "form"), name = field("input", m.name, "Name"), ctx = field("input", m.ctx, "Context, in tokens"), api_ = m.provider === "api";
  ctx.type = "number"; ctx.step = 1024; ctx.min = 4096; if (m.ctx_max) ctx.max = m.ctx_max;
  const remove = async files => { await api("/api/models/remove", { id: m.id, files }); Set_.edit = ""; await refreshState(); if (S.snap) S.snap = await api("/api/session/" + S.sid); renderEngine(); refreshList(); };
  f.append(row("Name", "", name), row("Context", (m.ctx_max ? `Up to ${m.ctx_max.toLocaleString()} tokens. ` : "") + (api_ ? "More context can cost more per message." : "More context takes more memory."), ctx));
  if (api_) { const see = toggle(m.vision, "Sees images", v => { m.vision = v; }); f.append(row("Sees images", "Turn this on if the model accepts pictures.", see)); }
  else f.append(el("small", "spec", m.path));
  f.append(line(button("Save", async () => { await api("/api/models/change", { id: m.id, name: name.value || m.name, ctx: Math.round(+ctx.value) || m.ctx, vision: m.vision }); Set_.edit = ""; await refreshState(); refreshList(); }, "btn small primary"),
    sureButton("Remove from the list", "Remove it?", () => remove(false)), m.own_file && m.downloaded && sureButton(`Delete the file (${m.size_gb} GB)`, "Delete for good?", () => remove(true))));
  return f;
}

/* ----------------------------------------------------------- add a model */
function addModel() {
  const d = el("div", "add"), ways = el("div", "ways"); d.id = "addModel";
  const way = (id, name, about, run) => { const b = el("button", Set_.add === id ? "on" : ""); b.append(el("b", null, name), el("small", null, about)); b.onclick = run || (() => { Set_.add = Set_.add === id ? "" : id; redrawAdd(); }); ways.append(b); };
  way("api", "Use an API key", "OpenAI, Claude, Gemini and others, your Claude plan, or a server of your own");
  way("hf", "Download a model", "From Hugging Face. It runs on this PC and stays private");
  way("file", "Pick a file", "A .gguf model you already have", async () => {
    try { complain(""); const r = await api("/api/models/pick", {}); if (r.model) { await refreshState(); showSettings("models"); renderEngine(); } } catch (e) { complain(e.message); }
  });
  d.append(h("Add a model"), ways);
  if (Set_.add === "api") d.append(apiForm());
  if (Set_.add === "hf") d.append(hfForm());
  return d;
}
const redrawAdd = () => { const a = $("#addModel"); if (a) a.replaceWith(addModel()); };

function apiForm() {
  const o = Set_.online, f = el("form", "form"), x = Set_.x;
  o.provider = o.provider || "openai";
  const p = x.providers.find(q => q.id === o.provider), plan = p.id === "claude", base = field("input", o.base, "Address, for example http://localhost:8000/v1");
  const key = field("input", "", plan ? (p.saved ? "Saved. Paste a new token to replace it" : "Claude token") : p.saved ? "Saved. Type a new key to replace it" : p.local ? "API key, if it needs one" : p.id === "custom" ? "API key, if it needs one" : p.name + " API key"); key.type = "password";
  f.append(row("Service", "", select(x.providers.map(q => [q.id, q.name]), o.provider, v => { Set_.online = { provider: v }; redrawAdd(); })));
  if (p.id === "custom") f.append(base);
  if (!p.local) f.append(key);
  const go = el("button", "btn primary", "Show its models"), say = el("p", "why");
  if (plan) f.append(el("p", "hint", "Uses your own Pro or Max plan instead of an API key. Paste your token here. A token from another PC of yours works too, without signing in on this one. No token yet? Get a token opens a window where you sign in to Claude and copy one. It lasts a year. Claude Code has to be installed."));
  f.append(el("p", "hint", p.local ? "It has to be running already. Nothing leaves this PC."
    : plan ? "The token is encrypted by Windows for your account and only given to Claude Code. Your messages and the files Claude reads go to Anthropic and count toward your plan's limits."
    : `The key is encrypted by Windows for your account and only ever sent to ${p.id === "custom" ? "that address" : p.name}. When you use one of its models, your messages and the files it reads go there too, and it may cost money.`),
    line(go, plan && button("Get a token", () => api("/api/models/claude-token", {}))), say);
  f.onsubmit = async e => {
    e.preventDefault(); go.disabled = true; go.textContent = "Connecting"; say.textContent = "";
    try {
      o.base = base.value; o.models = (await api("/api/models/connect", { provider: o.provider, base: o.base, key: key.value })).models;
      await loadExtras(true); redrawAdd(); await refreshState();
    } catch (err) { say.textContent = err.message; go.disabled = false; go.textContent = "Show its models"; }
  };
  if (o.models) {
    const search = field("input", "", `Search ${several(o.models.length, "model")}`), list = el("div", "pick");
    const draw = () => {
      list.innerHTML = "";
      const q = search.value.toLowerCase(), hits = o.models.filter(m => (m.name + " " + m.remote).toLowerCase().includes(q));
      for (const m of hits.slice(0, 60)) {
        const have = S.data.models.some(y => y.remote === m.remote && y.provider === "api"), r = el("div", "pick-row"), l = el("div");
        l.append(el("b", null, m.name), el("small", null, (m.about || m.remote) + (m.ctx ? ` \u00b7 ${Math.round(m.ctx / 1000)}k context` : "")));
        r.append(l, have ? el("small", null, "Added") : button("Add", async () => { await api("/api/models/add-api", { provider: o.provider, base: o.base, model: m }); await refreshState(); refreshList(); draw(); renderEngine(); }, "btn small"));
        list.append(r);
      }
      if (!hits.length) {                      // a server that doesn't list its models: add one by name
        list.append(el("p", "hint", o.models.length ? "Nothing matches." : "It didn't list any models. Type a model's exact name above to add it."));
        if (search.value.trim()) list.append(button(`Add "${search.value.trim()}"`, async () => { await api("/api/models/add-api", { provider: o.provider, base: o.base, model: { remote: search.value.trim(), thinking: true } }); await refreshState(); refreshList(); search.value = ""; draw(); }, "btn small"));
      }
    };
    search.oninput = draw; search.onkeydown = e => { if (e.key === "Enter") e.preventDefault(); };
    f.append(search, list); draw();
  }
  return f;
}

function hfForm() {
  const o = Set_.hf, f = el("form", "form"), q = field("input", o.query, "Search, or paste a Hugging Face link"), go = el("button", "btn primary", "Search"), say = el("p", "why"), list = el("div", "pick");
  const top = el("div", "folder-form"); top.append(q, go); f.append(top, el("p", "hint", "Models come in GGUF files of different sizes. Bigger is more accurate. One that fits on your GPU is many times faster."), say, list);
  const ask = async query => {
    o.query = query; go.disabled = true; go.textContent = "Looking"; say.textContent = "";
    try { Object.assign(o, { found: null, files: null, repo: "" }, await api("/api/models/find", { query })); redrawAdd(); }
    catch (e) { say.textContent = e.message; go.disabled = false; go.textContent = "Search"; }
  };
  f.onsubmit = e => { e.preventDefault(); if (q.value.trim()) ask(q.value.trim()); };
  for (const m of o.found || []) {
    const r = el("div", "pick-row"), l = el("div"), [who, ...name] = m.repo.split("/");
    l.append(el("b", null, name.join("/")), el("small", null, `${who} \u00b7 ${m.downloads.toLocaleString()} downloads`));
    r.append(l, button("Sizes", () => ask(m.repo), "btn small")); list.append(r);
  }
  if (o.found && !o.found.length) list.append(el("p", "hint", "Nothing found. Try the model's short name, like qwen or gemma."));
  if (o.files) list.append(el("p", "hint", o.repo));
  const fits = (o.files || []).filter(x => x.fit.startsWith("fits") && !/^B?F(16|32)/i.test(x.quant)), best = fits.sort((a, b) => b.size_gb - a.size_gb)[0];
  for (const x of best ? [best, ...o.files.filter(x => x !== best)] : o.files || []) {
    const r = el("div", "pick-row"), l = el("div"), good = x.fit.startsWith("fits");
    l.append(el("b", null, `${x.quant} \u00b7 ${x.size_gb} GB`), el("small", good ? "good" : "", x.fit[0].toUpperCase() + x.fit.slice(1) + (x === best ? ". The most accurate one that does" : "")));
    r.append(l, button("Download", async () => { await api("/api/models/get", { repo: o.repo, file: x.file }); Set_.add = ""; await refreshState(); showSettings("models"); renderEngine(); }, "btn small")); list.append(r);
  }
  return f;
}
