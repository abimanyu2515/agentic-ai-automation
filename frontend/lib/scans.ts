import type { A11yPage, A11yReport, GateStatus, ImpactCounts, ScanKind, ScanStatus, VisualPage, VisualReport } from '@/lib/api/scans';

// Words and rules of the accessibility (spec 0011) and visual (spec 0013)
// panels, as in the old `accessibility.js` and `visual.js` (spec 0014, task 10).

export const POLL_MS = 3000;
export const isActive = (status: ScanStatus | undefined) => status === 'queued' || status === 'running';

type BadgeVariant = 'success' | 'warning' | 'destructive' | 'outline';

const GATE_BADGE: Record<GateStatus, BadgeVariant> = { PASS: 'success', WARN: 'warning', BLOCKED: 'destructive', NOT_SCANNED: 'outline' };

export function gateLook(status: GateStatus | undefined, kind: ScanKind): { label: string; badge: BadgeVariant } {
  const gate = status ?? 'NOT_SCANNED';
  const label = { PASS: 'Pass', WARN: 'Warn', BLOCKED: 'Blocked', NOT_SCANNED: kind === 'visual' ? 'Not captured' : 'Not scanned' }[gate] ?? gate;
  return { label, badge: GATE_BADGE[gate] ?? 'outline' };
}

export const SCAN_WORDS: Record<ScanKind, { title: string; start: string; noun: string; intro: string; empty: string; started: string }> = {
  accessibility: {
    title: 'Accessibility scans',
    start: 'Run accessibility scan',
    noun: 'scan',
    intro: 'Check chosen pages against WCAG 2.2 AA without writing a test. An automated scan does not certify WCAG conformance.',
    empty: 'No scans yet. Run one to check chosen pages without writing a test.',
    started: 'Accessibility scan started. The list updates when it finishes.',
  },
  visual: {
    title: 'Visual regression',
    start: 'Run visual check',
    noun: 'visual check',
    intro: 'Screenshot chosen pages and compare them with their approved baselines, without writing a test.',
    empty: 'No visual checks yet. Run one to capture baselines for chosen pages without writing a test.',
    started: 'Visual check started.',
  },
};

export const LOGIN_HELP: Record<ScanKind, { safe: string; unsafe: string }> = {
  accessibility: {
    safe: "Signs in with the project's stored username and password, then scans the pages that redirected to a login page. Multi step and single sign on logins are not supported.",
    unsafe: 'Available only for projects marked as a safe test environment, because it submits real credentials. Public pages can still be scanned.',
  },
  visual: {
    safe: "Signs in with the project's stored username and password, then captures the pages that redirected to a login page.",
    unsafe: 'Available only for projects marked as a safe test environment, because it submits real credentials.',
  },
};

const SOURCE_LABEL: Record<string, string> = {
  target_url: 'target URL', object_repository: 'object repository', test_case: 'test case', custom: 'added by you',
};
export const sourceLabel = (source: string) => SOURCE_LABEL[source] ?? source.replaceAll('_', ' ');

/**
 * A path typed in the scan dialog, as a full address on the project's site.
 * `taken` holds the addresses already in the list.
 */
