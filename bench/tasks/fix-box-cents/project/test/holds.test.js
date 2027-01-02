'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const holds = require('../src/holds');
const { buy } = require('../src/orders');
const { theatre, NOW, later } = require('./helpers');

test('a hold blocks others for ten minutes', () => {
  const state = theatre();
  holds.hold(state, 'S1', ['A1'], 'ann', NOW);
  assert.throws(() => buy(state, { showId: 'S1', seats: ['A1'], customer: 'bo', now: later(9) }), /taken/);
});

test('a hold is gone after exactly ten minutes', () => {
  const state = theatre();
  holds.hold(state, 'S1', ['A1'], 'ann', NOW);
  assert.equal(buy(state, { showId: 'S1', seats: ['A1'], customer: 'bo', now: later(10) }).total, 3000);
});

test('your own hold does not block you', () => {
  const state = theatre();
  holds.hold(state, 'S1', ['A1'], 'ann', NOW);
  assert.equal(buy(state, { showId: 'S1', seats: ['A1'], customer: 'ann', now: later(1) }).total, 3000);
});
