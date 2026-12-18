import { test } from 'node:test';
import assert from 'node:assert/strict';
import { parseRa, parseDec, formatRa, formatDec } from './coords.ts';

const close = (a: number | null, b: number, eps = 1e-4) =>
  assert.ok(a !== null && Math.abs(a - b) < eps, `${a} != ${b}`);

test('parseRa: formats sexagésimaux et décimal', () => {
  close(parseRa('05:34:31.9'), 5 + 34 / 60 + 31.9 / 3600);
  close(parseRa('5h34m32s'), 5 + 34 / 60 + 32 / 3600);
  close(parseRa('5h 34m 32s'), 5 + 34 / 60 + 32 / 3600);
  close(parseRa('5 34 32'), 5 + 34 / 60 + 32 / 3600);
  close(parseRa('5.576'), 5.576);
  close(parseRa('5,576'), 5.576);
  close(parseRa('05:34'), 5 + 34 / 60);
});

test('parseRa: hors bornes ou illisible → null', () => {
  for (const s of ['24', '24:00:00', '-1', '5:60:00', 'abc', '', '5:34:31:2']) assert.equal(parseRa(s), null, s);
});

test('parseDec: formats et signe', () => {
  close(parseDec('+22:00:52'), 22 + 52 / 3600);
  close(parseDec(`22°00'52"`), 22 + 52 / 3600);
  close(parseDec('22° 00′ 52″'), 22 + 52 / 3600);
  close(parseDec('-00:30:00'), -0.5);
  close(parseDec('-5.5'), -5.5);
  close(parseDec('-5 30'), -5.5);
});

test('parseDec: hors bornes ou illisible → null', () => {
  for (const s of ['91', '-90:00:01', 'abc', '', '10:61:00']) assert.equal(parseDec(s), null, s);
});

test('formatRa / formatDec: aller-retour', () => {
  assert.equal(formatRa(5 + 34 / 60 + 32 / 3600), '05h34m32s');
  assert.equal(formatDec(22 + 52 / 3600), '+22°00′52″');
  assert.equal(formatDec(-0.5), '-00°30′00″');
  assert.equal(formatRa(23.99999), '00h00m00s');
  close(parseRa(formatRa(12.3456)), 12.3456, 1e-3);
  close(parseDec(formatDec(-41.27)), -41.27, 1e-3);
});