export function customPage(input: string, targetUrl: string | null, taken: string[]): { url: string } | { error: string } {
  let value = input.trim();
  if (!value) return { error: 'Type a path first.' };
  if (!/^https?:\/\//i.test(value) && !value.startsWith('/')) value = `/${value}`;
  let base: URL;
  let url: URL;
  try {
    base = new URL(targetUrl ?? '');
    url = new URL(value, base.origin);
  } catch {
    return { error: 'That is not a valid path.' };
  }
  if (url.origin !== base.origin) return { error: `Only pages on ${base.origin} can be checked.` };
  url.hash = '';
  const isTaken = taken.some((address) => {
    try { return new URL(address).pathname === url.pathname; } catch { return false; }
  });
  return isTaken ? { error: `${url.pathname} is already in the list.` } : { url: url.href };
}

export const formatWhen = (value: string | null | undefined) => {
  if (!value) return '';
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? '' : date.toLocaleString();
};

// ---------------------------------------------------------------- accessibility

export const IMPACTS = ['critical', 'serious', 'moderate', 'minor'] as const;

export const A11Y_DISCLAIMER = 'An automated scan does not certify WCAG conformance.';
export const MANUAL_NOTE = 'The scanner could not decide on these, so a person should look at them. They do not affect the gate, and there is nothing to approve here.';

const NOT_SCANNED_REASON: Record<string, string> = {
  disabled: 'Accessibility scanning is turned off for this project.',
  scan_error: 'The accessibility scan could not run for this execution. The test result is not affected.',
  no_report: 'This execution has no accessibility report. It may have run before scanning was available.',
};

export function notScannedReason(report: A11yReport): string {
  if (report.source === 'scan' && report.gate_reason === 'scan_error') {
    return 'The scan could not finish. Try again, or check that the project target URL opens.';
  }
  return NOT_SCANNED_REASON[report.gate_reason ?? ''] ?? 'This execution was not scanned.';
}

const SCAN_ERROR: Record<string, string> = {
  timeout: 'The scan did not finish within 15 minutes and was stopped.',
  login_failed: 'Login failed, so pages behind login were not scanned.',
  scan_error: 'The scan could not finish.',
};

export function a11yStatusText(report: A11yReport): string {
  if (report.status === 'queued') return 'Queued';
  if (report.status === 'running') return 'Running';
  if (report.status === 'failed') return SCAN_ERROR[report.error ?? ''] ? `Failed: ${SCAN_ERROR[report.error!]}` : 'Failed';
  return 'Finished';
}

export function loginNote(report: A11yReport): string {
  if (report.source !== 'scan' || !report.login_status || report.login_status === 'not_requested') return '';
  return `Login: ${report.login_status}${report.error === 'login_failed' ? `. ${SCAN_ERROR.login_failed}` : ''}`;
}

export const PAGE_ERROR: Record<string, string> = {
  budget: 'skipped, page or time limit reached',
  csp_blocked: 'skipped, the page blocks the scanner',
  requires_login: 'skipped, needs login',
  navigation_failed: 'could not be opened',
  axe_error: 'the scanner failed on this page',
};

const SKIP_REASON: Record<string, string> = {
  budget: 'page or time limit reached',
  csp_blocked: 'page blocks the scanner',
  requires_login: 'needs login',
  navigation_failed: 'could not be opened',
  axe_error: 'scanner failed',
};

/** "1 of 2 pages scanned. 1 skipped: needs login", or '' when nothing was skipped. A partial scan never reads as a clean pass. */
export function coverageText(pages: A11yPage[] | undefined): string {
  const all = pages ?? [];
  const skipped = all.filter((page) => page.error);
  if (!skipped.length) return '';
  const reasons = new Map<string, number>();
  for (const page of skipped) {
    const reason = SKIP_REASON[page.error!] ?? page.error!;
    reasons.set(reason, (reasons.get(reason) ?? 0) + 1);
  }
  const why = reasons.size === 1
    ? [...reasons.keys()][0]
    : [...reasons].map(([reason, count]) => `${reason} (${count})`).join(', ');
  return `${all.length - skipped.length} of ${all.length} page${all.length === 1 ? '' : 's'} scanned. ${skipped.length} skipped: ${why}`;
}

/** Why some pages were skipped, and how to include pages behind login. */
export function coverageHint(report: A11yReport): string {
  const needsLogin = report.source === 'scan' && report.login_status === 'not_requested'
    && (report.pages ?? []).some((page) => page.error === 'requires_login');
  return needsLogin ? 'To scan pages that need login, tick "Include pages behind login" when you start a scan.' : '';
}

export function countsSummary(counts: Partial<ImpactCounts> | undefined): string {
  const c = counts ?? {};
  return `${c.critical ?? 0} critical, ${c.serious ?? 0} serious, ${c.moderate ?? 0} moderate, ${c.minor ?? 0} minor, ${c.needs_review ?? 0} to check manually`;
}

export function pagesText(pages: A11yPage[] | undefined): string {
  const count = (pages ?? []).length;
  return coverageText(pages) || `${count} page${count === 1 ? '' : 's'}`;
}

// ---------------------------------------------------------------- visual

export const VISUAL_DISCLAIMER = 'AI triage is a hint for reviewers. It never approves a change or changes the gate.';

export const STATUS_LOOK: Record<string, { label: string; badge: BadgeVariant }> = {
  new: { label: 'New baseline', badge: 'outline' },
  unchanged: { label: 'Unchanged', badge: 'success' },
  changed: { label: 'Changed', badge: 'warning' },
  error: { label: 'Error', badge: 'destructive' },
  skipped: { label: 'Skipped', badge: 'outline' },
};

export const VERDICT_LABEL: Record<string, string> = {
  likely_bug: 'AI: likely a bug',
  intended_change: 'AI: looks intended',
  noise: 'AI: probably noise',
  unknown: 'AI: unsure',
};

export const REVIEW_LABEL: Record<string, string> = { pending: 'Needs review', approved: 'Approved', rejected: 'Rejected' };

const NOT_CAPTURED_REASON: Record<string, string> = {
  no_report: 'This run has no visual regression report. Visual regression may be off for this project.',
  disabled: 'Visual regression is turned off for this project.',
  capture_error: 'The screenshots could not be captured for this run. The test result is not affected.',
  timeout: 'The visual check did not finish in time and was stopped.',
  login_failed: 'Login failed, so pages behind login were not captured.',
  in_progress: 'The visual check is still running.',
};

/** Why a visual report shows no pages, or null when it has them. */
export function notCapturedReason(report: VisualReport): string | null {
  if (!report.id) return NOT_CAPTURED_REASON[report.gate_reason ?? ''] ?? NOT_CAPTURED_REASON.no_report;
  if (report.status === 'failed') return NOT_CAPTURED_REASON[report.error ?? 'capture_error'] ?? NOT_CAPTURED_REASON.capture_error;
  if (isActive(report.status)) return NOT_CAPTURED_REASON.in_progress;
  return null;
}

export const VISUAL_PAGE_ERROR: Record<string, string> = {
  budget: 'skipped, over the page or time limit',
  requires_login: 'skipped, the page needs login',
  navigation_failed: 'the page could not be opened',
  capture_error: 'the screenshot failed',
  missing_file: 'the screenshot file is missing',
  baseline_missing: 'the baseline image is missing',
  baseline_unavailable: 'the baseline image could not be downloaded',
  baseline_not_saved: 'the first screenshot could not be saved as the baseline',
};

/** "1.25%", and "<0.01%" for a change too small to show. */
export function changedPercent(ratio: number | null | undefined): string {
  const value = (Number(ratio) || 0) * 100;
  return value >= 0.01 || value === 0 ? `${value.toFixed(2)}%` : '<0.01%';
}

export function visualChangeText(page: VisualPage): string {
  if (page.error) return VISUAL_PAGE_ERROR[page.error] ?? page.error;
  if (page.status !== 'changed') return '';
  return `${changedPercent(page.changed_ratio)} changed${page.size_changed ? ', size changed' : ''}`;
}

/** Changed pages still waiting for a decision: what **Approve all** approves. */
export const pendingChanges = (report: VisualReport) =>
  (report.pages ?? []).filter((page) => page.status === 'changed' && page.review === 'pending').length;

export function visualListText(report: VisualReport): string {
  if (report.status === 'failed') return NOT_CAPTURED_REASON[report.error ?? ''] ?? 'Failed';
  const c = report.counts ?? {};
  return `${c.changed ?? 0} changed, ${c.new ?? 0} new, ${c.unchanged ?? 0} unchanged`;
}
