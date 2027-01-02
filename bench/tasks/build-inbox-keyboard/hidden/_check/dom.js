// Small jsdom harness for the page checks.
const fs = require('node:fs');
const path = require('node:path');
const { JSDOM, VirtualConsole } = require('jsdom');

function source() {
  let html = fs.readFileSync('index.html', 'utf8');
  const atEnd = [];
  html = html.replace(/<script\b([^>]*?)\ssrc\s*=\s*["'](?!https?:|\/\/)([^"']+)["']([^>]*)>\s*<\/script>/gi, (_, a, src, b) => {
    const code = '<script>' + fs.readFileSync(path.join('.', src), 'utf8').replace(/<\/script/gi, '<\\/script') + '</script>';
    if (!/\bdefer\b|type\s*=\s*["']module/i.test(a + b)) return code;
    atEnd.push(code);
    return '';
  });
  return atEnd.length ? html.replace(/<\/body>|$/i, (m) => atEnd.join('') + m) : html;
}

const sleep = (ms = 20) => new Promise((r) => setTimeout(r, ms));

async function load(storage = {}) {
  const dom = new JSDOM(source(), {
    url: 'http://localhost/', runScripts: 'dangerously', pretendToBeVisual: true, virtualConsole: new VirtualConsole(),
    beforeParse(w) {
      for (const [k, v] of Object.entries(storage)) w.localStorage.setItem(k, v);
      w.Element.prototype.scrollIntoView = () => {};
      w.matchMedia = () => ({ matches: false, addEventListener() {}, addListener() {} });
      w.alert = () => {};
      w.confirm = () => true;
    },
  });
  const w = dom.window;
  const doc = w.document;
  if (doc.readyState !== 'complete') await Promise.race([new Promise((r) => w.addEventListener('load', r)), sleep(500)]);
  await sleep();

  const page = {
    w, doc,
    $: (s) => doc.querySelector(s),
    $$: (s) => [...doc.querySelectorAll(s)],
    visible(el) {
      if (!el || !el.isConnected) return false;
      for (let e = el; e && e.nodeType === 1; e = e.parentElement) {
        if (e.hidden || w.getComputedStyle(e).display === 'none') return false;
      }
      return true;
    },
    async click(el) {
      if (!el) throw new Error('element to click not found');
      el.focus?.();
      el.click();
      await sleep();
    },
    async type(el, value, wait = 20) {
      if (!el) throw new Error('input not found');
      el.focus();
      el.value = value;
      el.dispatchEvent(new w.Event('input', { bubbles: true }));
      el.dispatchEvent(new w.Event('change', { bubbles: true }));
      await sleep(wait);
    },
    // Fires a key where the user's focus is (or on `el`). Returns false if the page called preventDefault.
    async key(k, el) {
      const target = el || doc.activeElement || doc.body;
      const opts = { key: k, bubbles: true, cancelable: true };
      const ok = target.dispatchEvent(new w.KeyboardEvent('keydown', opts));
      if (ok && k === 'Enter') target.dispatchEvent(new w.KeyboardEvent('keypress', opts));
      target.dispatchEvent(new w.KeyboardEvent('keyup', opts));
      await sleep();
      return ok;
    },
    async reload() {
      w.dispatchEvent(new w.Event('beforeunload'));
      w.dispatchEvent(new w.Event('pagehide'));
      const saved = {};
      for (let i = 0; i < w.localStorage.length; i++) saved[w.localStorage.key(i)] = w.localStorage.getItem(w.localStorage.key(i));
      return load(saved);
    },
  };
  return page;
}

async function run(tests) {
  for (const [name, fn] of Object.entries(tests)) {
    let timer;
    try {
      await Promise.race([fn(), new Promise((_, no) => { timer = setTimeout(() => no(new Error('timeout')), 3000); })]);
      console.log(`PASS ${name}`);
    } catch (e) {
      console.log(`FAIL ${name}: ${String(e && e.message).slice(0, 200)}`);
    }
    clearTimeout(timer);
  }
  process.exit(0);
}

module.exports = { load, run, sleep };
