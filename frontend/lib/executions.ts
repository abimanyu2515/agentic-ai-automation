import type { BugStatus, HealingRun, LocatorHeal, SavedRun } from '@/lib/api/executions';
import type { ProjectRuns } from '@/lib/api/workspace';
import type { Execution } from '@/lib/playwright/execution-queue';
import type { BadgeVariant } from '@/lib/run-status';

// What the Executions, run, batch, Bugs, and Reports pages show (spec 0014, task 8).

export type RunKind = 'backend' | 'workspace';

/** One row of the Executions list: a run, whichever server knows it. */
export interface RunRow {
  id: string;
  kind: RunKind;
  status: string;
  testCaseIds: string[];
  started: string;
  duration: number;
  /** The FastAPI record, with the triage. Null while a workspace run has not reported back. */
  saved: SavedRun | null;
  testCycleId: string | null;
}

const ACTIVE = new Set(['queued', 'running', 'paused']);

function fromQueue(run: Execution): Omit<RunRow, 'kind'> {
  const { metadata } = run;
  return {
    id: metadata.executionId,
    status: metadata.status,
    testCaseIds: metadata.testCaseIds ?? [],
    started: metadata.started,
    duration: metadata.duration ?? 0,
    saved: null,
    testCycleId: metadata.testCycleId ?? null,
  };
}

function fromSaved(run: SavedRun): Omit<RunRow, 'kind'> {
  return {
    id: run.id,
    status: run.status,
    testCaseIds: [run.test_case_id],
    started: run.executed_at,
    duration: run.duration_seconds,
    saved: run,
    testCycleId: run.test_cycle_id,
  };
}

/**
 * The combined list (spec 0014, AC-14 and *Value sourcing*): one row per execution ID,
 * newest first. FastAPI wins for a finished run, the queue for an active one. A run is
 * a workspace run when its ID is in `workspaceIds`, else a backend run.
 */
export function mergeRuns(saved: SavedRun[], live: Pick<ProjectRuns, 'executions' | 'workspaceIds'> | null): RunRow[] {
  const rows = new Map<string, Omit<RunRow, 'kind'>>();
  for (const run of saved) rows.set(run.id, fromSaved(run));
  for (const run of live?.executions ?? []) {
    const id = run.metadata.executionId;
    const known = rows.get(id);
    if (!known) rows.set(id, fromQueue(run));
    else if (ACTIVE.has(run.metadata.status)) rows.set(id, { ...fromQueue(run), saved: known.saved });
  }
  const workspace = new Set(live?.workspaceIds ?? []);
  const time = (row: Omit<RunRow, 'kind'>) => new Date(row.started).getTime() || 0;
  return Array.from(rows.values(), (row): RunRow => ({ ...row, kind: workspace.has(row.id) ? 'workspace' : 'backend' }))
    .sort((a, b) => time(b) - time(a));
}

/** The list of the chosen cycle, as the old view did. No cycle: every run. */
export const inCycle = (rows: RunRow[], cycleId: string | null) =>
  cycleId ? rows.filter((row) => row.testCycleId === cycleId) : rows;

export const isFailure = (status: string) => status === 'failed' || status === 'error';

/** A score of the log analyser, 0 to 1, as a percentage. */
export function triagePercent(value: number | null | undefined): string {
  return typeof value === 'number' && Number.isFinite(value) ? `${Math.round(value * 100)}%` : 'N/A';
}

export function categoryVariant(category: string): BadgeVariant {
  if (category === 'Product Bug') return 'destructive';
  if (category === 'Test Environment Issue') return 'warning';
  return 'outline';
}

/** Flaky from recent run history, the same 50% line the old list used. */
export const isFlaky = (run: Pick<SavedRun, 'flaky_score'>) => typeof run.flaky_score === 'number' && run.flaky_score >= 0.5;

export function flakyText(run: Pick<SavedRun, 'flaky_score' | 'run_history_summary'>): string {
  const history = run.run_history_summary;
  const base = triagePercent(run.flaky_score);
  return history?.runs ? `${base} (${history.flips ?? 0} flips in the last ${history.runs} runs)` : base;
}

// ── A finished backend run ──────────────────────────────────────────

export type StageState = 'done' | 'active' | 'waiting';

