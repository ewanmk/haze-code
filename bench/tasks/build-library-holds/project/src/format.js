'use strict';
const { openLoan } = require('./loans');

function status(db, book) {
  const loan = openLoan(db, book.id);
  if (!loan) return 'available';
  const member = db.members.find((m) => m.id === loan.member);
  return `out to ${member.name}, due ${loan.due}`;
}

function bookLine(db, book) {
  const author = book.author ? ` by ${book.author}` : '';
  return `${book.id}  ${book.title}${author}  [${status(db, book)}]`;
}

module.exports = { status, bookLine };
