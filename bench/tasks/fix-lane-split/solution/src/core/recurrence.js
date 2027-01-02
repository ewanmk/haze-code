'use strict';

const { addDays, addMonths } = require('./dates');

// ---------------------------------------------------------------- repeat rules
// 'daily', 'weekly', 'monthly' or 'every N days' / 'every N weeks'.

function parseRepeat(text) {
  const value = String(text).trim().toLowerCase();
  if (value === 'daily') return { unit: 'days', step: 1 };
  if (value === 'weekly') return { unit: 'days', step: 7 };
  if (value === 'monthly') return { unit: 'months', step: 1 };
  const match = /^every (\d+) (day|week)s?$/.exec(value);
  if (match && Number(match[1]) > 0) {
    return { unit: 'days', step: Number(match[1]) * (match[2] === 'week' ? 7 : 1) };
  }
  throw new Error(`unknown repeat rule: ${text}`);
}

function nextDue(due, repeat) {
  const rule = parseRepeat(repeat);
  return rule.unit === 'months' ? addMonths(due, rule.step) : addDays(due, rule.step);
}

// The fields of the follow-up task of a repeating task.
function spawnNext(task, today) {
  return {
    title: task.title,
    priority: task.priority,
    tags: [...task.tags],
    due: nextDue(task.due || today, task.repeat),
    repeat: task.repeat,
    checklist: task.checklist.map((item) => ({ text: item.text, done: false })),
    created: today,
  };
}

module.exports = { parseRepeat, nextDue, spawnNext };
