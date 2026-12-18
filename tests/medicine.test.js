'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const { medicineContext } = require('../app/static/medicine.js');

const hour = 3600000;
const at = Date.parse('2026-10-25T01:30:45Z');
function row(id, hours, medicine = 1) {
  return { id, medicine, ts: new Date(at + hours * hour).toISOString() };
}

test('backdating checks both neighbours, ignores the edited row and other medicines', () => {
  const events = [row(4, 1), row(3, 0), row(2, -1, 2), row(1, -2)];
  const result = medicineContext(events, 1, 3, at);
  assert.equal(result.previous.id, 1);
  assert.equal(result.next.id, 4);
  assert.equal(result.peak, 2);
});

test('the rolling count includes later windows affected by the new dose', () => {
  const events = [row(4, 17), row(3, 9), row(2, -4), row(1, -23)];
  assert.equal(medicineContext(events, 1, null, at).peak, 3);
});

test('exactly 24 hours apart never counts twice', () => {
  const events = [row(4, 24), row(3, 12), row(2, -12), row(1, -24)];
  assert.equal(medicineContext(events, 1, null, at).peak, 1);
});

test('same-second entries stay distinct and the most recent id is used for the hint', () => {
  const result = medicineContext([row(3, 0), row(2, 0)], 1, null, at);
  assert.equal(result.previous.id, 3);
  assert.equal(result.peak, 2);
  assert.equal(result.next, undefined);
});
