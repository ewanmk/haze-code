const assert = require('node:assert/strict');
const { load, run } = require('./dom.js');

const ALL = ['chili', 'friedrice', 'greek', 'soup', 'roast', 'dal', 'shak', 'aglio']; // by title
const cards = (p) => p.$$('article[data-id]').filter((c) => p.visible(c)).map((c) => c.dataset.id);
const card = (p, id) => p.$(`article[data-id="${id}"]`);
const same = (p, ids) => assert.deepEqual(cards(p), ALL.filter((i) => ids.includes(i)));
const search = (p, q) => p.type(p.$('#search'), q, 300);
const tag = (p, t) => p.click(p.$(`#tags [data-tag="${t}"]`));
const time = (p, v) => p.type(p.$('#max-time'), v);
const fav = (p, id) => p.click(card(p, id)?.querySelector('[data-fav]'));
const favsOnly = (p) => p.click(p.$('#favs-only'));
const count = (p) => p.$('#count').textContent.replace(/\s+/g, ' ').match(/Showing (\d+) of (\d+)/)?.slice(1).map(Number);

run({
  async searchTitle() {
    const p = await load();
    await search(p, 'SOUP');
    same(p, ['soup']);
    await search(p, '');
    same(p, ALL);
  },
  async searchIngredient() {
    const p = await load();
    await search(p, 'cumin');
    same(p, ['chili', 'dal', 'shak']);
  },
  async tagButtons() {
    const p = await load();
    const tags = p.$$('#tags [data-tag]').map((b) => b.dataset.tag).sort();
    assert.deepEqual(tags, ['batch', 'cheap', 'quick', 'vegan', 'vegetarian']);
    await tag(p, 'vegan');
    assert.equal(p.$('#tags [data-tag="vegan"]').getAttribute('aria-pressed'), 'true');
    same(p, ['chili', 'dal', 'aglio']);
    await tag(p, 'vegan');
    assert.equal(p.$('#tags [data-tag="vegan"]').getAttribute('aria-pressed'), 'false');
    same(p, ALL);
  },
  async tagsAreAnd() {
    const p = await load();
    await tag(p, 'vegan');
    await tag(p, 'cheap');
    same(p, ['dal', 'aglio']);
  },
  async maxTime() {
    const p = await load();
    await time(p, '15');
    same(p, ['friedrice', 'greek', 'aglio']);
    await time(p, '60');
    same(p, ALL.filter((i) => i !== 'roast'));
    await time(p, '');
    same(p, ALL);
  },
  async combined() {
    const p = await load();
    await search(p, 'onion');
    await tag(p, 'cheap');
    await time(p, '30');
    same(p, ['dal', 'shak']);
    await tag(p, 'vegan');
    same(p, ['dal']);
  },
  async favouriteToTop() {
    const p = await load();
    await fav(p, 'shak');
    await fav(p, 'dal');
    assert.deepEqual(cards(p), ['dal', 'shak', ...ALL.filter((i) => i !== 'dal' && i !== 'shak')]);
    assert.equal(card(p, 'dal').querySelector('[data-fav]').getAttribute('aria-pressed'), 'true');
    await fav(p, 'dal');
    assert.equal(cards(p)[0], 'shak');
    assert.equal(card(p, 'dal').querySelector('[data-fav]').getAttribute('aria-pressed'), 'false');
  },
  async favsOnly() {
    const p = await load();
    await fav(p, 'greek');
    await fav(p, 'roast');
    await favsOnly(p);
    same(p, ['greek', 'roast']);
    await time(p, '30');
    same(p, ['greek']);
    await fav(p, 'greek');
    same(p, []);
  },
  async counter() {
    const p = await load();
    assert.deepEqual(count(p), [8, 8]);
    await tag(p, 'batch');
    assert.deepEqual(count(p), [3, 8]);
    await search(p, 'zzz');
    assert.deepEqual(count(p), [0, 8]);
  },
  async noResults() {
    const p = await load();
    assert.ok(!p.visible(p.$('#no-results')));
    await search(p, 'zzz');
    assert.ok(p.visible(p.$('#no-results')));
    assert.ok(p.$('#no-results').contains(p.$('#clear-filters')));
    await search(p, 'dal');
    assert.ok(!p.visible(p.$('#no-results')));
  },
  async clearFilters() {
    const p = await load();
    await fav(p, 'roast');
    await favsOnly(p);
    await tag(p, 'vegan');
    await time(p, '15');
    await search(p, 'zzz');
    await p.click(p.$('#clear-filters'));
    assert.deepEqual(cards(p), ['roast', ...ALL.filter((i) => i !== 'roast')]);
    assert.deepEqual([p.$('#search').value, p.$('#max-time').value, p.$('#favs-only').checked], ['', '', false]);
    assert.equal(p.$$('#tags [aria-pressed="true"]').length, 0);
    await search(p, 'a');
    assert.ok(cards(p).length > 1, 'old filters came back');
  },
  async slashFocuses() {
    const p = await load();
    const notPrevented = await p.key('/', p.doc.body);
    assert.equal(p.doc.activeElement, p.$('#search'));
    assert.equal(notPrevented, false, 'the slash would be typed into the box');
    assert.equal(await p.key('/'), true, 'slash cannot be typed in the search box');
  },
  async escapeClears() {
    const p = await load();
    await search(p, 'soup');
    await p.key('Escape', p.$('#search'));
    await new Promise((r) => setTimeout(r, 300));
    assert.equal(p.$('#search').value, '');
    same(p, ALL);
  },
  async favouritesPersist() {
    let p = await load();
    await fav(p, 'soup');
    p = await p.reload();
    assert.equal(cards(p)[0], 'soup');
    assert.equal(card(p, 'soup').querySelector('[data-fav]').getAttribute('aria-pressed'), 'true');
  },
  async filtersPersist() {
    let p = await load();
    await fav(p, 'dal');
    await search(p, 'onion');
    await tag(p, 'cheap');
    await time(p, '30');
    await favsOnly(p);
    p = await p.reload();
    same(p, ['dal']);
    assert.deepEqual([p.$('#search').value, p.$('#max-time').value, p.$('#favs-only').checked], ['onion', '30', true]);
    assert.equal(p.$('#tags [data-tag="cheap"]').getAttribute('aria-pressed'), 'true');
  },
  async openStaysOpen() {
    const p = await load();
    await p.click(card(p, 'dal').querySelector('[data-toggle]'));
    await search(p, 'lentil');
    await fav(p, 'dal');
    await search(p, '');
    assert.ok(p.visible(card(p, 'dal').querySelector('ul')));
    assert.ok(!p.visible(card(p, 'soup').querySelector('ul')));
    await p.click(card(p, 'dal').querySelector('[data-toggle]'));
    assert.ok(!p.visible(card(p, 'dal').querySelector('ul')), 'toggle broken');
  },
});
