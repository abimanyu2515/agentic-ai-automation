import type { Scenario } from '@/lib/api/scenarios';
import type { EvaluationStatus, HealDecision, ScriptHeal, ScriptValidationStatus, TestCase } from '@/lib/api/test-cases';

type BadgeVariant = 'success' | 'warning' | 'destructive' | 'outline';

export const EVALUATION: Record<EvaluationStatus, { label: string; variant: BadgeVariant }> = {
  pending: { label: 'Pending', variant: 'outline' },
  needs_review: { label: 'Needs review', variant: 'warning' },
  approved: { label: 'Approved', variant: 'success' },
  rejected: { label: 'Rejected', variant: 'destructive' },
};

export const VALIDATION: Record<ScriptValidationStatus, { label: string; variant: BadgeVariant }> = {
  unverified: { label: 'Unverified', variant: 'outline' },
  running: { label: 'Checking', variant: 'warning' },
  validated: { label: 'Validated', variant: 'success' },
  failed: { label: 'Failed', variant: 'destructive' },
};

/** The result of the last run. */
export function runBadge(status: string): { label: string; variant: BadgeVariant } {
  if (status === 'passed') return { label: 'Passed', variant: 'success' };
  if (status === 'failed') return { label: 'Failed', variant: 'destructive' };
  if (status === 'blocked') return { label: 'Blocked', variant: 'warning' };
  return { label: status ? status.replaceAll('_', ' ') : 'pending', variant: 'outline' };
}

/** Test cases are written only from approved scenarios, so only those show. */
export const ofApprovedScenarios = (testCases: TestCase[], scenarios: Pick<Scenario, 'id' | 'approved'>[]) => {
  const approved = new Set(scenarios.filter(({ approved }) => approved).map(({ id }) => id));
  return testCases.filter(({ scenario_id }) => approved.has(scenario_id));
};

/** In the review queue (spec 0014, *Value sourcing*): no decision yet, and its scenario is approved. */
export const isAwaitingReview = ({ evaluation_status }: Pick<TestCase, 'evaluation_status'>) =>
  evaluation_status === 'pending' || evaluation_status === 'needs_review';

export type Generation = 'no-approved-scenario' | 'all-covered' | 'ready';

/** FastAPI keeps this test case when it generates again: an approved one, or one sent back to review that has a script (spec 0015, AC-9). */
export const isKept = ({ evaluation_status: status, playwright_script: script }: Pick<TestCase, 'evaluation_status' | 'playwright_script'>) =>
  status === 'approved' || (status === 'needs_review' && !!script);

/** FastAPI skips a scenario whose test case it keeps. */
export function generationState(
  scenarios: Pick<Scenario, 'id' | 'approved'>[], testCases: Pick<TestCase, 'scenario_id' | 'evaluation_status' | 'playwright_script'>[],
): Generation {
  const approved = scenarios.filter(({ approved }) => approved);
  if (!approved.length) return 'no-approved-scenario';
  const covered = new Set(testCases.filter(isKept).map(({ scenario_id }) => scenario_id));
  return approved.every(({ id }) => covered.has(id)) ? 'all-covered' : 'ready';
}

/** These test cases that have no script yet. */
export const withoutScript = (ids: string[], testCases: Pick<TestCase, 'id' | 'playwright_script'>[]) =>
  ids.filter((id) => testCases.find((testCase) => testCase.id === id && !testCase.playwright_script));

export interface RunPermissions {
  /** `Executions.create`: the run itself. */
  canRun: boolean;
  /** `Playwright.create`: writing the scripts the selection lacks. */
  canWrite: boolean;
  /** `Playwright.view`: the workspace page Run Selected Batch opens. */
  canOpenWorkspace: boolean;
}

/** How many unapproved titles a refusal names before it says "and N more". */
const NAMED = 5;

/**
 * The two run buttons (spec 0014, *Buttons that call more than one route*): shown
 * for the run permission, hidden without the page they open, and disabled with the
 * reason when the selection holds an unapproved test case (spec 0015, AC-2: the
 * backend refuses the whole batch) or needs scripts the role may not write.
 */
