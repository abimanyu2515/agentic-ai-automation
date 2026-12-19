import { expect, test } from 'vitest';
import { type ExportItem, exportFileName, testCasesCsv } from '../lib/test-case-export';

const item = (change = {}): ExportItem => ({
  testCase: {
    id: 'a1', test_case_ref_id: 'US01-TC01', title: 'Sign in', preconditions: ['An account exists'], steps: ['Open the page', 'Say "hi", then go'],
    expected_result: 'The dashboard opens', priority: 'high', status: 'passed', confidence: 0.856, evaluation_status: 'approved', ...change,
  },
  scenario: { scenario_name: 'Happy path' },
  requirement: { title: 'Login', requirement_id: 'REQ-1', requirement_title: 'Login' },
}) as unknown as ExportItem;

test('a test case is one quoted row, led by the golden import columns', () => {
  const csv = testCasesCsv([item()]);
  expect(csv.startsWith('﻿"ref_id","title","preconditions","steps","expected_result",')).toBe(true);
  expect(csv).toContain('\r\n"US01-TC01","Sign in","1. An account exists","1. Open the page\n2. Say ""hi"", then go","The dashboard opens",'
    + '"REQ-1: Login","Happy path","high","Approved","86%","Passed","AI · model not recorded"\r\n');
});

test('text that looks like a formula stays text', () => {
  expect(testCasesCsv([item({ title: '=HYPERLINK("x")' })])).toContain(`"'=HYPERLINK(""x"")"`);
});

test('a test case without its scenario or ID still exports', () => {
  const csv = testCasesCsv([{ ...item({ test_case_ref_id: null }), scenario: null, requirement: null }]);
  expect(csv).toContain('\r\n"","Sign in"');
  expect(csv).toContain('"The dashboard opens","","","high"');
});

test('the file is named after one test case, or the day for more', () => {
  expect(exportFileName([item()])).toBe('test-case-US01-TC01.csv');
  expect(exportFileName([item({ test_case_ref_id: 'US/01 ../x' })])).toBe('test-case-US-01-x.csv');
  expect(exportFileName([item(), item()], new Date(2026, 11, 7))).toBe('test-cases-2026-12-07.csv');
});
