const assert = require('node:assert/strict');
const { load, run } = require('./dom.js');

const named = (page, attr, name) => page.$$(`[data-${attr}]:not(input):not(label)`).find((e) => e.getAttribute(`data-${attr}`) === name);
const money = (el) => {
  assert.ok(el, 'amount element missing');
  const m = el.textContent.replace(/,/g, '').match(/\d+\.\d\d(?!\d)/);
  assert.ok(m, `no 2-decimal amount in "${el.textContent}"`);
  return Math.round(Number(m[0]) * 100);
};
const total = (page, name) => money(named(page, 'total', name));
const grand = (page) => money(page.$('#grand-total'));
const people = (page) => page.$$('[data-person]:not(input):not(label)').map((e) => e.getAttribute('data-person'));
const items = (page) => page.$$('[data-item]').map((e) => e.getAttribute('data-item'));
const box = (page, name) => page.$$('#item-people input[type=checkbox]').find((b) => b.value === name);
const errorText = (page) => page.$('#error').textContent.trim();

async function addPerson(page, name) {
  await page.type(page.$('#person-name'), name);
  await page.click(page.$('#add-person'));
}
async function addItem(page, name, price, who) {
  for (const b of page.$$('#item-people input[type=checkbox]')) {
    const want = !who || who.includes(b.value);
    if (b.checked !== want) await page.click(b);
  }
  await page.type(page.$('#item-name'), name);
  await page.type(page.$('#item-price'), price);
  await page.click(page.$('#add-item'));
}
async function table(...names) {
  const page = await load();
  for (const n of names) await addPerson(page, n);
  return page;
}
async function tip(page, value) { await page.type(page.$('#tip'), value); }

