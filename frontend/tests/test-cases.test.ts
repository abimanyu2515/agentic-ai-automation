import { describe, expect, test } from 'vitest';
import { oldViewOf, routes } from '../lib/routes';
import {
  diffLines, generationState, healBadge, healDecisions, isAwaitingReview, ofApprovedScenarios, runSelectedState, stepsFromText,
  validationProgress, withoutScript, writeMissingScripts,
} from '../lib/test-cases';

const scenarios = [{ id: 's1', approved: true }, { id: 's2', approved: true }, { id: 's3', approved: false }];

test('only test cases of approved scenarios show', () => {
  const testCases = [{ scenario_id: 's1' }, { scenario_id: 's3' }, { scenario_id: 'gone' }] as never[];
  expect(ofApprovedScenarios(testCases, scenarios)).toEqual([{ scenario_id: 's1' }]);
});

test('pending and needs review wait for a decision, approved and rejected do not', () => {
  expect((['pending', 'needs_review', 'approved', 'rejected'] as const).map((evaluation_status) => isAwaitingReview({ evaluation_status })))
    .toEqual([true, true, false, false]);
});

test('generation needs an approved scenario without an approved test case', () => {
  expect(generationState([{ id: 's3', approved: false }], [])).toBe('no-approved-scenario');
  expect(generationState(scenarios, [{ scenario_id: 's1', evaluation_status: 'approved', playwright_script: null }])).toBe('ready');
  expect(generationState(scenarios, [
    { scenario_id: 's1', evaluation_status: 'approved', playwright_script: null },
    { scenario_id: 's2', evaluation_status: 'approved', playwright_script: null },
  ])).toBe('all-covered');
  // A test case that waits for review does not cover its scenario.
  expect(generationState([scenarios[0]], [{ scenario_id: 's1', evaluation_status: 'needs_review', playwright_script: null }])).toBe('ready');
  // One sent back to review with a script is kept (spec 0015, AC-9).
  expect(generationState([scenarios[0]], [{ scenario_id: 's1', evaluation_status: 'needs_review', playwright_script: 'x' }])).toBe('all-covered');
});

test('only the missing scripts are written, five at a time', async () => {
  const testCases = Array.from({ length: 8 }, (_, index) => ({ id: `t${index}`, playwright_script: index === 0 ? 'done' : null }));
  let running = 0;
  let most = 0;
  const written: string[] = [];
  const progress: [number, number][] = [];
  const count = await writeMissingScripts(testCases.map(({ id }) => id), testCases, async (id) => {
    most = Math.max(most, ++running);
    await new Promise((resolve) => setTimeout(resolve, 1));
    written.push(id);
    running--;
  }, (done, total) => progress.push([done, total]));
  expect(count).toBe(7);
  expect(written.sort()).toEqual(['t1', 't2', 't3', 't4', 't5', 't6', 't7']);
  expect(most).toBe(5);
  expect(progress.at(-1)).toEqual([7, 7]);
});

test('a failed script stops the batch with its reason', async () => {
  const testCases = [{ id: 'a', playwright_script: null }, { id: 'b', playwright_script: null }];
  await expect(writeMissingScripts(['a', 'b'], testCases, async (id) => {
    if (id === 'b') throw new Error('No locator');
  })).rejects.toThrow('No locator');
});

test('a script check ends when every test case has a final status, or one is gone', () => {
  const ids = ['a', 'b'];
  expect(validationProgress(ids, [{ id: 'a', script_validation_status: 'validated' }, { id: 'b', script_validation_status: 'running' }]))
    .toEqual({ finished: 1, total: 2, isDone: false });
  expect(validationProgress(ids, [{ id: 'a', script_validation_status: 'failed' }, { id: 'b', script_validation_status: 'unverified' }]).isDone)
    .toBe(true);
  expect(validationProgress(ids, [{ id: 'a', script_validation_status: 'running' }]).isDone).toBe(true);
});

test('a script repair has a text badge and the decisions its status allows', () => {
  expect(healBadge(null)).toBeNull();
  expect(healBadge({ status: 'applied' })?.label).toBe('Script repaired');
  expect(healBadge({ status: 'suggested' })?.label).toBe('Script suggestion');
  expect(healBadge({ status: 'reverted' })).toBeNull();
  expect(['suggested', 'applied', 'accepted', 'rejected'].map(healDecisions)).toEqual([['accept', 'reject'], ['revert'], ['revert'], []]);
});

