'use strict';
const fs = require('node:fs');

const DEFAULTS = { maxLoans: 3, loanDays: 21, maxHolds: 3 };

function loadConfig(file = 'shelf.config.json') {
  if (!fs.existsSync(file)) return { ...DEFAULTS };
  return { ...DEFAULTS, ...JSON.parse(fs.readFileSync(file, 'utf8')) };
}

module.exports = { loadConfig, DEFAULTS };
