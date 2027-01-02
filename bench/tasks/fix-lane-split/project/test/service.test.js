'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { Store } = require('../src/core');
const { TaskService } = require('../src/service');

test('completing a repeating task creates the next one', () => {
  const service = new TaskService(new Store(), '2026-03-02');
  service.add('Bins', { repeat: 'weekly', due: '2026-03-02' });
  const { next } = service.complete(1);
  assert.equal(next.due, '2026-03-09');
  assert.equal(service.list('status:open').length, 1);
});
