'use strict';

const HOLD_MS = 10 * 60 * 1000;

function isActive(hold, now) {
  return new Date(now) - new Date(hold.at) <= HOLD_MS;
}

function activeHolds(state, showId, now) {
  return state.holds.filter((hold) => hold.showId === showId && isActive(hold, now));
}

// Seat labels that are sold or held. Seats of `owner`'s own holds are free for them.
function takenSeats(state, showId, now, owner = null) {
  const taken = new Set();
  for (const order of state.orders) {
    if (order.showId !== showId) continue;
    for (const ticket of order.tickets) {
      if (!ticket.refunded) taken.add(ticket.seat);
    }
  }
  for (const hold of activeHolds(state, showId, now)) {
    if (hold.owner !== owner) hold.seats.forEach((seat) => taken.add(seat));
  }
  return taken;
}

function hold(state, showId, seats, owner, now) {
  const taken = takenSeats(state, showId, now, owner);
  const blocked = seats.filter((seat) => taken.has(seat));
  if (blocked.length) throw new Error(`already taken: ${blocked.join(', ')}`);
  state.holds = state.holds.filter((item) => !(item.showId === showId && item.owner === owner));
  const entry = { showId, owner, seats: [...seats], at: new Date(now).toISOString() };
  state.holds.push(entry);
  return entry;
}

function release(state, showId, owner) {
  state.holds = state.holds.filter((item) => !(item.showId === showId && item.owner === owner));
}

module.exports = { HOLD_MS, isActive, activeHolds, takenSeats, hold, release };
