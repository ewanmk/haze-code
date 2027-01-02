'use strict';

const { daysBetween } = require('./dates');

// ---------------------------------------------------------------- queries

const PRIORITIES = ['low', 'normal', 'high'];

function parseTerm(raw) {
  let text = raw;
  let negate = false;
  if (text.startsWith('-') && text.length > 1) {
    negate = true;
    text = text.slice(1);
  }
  const colon = text.indexOf(':');
  if (colon > 0) {
    const field = text.slice(0, colon).toLowerCase();
    const value = text.slice(colon + 1).toLowerCase();
    if (['status', 'tag', 'priority', 'due'].includes(field)) return { field, value, negate };
  }
  return { field: 'text', value: text.toLowerCase(), negate };
}

function parseQuery(text) {
  return String(text || '').split(/\s+/).filter(Boolean).map(parseTerm);
}

function matchesDue(task, value, today) {
  if (value === 'none') return !task.due;
  if (!task.due) return false;
  if (value === 'today') return task.due === today;
  if (value === 'overdue') return task.status === 'open' && task.due < today;
  if (value === 'week') {
    const ahead = daysBetween(today, task.due);
    return ahead >= 0 && ahead < 7;
  }
  return task.due === value;
}

function matchesTerm(task, term, today) {
  switch (term.field) {
    case 'status':
      return task.status === term.value;
    case 'tag':
      return task.tags.includes(term.value);
    case 'priority':
      return task.priority === term.value;
    case 'due':
      return matchesDue(task, term.value, today);
    default:
      return task.title.toLowerCase().includes(term.value);
  }
}

function matches(task, terms, today) {
  return terms.every((term) => matchesTerm(task, term, today) !== term.negate);
}

function compareTasks(a, b) {
  const byDue = (a.due || '9999').localeCompare(b.due || '9999');
  if (byDue) return byDue;
  const byPriority = PRIORITIES.indexOf(b.priority) - PRIORITIES.indexOf(a.priority);
  return byPriority || a.id - b.id;
}

module.exports = { PRIORITIES, parseQuery, matches, compareTasks };
