'use strict';
const { UserError } = require('./errors');

function addMember(db, name) {
  if (!name) throw new UserError('a member needs a name');
  const member = { id: `m${db.nextMember++}`, name };
  db.members.push(member);
  return member;
}

function findMember(db, id) {
  const member = db.members.find((m) => m.id === id);
  if (!member) throw new UserError(`no member ${id}`);
  return member;
}

function removeMember(db, id) {
  const member = findMember(db, id);
  if (db.loans.some((l) => l.member === id && !l.returned)) throw new UserError(`${member.name} still has books out`);
  db.members = db.members.filter((m) => m !== member);
  db.holds = db.holds.filter((h) => h.member !== id);
  return member;
}

module.exports = { addMember, findMember, removeMember };
