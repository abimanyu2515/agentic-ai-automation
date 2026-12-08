import { api } from './client';

// Accessibility scans (spec 0011) and visual checks (spec 0013): the dashboard
// panels and the sections of a run page (spec 0014, task 10).

export type GateStatus = 'PASS' | 'WARN' | 'BLOCKED' | 'NOT_SCANNED';
export type ScanStatus = 'queued' | 'running' | 'completed' | 'failed';
export type ScanKind = 'accessibility' | 'visual';

export interface ScanPage {
  url: string;
  source: 'target_url' | 'object_repository' | 'test_case' | 'custom' | string;
  /** Set for a wildcard pattern, which cannot be opened. */
  skipped_reason: string | null;
}

export interface ScanPages {
  pages: ScanPage[];
  max_pages: number;
}

export interface Paged<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

// ---------------------------------------------------------------- accessibility

export type Impact = 'critical' | 'serious' | 'moderate' | 'minor';
export type ImpactCounts = Record<Impact | 'needs_review', number>;

export interface A11yFinding {
  signature: string;
  kind: 'violation' | 'needs_review';
  rule_id: string;
  impact: Impact | null;
  wcag_criteria: string[];
  help: string;
  help_url: string | null;
  selector: string;
  html_snippet: string | null;
  pages: string[];
  occurrences: number;
  failure_summary: string | null;
  ai_explanation: string | null;
  ai_fix: string | null;
  ai_source: 'llm' | 'axe_fallback' | null;
  /** A file name for the screenshot route. */
  screenshot_path: string | null;
  bug_report_id: string | null;
}

export interface A11yPage {
  url: string;
  title: string | null;
  error: string | null;
}

/** A full report, a list item (no findings), or only the gate of a run that has none. */
export interface A11yReport {
  id?: string;
  source?: 'run' | 'scan' | string;
  status?: ScanStatus;
  error?: string | null;
  login_status?: string | null;
  gate_status?: GateStatus;
  gate_mode?: string | null;
  gate_reason?: string | null;
  pages?: A11yPage[];
  findings?: A11yFinding[];
  counts?: Partial<ImpactCounts>;
  created_at?: string;
}

// ---------------------------------------------------------------- visual

export type VisualPageStatus = 'new' | 'unchanged' | 'changed' | 'error' | 'skipped';
export type ImageKind = 'baseline' | 'current' | 'diff';

export interface VisualPage {
  path_key: string;
  page_id: string;
  url: string;
  status: VisualPageStatus;
  /** 0 to 1. */
  changed_ratio: number | null;
  size_changed: boolean;
  baseline_id: string | null;
  baseline_version: number | null;
  ai_verdict: 'likely_bug' | 'intended_change' | 'noise' | 'unknown' | null;
  ai_summary: string | null;
  review: 'pending' | 'approved' | 'rejected' | null;
  error: string | null;
}

export interface VisualReport {
  id?: string;
  source?: 'run' | 'scan' | string;
  status?: ScanStatus;
  error?: string | null;
  login_status?: string | null;
  viewport?: string;
  gate_mode?: string | null;
  gate_status?: GateStatus;
  gate_reason?: string | null;
  threshold_percent?: number;
  pages?: VisualPage[];
  counts?: Partial<Record<VisualPageStatus, number>>;
  created_at?: string;
}

export interface VisualBaseline {
  id: string;
  path_key: string;
  url: string;
  viewport: string;
  version: number;
  active: boolean;
  /** Null for the first capture, which became the baseline by itself. */
  approved_by: string | null;
  approved_at: string | null;
}

// ---------------------------------------------------------------- calls

const inProject = (projectId: string) => `/api/v1/projects/${encodeURIComponent(projectId)}`;
const enc = encodeURIComponent;

export const getScanPages = (projectId: string, kind: ScanKind) => api<ScanPages>(`${inProject(projectId)}/${kind}/scan-pages`);

/** Needs `Executions.edit`. Answers 202 at once; the list shows the progress. */
export const startScan = (projectId: string, kind: ScanKind, paths: string[], includeLogin: boolean) =>
  api<{ report_id: string; status: ScanStatus }>(`${inProject(projectId)}/${kind}/scans`, {
    method: 'POST',
    json: { paths, include_login: includeLogin },
  });

/** Standalone scans only, newest first, without findings or pages. */
export const listScanReports = <T extends A11yReport | VisualReport>(projectId: string, kind: ScanKind) =>
  api<Paged<T>>(`${inProject(projectId)}/${kind}/reports?source=scan&limit=20&offset=0`);

export const getA11yReport = (projectId: string, reportId: string) =>
  api<A11yReport>(`${inProject(projectId)}/accessibility/reports/${enc(reportId)}`);
export const getRunA11y = (projectId: string, executionId: string) =>
  api<A11yReport>(`${inProject(projectId)}/executions/${enc(executionId)}/accessibility`);
export const a11yScreenshotUrl = (projectId: string, reportId: string, name: string) =>
  `${inProject(projectId)}/accessibility/reports/${enc(reportId)}/screenshots/${enc(name)}`;

export const getVisualReport = (projectId: string, reportId: string) =>
  api<VisualReport>(`${inProject(projectId)}/visual/reports/${enc(reportId)}`);
export const getRunVisual = (projectId: string, executionId: string) =>
  api<VisualReport>(`${inProject(projectId)}/executions/${enc(executionId)}/visual`);
export const visualImageUrl = (projectId: string, reportId: string, kind: ImageKind, pageId: string) =>
  `${inProject(projectId)}/visual/reports/${enc(reportId)}/images/${enc(kind)}/${enc(pageId)}`;

const reviewAt = (projectId: string, reportId: string) => `${inProject(projectId)}/visual/reports/${enc(reportId)}`;
export const approveVisualPage = (projectId: string, reportId: string, pageId: string) =>
  api<VisualReport>(`${reviewAt(projectId, reportId)}/pages/${enc(pageId)}/approve`, { method: 'POST' });
export const rejectVisualPage = (projectId: string, reportId: string, pageId: string) =>
  api<VisualReport>(`${reviewAt(projectId, reportId)}/pages/${enc(pageId)}/reject`, { method: 'POST' });
export const approveAllVisualPages = (projectId: string, reportId: string) =>
  api<VisualReport>(`${reviewAt(projectId, reportId)}/approve-all`, { method: 'POST' });

export const listBaselines = (projectId: string) => api<{ items: VisualBaseline[] }>(`${inProject(projectId)}/visual/baselines`);
export const baselineImageUrl = (projectId: string, baselineId: string) =>
  `${inProject(projectId)}/visual/baselines/${enc(baselineId)}/image`;
export const revertBaseline = (projectId: string, baselineId: string) =>
  api<unknown>(`${inProject(projectId)}/visual/baselines/${enc(baselineId)}/revert`, { method: 'POST' });