export function runSelectedState(
  ids: string[], testCases: Pick<TestCase, 'id' | 'title' | 'playwright_script' | 'evaluation_status'>[],
  { canRun, canWrite, canOpenWorkspace }: RunPermissions,
) {
  const unapproved = testCases.filter(({ id, evaluation_status: status }) => ids.includes(id) && status !== 'approved').map(({ title }) => title);
  const missing = canRun && !canWrite ? withoutScript(ids, testCases).length : 0;
  const more = unapproved.length > NAMED ? ` and ${unapproved.length - NAMED} more` : '';
  const blocked = unapproved.length
    ? `Approve these test cases before they run: ${unapproved.slice(0, NAMED).join(', ')}${more}.`
    : missing
      ? `${missing} selected test ${missing === 1 ? 'case has' : 'cases have'} no script, and writing scripts needs the Playwright.create permission.`
      : null;
  return { showBackend: canRun, showWorkspace: canRun && canOpenWorkspace, blocked };
}

/**
 * Write a script for each of these test cases that has none, five at a time,
 * and stop at the first failure. Reports (written, total) as it goes.
 */
export async function writeMissingScripts(
  ids: string[], testCases: Pick<TestCase, 'id' | 'playwright_script'>[], write: (id: string) => Promise<unknown>,
  onProgress: (written: number, total: number) => void = () => {},
): Promise<number> {
  const missing = withoutScript(ids, testCases);
  let written = 0;
  for (let start = 0; start < missing.length; start += 5) {
    onProgress(written, missing.length);
    const results = await Promise.allSettled(missing.slice(start, start + 5).map(async (id) => {
      await write(id);
      onProgress(++written, missing.length);
    }));
    const failed = results.find((result): result is PromiseRejectedResult => result.status === 'rejected');
    if (failed) throw failed.reason;
  }
  return written;
}

const FINISHED: ScriptValidationStatus[] = ['validated', 'failed', 'unverified'];

/** How far a script check of these test cases is. Done once every one has a final status. */
export function validationProgress(ids: string[], testCases: Pick<TestCase, 'id' | 'script_validation_status'>[]) {
  const checked = testCases.filter(({ id }) => ids.includes(id));
  const finished = checked.filter(({ script_validation_status: status }) => FINISHED.includes(status)).length;
  // A test case deleted meanwhile is never checked.
  return { finished, total: ids.length, isDone: checked.length < ids.length || finished === ids.length };
}

export const HEAL_STATUS: Record<string, string> = {
  applied: 'Applied by self healing',
  suggested: 'Waiting for review',
  accepted: 'Accepted',
  rejected: 'Rejected',
  reverted: 'Reverted',
};

/** A text badge beside the validation badge, so the color is never the only sign. */
export function healBadge(heal: Pick<ScriptHeal, 'status'> | null): { label: string; variant: BadgeVariant } | null {
  if (heal?.status === 'applied' || heal?.status === 'accepted') return { label: 'Script repaired', variant: 'success' };
  if (heal?.status === 'suggested') return { label: 'Script suggestion', variant: 'warning' };
  return null;
}

export function healDecisions(status: string): HealDecision[] {
  if (status === 'suggested') return ['accept', 'reject'];
  if (status === 'applied' || status === 'accepted') return ['revert'];
  return [];
}

export interface DiffLine {
  text: string;
  /** Not in the other script. */
  isChanged: boolean;
}

/** A line is marked when the other script does not have it. Shared lines stay plain. */
export function diffLines(script: string, other: string): DiffLine[] {
  const others = new Set(other.split('\n'));
  return script.split('\n').map((text) => ({ text, isChanged: !others.has(text) }));
}

/** The editor gives one line per step. Blank lines are dropped. */
export const stepsFromText = (text: string) => text.split('\n').map((step) => step.trim()).filter(Boolean);
