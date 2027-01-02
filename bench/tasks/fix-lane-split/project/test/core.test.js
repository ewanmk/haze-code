'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { addDays, addMonths, Store, nextDue } = require('../src/core');

test('dates', () => {
  assert.equal(addDays('2026-02-27', 2), '2026-03-01');
  assert.equal(addMonths('2026-01-31', 1), '2026-02-28');
  assert.equal(nextDue('2026-03-02', 'every 2 weeks'), '2026-03-16');
});

test('query', () => {
  const store = new Store();
  store.add({ title: 'Water plants', tags: ['home'], due: '2026-03-01' });
  store.add({ title: 'File taxes', tags: ['work'], priority: 'high' });
  assert.deepEqual(store.query('tag:home', '2026-03-02').map((t) => t.id), [1]);
  assert.deepEqual(store.query('-tag:home', '2026-03-02').map((t) => t.id), [2]);
  assert.deepEqual(store.query('due:overdue', '2026-03-02').map((t) => t.id), [1]);
});
