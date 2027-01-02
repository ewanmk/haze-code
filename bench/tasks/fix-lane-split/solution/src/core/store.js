'use strict';

const { parseDate } = require('./dates');
const { PRIORITIES, parseQuery, matches, compareTasks } = require('./query');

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
    this.invalidate();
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

module.exports = { Store };
