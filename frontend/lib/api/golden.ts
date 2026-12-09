import { api } from './client';

// Each project's golden test cases and their scoring (spec 0023, docs/api.md "Golden Dataset").

export type GoldenSource = 'upload' | 'promote' | 'manual' | 'jira';

export interface GoldenCase {
  id: string;
  ref_id: string;
  title: string;
  preconditions: string[];
  steps: string[];
  expected_result: string;
  source: GoldenSource;
  source_ref: string | null;
  created_at: string;
  updated_at: string;
}

export interface GoldenSummary {
  count: number;
  /** Null until a fresh score exists. */
  average_score: number | null;
  scored_count: number;
  /** Golden cases no fresh match or partial score points at. Null until scored. */
  coverage_gaps: number | null;
}

export interface GoldenCaseList {
  items: GoldenCase[];
  total: number;
  counts_by_source: Record<GoldenSource, number>;
  summary: GoldenSummary;
}

/** One previewed row. Rows with `errors` are skipped when stored. */
export interface GoldenRow {
  ref_id: string | null;
  title: string;
  preconditions: string[];
  steps: string[];
  expected_result: string;
  errors: string[];
  ai_provenance: Record<string, unknown>;
  source_ref: string | null;
}

export interface GoldenImportPreview {
  rows: GoldenRow[];
  source_ref: string;
  counts: { valid: number; invalid: number };
  warnings: string[];
}

export interface GoldenImportResult {
  added: number;
  updated: number;
  deleted: number;
  skipped: number;
}

export interface GoldenScoringRun {
  run_id: string;
  status: 'running' | 'completed' | 'failed';
  total: number;
  done: number;
  failed_count: number;
}

const at = (projectId: string) => `/api/v1/projects/${encodeURIComponent(projectId)}`;
const cases = (projectId: string) => `${at(projectId)}/golden-cases`;

/** The summary and the first page. Needs `GoldenDataset.view`. */
export const listGoldenCases = (projectId: string, limit = 50) =>
  api<GoldenCaseList>(`${cases(projectId)}?limit=${limit}`);

/** A CSV with the import headers and one example row. A plain link, the login cookie goes with it. */
export const goldenTemplateUrl = (projectId: string) => `${cases(projectId)}/template.csv`;

/** Parses a .csv, .xlsx, .json, .pdf or .docx of at most 10 MB. Stores nothing. Needs `GoldenDataset.create`. */
export function previewGoldenImport(projectId: string, file: File) {
  const body = new FormData();
  body.append('file', file);
  return api<GoldenImportPreview>(`${cases(projectId)}/import/preview`, { method: 'POST', body });
}

/** Stores previewed rows. Merge updates cases with the same ref id; replace deletes every case first. */
export const confirmGoldenImport = (projectId: string, preview: GoldenImportPreview, mode: 'merge' | 'replace') =>
  api<GoldenImportResult>(`${cases(projectId)}/import/confirm`, {
    method: 'POST',
    json: { mode, source: 'upload', source_ref: preview.source_ref, rows: preview.rows },
  });

/** Needs `GoldenDataset.delete`. */
export const deleteAllGoldenCases = (projectId: string) =>
  api<{ deleted: number }>(`${cases(projectId)}?confirm=true`, { method: 'DELETE' });

/** Scores test cases whose score is missing or stale, or all of them with `rescoreAll`. 409 while one is going. */
export const startGoldenScoring = (projectId: string, rescoreAll = false) =>
  api<{ run_id: string; total: number }>(`${at(projectId)}/golden-scoring-runs`, { method: 'POST', json: { rescore_all: rescoreAll } });

export const getGoldenScoringRun = (projectId: string, runId: string) =>
  api<GoldenScoringRun>(`${at(projectId)}/golden-scoring-runs/${encodeURIComponent(runId)}`);
