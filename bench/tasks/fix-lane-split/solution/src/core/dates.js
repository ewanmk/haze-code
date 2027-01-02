'use strict';

// ---------------------------------------------------------------- dates
// Dates are plain 'YYYY-MM-DD' strings; arithmetic happens in UTC so no zone can shift them.

const DAY_MS = 24 * 60 * 60 * 1000;

function parseDate(text) {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(text || '');
  if (!match) throw new Error(`bad date: ${text}`);
  const [, year, month, day] = match.map(Number);
  const value = new Date(Date.UTC(year, month - 1, day));
  if (value.getUTCMonth() !== month - 1 || value.getUTCDate() !== day) {
    throw new Error(`no such day: ${text}`);
  }
  return value;
}

function formatDate(value) {
  return value.toISOString().slice(0, 10);
}

function addDays(text, count) {
  return formatDate(new Date(parseDate(text).getTime() + count * DAY_MS));
}

// Same day of the month `count` months later, or the last day of that month if it is shorter.
function addMonths(text, count) {
  const start = parseDate(text);
  const year = start.getUTCFullYear();
  const month = start.getUTCMonth() + count;
  const last = new Date(Date.UTC(year, month + 1, 0)).getUTCDate();
  return formatDate(new Date(Date.UTC(year, month, Math.min(start.getUTCDate(), last))));
}

function daysBetween(from, to) {
  return Math.round((parseDate(to) - parseDate(from)) / DAY_MS);
}

module.exports = { parseDate, formatDate, addDays, addMonths, daysBetween };