/** The steps of a finished backend run, from its saved record. */
export function runStages(run: SavedRun, hasReport: boolean): { label: string; state: StageState }[] {
  const ran = ['passed', 'failed', 'error', 'skipped'].includes(run.status);
  const failed = isFailure(run.status);
  const stages: { label: string; state: StageState }[] = [
    { label: 'Queued', state: 'done' },
    { label: 'Preparing', state: 'done' },
    { label: 'Running', state: ran ? 'done' : 'active' },
    { label: 'Analysis', state: run.analysis_status === 'pending' ? 'active' : run.failure_category ? 'done' : failed ? 'active' : 'waiting' },
  ];
  if (run.heal_rerun_of || run.heal_ids?.length) stages.push({ label: 'Self healing', state: 'done' });
  stages.push({
    label: 'Jira sync',
    state: run.jira_bug_id ? 'done' : run.status === 'failed' && run.failure_category === 'Product Bug' ? 'active' : 'waiting',
  });
  stages.push({ label: 'Reporting', state: hasReport || ran ? 'done' : 'waiting' });
  stages.push({ label: 'Finished', state: ran ? 'done' : 'waiting' });
  return stages;
}

// ── Live events from FastAPI ────────────────────────────────────────

/** One event of the backend run stream or the batch stream. Every field is optional. */
export interface LiveEvent {
  status?: string;
  log?: string;
  timeline?: string;
  stage?: string;
  progress?: number;
  etr?: string;
  total_tasks?: number;
  remaining_tasks?: number;
  passed_count?: number;
  failed_count?: number;
  skipped_count?: number;
  current_state?: string;
  next_required_state?: string;
  navigation_decision?: string;
  current_retry?: number;
  current_dataset_row?: string | number;
  artifact?: unknown;
  untracked?: boolean;
  healing?: Partial<HealingRun>;
  activity?: { seq: number; agent: string; message: string; ai: boolean; at: string };
}

export interface LiveState {
  logs: string[];
  progress: number;
  stage: string | null;
  etr: string | null;
  done: number | null;
  total: number | null;
  counts: { passed: number; failed: number; skipped: number };
  appState: { current: string | null; next: string | null; decision: string | null; retry: number; row: string | null };
  /** `Completed` or `Error` arrived. */
  finished: boolean;
  /** The batch is not tracked on this server, so there is no live view. */
  untracked: boolean;
  /** The run produced a result. A broken run has none. */
  hasResult: boolean;
}

export const emptyLive = (): LiveState => ({
  logs: [], progress: 0, stage: null, etr: null, done: null, total: null,
  counts: { passed: 0, failed: 0, skipped: 0 },
  appState: { current: null, next: null, decision: null, retry: 0, row: null },
  finished: false, untracked: false, hasResult: false,
});

/** Both streams end with `Completed`, the batch stream also with `Error`. */
export const endsLive = (event: LiveEvent) => event.status === 'Completed' || event.status === 'Error';

export function applyLive(state: LiveState, event: LiveEvent): LiveState {
  const next = { ...state, counts: { ...state.counts }, appState: { ...state.appState } };
  if (event.log) next.logs = [...state.logs, event.log];
  if (event.progress !== undefined) next.progress = event.progress;
  if (event.stage !== undefined) next.stage = event.stage;
  if (event.etr !== undefined) next.etr = event.etr;
  if (event.total_tasks !== undefined) {
    next.total = event.total_tasks;
    next.done = event.total_tasks - (event.remaining_tasks ?? event.total_tasks);
  }
  if (event.passed_count !== undefined) next.counts.passed = event.passed_count;
  if (event.failed_count !== undefined) next.counts.failed = event.failed_count;
  if (event.skipped_count !== undefined) next.counts.skipped = event.skipped_count;
  if (event.current_state !== undefined) next.appState.current = event.current_state;
  if (event.next_required_state !== undefined) next.appState.next = event.next_required_state;
  if (event.navigation_decision !== undefined) next.appState.decision = event.navigation_decision;
  if (event.current_retry !== undefined) next.appState.retry = event.current_retry;
  if (event.current_dataset_row !== undefined) next.appState.row = String(event.current_dataset_row);
  if (event.untracked) next.untracked = true;
  if (endsLive(event)) {
    next.finished = true;
    next.hasResult = Boolean(event.artifact) || event.status === 'Completed';
  }
  return next;
}

// ── Self healing (spec 0011) ────────────────────────────────────────

export const HEAL_OUTCOMES: Record<string, string> = {
  waiting: 'Waiting', analyzing: 'Waiting for analysis', running: 'Running',
  healed: 'Healed', suggested: 'Suggestion waiting', reverted: 'Not kept',
  skipped: 'Skipped', not_needed: 'Not needed', off: 'Off', interrupted: 'Interrupted',
};

export const HEAL_STAGES: Record<string, string> = {
  queued: 'Queued',
  running_test: 'Running the test',
  analyzing: 'Analyzing the failure',
  heal_locators: 'Healing locators',
  verify_locators: 'Checking healed locators',
  repair_script: 'Repairing the script',
  verify_script: 'Checking the repaired script',
  rerun: 'Rerunning with the fix',
  reporting: 'Saving the report',
  completed: 'Finished',
};

