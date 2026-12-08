import { expect, test } from 'vitest';
import type { A11yPage, VisualPage, VisualReport } from '../lib/api/scans';
import { domainRows, failRatio, percentOf, scopeChoice, trendRows, workflowSteps } from '../lib/dashboard';
import {
  a11yStatusText, changedPercent, countsSummary, coverageHint, coverageText, customPage, gateLook, notCapturedReason,
  notScannedReason, pendingChanges, visualChangeText,
} from '../lib/scans';

// Both dashboards and the scan panels (spec 0014, task 10, AC-11).

const steps = (input: Partial<Parameters<typeof workflowSteps>[0]>) => workflowSteps({
  requirements: 0, scenarios: 0, hasApprovedScenario: false, testCases: 0, hasScript: false, executions: 0, ...input,
}).map(({ state }) => state);

test('a workflow step is done only when every step before it is', () => {
  expect(steps({})).toEqual(['pending', 'pending', 'pending', 'pending', 'pending', 'pending', 'pending']);
  expect(steps({ requirements: 2 })).toEqual(['completed', 'active', 'pending', 'pending', 'pending', 'pending', 'pending']);
  // Runs without an approved scenario still stop at the approval step.
  expect(steps({ requirements: 1, scenarios: 3, testCases: 4, hasScript: true, executions: 2 }))
    .toEqual(['completed', 'completed', 'active', 'pending', 'pending', 'pending', 'pending']);
  expect(steps({ requirements: 1, scenarios: 1, hasApprovedScenario: true, testCases: 1, hasScript: true, executions: 1 }))
    .toEqual(Array(7).fill('completed'));
});

test('rates come from FastAPI text, and the fail rate needs runs', () => {
  expect(percentOf('85%')).toBe(85);
  expect(percentOf('')).toBe(0);
  expect(failRatio({ totalExecutions: 4, passRatio: '75%' })).toBe('25%');
  expect(failRatio({ totalExecutions: 0, passRatio: '0%' })).toBe('0%');
});

test('the scope follows the release and cycle of the top bar, else the whole project', () => {
  const release = { id: 'r1', name: 'R1' };
  const cycle = { id: 'c1', name: 'Sprint 1' };
  expect(scopeChoice('release', release, cycle)).toMatchObject({ scope: 'release', id: 'r1' });
  expect(scopeChoice('cycle', release, cycle)).toMatchObject({ scope: 'cycle', id: 'c1', label: 'Test cycle: Sprint 1' });
  expect(scopeChoice('cycle', release, null)).toMatchObject({ scope: 'project', id: null });
  expect(scopeChoice('project', release, cycle)).toMatchObject({ scope: 'project', id: null });
});

test('chart rows pair the parallel lists, and a missing count is zero', () => {
  expect(trendRows({ trendLabels: ['Dec 06', 'Dec 07'], trendPassed: [3, 1], trendFailed: [0] }))
    .toEqual([{ day: 'Dec 06', passed: 3, failed: 0 }, { day: 'Dec 07', passed: 1, failed: 0 }]);
  expect(domainRows({ domainLabels: ['general'], domainCountsData: [2] })).toEqual([{ domain: 'general', count: 2 }]);
});

test('a partial accessibility scan never reads as a clean pass', () => {
  const page = (url: string, error: string | null = null): A11yPage => ({ url, title: null, error });
  expect(coverageText([page('/a'), page('/b')])).toBe('');
  expect(coverageText([page('/a'), page('/b', 'requires_login')])).toBe('1 of 2 pages scanned. 1 skipped: needs login');
  expect(coverageText([page('/a', 'budget'), page('/b', 'requires_login'), page('/c', 'requires_login')]))
    .toBe('0 of 3 pages scanned. 3 skipped: page or time limit reached (1), needs login (2)');
  expect(coverageHint({ source: 'scan', login_status: 'not_requested', pages: [page('/b', 'requires_login')] })).toMatch(/Include pages behind login/);
  expect(coverageHint({ source: 'run', login_status: 'not_requested', pages: [page('/b', 'requires_login')] })).toBe('');
});

test('accessibility words match the old panel', () => {
  expect(gateLook('BLOCKED', 'accessibility')).toEqual({ label: 'Blocked', badge: 'destructive' });
  expect(gateLook(undefined, 'accessibility').label).toBe('Not scanned');
  expect(gateLook(undefined, 'visual').label).toBe('Not captured');
  expect(notScannedReason({ source: 'scan', gate_reason: 'scan_error' })).toMatch(/could not finish/);
  expect(notScannedReason({ source: 'run', gate_reason: 'disabled' })).toBe('Accessibility scanning is turned off for this project.');
  expect(a11yStatusText({ status: 'failed', error: 'timeout' })).toBe('Failed: The scan did not finish within 15 minutes and was stopped.');
  expect(countsSummary({ critical: 1, needs_review: 2 })).toBe('1 critical, 0 serious, 0 moderate, 0 minor, 2 to check manually');
});

test('a typed path must be on the project site, once', () => {
  const target = 'https://shop.example/home';
  expect(customPage('checkout', target, [])).toEqual({ url: 'https://shop.example/checkout' });
  expect(customPage('/cart#top', target, [])).toEqual({ url: 'https://shop.example/cart' });
  expect(customPage('https://evil.example/x', target, [])).toEqual({ error: 'Only pages on https://shop.example can be checked.' });
  expect(customPage('/home', target, ['https://shop.example/home'])).toEqual({ error: '/home is already in the list.' });
  expect(customPage('/x', null, [])).toEqual({ error: 'That is not a valid path.' });
});

test('visual pages and reports say why they show nothing', () => {
  const page = (status: VisualPage['status'], review: VisualPage['review'], extra: Partial<VisualPage> = {}): VisualPage => ({
    path_key: '/', page_id: status, url: '/', status, changed_ratio: 0.0123, size_changed: false, baseline_id: null,
    baseline_version: 1, ai_verdict: null, ai_summary: null, review, error: null, ...extra,
  });
  expect(changedPercent(0.0123)).toBe('1.23%');
  expect(changedPercent(0.00001)).toBe('<0.01%');
  expect(changedPercent(0)).toBe('0.00%');
  expect(visualChangeText(page('changed', 'pending', { size_changed: true }))).toBe('1.23% changed, size changed');
  expect(visualChangeText(page('error', null, { error: 'missing_file' }))).toBe('the screenshot file is missing');
  const report: VisualReport = { id: 'v1', status: 'completed', pages: [page('changed', 'pending'), page('changed', 'approved'), page('new', 'pending')] };
  expect(pendingChanges(report)).toBe(1);
  expect(notCapturedReason(report)).toBeNull();
  expect(notCapturedReason({ gate_reason: 'disabled' })).toBe('Visual regression is turned off for this project.');
  expect(notCapturedReason({ id: 'v2', status: 'running' })).toBe('The visual check is still running.');
});
