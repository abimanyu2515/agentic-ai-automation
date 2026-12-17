import type { Requirement } from '@/lib/api/requirements';
import type { Scenario } from '@/lib/api/scenarios';
import type { TestCase } from '@/lib/api/test-cases';
import { aiLabelText } from '@/lib/ai-provenance';
import { requirementLabel } from '@/lib/requirements';
import { EVALUATION, runBadge } from '@/lib/test-cases';

export interface ExportItem {
  testCase: TestCase;
  scenario: Scenario | null;
  requirement: Requirement | null;
}

/** The first five are the golden dataset import columns (spec 0023), so an exported file can be imported there. */
const COLUMNS = [
  'ref_id', 'title', 'preconditions', 'steps', 'expected_result', 'requirement', 'scenario', 'priority', 'evaluation', 'score', 'last_run',
  'written_by',
];

/** Excel runs a cell that starts with one of these as a formula, so it gets a leading apostrophe. */
const cell = (value: string) => `"${(/^\s*[=+\-@]/.test(value) ? `'${value}` : value).replaceAll('"', '""')}"`;

const numbered = (items: string[]) => items.map((item, index) => `${index + 1}. ${item}`).join('\n');

/** One row per test case. The BOM makes Excel read it as UTF-8. Scripts and test data are left out. */
export function testCasesCsv(items: ExportItem[]): string {
  const rows = items.map(({ testCase, scenario, requirement }) => [
    testCase.test_case_ref_id ?? '',
    testCase.title,
    numbered(testCase.preconditions),
    numbered(testCase.steps),
    testCase.expected_result,
    requirement ? requirementLabel(requirement) : '',
    scenario?.scenario_name ?? '',
    testCase.priority,
    EVALUATION[testCase.evaluation_status].label,
    `${Math.round(testCase.confidence * 100)}%`,
    runBadge(testCase.status).label,
    // The AI label of the page goes with the content (spec 0017).
    aiLabelText(testCase.ai_provenance?.steps, { unknownIsAI: true })?.text ?? '',
  ]);
  return `﻿${[COLUMNS, ...rows].map((row) => row.map(cell).join(',')).join('\r\n')}\r\n`;
}

/** Named after the test case when there is one, else after the day. */
export function exportFileName(items: ExportItem[], now = new Date()): string {
  if (items.length === 1) {
    const { test_case_ref_id: refId, id } = items[0].testCase;
    return `test-case-${(refId || id).replace(/[^\w-]+/g, '-')}.csv`;
  }
  const day = [now.getFullYear(), now.getMonth() + 1, now.getDate()].map((part) => String(part).padStart(2, '0')).join('-');
  return `test-cases-${day}.csv`;
}
