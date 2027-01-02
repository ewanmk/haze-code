'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { buy } = require('../src/orders');
const { ordersCsv, dailySales } = require('../src/reports');
const { theatre, NOW } = require('./helpers');

test('csv quotes awkward names', () => {
  const state = theatre();
  buy(state, { showId: 'S1', seats: ['A1'], customer: 'Doe, "JD" Jane', now: NOW });
  assert.equal(ordersCsv(state).split('\r\n')[1], 'O0001,2026-03-02,Hamlet,"Doe, ""JD"" Jane",A1,30.00');
});

test('daily sales add up', () => {
  const state = theatre();
  buy(state, { showId: 'S1', seats: ['A1', 'B1'], customer: 'ann', now: NOW });
  assert.equal(dailySales(state, '2026-03-02').net, 5000);
});
