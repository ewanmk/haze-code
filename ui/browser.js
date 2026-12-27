"use strict";
/* The browser pane. The page inside it is a second web view that the window (scripts/window.cs) lays over
   #paneSpot, so this file only says where it goes, passes requests on, and shows the address. */
const Pane = { url: "", title: "", log: [], asked: new Map(), made: false, shown: "" };
const tell = (...parts) => host && host.postMessage(["pane", ...parts].join("\t"));

/* Keep the web view exactly over its spot. It floats above this page, so it hides while a dialog is open. */
function placePane() {
  if (!host) return;
  const spot = $("#paneSpot"), r = spot.getBoundingClientRect();
  const see = Pane.made && r.width > 40 && r.height > 40 && !document.querySelector("dialog[open]");
  const k = devicePixelRatio, where = see ? [r.left * k, r.top * k, r.width * k, r.height * k].map(Math.round).join(" ") : "";
  if (where === Pane.shown) return;
  Pane.shown = where;
  if (see) tell("place", where); else tell("hide");
}
new ResizeObserver(placePane).observe($("#paneSpot"));
addEventListener("resize", placePane);
for (const d of document.querySelectorAll("dialog")) new MutationObserver(placePane).observe(d, { attributes: true, attributeFilter: ["open"] });
if (!host) $("#paneNote p").textContent = "The browser works in Haze Code's own window. This page is open in a normal browser.";

function showPane() { Pane.made = true; showTab("browser"); placePane(); }

/* one command in the browser's DevTools protocol; the answer comes back as a message from the window */
function cdp(method, params = {}) {
  if (!host) return Promise.reject(new Error("The browser pane only works in Haze Code's own window."));
  const id = Math.random().toString(36).slice(2, 10);
  return new Promise((ok, no) => { Pane.asked.set(id, { ok, no }); tell("cdp", id, method, JSON.stringify(params)); });
}

function goTo(text) {
  let url = text.trim();
  if (!url) return;
  if (/^(localhost|127\.0\.0\.1|\[::1\])([:/]|$)/i.test(url)) url = "http://" + url;
  else if (/^:?\d{2,5}(\/|$)/.test(url)) url = "http://localhost:" + url.replace(/^:/, "");
  else if (/^[a-z]:[\\/]/i.test(url)) url = "file:///" + url.replace(/\\/g, "/");
  else if (!/^(https?|file):\/\//i.test(url)) url = "https://" + url;
  showPane(); $("#addressInput").value = url;
  cdp("Page.navigate", { url: encodeURI(decodeURI(url)) }).then(r => { if (r.errorText) setStatus("That page didn't open"); }).catch(e => setStatus(e.message));
}
$("#address").onsubmit = e => { e.preventDefault(); goTo($("#addressInput").value); $("#addressInput").blur(); };
$("#addressInput").onfocus = e => e.target.select();
for (const b of $("#address").querySelectorAll("[data-go]")) b.onclick = () => {
  if (b.dataset.go !== "outside") tell(b.dataset.go);
  else if (/^https?:/.test(Pane.url)) api("/api/open-url", { url: Pane.url });
};

/* the model wants something from the pane (haze/browser.py) */
async function browserAsked(ev) {
  let answer;
  try {
    let result = null;
    if (ev.do === "show") { showPane(); await new Promise(r => setTimeout(r, 60)); }
    else if (ev.do === "where") result = Pane.url;
    else if (ev.do === "log") result = Pane.log;
    else result = await cdp(ev.method, ev.params);
    answer = { id: ev.id, result };
  } catch (e) { answer = { id: ev.id, error: e.message }; }
  api("/api/browser", answer);
}

const shownValue = a => a.value !== undefined ? String(a.value) : a.description || (a.preview ? JSON.stringify(a.preview.properties?.map(p => p.name + ": " + p.value)) : a.type);
function logged(ev, d) {
  if (ev === "Runtime.consoleAPICalled") return { level: { warning: "warn" }[d.type] || d.type, text: d.args.map(shownValue).join(" ") };
  if (ev === "Runtime.exceptionThrown") return { level: "error", text: d.exceptionDetails.exception?.description || d.exceptionDetails.text };
  return { level: d.entry.level === "warning" ? "warn" : d.entry.level, text: d.entry.text + (d.entry.url ? " " + d.entry.url : "") };
}

if (host) host.addEventListener("message", e => {
  const m = e.data;
  if (m.closing) return leaving();
  if (m.pane === "reply") {
    const a = Pane.asked.get(m.id); Pane.asked.delete(m.id);
    if (a) m.error ? a.no(new Error(m.error)) : a.ok(m.result);
  } else if (m.pane === "at") {
    Object.assign(Pane, { url: m.url === "about:blank" ? "" : m.url, title: m.title });
    if (document.activeElement !== $("#addressInput")) $("#addressInput").value = Pane.url;
    $('[data-go="back"]').disabled = !m.back; $('[data-go="forward"]').disabled = !m.forward;
    $("#paneNote").hidden = !!Pane.url;
  } else if (m.pane === "loading") {
    $("#address").classList.toggle("loading", m.on);
    if (m.on) Pane.log = [];
  } else if (m.pane === "log") {
    const x = logged(m.event, m.data);
    if (/\/favicon\.ico$/.test(x.text)) return;                       // every page without an icon; not worth a model's time
    Pane.log.push(x); if (Pane.log.length > 200) Pane.log.shift();
  }
});

/* The window is about to close. Usually it just does; a running task gets a say first. */
async function leaving() {
  const late = new Promise(ok => setTimeout(ok, 800));                  // never keep the window open for a slow answer
  const fresh = await Promise.race([api("/api/state").catch(() => null), late]);
  if (fresh) S.data = fresh;
  const working = S.busy || (S.data && S.data.sessions.some(s => s.busy));
  if (!working) return host.postMessage("quit");
  if (!$("#closing").open) $("#closing").showModal();
}
for (const b of document.querySelectorAll("[data-close-how]")) b.onclick = async () => {
  $("#closing").close(b.dataset.closeHow);
  if (b.dataset.closeHow === "stop") await Promise.allSettled(S.data.sessions.filter(s => s.busy || s.id === S.sid && S.busy).map(s => api(`/api/session/${s.id}/stop`, {})));
  if (b.dataset.closeHow !== "stay") host.postMessage("quit");
};
$("#closing").addEventListener("close", () => { if (!["finish", "stop"].includes($("#closing").returnValue)) host.postMessage("stay"); });
