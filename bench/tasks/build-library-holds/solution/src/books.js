'use strict';
const { UserError } = require('./errors');

function addBook(db, title, author) {
  if (!title) throw new UserError('a book needs a title');
  const book = { id: `b${db.nextBook++}`, title, author: author || '' };
  db.books.push(book);
  return book;
}

function findBook(db, id) {
  const book = db.books.find((b) => b.id === id);
  if (!book) throw new UserError(`no book ${id}`);
  return book;
}

module.exports = { addBook, findBook };
