'use strict';

function assertCents(value) {
  if (!Number.isInteger(value)) throw new Error(`not a whole number of cents: ${value}`);
  return value;
}

// Percentage of an amount, rounded half up to a cent.
function percentOf(cents, percent) {
  return Math.floor((assertCents(cents) * percent + 50) / 100);
}

function format(cents) {
  const sign = cents < 0 ? '-' : '';
  const value = Math.abs(assertCents(cents));
  return `${sign}${Math.floor(value / 100)}.${String(value % 100).padStart(2, '0')}`;
}

function sum(values) {
  return values.reduce((total, value) => total + value, 0);
}

module.exports = { assertCents, percentOf, format, sum };
