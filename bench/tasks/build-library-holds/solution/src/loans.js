'use strict';
const { UserError } = require('./errors');
const { today, addDays } = require('./clock');
const { findBook } = require('./books');
const { findMember } = require('./members');

const openLoan = (db, bookId) => db.loans.find((l) => l.book === bookId && !l.returned);

function lend(db, config, bookId, memberId) {
  const book = findBook(db, bookId);
  const member = findMember(db, memberId);
  if (openLoan(db, bookId)) throw new UserError(`${book.title} is already out`);
  if (db.loans.filter((l) => l.member === memberId && !l.returned).length >= config.maxLoans) {
    throw new UserError(`${member.name} already has ${config.maxLoans} books`);
  }
  const first = db.holds.find((h) => h.book === bookId);
  if (first && first.member !== memberId) {
    throw new UserError(`${book.title} is held for ${findMember(db, first.member).name}`);
  }
  if (first) db.holds.splice(db.holds.indexOf(first), 1);
  const loan = { book: bookId, member: memberId, out: today(), due: addDays(today(), config.loanDays), returned: null };
  db.loans.push(loan);
  return loan;
}

function giveBack(db, bookId) {
  findBook(db, bookId);
  const loan = openLoan(db, bookId);
  if (!loan) throw new UserError('that book is not out');
  loan.returned = today();
  return loan;
}

module.exports = { lend, giveBack, openLoan };
