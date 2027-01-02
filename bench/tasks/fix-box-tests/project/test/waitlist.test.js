'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const waitlist = require('../src/waitlist');
const { buy } = require('../src/orders');
const { refund } = require('../src/refunds');
const { allSeats } = require('../src/seats');
const { theatre, NOW } = require('./helpers');

test('returned seats go to the first who fits', () => {
  const state = theatre();
  buy(state, { showId: 'S1', seats: allSeats(state.shows[0].hall), customer: 'all', now: NOW });
  waitlist.join(state, 'S1', 'big', 3, NOW);
  waitlist.join(state, 'S1', 'first', 1, NOW);
  waitlist.join(state, 'S1', 'second', 1, NOW);
  refund(state, 'O0001', ['A1'], '2026-03-02');
  assert.deepEqual(waitlist.offer(state, 'S1', NOW), [{ customer: 'first', count: 1 }]);
  assert.equal(state.waitlist.length, 2);
});
