'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const { empty } = require('../src/store');
const { addBook } = require('../src/books');
const { addMember } = require('../src/members');
const { lend, giveBack } = require('../src/loans');
const { DEFAULTS } = require('../src/config');

function setup() {
  const db = empty();
  addBook(db, 'Dune');
  addMember(db, 'Ana');
  addMember(db, 'Bo');
  return db;
}

test('a book can only be out once', () => {
  const db = setup();
  lend(db, DEFAULTS, 'b1', 'm1');
  assert.throws(() => lend(db, DEFAULTS, 'b1', 'm2'), /already out/);
});

test('returned books can be lent again', () => {
  const db = setup();
  lend(db, DEFAULTS, 'b1', 'm1');
  giveBack(db, 'b1');
  assert.ok(lend(db, DEFAULTS, 'b1', 'm2'));
});
