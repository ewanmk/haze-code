'use strict';

const fs = require('fs');
const path = require('path');

function emptyState() {
  return { shows: [], coupons: [], orders: [], holds: [], waitlist: [] };
}

function readJson(file, fallback) {
  return fs.existsSync(file) ? JSON.parse(fs.readFileSync(file, 'utf8')) : fallback;
}

// shows.json and coupons.json are edited by hand, state.json is ours.
function load(directory) {
  const state = emptyState();
  state.shows = readJson(path.join(directory, 'shows.json'), []);
  state.coupons = readJson(path.join(directory, 'coupons.json'), []);
  Object.assign(state, readJson(path.join(directory, 'state.json'), {}));
  return state;
}

function save(directory, state) {
  const { orders, holds, waitlist } = state;
  const file = path.join(directory, 'state.json');
  fs.writeFileSync(`${file}.tmp`, JSON.stringify({ orders, holds, waitlist }, null, 2));
  fs.renameSync(`${file}.tmp`, file);
}

module.exports = { emptyState, load, save };
