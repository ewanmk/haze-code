'use strict';

const fs = require('fs');
const { Store } = require('./core');

function loadStore(file) {
  if (!fs.existsSync(file)) return new Store();
  const data = JSON.parse(fs.readFileSync(file, 'utf8'));
  if (data.format !== 1) throw new Error(`unsupported file format: ${data.format}`);
  return new Store(data.tasks, data.nextId);
}

function saveStore(file, store) {
  const data = { format: 1, nextId: store.nextId, tasks: store.tasks };
  const temp = `${file}.tmp`;
  fs.writeFileSync(temp, JSON.stringify(data, null, 2));
  fs.renameSync(temp, file);
}

module.exports = { loadStore, saveStore };
