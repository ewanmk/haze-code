'use strict';

const { spawnNext, parseRepeat, addDays } = require('./core');

class TaskService {
  constructor(store, today) {
    this.store = store;
    this.today = today;
  }

  add(title, options = {}) {
    if (options.repeat) parseRepeat(options.repeat);
    return this.store.add({ ...options, title, created: this.today });
  }

  complete(id) {
    const task = this.store.get(id);
    if (task.status === 'done') throw new Error(`#${id} is already done`);
    this.store.update(id, { status: 'done', completed: this.today });
    if (!task.repeat) return { task, next: null };
    return { task, next: this.store.add(spawnNext(task, this.today)) };
  }

  reopen(id) {
    return this.store.update(id, { status: 'open', completed: null });
  }

  edit(id, changes) {
    const patch = {};
    for (const key of ['title', 'priority', 'due', 'repeat']) {
      if (changes[key] !== undefined) patch[key] = changes[key] === 'none' && key !== 'title' ? null : changes[key];
    }
    if (patch.priority === null) patch.priority = 'normal';
    if (patch.repeat) parseRepeat(patch.repeat);
    if (!Object.keys(patch).length) throw new Error('nothing to change');
    return this.store.update(id, patch);
  }

  tag(id, add = [], remove = []) {
    const task = this.store.get(id);
    const gone = new Set(remove.map((t) => t.toLowerCase()));
    const kept = task.tags.filter((t) => !gone.has(t));
    task.tags = [...new Set(kept.concat(add.map((t) => t.trim().toLowerCase())).filter(Boolean))];
    return task;
  }

  renameTag(from, to) {
    const ids = [...(this.store.tagIndex().get(from.toLowerCase()) || [])];
    for (const id of ids) this.tag(id, [to], [from]);
    return ids.length;
  }

  postpone(id, days) {
    const task = this.store.get(id);
    return this.store.update(id, { due: addDays(task.due || this.today, days) });
  }

  check(id, text) {
    const task = this.store.get(id);
    const checklist = task.checklist.concat({ text, done: false });
    return this.store.update(id, { checklist });
  }

  tick(id, number) {
    const task = this.store.get(id);
    if (!task.checklist[number - 1]) throw new Error(`#${id} has no item ${number}`);
    const checklist = task.checklist.map((item, i) => (i === number - 1 ? { ...item, done: true } : item));
    return this.store.update(id, { checklist });
  }

  remove(id) {
    return this.store.remove(id);
  }

  list(query = '') {
    return this.store.query(query, this.today);
  }
}

module.exports = { TaskService };
