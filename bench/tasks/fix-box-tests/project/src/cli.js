'use strict';

const store = require('./store');
const seats = require('./seats');
const holds = require('./holds');
const orders = require('./orders');
const { refund } = require('./refunds');
const waitlist = require('./waitlist');
const reports = require('./reports');
const { findShow } = require('./shows');
const { format } = require('./money');

const HELP = `usage: boxoffice [--data DIR] <command>
  shows                              seats SHOW
  buy SHOW --seats A1,A2 [--coupon CODE] [--name WHO]
  best SHOW COUNT                    hold SHOW --seats A1,A2 --name WHO
  refund ORDER SEAT...               wait SHOW COUNT --name WHO
  sales DATE                         export`;

function option(args, name, fallback = null) {
  const index = args.indexOf(`--${name}`);
  if (index === -1) return fallback;
  const [, value] = args.splice(index, 2);
  if (value === undefined) throw new Error(`--${name} needs a value`);
  return value;
}

function seatMap(state, show, now) {
  const taken = holds.takenSeats(state, show.id, now);
  const lines = [];
  for (let row = 0; row < show.hall.rows; row += 1) {
    let text = seats.rowName(row).padStart(2) + ' ';
    for (let number = 1; number <= show.hall.perRow; number += 1) {
      text += taken.has(seats.seatLabel(row, number)) ? 'x' : '.';
      if ((show.hall.aisles || []).includes(number)) text += ' ';
    }
    lines.push(text);
  }
  return lines.join('\n');
}

function execute(state, args, now, io) {
  const name = option(args, 'name', 'counter');
  const coupon = option(args, 'coupon');
  const chosen = (option(args, 'seats', '') || '').split(',').filter(Boolean);
  const [command, ...rest] = args;
  const today = now.toISOString().slice(0, 10);
  switch (command) {
    case 'shows':
      return io.out(state.shows.map((show) => `${show.id}  ${show.title}  ${show.date}`).join('\n'));
    case 'seats':
      return io.out(seatMap(state, findShow(state, rest[0]), now));
    case 'buy': {
      const order = orders.buy(state, { showId: rest[0], seats: chosen, coupon, customer: name, now });
      return io.out(`${order.id}  ${order.tickets.length} tickets  ${format(order.total)}`);
    }
    case 'best': {
      const show = findShow(state, rest[0]);
      const block = seats.bestAvailable(show.hall, holds.takenSeats(state, show.id, now), Number(rest[1]));
      return io.out(block ? block.join(',') : 'no block that large');
    }
    case 'hold':
      holds.hold(state, findShow(state, rest[0]).id, chosen, name, now);
      return io.out(`held for ${name}`);
    case 'refund': {
      const amount = refund(state, rest[0], rest.slice(1), today);
      const order = orders.findOrder(state, rest[0]);
      io.out(`refunded ${format(amount)}`);
      for (const person of waitlist.offer(state, order.showId, now)) {
        io.out(`offer ${person.count} seats to ${person.customer}`);
      }
      return undefined;
    }
    case 'wait':
      waitlist.join(state, rest[0], name, Number(rest[1]), now);
      return io.out(`${name} is on the waiting list`);
    case 'sales':
      return io.out(reports.renderDaily(reports.dailySales(state, rest[0] || today)));
    case 'export':
      return io.out(reports.ordersCsv(state));
    default:
      throw new Error(command ? `unknown command: ${command}` : HELP);
  }
}

function run(argv, io, now = new Date()) {
  const args = [...argv];
  try {
    const directory = option(args, 'data', 'data');
    const state = store.load(directory);
    execute(state, args, now, io);
    store.save(directory, state);
    return 0;
  } catch (error) {
    io.err(`error: ${error.message}`);
    return 1;
  }
}

module.exports = { run, HELP };