test('the diff marks the lines the other script lacks', () => {
  expect(diffLines('a\nb\nc', 'a\nc\nd')).toEqual([
    { text: 'a', isChanged: false }, { text: 'b', isChanged: true }, { text: 'c', isChanged: false },
  ]);
});

test('steps are one per line, without blank lines', () => {
  expect(stepsFromText(' Open the page \n\nSign in\n')).toEqual(['Open the page', 'Sign in']);
});

test('backend run, batch, and report pages are in the new app (task 8)', () => {
  expect(routes.execution('p', 'e1')).toBe('/projects/p/executions/e1');
  expect(routes.batch('p', 'b1')).toBe('/projects/p/batches/b1');
  expect(routes.executionReport('p', 'e1')).toBe('/projects/p/executions/e1/report');
  expect(routes.batchReport('p', 'b1')).toBe('/projects/p/batches/b1/report');
  expect(routes.bugs('p', { report: 'r1' })).toBe('/projects/p/bugs?report=r1');
  // No old view stands in for them any more.
  expect(oldViewOf('executions/e1', true)).toBeNull();
  expect(oldViewOf('batches/b1', true)).toBeNull();
  expect(oldViewOf('batches/b1/report', true)).toBeNull();
  expect(oldViewOf('test-cases', true)).toBe('testcases');
  expect(routes.workspace('p', { test_case_ids: ['a', 'b'], test_cycle_id: undefined })).toBe('/projects/p/workspace?test_case_ids=a%2Cb');
});

describe('the run buttons follow every route they call (spec 0014, AC-10)', () => {
  const approved = { evaluation_status: 'approved' } as const;
  const testCases = [
    { id: 'a', title: 'A', playwright_script: 'x', ...approved },
    { id: 'b', title: 'B', playwright_script: null, ...approved },
    { id: 'c', title: 'C', playwright_script: '', ...approved },
  ];
  const all = { canRun: true, canWrite: true, canOpenWorkspace: true };

  test('only test cases without a script need one written', () => {
    expect(withoutScript(['a', 'b', 'c', 'gone'], testCases)).toEqual(['b', 'c']);
  });

  test('without the run permission both buttons are hidden', () => {
    expect(runSelectedState(['a'], testCases, { ...all, canRun: false })).toEqual({ showBackend: false, showWorkspace: false, blocked: null });
  });

  test('without the workspace page only Run Selected Batch is hidden', () => {
    expect(runSelectedState(['a'], testCases, { ...all, canOpenWorkspace: false })).toEqual({ showBackend: true, showWorkspace: false, blocked: null });
  });

  test('a role that may not write scripts runs test cases that have one', () => {
    expect(runSelectedState(['a'], testCases, { ...all, canWrite: false }).blocked).toBeNull();
  });

  test('a role that may not write scripts is told why a selection without them cannot run', () => {
    expect(runSelectedState(['a', 'b'], testCases, { ...all, canWrite: false }).blocked)
      .toBe('1 selected test case has no script, and writing scripts needs the Playwright.create permission.');
    expect(runSelectedState(['b', 'c'], testCases, { ...all, canWrite: false }).blocked)
      .toBe('2 selected test cases have no script, and writing scripts needs the Playwright.create permission.');
  });

  test('a role that may write scripts is never blocked by missing ones', () => {
    expect(runSelectedState(['b', 'c'], testCases, all).blocked).toBeNull();
  });

  test('an unapproved test case blocks the whole selection, named before any script is written (spec 0015, AC-2)', () => {
    const waiting = [...testCases, { id: 'd', title: 'D', playwright_script: 'x', evaluation_status: 'needs_review' as const }];
    expect(runSelectedState(['a', 'd'], waiting, all).blocked).toBe('Approve these test cases before they run: D.');
    // It comes before the missing script reason.
    expect(runSelectedState(['b', 'd'], waiting, { ...all, canWrite: false }).blocked).toBe('Approve these test cases before they run: D.');
  });

  test('a long refusal names five and counts the rest', () => {
    const many = Array.from({ length: 7 }, (_, i) => ({ id: `p${i}`, title: `P${i}`, playwright_script: 'x', evaluation_status: 'pending' as const }));
    expect(runSelectedState(many.map(({ id }) => id), many, all).blocked)
      .toBe('Approve these test cases before they run: P0, P1, P2, P3, P4 and 2 more.');
  });
});
