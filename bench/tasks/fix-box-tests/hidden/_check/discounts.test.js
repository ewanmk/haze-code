'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { buy } = require('../src/orders');
const { theatre, NOW } = require('./helpers');

const order = (state, seats, coupon, now = NOW) =>
  buy(state, { showId: 'S1', seats, coupon, customer: 'ann', now });

test('a coupon works on its last day', () => {
  assert.equal(order(theatre(), ['A1'], 'ten').total, 2700);
});

test('a coupon fails after its last day', () => {
  assert.throws(() => order(theatre(), ['A1'], 'TEN', new Date('2026-03-03T09:00:00Z')), /expired/);
});

test('a coupon stops at its limit', () => {
  const state = theatre();
  order(state, ['B1'], 'ONCE');
  assert.throws(() => order(state, ['B2'], 'ONCE'), /used up/);
});

test('group discount and coupon are not added up', () => {
  assert.equal(order(theatre(), ['B1', 'B2', 'B3'], 'ONCE').total, 5500);
  assert.equal(order(theatre(), ['B1', 'B2', 'B3']).total, 5700);
});
