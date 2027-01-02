'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { main } = require('../src/cli');

test('add and list', () => {
  process.env.SHELF_DB = path.join(fs.mkdtempSync(path.join(os.tmpdir(), 'shelf-')), 'db.json');
  const lines = [];
  const out = (s) => lines.push(s);
  main(['book', 'add', 'Emma', '--author', 'Austen'], out);
  main(['list'], out);
  assert.equal(lines[1], 'b1  Emma by Austen  [available]');
});
