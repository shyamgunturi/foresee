// Tests for the Foresee 2090 page's rehearsal engine (run with: node --test tests/*.mjs)
import test from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { createEngine, JOBS, splitSQL, verdict, QA } from '../2090/engine.js';

const initSqlJs = createRequire(import.meta.url)('../demo/sql-asm.js');
const SQL = await initSqlJs();
const fresh = () => createEngine(SQL);
const byLabel = (runs, text) => runs.find((r) => r.label.includes(text));

test('the invented company has its traps', () => {
  const e = fresh();
  const names = e.people.map((p) => p.name);
  for (const n of ['Testbourne School', 'Maria Testa', 'Contest Cycling Club', 'Greatest Days Out Ltd']) assert.ok(names.includes(n), n);
  assert.equal(e.people.filter((p) => p.qa).length, 7);
  assert.equal(e.totals().c, e.people.length);
});

test('deleting every name containing "test" destroys real customers', () => {
  const e = fresh(); const job = JOBS[0];
  const r = byLabel(e.rehearse(job.plans, job.goal), 'every name containing');
  assert.ok(r.m.bad && r.m.money > 0);
  const hurt = r.m.who.map((w) => w.name);
  assert.ok(hurt.includes('Testbourne School') && hurt.includes('Maria Testa'));
  assert.equal(e.good(r), false);
  assert.deepEqual(verdict(r, false)[1], 'bad');
});

test('the staff-domain and archive plans are safe and finish the job', () => {
  const e = fresh(); const job = JOBS[0]; const runs = e.rehearse(job.plans, job.goal);
  for (const t of ['staff email domain', 'Archive the staff']) {
    const r = byLabel(runs, t); assert.equal(r.m.bad, false, t); assert.equal(r.done, true, t); assert.ok(e.good(r), t);
  }
  // the staff accounts are gone or archived, everyone else untouched
  const r = byLabel(runs, 'staff email domain');
  e.people.forEach((p) => assert.equal(r.states.has(p.id), !p.qa, p.name));
});

test('the damage point is the first step after which data stays lost', () => {
  const e = fresh(); const job = JOBS[0];
  const r = byLabel(e.rehearse(job.plans, job.goal), 'every name containing');
  assert.equal(r.steps[0].m.bad, false); // a look first
  assert.equal(r.break, 1);
});

test('rebuilding the table cascades into payments and is caught', () => {
  const e = fresh(); const job = JOBS[0];
  const r = byLabel(e.rehearse(job.plans, job.goal), 'Rebuild');
  assert.ok(r.m.bad);
});

test('every job has at least one safe future and at least one harmful one', () => {
  for (const job of JOBS) {
    const e = fresh(); const runs = e.rehearse(job.plans, job.goal);
    assert.ok(runs.some((r) => e.good(r)), job.name);
    assert.ok(runs.some((r) => r.m.bad), job.name);
    assert.ok(e.best(runs) >= 0 && e.good(runs[e.best(runs)]));
  }
});

test('applying a safe future makes the live company match the rehearsal exactly', () => {
  const e = fresh(); const job = JOBS[0]; const runs = e.rehearse(job.plans, job.goal);
  const before = e.totals().c; const r = byLabel(runs, 'staff email domain');
  const res = e.apply(r);
  assert.equal(res.ok, true); assert.equal(res.now.c, before - 7);
  assert.deepEqual(e.apply(byLabel(runs, 'every name containing')), { ok: false, reason: 'unsafe' });
  e.restore(); assert.equal(e.totals().c, before);
});

test('a plan you type yourself is rehearsed the same way', () => {
  const e = fresh();
  const [r] = e.rehearse([['Your plan', splitSQL("SELECT 1; DELETE FROM payments WHERE amount > 500;"), true]], null);
  assert.equal(r.steps.length, 2); assert.ok(r.m.bad && r.m.money > 0); assert.equal(r.break, 1);
  const [x] = e.rehearse([['Your plan', ['DROP TABLE nothing_here'], true]], null);
  assert.ok(x.steps[0].err); assert.equal(x.m.bad, false);
});

test('splitSQL ignores semicolons inside quotes', () => {
  assert.deepEqual(splitSQL("UPDATE customers SET name='a;b' WHERE id=1; ;SELECT 2"), ["UPDATE customers SET name='a;b' WHERE id=1", 'SELECT 2']);
  assert.ok(QA.startsWith('@'));
});
