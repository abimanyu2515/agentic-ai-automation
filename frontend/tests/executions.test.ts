import { expect, test } from 'vitest';
import type { SavedRun } from '../lib/api/executions';
import type { Execution } from '../lib/playwright/execution-queue';
import {
  applyHealEvent, applyLive, batchOf, emptyLive, filterReports, flakyText, inCycle, liveHealCard, mergeRuns, refOptions,
  reportChoices, reportTotals, runStages, shownHealingRuns, triagePercent,
} from '../lib/executions';

const saved = (id: string, extra: Partial<SavedRun> = {}): SavedRun => ({
  id, test_case_id: `tc-${id}`, status: 'passed', duration_seconds: 2, error_message: null, screenshot_path: null,
  video_path: null, trace_path: null, executed_at: '2026-12-01T10:00:00Z', test_cycle_id: null, batch_id: null,
  failure_category: null, root_cause_summary: null, trace_analysis: null, screenshot_findings: null, suggest_retry: null,
  retest_pending_candidate: null, failing_step: null, evidence: null, confidence: null, flaky_score: null,
  frontend_error_detected: null, frontend_error_details: null, run_history_summary: null, jira_bug_id: null,
  jira_bug_url: null, bug_report_id: null, heal_rerun_of: null, heal_ids: null, ...extra,
});

const queued = (id: string, status: Execution['metadata']['status'], started = '2026-12-01T11:00:00Z'): Execution => ({
  metadata: { executionId: id, status, started, browser: 'chromium', testCaseIds: [`tc-${id}`] },
  script: '', timeline: [], artifacts: { screenshots: [], logs: [], console: [] },
});

test('each run is listed once, marked by kind, newest first (AC-14)', () => {
  const rows = mergeRuns(
    [saved('a', { executed_at: '2026-12-01T09:00:00Z' }), saved('w', { status: 'failed' })],
    { executions: [queued('w', 'completed'), queued('live', 'running')], workspaceIds: ['w', 'live'] },
  );
  expect(rows.map(({ id, kind }) => [id, kind])).toEqual([['live', 'workspace'], ['w', 'workspace'], ['a', 'backend']]);
});

test('FastAPI wins for a finished run, the queue for an active one', () => {
  const finished = mergeRuns([saved('w', { status: 'failed', failure_category: 'Product Bug' })], {
    executions: [queued('w', 'completed')], workspaceIds: ['w'],
  });
  expect(finished[0].status).toBe('failed');
  expect(finished[0].saved?.failure_category).toBe('Product Bug');

  const active = mergeRuns([saved('w', { status: 'failed' })], { executions: [queued('w', 'running')], workspaceIds: ['w'] });
  expect(active[0].status).toBe('running');
  expect(active[0].saved?.status).toBe('failed');
});

test('a run whose evidence folder is gone counts as a backend run', () => {
  expect(mergeRuns([saved('old')], null)[0].kind).toBe('backend');
});

test('the chosen cycle narrows the list, no cycle shows every run', () => {
  const rows = mergeRuns([saved('a', { test_cycle_id: 'c1' }), saved('b')], null);
  expect(inCycle(rows, 'c1').map(({ id }) => id)).toEqual(['a']);
  expect(inCycle(rows, null)).toHaveLength(2);
});

test('triage scores show as percentages, missing ones as N/A', () => {
  expect([0.876, 0, null, undefined, Number.NaN].map(triagePercent)).toEqual(['88%', '0%', 'N/A', 'N/A', 'N/A']);
  expect(flakyText({ flaky_score: 0.5, run_history_summary: { runs: 10, flips: 3 } })).toBe('50% (3 flips in the last 10 runs)');
});

test('the stages of a finished run follow its record', () => {
  const stages = runStages(saved('a', { status: 'failed', failure_category: 'Product Bug', heal_ids: ['h'] }), false);
  expect(stages.map(({ label, state }) => `${label}:${state}`)).toEqual([
    'Queued:done', 'Preparing:done', 'Running:done', 'Analysis:done', 'Self healing:done', 'Jira sync:active', 'Reporting:done', 'Finished:done',
  ]);
});

