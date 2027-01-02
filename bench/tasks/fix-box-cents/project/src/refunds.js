'use strict';

const { findOrder } = require('./orders');
const { sum } = require('./money');

// Give back some tickets of an order. Returns the refunded amount.
function refund(state, orderId, seatLabels, today) {
  const order = findOrder(state, orderId);
  const wanted = seatLabels.map((label) => label.toUpperCase());
  if (!wanted.length || new Set(wanted).size !== wanted.length) throw new Error('name each seat once');
  const tickets = wanted.map((label) => {
    const ticket = order.tickets.find((item) => item.seat === label);
    if (!ticket) throw new Error(`${orderId} has no seat ${label}`);
    if (ticket.refunded) throw new Error(`${label} was already refunded`);
    return ticket;
  });
  const kept = 1 - order.discount / sum(order.tickets.map((ticket) => ticket.price));
  const amount = sum(tickets.map((ticket) => Math.round(ticket.price * kept)));
  tickets.forEach((ticket) => {
    ticket.refunded = true;
  });
  order.refunds.push({ date: today, seats: wanted, amount });
  return amount;
}

module.exports = { refund };
