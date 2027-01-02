'use strict';

const { formatTags, formatList, addDays } = require('./core');

function stats(service) {
  const open = service.list('status:open');
  const done = service.list('status:done');
  const overdue = service.list('due:overdue');
  const high = service.list('status:open priority:high');
  const lines = [
    `open: ${open.length}`,
    `done: ${done.length}`,
    `overdue: ${overdue.length}`,
    `high priority: ${high.length}`,
  ];
  const tags = formatTags(service.store.tagIndex());
  if (tags) lines.push(tags);
  return lines.join('\n');
}

// What was finished in the last seven days and what comes up in the next seven.
function weekly(service, options) {
  const since = addDays(service.today, -6);
  const finished = service.list('status:done').filter((t) => t.completed >= since);
  const coming = service.list('status:open due:week');
  return [
    `Finished since ${since}`,
    formatList(finished, service.today, options),
    '',
    'Coming up',
    formatList(coming, service.today, options),
  ].join('\n');
}

module.exports = { stats, weekly };
