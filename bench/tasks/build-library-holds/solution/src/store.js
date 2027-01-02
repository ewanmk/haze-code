'use strict';
const fs = require('node:fs');

const file = () => process.env.SHELF_DB || 'library.json';

const empty = () => ({ books: [], members: [], loans: [], holds: [], nextBook: 1, nextMember: 1 });

function load() {
  if (!fs.existsSync(file())) return empty();
  return { holds: [], ...JSON.parse(fs.readFileSync(file(), 'utf8')) };
}

function save(db) {
  fs.writeFileSync(file(), JSON.stringify(db, null, 2));
}

module.exports = { load, save, empty };