export function healOutcomeVariant(state: string): BadgeVariant {
  if (state === 'healed') return 'success';
  if (state === 'running' || state === 'analyzing') return 'default';
  if (state === 'suggested' || state === 'interrupted') return 'warning';
  if (state === 'reverted') return 'destructive';
  return 'outline';
}

export function describeChange({ status, verified }: LocatorHeal): string {
  if (status === 'applied' && verified === 'passed') return 'kept, the rerun passed';
  if (status === 'applied' && verified === 'failed') return 'put back as a suggestion, the rerun failed';
  if (status === 'applied' && verified === 'pending_script_repair') return 'resolved, script repair follows';
  if (status === 'applied') return 'applied, checking with a rerun';
  if (status === 'suggested') return 'saved as a suggestion for review';
  return status ?? '';
}

/** "2 locators, 1 script", or a dash. */
export function changeSummary(run: Pick<HealingRun, 'locator_heals' | 'script_heals'>): string {
  const count = (list: unknown[] | undefined, word: string) => {
    const n = list?.length ?? 0;
    return n ? `${n} ${word}${n === 1 ? '' : 's'}` : '';
  };
  return [count(run.locator_heals, 'locator'), count(run.script_heals, 'script')].filter(Boolean).join(', ') || '-';
}

/** The state of a healing run: its stage while it runs, else its outcome. */
export function healState(run: Pick<HealingRun, 'status' | 'stage' | 'outcome'>): { state: string; label: string } {
  if (run.status === 'running') return { state: 'running', label: HEAL_STAGES[run.stage] ?? 'Running' };
  const state = run.outcome ?? 'skipped';
  return { state, label: HEAL_OUTCOMES[state] ?? state };
}

/** Running runs come first from FastAPI and are never hidden. */
export const HEAL_ROWS_SHOWN = 5;
export function shownHealingRuns(runs: HealingRun[], showAll: boolean): HealingRun[] {
  const running = runs.filter((run) => run.status === 'running').length;
  return showAll ? runs : runs.slice(0, Math.max(HEAL_ROWS_SHOWN, running));
}

/** The card of a live run, from the stream: what self healing is doing now. */
export interface HealCard {
  state: string;
  text: string;
  healing: Pick<HealingRun, 'locator_heals' | 'script_heals'>;
  isFinal: boolean;
}

export const liveHealCard = (enabled: boolean): HealCard => enabled
  ? { state: 'waiting', text: 'Watching the run. Self healing starts after the failure analysis if a locator or the script needs fixing.', healing: { locator_heals: [], script_heals: [] }, isFinal: false }
  : { state: 'off', text: 'Self healing is off for this project. Turn it on in the project settings.', healing: { locator_heals: [], script_heals: [] }, isFinal: true };

export function applyHealEvent(card: HealCard, event: LiveEvent): HealCard {
  if (card.isFinal) return card;
  const { healing } = event;
  const changes = {
    locator_heals: healing?.locator_heals ?? card.healing.locator_heals,
    script_heals: healing?.script_heals ?? card.healing.script_heals,
  };
  if (healing?.outcome && healing.outcome !== 'running') {
    return { state: healing.outcome, text: healing.message ?? card.text, healing: changes, isFinal: true };
  }
  if (event.status === 'Self Healing' || healing?.outcome === 'running') {
    const text = event.timeline ? `${event.timeline}. ${event.log ?? ''}`.trim() : event.log ?? card.text;
    return { state: 'running', text, healing: changes, isFinal: false };
  }
  if (event.status === 'Execution Analysis') {
    return { ...card, state: 'analyzing', text: 'The run failed. Waiting for the failure analysis to decide whether self healing can help.' };
  }
  if (event.status === 'Completed') {
    return { ...card, state: 'skipped', text: 'The run ended before self healing reported a result.', isFinal: true };
  }
  return card;
}

// ── Bug reports ─────────────────────────────────────────────────────

export const BUG_STATUS: Record<BugStatus, { label: string; variant: BadgeVariant }> = {
  draft: { label: 'Draft', variant: 'warning' },
  submit_failed: { label: 'Submit failed', variant: 'destructive' },
  submitted: { label: 'Submitted', variant: 'success' },
  linked_duplicate: { label: 'Linked duplicate', variant: 'success' },
  resolved: { label: 'Resolved', variant: 'secondary' },
  dismissed: { label: 'Dismissed', variant: 'secondary' },
};

export const BUG_FILTERS: [BugStatus | '', string][] = [
  ['', 'All'], ['draft', 'Drafts'], ['submit_failed', 'Submit failed'], ['submitted', 'Submitted'],
  ['linked_duplicate', 'Duplicates'], ['resolved', 'Resolved'], ['dismissed', 'Dismissed'],
];

