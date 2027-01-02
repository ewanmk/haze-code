'use strict';

const ALPHABET = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ';

// 0 -> 'A', 25 -> 'Z', 26 -> 'AA'
function rowName(index) {
  let name = '';
  let n = index + 1;
  while (n > 0) {
    n -= 1;
    name = ALPHABET[n % 26] + name;
    n = Math.floor(n / 26);
  }
  return name;
}

function rowIndex(name) {
  let value = 0;
  for (const letter of name) value = value * 26 + ALPHABET.indexOf(letter) + 1;
  return value - 1;
}

function parseSeat(label) {
  const match = /^([A-Z]+)(\d+)$/.exec(String(label).trim().toUpperCase());
  if (!match) throw new Error(`bad seat: ${label}`);
  return { row: rowIndex(match[1]), number: Number(match[2]) };
}

function seatLabel(row, number) {
  return `${rowName(row)}${number}`;
}

// Every seat of a hall, front row first.
function allSeats(hall) {
  const labels = [];
  for (let row = 0; row < hall.rows; row += 1) {
    for (let number = 1; number <= hall.perRow; number += 1) labels.push(seatLabel(row, number));
  }
  return labels;
}

function exists(hall, label) {
  const { row, number } = parseSeat(label);
  return row >= 0 && row < hall.rows && number >= 1 && number <= hall.perRow;
}

// `count` neighbouring free seats, or null. hall.aisles lists the seat numbers after which there is an aisle.
function bestAvailable(hall, taken, count) {
  const aisles = new Set(hall.aisles || []);
  for (let row = 0; row < hall.rows; row += 1) {
    let block = [];
    for (let number = 1; number <= hall.perRow; number += 1) {
      const label = seatLabel(row, number);
      if (taken.has(label)) block = [];
      else block.push(label);
      if (block.length === count) return block;
      if (aisles.has(number)) block = [];
    }
  }
  return null;
}

module.exports = { rowName, rowIndex, parseSeat, seatLabel, allSeats, exists, bestAvailable };
