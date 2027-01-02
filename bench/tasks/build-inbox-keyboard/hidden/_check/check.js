const assert = require('node:assert/strict');
const { load, run } = require('./dom.js');

const SEED = [{ id: 'a1', text: 'alpha', done: false }, { id: 'b2', text: 'bravo', done: true },
  { id: 'c3', text: 'charlie', done: false }, { id: 'd4', text: 'delta', done: false }];
const start = (tasks = SEED) => load({ 'inbox.tasks': JSON.stringify(tasks) });
const lis = (p) => p.$$('#tasks li').filter((li) => p.visible(li));
const textOf = (li) => {
  const edit = li.querySelector('.edit-input');
  if (edit) return edit.value;
  return ['alpha', 'bravo', 'charlie', 'delta', 'echo', 'foxtrot'].filter((w) => li.textContent.toLowerCase().includes(w)).join('+') || li.textContent.trim();
};
const shown = (p) => lis(p).map(textOf);
const done = (p) => lis(p).filter((li) => li.querySelector('input[type=checkbox]').checked).map(textOf);
const sel = (p) => {
  const s = p.$$('#tasks [aria-selected="true"]').filter((li) => p.visible(li));
  assert.ok(s.length <= 1, 'more than one selected');
  return s[0] ? textOf(s[0]) : null;
};
async function press(p, ...keys) {
  for (const k of keys) {
    const a = p.doc.activeElement;
    if (a && a !== p.doc.body && a.matches('input:not([type=checkbox]), textarea')) a.blur();
    await p.key(k);
  }
}
async function ctrlZ(p) {
  (p.doc.activeElement || p.doc.body).dispatchEvent(new p.w.KeyboardEvent('keydown', { key: 'z', ctrlKey: true, bubbles: true, cancelable: true }));
  await new Promise((r) => setTimeout(r, 20));
}
const filter = (p, f) => p.click(p.$(`[data-filter="${f}"]`));
const left = (p) => p.$('#left').textContent.match(/(\d+)\s*left/)?.[1];
const edit = (p) => p.$('#tasks .edit-input');
const all = ['alpha', 'bravo', 'charlie', 'delta'];

