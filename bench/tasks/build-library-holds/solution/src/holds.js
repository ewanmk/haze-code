'use strict';
const { UserError } = require('./errors');
const { findBook } = require('./books');
const { findMember } = require('./members');

const queue = (db, bookId) => db.holds.filter((h) => h.book === bookId);

function place(db, config, bookId, memberId) {
  const book = findBook(db, bookId);
  const member = findMember(db, memberId);
  const out = db.loans.find((l) => l.book === bookId && !l.returned);
  if (!out && !queue(db, bookId).length) throw new UserError(`${book.title} is available, just lend it`);
  if (out && out.member === memberId) throw new UserError(`${member.name} already has it`);
  if (queue(db, bookId).some((h) => h.member === memberId)) throw new UserError('already on hold');
  if (db.holds.filter((h) => h.member === memberId).length >= config.maxHolds) throw new UserError('too many holds');
  db.holds.push({ book: bookId, member: memberId });
  return queue(db, bookId).length;
}

function cancel(db, bookId, memberId) {
  const i = db.holds.findIndex((h) => h.book === bookId && h.member === memberId);
  if (i === -1) throw new UserError('no such hold');
  db.holds.splice(i, 1);
}

module.exports = { queue, place, cancel };
