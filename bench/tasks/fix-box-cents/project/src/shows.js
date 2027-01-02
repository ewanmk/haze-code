'use strict';

const seats = require('./seats');

function findShow(state, showId) {
  const show = state.shows.find((item) => item.id === showId);
  if (!show) throw new Error(`no such show: ${showId}`);
  return show;
}

// The first price category whose row range covers the seat.
function priceOf(show, label) {
  const { row } = seats.parseSeat(label);
  const category = show.categories.find((item) => row <= seats.rowIndex(item.lastRow));
  if (!category) throw new Error(`no price for seat ${label}`);
  return { category: category.name, price: category.price };
}

function capacity(show) {
  return show.hall.rows * show.hall.perRow;
}

module.exports = { findShow, priceOf, capacity };
