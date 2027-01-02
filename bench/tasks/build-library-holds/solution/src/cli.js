'use strict';
const { UserError } = require('./errors');
const store = require('./store');
const { loadConfig } = require('./config');
const books = require('./books');
const members = require('./members');
const loans = require('./loans');
const format = require('./format');
const holds = require('./holds');

const HELP = `usage: shelf <command>

  book add <title> [--author NAME]
  member add <name>
  member remove <memberId>
  lend <bookId> <memberId>
  return <bookId>
  hold <bookId> <memberId>
  unhold <bookId> <memberId>
  show <bookId>
  list [--available]`;

function option(args, name) {
  const i = args.indexOf(name);
  if (i === -1) return undefined;
  const [, value] = args.splice(i, 2);
  return value;
}

function run(argv, out) {
  const args = [...argv];
  const [command, ...rest] = args;
  const db = store.load();
  const config = loadConfig();

  switch (command) {
    case 'book': {
      if (rest.shift() !== 'add') throw new UserError(HELP);
      const author = option(rest, '--author');
      const book = books.addBook(db, rest[0], author);
      out(`added ${book.id}`);
      break;
    }
    case 'member': {
      const action = rest.shift();
      if (action === 'add') out(`added ${members.addMember(db, rest[0]).id}`);
      else if (action === 'remove') out(`removed ${members.removeMember(db, rest[0]).name}`);
      else throw new UserError(HELP);
      break;
    }
    case 'lend': {
      const loan = loans.lend(db, config, rest[0], rest[1]);
      out(`due ${loan.due}`);
      break;
    }
    case 'return': {
      loans.giveBack(db, rest[0]);
      out('returned');
      const [next] = holds.queue(db, rest[0]);
      if (next) out(`hold for ${members.findMember(db, next.member).name}`);
      break;
    }
    case 'hold':
      out(`position ${holds.place(db, config, rest[0], rest[1])}`);
      break;
    case 'unhold':
      holds.cancel(db, rest[0], rest[1]);
      out('hold removed');
      break;
    case 'show': {
      out(format.bookLine(db, books.findBook(db, rest[0])));
      holds.queue(db, rest[0]).forEach((h, i) => out(`  ${i + 1}. ${members.findMember(db, h.member).name}`));
      return;
    }
    case 'list': {
      const only = rest.includes('--available');
      for (const book of db.books) {
        if (!only || format.status(db, book) === 'available') out(format.bookLine(db, book));
      }
      return;
    }
    case 'help':
    case '--help':
    case undefined:
      out(HELP);
      return;
    default:
      throw new UserError(`unknown command ${command}\n${HELP}`);
  }
  store.save(db);
}

function main(argv, out = console.log, err = console.error) {
  try {
    run(argv, out);
    return 0;
  } catch (e) {
    if (!(e instanceof UserError)) throw e;
    err(e.message);
    return 1;
  }
}

module.exports = { main };
