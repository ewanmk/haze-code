'use strict';

const seats = require('./seats');
const holds = require('./holds');
const { findShow, priceOf } = require('./shows');
const { bestDiscount, allocate } = require('./discounts');
const { sum } = require('./money');

function nextOrderId(state) {
  return `O${String(state.orders.length + 1).padStart(4, '0')}`;
}

function checkSeats(show, wanted) {
  if (!wanted.length) throw new Error('no seats chosen');
  const labels = wanted.map((label) => String(label).trim().toUpperCase());
  if (new Set(labels).size !== labels.length) throw new Error('a seat is listed twice');
  for (const label of labels) {
    if (!seats.exists(show.hall, label)) throw new Error(`no such seat: ${label}`);
  }
  return labels;
}

// Buy seats. `request` is { showId, seats, coupon?, customer, now }.
function buy(state, request) {
  const show = findShow(state, request.showId);
  const labels = checkSeats(show, request.seats);
  const taken = holds.takenSeats(state, show.id, request.now, request.customer);
  const blocked = labels.filter((label) => taken.has(label));
  if (blocked.length) throw new Error(`already taken: ${blocked.join(', ')}`);

  const today = new Date(request.now).toISOString().slice(0, 10);
  const priced = labels.map((seat) => ({ seat, ...priceOf(show, seat) }));
  const prices = priced.map((item) => item.price);
  const discount = bestDiscount(state, prices, request.coupon, today);
  const shares = allocate(prices, discount.amount);
  const tickets = priced.map((item, i) => ({
    seat: item.seat,
    category: item.category,
    price: item.price,
    paid: item.price - shares[i],
    refunded: false,
  }));
  const order = {
    id: nextOrderId(state),
    showId: show.id,
    customer: request.customer,
    date: today,
    coupon: discount.coupon,
    discount: discount.amount,
    total: sum(prices) - discount.amount,
    tickets,
    refunds: [],
  };
  state.orders.push(order);
  holds.release(state, show.id, request.customer);
  return order;
}

function findOrder(state, orderId) {
  const order = state.orders.find((item) => item.id === orderId);
  if (!order) throw new Error(`no such order: ${orderId}`);
  return order;
}

module.exports = { buy, findOrder, checkSeats };