run({
  async addPeople() {
    const p = await table('Ana', 'Bo');
    assert.deepEqual(people(p), ['Ana', 'Bo']);
  },
  async enterAdds() {
    const p = await load();
    const input = p.$('#person-name');
    await p.type(input, 'Ana');
    await p.key('Enter', input);
    if (!people(p).length && input.form) { input.form.requestSubmit(); }
    assert.deepEqual(people(p), ['Ana']);
  },
  async rejectsBadNames() {
    const p = await table('Ana');
    await addPerson(p, 'aNA');
    assert.ok(errorText(p), 'no message for duplicate');
    await addPerson(p, '   ');
    assert.deepEqual(people(p), ['Ana']);
    assert.ok(errorText(p));
  },
  async emptyHint() {
    const p = await load();
    assert.ok(p.visible(p.$('#empty')));
    await addPerson(p, 'Ana');
    assert.ok(!p.visible(p.$('#empty')));
    await p.click(named(p, 'person', 'Ana').querySelector('[data-remove]'));
    assert.ok(p.visible(p.$('#empty')));
  },
  async checkboxesDefaultOn() {
    const p = await table('Ana', 'Bo');
    assert.ok(box(p, 'Ana').checked && box(p, 'Bo').checked);
    assert.equal(p.$('#tip').value, '15');
  },
  async itemListedAndDefaultTip() {
    const p = await table('Ana', 'Bo');
    await addItem(p, 'Pizza', '20');
    assert.deepEqual(items(p), ['Pizza']);
    assert.deepEqual([grand(p), total(p, 'Ana'), total(p, 'Bo')], [2300, 1150, 1150]);
  },
  async subsetSplit() {
    const p = await table('Ana', 'Bo', 'Cy');
    await tip(p, '0');
    await addItem(p, 'Wine', '30', ['Ana', 'Bo']);
    await addItem(p, 'Cake', '6', ['Cy']);
    assert.deepEqual(['Ana', 'Bo', 'Cy'].map((n) => total(p, n)), [1500, 1500, 600]);
  },
  async tipLive() {
    const p = await table('Ana', 'Bo');
    await addItem(p, 'Pizza', '20', ['Ana']);
    await tip(p, '50');
    assert.deepEqual([grand(p), total(p, 'Ana'), total(p, 'Bo')], [3000, 3000, 0]);
  },
  async addsUpThirds() {
    const p = await table('Ana', 'Bo', 'Cy');
    await tip(p, '0');
    await addItem(p, 'Pizza', '10');
    const got = ['Ana', 'Bo', 'Cy'].map((n) => total(p, n));
    assert.equal(grand(p), 1000);
    assert.equal(got[0] + got[1] + got[2], 1000);
    assert.ok(got.every((c) => c === 333 || c === 334));
  },
  async addsUpMixed() {
    const p = await table('Ana', 'Bo', 'Cy', 'Di', 'Ed', 'Fi', 'Gu');
    await tip(p, '18');
    await addItem(p, 'A', '10');
    await addItem(p, 'B', '0.07', ['Ana', 'Bo']);
    await addItem(p, 'C', '23.45', ['Cy', 'Di', 'Ed']);
    const exact = [1000 / 7 + 3.5, 1000 / 7 + 3.5, 1000 / 7 + 2345 / 3, 1000 / 7 + 2345 / 3, 1000 / 7 + 2345 / 3, 1000 / 7, 1000 / 7].map((c) => c * 1.18);
    const got = ['Ana', 'Bo', 'Cy', 'Di', 'Ed', 'Fi', 'Gu'].map((n) => total(p, n));
    assert.equal(grand(p), 3955);
    assert.equal(got.reduce((a, b) => a + b), 3955);
    got.forEach((c, i) => assert.ok(Math.abs(c - exact[i]) <= 1.0001, `${c} vs ${exact[i]}`));
  },
  async rejectsBadPrice() {
    const p = await table('Ana');
    for (const price of ['0', '-4', 'abc', '']) {
      await addItem(p, 'X', price);
      assert.deepEqual(items(p), []);
      assert.ok(errorText(p), `no message for "${price}"`);
    }
  },
  async rejectsNobody() {
    const p = await table('Ana', 'Bo');
    await addItem(p, 'X', '5', []);
    assert.deepEqual(items(p), []);
    assert.ok(errorText(p));
  },
  async removeItem() {
    const p = await table('Ana');
    await tip(p, '0');
    await addItem(p, 'A', '5');
    await addItem(p, 'B', '7');
    await p.click(named(p, 'item', 'A').querySelector('[data-remove]'));
    assert.deepEqual([items(p), grand(p), total(p, 'Ana')], [['B'], 700, 700]);
  },
  async removePersonResplits() {
    const p = await table('Ana', 'Bo', 'Cy');
    await tip(p, '0');
    await addItem(p, 'Shared', '30');
    await p.click(named(p, 'person', 'Cy').querySelector('[data-remove]'));
    assert.deepEqual(people(p), ['Ana', 'Bo']);
    assert.deepEqual([total(p, 'Ana'), total(p, 'Bo'), grand(p)], [1500, 1500, 3000]);
    assert.ok(!box(p, 'Cy'));
  },
  async removePersonDropsOrphans() {
    const p = await table('Ana', 'Bo');
    await tip(p, '0');
    await addItem(p, 'Solo', '9', ['Bo']);
    await addItem(p, 'Both', '4');
    await p.click(named(p, 'person', 'Bo').querySelector('[data-remove]'));
    assert.deepEqual([items(p), grand(p)], [['Both'], 400]);
  },
  async persists() {
    let p = await table('Ana', 'Bo');
    await tip(p, '10');
    await addItem(p, 'Soup', '8', ['Bo']);
    p = await p.reload();
    assert.deepEqual([people(p), items(p), p.$('#tip').value], [['Ana', 'Bo'], ['Soup'], '10']);
    assert.deepEqual([total(p, 'Bo'), grand(p)], [880, 880]);
    assert.ok(box(p, 'Ana') && box(p, 'Bo'), 'checkboxes missing after reload');
  },
  async namesAreText() {
    const p = await table('<img src=x>');
    await addItem(p, '<b>tea</b>', '3');
    assert.deepEqual(people(p), ['<img src=x>']);
    assert.deepEqual(items(p), ['<b>tea</b>']);
    assert.equal(p.$$('img, b').length, 0);
  },
  async zeroTipAfterClearingBox() {
    const p = await table('Ana');
    await addItem(p, 'A', '12.34');
    await tip(p, '0');
    assert.deepEqual([grand(p), total(p, 'Ana')], [1234, 1234]);
    await tip(p, '100');
    assert.deepEqual([grand(p), total(p, 'Ana')], [2468, 2468]);
  },
});
