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

// ---------------------------------------------------------------- store

function cleanTags(tags) {
  return [...new Set((tags || []).map((tag) => tag.trim().toLowerCase()).filter(Boolean))];
}

class Store {
  constructor(tasks = [], nextId = null) {
    this.tasks = tasks;
    this.nextId = nextId || tasks.reduce((top, task) => Math.max(top, task.id), 0) + 1;
    this.cache = new Map();
    this.tagCache = null;
  }

  // Forget everything derived from the tasks.
  invalidate() {
    this.cache.clear();
    this.tagCache = null;
  }

  add(fields) {
    const title = String(fields.title || '').trim();
    if (!title) throw new Error('a task needs a title');
    const priority = fields.priority || 'normal';
    if (!PRIORITIES.includes(priority)) throw new Error(`unknown priority: ${priority}`);
    if (fields.due) parseDate(fields.due);
    const task = {
      id: this.nextId,
      title,
      status: 'open',
      priority,
      tags: cleanTags(fields.tags),
      due: fields.due || null,
      repeat: fields.repeat || null,
      checklist: fields.checklist || [],
      created: fields.created || null,
      completed: null,
    };
    this.nextId += 1;
    this.tasks.push(task);
    this.invalidate();
    return task;
  }

  get(id) {
    const task = this.tasks.find((item) => item.id === id);
    if (!task) throw new Error(`no task #${id}`);
    return task;
  }

  update(id, patch) {
    const task = this.get(id);
    if (patch.priority && !PRIORITIES.includes(patch.priority)) {
      throw new Error(`unknown priority: ${patch.priority}`);
    }
    if (patch.due) parseDate(patch.due);
    if (patch.tags) patch = { ...patch, tags: cleanTags(patch.tags) };
    Object.assign(task, patch);
    if (patch.status) this.invalidate();
    return task;
  }

  remove(id) {
    const task = this.get(id);
    this.tasks.splice(this.tasks.indexOf(task), 1);
    this.invalidate();
    return task;
  }

  // Map of tag -> ids of the tasks that carry it.
  tagIndex() {
    if (!this.tagCache) {
      this.tagCache = new Map();
      for (const task of this.tasks) {
        for (const tag of task.tags) {
          if (!this.tagCache.has(tag)) this.tagCache.set(tag, []);
          this.tagCache.get(tag).push(task.id);
        }
      }
    }
    return this.tagCache;
  }

  query(text, today) {
    const key = `${today}|${text}`;
    let found = this.cache.get(key);
    if (!found) {
      const terms = parseQuery(text);
      found = this.tasks.filter((task) => matches(task, terms, today)).sort(compareTasks);
      this.cache.set(key, found);
    }
    return found.slice();
  }
}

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

// ---------------------------------------------------------------- formatting

function formatDue(due, today, style) {
  if (!due) return '';
  if (style === 'relative') {
    const ahead = daysBetween(today, due);
    if (ahead === 0) return 'today';
    if (ahead === 1) return 'tomorrow';
    if (ahead === -1) return 'yesterday';
    return ahead > 0 ? `in ${ahead} days` : `${-ahead} days ago`;
  }
  return due;
}

function formatTask(task, today, options = {}) {
  const mark = task.status === 'done' ? 'x' : ' ';
  const parts = [`#${task.id} [${mark}] ${task.title}`];
  if (task.priority === 'high') parts.push('(!)');
  if (options.showTags !== false && task.tags.length) parts.push(task.tags.map((t) => `+${t}`).join(' '));
  if (task.due) parts.push(`due ${formatDue(task.due, today, options.dateStyle)}`);
  if (task.repeat) parts.push(`repeats ${task.repeat}`);
  if (task.checklist.length) {
    const done = task.checklist.filter((item) => item.done).length;
    parts.push(`[${done}/${task.checklist.length}]`);
  }
  return parts.join('  ');
}

function formatList(tasks, today, options) {
  if (!tasks.length) return 'nothing to show';
  return tasks.map((task) => formatTask(task, today, options)).join('\n');
}

function formatTags(index) {
  return [...index.entries()]
    .sort(([a, x], [b, y]) => y.length - x.length || a.localeCompare(b))
    .map(([tag, ids]) => `+${tag}: ${ids.length}`)
    .join('\n');
}

module.exports = {
  parseDate,
  formatDate,
  addDays,
  addMonths,
  daysBetween,
  PRIORITIES,
  parseQuery,
  matches,
  compareTasks,
  Store,
  parseRepeat,
  nextDue,
  spawnNext,
  formatTask,
  formatList,
  formatTags,
};
