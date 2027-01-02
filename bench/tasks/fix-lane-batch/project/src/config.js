'use strict';

const fs = require('fs');
const path = require('path');

const DEFAULTS = Object.freeze({
  file: 'tasklane.json',
  defaultPriority: 'normal',
  dateStyle: 'iso',
  showTags: true,
});

function loadConfig(directory) {
  const file = path.join(directory, '.tasklanerc.json');
  if (!fs.existsSync(file)) return { ...DEFAULTS };
  const extra = JSON.parse(fs.readFileSync(file, 'utf8'));
  for (const key of Object.keys(extra)) {
    if (!(key in DEFAULTS)) throw new Error(`unknown setting: ${key}`);
  }
  return { ...DEFAULTS, ...extra };
}

module.exports = { DEFAULTS, loadConfig };
