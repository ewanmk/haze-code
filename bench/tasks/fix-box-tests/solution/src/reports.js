'use strict';

const { format, sum } = require('./money');
const { findShow } = require('./shows');

// Sales and refunds that happened on one day, grouped by show.
function dailySales(state, date) {
  const rows = new Map();
  const row = (showId) => {
    if (!rows.has(showId)) {
      rows.set(showId, { showId, title: findShow(state, showId).title, tickets: 0, sales: 0, refunds: 0 });
    }
    return rows.get(showId);
  };
  for (const order of state.orders) {
    if (order.date === date) {
      const entry = row(order.showId);
      entry.tickets += order.tickets.length;
      entry.sales += sum(order.tickets.map((ticket) => ticket.paid));
    }
    for (const refund of order.refunds) {
      if (refund.date === date) row(order.showId).refunds += refund.amount;
    }
  }
  const shows = [...rows.values()].sort((a, b) => a.showId.localeCompare(b.showId));
  const sales = sum(shows.map((item) => item.sales));
  const refunds = sum(shows.map((item) => item.refunds));
  return { date, shows, sales, refunds, net: sales - refunds };
}

function renderDaily(report) {
  const lines = [`Sales on ${report.date}`];
  for (const show of report.shows) {
    lines.push(
      `${show.showId}  ${show.title.padEnd(28)} ${String(show.tickets).padStart(3)} tickets  ` +
        `${format(show.sales).padStart(9)}  refunded ${format(show.refunds).padStart(8)}`,
    );
  }
  lines.push(`net ${format(report.net)}`);
  return lines.join('\n');
}

function csvField(value) {
  const text = String(value);
  return /[",\r\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
}

function ordersCsv(state) {
  const head = ['order', 'date', 'show', 'customer', 'seats', 'total'];
  const rows = state.orders.map((order) => [
    order.id,
    order.date,
    findShow(state, order.showId).title,
    order.customer,
    order.tickets.map((ticket) => ticket.seat).join(' '),
    format(order.total),
  ]);
  return [head, ...rows].map((cells) => cells.map(csvField).join(',')).join('\r\n');
}

module.exports = { dailySales, renderDaily, csvField, ordersCsv };