run({
  async moves() {
    const p = await start();
    assert.equal(sel(p), 'alpha');
    await press(p, 'j'); assert.equal(sel(p), 'bravo');
    await press(p, 'ArrowDown'); assert.equal(sel(p), 'charlie');
    await press(p, 'k'); assert.equal(sel(p), 'bravo');
    await press(p, 'ArrowUp', 'ArrowUp', 'k'); assert.equal(sel(p), 'alpha');
    await press(p, 'j', 'j', 'j', 'j', 'j'); assert.equal(sel(p), 'delta');
  },
  async toggles() {
    let p = await start();
    await press(p, 'j', 'j', 'x');
    assert.deepEqual(done(p), ['bravo', 'charlie']);
    assert.equal(sel(p), 'charlie');
    p = await p.reload();
    assert.deepEqual(done(p), ['bravo', 'charlie']);
  },
  async deletes() {
    let p = await start();
    await press(p, 'j', 'd');
    assert.deepEqual(shown(p), ['alpha', 'charlie', 'delta']);
    assert.equal(sel(p), 'charlie');
    await press(p, 'j', 'Delete');
    assert.equal(sel(p), 'charlie');
    p = await p.reload();
    assert.deepEqual(shown(p), ['alpha', 'charlie']);
  },
  async filters() {
    const p = await start();
    await filter(p, 'active');
    assert.deepEqual(shown(p), ['alpha', 'charlie', 'delta']);
    assert.equal(p.$('[data-filter="active"]').getAttribute('aria-pressed'), 'true');
    assert.notEqual(p.$('[data-filter="all"]').getAttribute('aria-pressed'), 'true');
    await filter(p, 'done');
    assert.deepEqual(shown(p), ['bravo']);
    assert.equal(sel(p), 'bravo');
    await filter(p, 'all');
    assert.deepEqual(shown(p), all);
  },
  async filterPersists() {
    let p = await start();
    await filter(p, 'done');
    p = await p.reload();
    assert.deepEqual(shown(p), ['bravo']);
    assert.equal(p.$('[data-filter="done"]').getAttribute('aria-pressed'), 'true');
  },
  async selectionInFilter() {
    const p = await start();
    await filter(p, 'active');
    await press(p, 'j', 'x');
    assert.deepEqual(shown(p), ['alpha', 'delta']);
    assert.equal(sel(p), 'delta');
    await press(p, 'x');
    assert.equal(sel(p), 'alpha');
    await press(p, 'j', 'k');
    assert.equal(sel(p), 'alpha');
  },
  async editSaves() {
    let p = await start();
    await press(p, 'j', 'j', 'e');
    assert.ok(edit(p), 'no edit box');
    assert.equal(edit(p).value, 'charlie');
    assert.equal(p.doc.activeElement, edit(p), 'edit box not focused');
    await p.type(edit(p), 'echo');
    await p.key('Enter', edit(p));
    assert.ok(!edit(p));
    assert.deepEqual(shown(p), ['alpha', 'bravo', 'echo', 'delta']);
    p = await p.reload();
    assert.deepEqual(shown(p), ['alpha', 'bravo', 'echo', 'delta']);
  },
  async editCancelAndEmpty() {
    const p = await start();
    await press(p, 'e');
    await p.type(edit(p), 'echo');
    await p.key('Escape', edit(p));
    assert.ok(!edit(p));
    assert.deepEqual(shown(p), all);
    await press(p, 'e');
    await p.type(edit(p), '   ');
    await p.key('Enter', edit(p));
    assert.deepEqual(shown(p), all);
  },
  async undoDelete() {
    let p = await start();
    await press(p, 'j', 'd', 'u');
    assert.deepEqual(shown(p), all);
    assert.deepEqual(done(p), ['bravo']);
    p = await p.reload();
    assert.deepEqual(shown(p), all);
  },
  async undoMany() {
    const p = await start();
    await press(p, 'x', 'j', 'd', 'e');
    await p.type(edit(p), 'echo');
    await p.key('Enter', edit(p));
    await press(p, 'u');
    assert.deepEqual(shown(p), ['alpha', 'charlie', 'delta']);
    await ctrlZ(p);
    assert.deepEqual(shown(p), all);
    assert.deepEqual(done(p), ['alpha', 'bravo']);
    await press(p, 'u');
    assert.deepEqual(done(p), ['bravo']);
    await press(p, 'u', 'u');
    assert.deepEqual([shown(p), done(p)], [all, ['bravo']]);
  },
  async undoMouse() {
    const p = await start();
    await p.click(lis(p)[2].querySelector('.delete'));
    await p.click(lis(p)[0].querySelector('input[type=checkbox]'));
    assert.deepEqual([shown(p), done(p)], [['alpha', 'bravo', 'delta'], ['alpha', 'bravo']]);
    await press(p, 'u', 'u');
    assert.deepEqual([shown(p), done(p)], [all, ['bravo']]);
  },
  async clearDone() {
    const p = await start();
    await press(p, 'j', 'j', 'x');
    await p.click(p.$('#clear-done'));
    assert.deepEqual(shown(p), ['alpha', 'delta']);
    await press(p, 'u');
    assert.deepEqual(shown(p), all);
    assert.deepEqual(done(p), ['bravo', 'charlie']);
  },
  async counter() {
    const p = await start();
    assert.equal(left(p), '3');
    await press(p, 'x');
    assert.equal(left(p), '2');
    await filter(p, 'done');
    assert.equal(left(p), '2');
  },
  async emptyState() {
    const p = await start([{ id: 'a1', text: 'alpha', done: false }]);
    assert.ok(!p.visible(p.$('#empty')));
    await filter(p, 'done');
    assert.ok(p.visible(p.$('#empty')));
    await filter(p, 'all');
    await press(p, 'd');
    assert.ok(p.visible(p.$('#empty')));
    await press(p, 'j', 'k', 'x', 'd', 'u');
    assert.deepEqual([shown(p), p.visible(p.$('#empty')), sel(p)], [['alpha'], false, 'alpha']);
  },
  async newTaskKey() {
    const p = await start();
    const notPrevented = await p.key('n', p.doc.body);
    assert.equal(p.doc.activeElement, p.$('#new-task'));
    assert.equal(notPrevented, false, 'the n would be typed into the box');
  },
  async ignoredWhileTyping() {
    const p = await start();
    await press(p, 'j');
    const box = p.$('#new-task');
    box.focus();
    for (const k of ['x', 'd', 'j', 'e', 'u', 'n', 'Delete']) assert.equal(await p.key(k, box), true, `${k} swallowed`);
    assert.deepEqual([shown(p), done(p), sel(p)], [all, ['bravo'], 'bravo']);
    assert.ok(!edit(p));
    await press(p, 'e');
    const e = edit(p);
    for (const k of ['x', 'd', 'j']) await p.key(k, e);
    assert.deepEqual([shown(p).length, done(p).length, edit(p) !== null], [4, 1, true]);
  },
  async addStillWorks() {
    const p = await start([]);
    await p.type(p.$('#new-task'), 'foxtrot');
    p.$('#add-form').requestSubmit();
    await new Promise((r) => setTimeout(r, 20));
    assert.deepEqual([shown(p), sel(p), left(p)], [['foxtrot'], 'foxtrot', '1']);
  },
});
