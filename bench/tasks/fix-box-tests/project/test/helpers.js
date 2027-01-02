'use strict';

const { emptyState } = require('../src/store');

function theatre() {
  const state = emptyState();
  state.shows = [
    {
      id: 'S1',
      title: 'Hamlet',
      date: '2026-03-20',
      hall: { rows: 3, perRow: 6, aisles: [3] },
      categories: [
        { name: 'front', lastRow: 'A', price: 3000 },
        { name: 'rest', lastRow: 'C', price: 2000 },
      ],
    },
  ];
  state.coupons = [
    { code: 'TEN', percent: 10, lastDay: '2026-03-02', limit: 100 },
    { code: 'ONCE', amount: 500, lastDay: '2026-12-31', limit: 1 },
  ];
  return state;
}

const NOW = new Date('2026-03-02T12:00:00Z');

const later = (minutes) => new Date(NOW.getTime() + minutes * 60000);

module.exports = { theatre, NOW, later };
