const assert = require('node:assert/strict');
const path = require('node:path');
const { createCache } = require(path.resolve('cache.js'));

const clock = () => { const c = { t: 1000 }; c.now = () => c.t; return c; };
const spy = () => { const calls = []; return { calls, fn: (...a) => calls.push(a) }; };
const tests = {
  basics() {
    const c = createCache();
    const obj = {};
    for (const [k, v] of [['a', 0], ['b', false], ['c', null], ['d', ''], [obj, 5], [1, 'n']]) c.set(k, v);
    assert.deepEqual([c.get('a'), c.get('b'), c.get('c'), c.get('d'), c.get(obj), c.get(1), c.get('1'), c.get({})],
      [0, false, null, '', 5, 'n', undefined, undefined]);
    assert.ok(c.has('a') && c.has('c') && !c.has('zz'));
    assert.equal(c.size, 6);
  },
  badMax() {
    for (const max of [0, -1, 1.5, '3']) assert.throws(() => createCache({ max }));
    createCache({ max: 1 });
  },
  lru() {
    const c = createCache({ max: 2 });
    c.set('a', 1); c.set('b', 2); c.set('c', 3);
    assert.deepEqual([c.has('a'), c.has('b'), c.has('c'), c.size], [false, true, true, 2]);
  },
  getRefreshes() {
    const c = createCache({ max: 2 });
    c.set('a', 1); c.set('b', 2); c.get('a'); c.set('c', 3);
    assert.deepEqual([c.has('a'), c.has('b')], [true, false]);
  },
  hasDoesNotRefresh() {
    const c = createCache({ max: 2 });
    c.set('a', 1); c.set('b', 2); c.has('a'); c.keys(); c.set('c', 3);
    assert.deepEqual([c.has('a'), c.has('b')], [false, true]);
  },
  overwrite() {
    const c = createCache({ max: 2 });
    c.set('a', 1); c.set('b', 2); c.set('a', 10);
    assert.equal(c.size, 2);
    c.set('c', 3);
    assert.deepEqual([c.get('a'), c.has('b')], [10, false]);
  },
  expiry() {
    const k = clock();
    const c = createCache({ ttl: 100, now: k.now });
    c.set('a', 1);
    k.t += 99; assert.equal(c.get('a'), 1);
    k.t += 1; assert.equal(c.get('a'), undefined); assert.equal(c.has('a'), false);
  },
  perEntryTtl() {
    const k = clock();
    const c = createCache({ ttl: 100, now: k.now });
    c.set('short', 1, { ttl: 10 }); c.set('forever', 2, { ttl: 0 }); c.set('long', 3, { ttl: 500 }); c.set('def', 4);
    k.t += 200;
    assert.deepEqual(['short', 'forever', 'long', 'def'].map((x) => c.has(x)), [false, true, true, false]);
  },
  sizeAndKeys() {
    const k = clock();
    const c = createCache({ now: k.now });
    c.set('a', 1); c.set('b', 2, { ttl: 5 }); c.set('c', 3); c.get('a');
    assert.deepEqual(c.keys(), ['a', 'c', 'b']);
    k.t += 5;
    assert.equal(c.size, 2);
    assert.deepEqual(c.keys(), ['a', 'c']);
  },
  expiredGoFirst() {
    const k = clock();
    const s = spy();
    const c = createCache({ max: 2, now: k.now, onEvict: s.fn });
    c.set('old', 1); c.set('brief', 2, { ttl: 5 });
    k.t += 10;
    c.set('new', 3);
    assert.deepEqual([c.has('old'), c.has('new')], [true, true]);
    assert.deepEqual(s.calls, [['brief', 2, 'expired']]);
  },
  evictLru() {
    const s = spy();
    const c = createCache({ max: 1, onEvict: s.fn });
    c.set('a', 1); c.set('b', 2);
    assert.deepEqual(s.calls, [['a', 1, 'lru']]);
  },
  evictExpiredOnce() {
    const k = clock();
    const s = spy();
    const c = createCache({ ttl: 5, now: k.now, onEvict: s.fn });
    c.set('a', 1);
    k.t += 6;
    c.get('a'); c.has('a'); c.size; c.keys(); c.get('a');
    assert.deepEqual(s.calls, [['a', 1, 'expired']]);
  },
  noEvictOnDeleteClearOverwrite() {
    const s = spy();
    const c = createCache({ max: 2, onEvict: s.fn });
    c.set('a', 1); c.set('a', 2); c.delete('a'); c.set('b', 1); c.set('c', 1); c.clear();
    assert.equal(s.calls.length, 0);
    assert.equal(c.size, 0);
    c.set('x', 1); c.set('y', 1); c.set('z', 1);
    assert.equal(s.calls.length, 1);
  },
  deleteResult() {
    const k = clock();
    const c = createCache({ now: k.now });
    c.set('a', 1); c.set('b', 2, { ttl: 5 });
    assert.equal(c.delete('a'), true);
    assert.equal(c.delete('a'), false);
    k.t += 5;
    assert.equal(c.delete('b'), false);
  },
  async getOrSet() {
    const k = clock();
    const c = createCache({ now: k.now });
    let n = 0;
    const load = () => ++n;
    assert.equal(await c.getOrSet('a', load, { ttl: 10 }), 1);
    assert.equal(await c.getOrSet('a', load), 1);
    assert.equal(c.get('a'), 1);
    c.set('z', 0);
    assert.equal(await c.getOrSet('z', load), 0);
    k.t += 10;
    assert.equal(await c.getOrSet('a', load), 2);
  },
  async sharedLoad() {
    const c = createCache();
    let n = 0;
    const load = () => new Promise((r) => setTimeout(() => r(++n), 20));
    const got = await Promise.all([c.getOrSet('a', load), c.getOrSet('a', load), c.getOrSet('b', load)]);
    assert.equal(n, 2);
    assert.equal(got[0], got[1]);
  },
  async failedLoad() {
    const c = createCache();
    await assert.rejects(c.getOrSet('a', async () => { throw new Error('nope'); }), /nope/);
    assert.equal(c.has('a'), false);
    await assert.rejects(c.getOrSet('b', () => { throw new Error('sync'); }), /sync/);
    assert.equal(await c.getOrSet('a', async () => 7), 7);
  },
};

(async () => {
  for (const [name, fn] of Object.entries(tests)) {
    let timer;
    try {
      await Promise.race([Promise.resolve().then(fn), new Promise((_, no) => { timer = setTimeout(() => no(new Error('timeout')), 1000); })]);
      console.log(`PASS ${name}`);
    } catch (e) {
      console.log(`FAIL ${name}: ${String(e.message).slice(0, 200)}`);
    }
    clearTimeout(timer);
  }
  process.exit(0);
})();
