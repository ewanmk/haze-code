'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { rowName, parseSeat, bestAvailable } = require('../src/seats');

test('rows continue after Z', () => {
  assert.deepEqual([rowName(0), rowName(25), rowName(26), rowName(27)], ['A', 'Z', 'AA', 'AB']);
  assert.equal(parseSeat('ab3').row, 27);
});

test('best available does not span an aisle', () => {
  const hall = { rows: 2, perRow: 6, aisles: [3] };
  assert.deepEqual(bestAvailable(hall, new Set(['A2']), 3), ['A4', 'A5', 'A6']);
  assert.deepEqual(bestAvailable(hall, new Set(['A2', 'A5']), 2), ['B1', 'B2']);
  assert.equal(bestAvailable(hall, new Set(), 4), null);
});