export const SEVERITIES = ['critical', 'major', 'minor', 'trivial'] as const;
export const PRIORITIES = ['highest', 'high', 'medium', 'low'] as const;

/** Only these can be edited, submitted, or dismissed. */
export const isEditableBug = (status: BugStatus) => status === 'draft' || status === 'submit_failed';

export function severityVariant(severity: string): BadgeVariant {
  if (severity === 'critical' || severity === 'major') return 'destructive';
  if (severity === 'minor') return 'warning';
  return 'outline';
}


// ── Reports ─────────────────────────────────────────────────────────

/** `US02-TC01` as its two parts, or null for any other reference. */
export function refParts(refId: string | null | undefined): { us: string; tc: string } | null {
  const match = /^(US\d+)-(TC\d+)$/i.exec(refId ?? '');
  return match ? { us: match[1].toUpperCase(), tc: match[2].toUpperCase() } : null;
}

const byNumber = (a: string, b: string) => Number(a.replace(/\D/g, '')) - Number(b.replace(/\D/g, ''));

/** The user stories and test cases that have runs, for the filters. */
export function refOptions(runs: Pick<SavedRun, 'test_case_id'>[], refOf: (testCaseId: string) => string | null) {
  const us = new Set<string>();
  const tc = new Set<string>();
  for (const run of runs) {
    const parts = refParts(refOf(run.test_case_id));
    if (parts) {
      us.add(parts.us);
      tc.add(parts.tc);
    }
  }
  return { us: [...us].sort(byNumber), tc: [...tc].sort(byNumber) };
}

export interface ReportFilters {
  us: string;
  tc: string;
  status: string;
}

/** A US or TC filter keeps only runs whose test case has a `USnn-TCnn` reference. */
export function filterReports(runs: SavedRun[], filters: ReportFilters, refOf: (testCaseId: string) => string | null): SavedRun[] {
  return runs.filter((run) => {
    if (filters.status && run.status !== filters.status) return false;
    if (!filters.us && !filters.tc) return true;
    const parts = refParts(refOf(run.test_case_id));
    return Boolean(parts) && (!filters.us || parts!.us === filters.us) && (!filters.tc || parts!.tc === filters.tc);
  });
}

export interface ReportTotals {
  total: number;
  passed: number;
  failed: number;
  /** Errors and skipped runs together, as the old view showed them. */
  blocked: number;
  passRate: number;
  averageSeconds: number;
}

export function reportTotals(runs: SavedRun[]): ReportTotals {
  const count = (status: string) => runs.filter((run) => run.status === status).length;
  const total = runs.length;
  const passed = count('passed');
  const seconds = runs.reduce((sum, run) => sum + (run.duration_seconds || 0), 0);
  return {
    total,
    passed,
    failed: count('failed'),
    blocked: count('error') + count('skipped'),
    passRate: total ? Math.round((passed / total) * 100) : 0,
    averageSeconds: total ? seconds / total : 0,
  };
}

/** One choice of the report picker: a batch, or a run outside any batch. */
export type ReportChoice =
  | { kind: 'batch'; id: string; at: number; cases: number; passed: number; runs: SavedRun[] }
  | { kind: 'run'; id: string; at: number; run: SavedRun };

/** Batches grouped by `batch_id`, newest first across both kinds (spec 0012, AC-9). */
export function reportChoices(runs: SavedRun[]): ReportChoice[] {
  const time = (run: SavedRun) => new Date(run.executed_at).getTime() || 0;
  const batches = new Map<string, SavedRun[]>();
  const choices: ReportChoice[] = [];
  for (const run of runs) {
    if (run.batch_id) batches.set(run.batch_id, [...(batches.get(run.batch_id) ?? []), run]);
    else choices.push({ kind: 'run', id: run.id, at: time(run), run });
  }
  for (const [id, members] of batches) {
    choices.push({
      kind: 'batch', id, runs: members, cases: members.length,
      at: Math.max(...members.map(time)),
      passed: members.filter((run) => run.status === 'passed').length,
    });
  }
  return choices.sort((a, b) => b.at - a.at);
}

/** The runs of one batch, and the cycle they counted toward when they all share one. */
export function batchOf(runs: SavedRun[], batchId: string): { runs: SavedRun[]; testCaseIds: string[]; testCycleId: string | null } {
  const members = runs.filter((run) => run.batch_id === batchId);
  const cycles = new Set(members.map((run) => run.test_cycle_id));
  return {
    runs: members,
    testCaseIds: [...new Set(members.map((run) => run.test_case_id))],
    testCycleId: cycles.size === 1 ? [...cycles][0] : null,
  };
}