test('live events add up, and the run ends on Completed or Error', () => {
  let live = emptyLive();
  live = applyLive(live, { log: 'one', progress: 40, total_tasks: 5, remaining_tasks: 3, passed_count: 2 });
  live = applyLive(live, { log: 'two', current_state: 'CART' });
  expect(live).toMatchObject({ logs: ['one', 'two'], progress: 40, done: 2, total: 5, counts: { passed: 2 }, finished: false });
  expect(live.appState.current).toBe('CART');
  expect(applyLive(live, { status: 'Error', untracked: true })).toMatchObject({ finished: true, untracked: true, hasResult: false });
  expect(applyLive(live, { status: 'Completed', artifact: {} })).toMatchObject({ finished: true, hasResult: true });
});

test('the healing card follows the stream and keeps its final outcome', () => {
  let card = liveHealCard(true);
  card = applyHealEvent(card, { status: 'Execution Analysis' });
  expect(card.state).toBe('analyzing');
  card = applyHealEvent(card, { status: 'Self Healing', timeline: 'Healing locators', log: 'login button' });
  expect(card).toMatchObject({ state: 'running', text: 'Healing locators. login button' });
  card = applyHealEvent(card, { healing: { outcome: 'healed', message: 'Fixed', locator_heals: [{ key: 'login' }] } });
  expect(card).toMatchObject({ state: 'healed', text: 'Fixed', isFinal: true });
  expect(applyHealEvent(card, { status: 'Completed' }).state).toBe('healed');
  expect(applyHealEvent(liveHealCard(false), { status: 'Self Healing' }).state).toBe('off');
});

test('running healing runs are never hidden', () => {
  const run = (id: string, status: string) => ({ id, status }) as never;
  const runs = [...Array.from({ length: 7 }, (_, i) => run(`r${i}`, 'running')), run('done', 'finished')];
  expect(shownHealingRuns(runs, false)).toHaveLength(7);
  expect(shownHealingRuns(runs, true)).toHaveLength(8);
});

test('report filters read the US and TC parts of the reference', () => {
  const refs: Record<string, string> = { 'tc-a': 'US02-TC01', 'tc-b': 'us10-tc03', 'tc-c': 'LOGIN-1' };
  const refOf = (id: string) => refs[id] ?? null;
  const runs = [saved('a'), saved('b', { status: 'failed' }), saved('c')];
  expect(refOptions(runs, refOf)).toEqual({ us: ['US02', 'US10'], tc: ['TC01', 'TC03'] });
  expect(filterReports(runs, { us: 'US10', tc: '', status: '' }, refOf).map(({ id }) => id)).toEqual(['b']);
  expect(filterReports(runs, { us: '', tc: '', status: 'passed' }, refOf).map(({ id }) => id)).toEqual(['a', 'c']);
});

test('report totals count errors and skipped runs as blocked', () => {
  const totals = reportTotals([saved('a'), saved('b', { status: 'failed' }), saved('c', { status: 'error' }), saved('d', { status: 'skipped' })]);
  expect(totals).toMatchObject({ total: 4, passed: 1, failed: 1, blocked: 2, passRate: 25, averageSeconds: 2 });
});

test('batches are grouped and sorted with single runs, newest first', () => {
  const choices = reportChoices([
    saved('a', { executed_at: '2026-12-01T08:00:00Z' }),
    saved('b1', { batch_id: 'B', executed_at: '2026-12-01T09:00:00Z' }),
    saved('b2', { batch_id: 'B', status: 'failed', executed_at: '2026-12-01T09:05:00Z' }),
  ]);
  expect(choices.map(({ kind, id }) => `${kind}:${id}`)).toEqual(['batch:B', 'run:a']);
  expect(choices[0]).toMatchObject({ cases: 2, passed: 1 });
});

test('a batch reruns its test cases once, in the cycle they shared', () => {
  const runs = [saved('1', { batch_id: 'B', test_case_id: 'x', test_cycle_id: 'c' }), saved('2', { batch_id: 'B', test_case_id: 'x', test_cycle_id: 'c' })];
  expect(batchOf(runs, 'B')).toMatchObject({ testCaseIds: ['x'], testCycleId: 'c' });
  expect(batchOf([...runs, saved('3', { batch_id: 'B', test_case_id: 'y' })], 'B').testCycleId).toBeNull();
});
