'use strict';

const { findShow, capacity } = require('./shows');
const { takenSeats } = require('./holds');

function freeSeats(state, showId, now) {
  return capacity(findShow(state, showId)) - takenSeats(state, showId, now).size;
}

function join(state, showId, customer, count, now) {
  if (!Number.isInteger(count) || count < 1) throw new Error('how many seats?');
  if (freeSeats(state, showId, now) >= count) throw new Error('there are enough seats, just buy them');
  if (state.waitlist.some((item) => item.showId === showId && item.customer === customer)) {
    throw new Error(`${customer} is already waiting`);
  }
  state.waitlist.push({ showId, customer, count });
}

// Who can be offered seats now, in the order they joined. Offered people leave the list.
function offer(state, showId, now) {
  let free = freeSeats(state, showId, now);
  const offered = [];
  state.waitlist = state.waitlist.filter((item) => {
    if (item.showId !== showId) return true;
    if (item.count > free) free = 0;
    if (item.count > free) return true;
    free -= item.count;
    offered.push({ customer: item.customer, count: item.count });
    return false;
  });
  return offered;
}

module.exports = { freeSeats, join, offer };
