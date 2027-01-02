'use strict';

const { daysBetween } = require('./dates');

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

module.exports = { formatTask, formatList, formatTags };
