import type { ProvenanceMap } from '@/lib/ai-provenance';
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
  /** `content` when the LLM extracted the case (spec 0017). */
  ai_provenance?: ProvenanceMap;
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
  ai_provenance: ProvenanceMap;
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

/** A hand written or hand edited golden case. A missing `ref_id` gets the next `GD-` id on add and stays as it is on edit. */
export interface GoldenCaseInput {
  ref_id: string | null;
  title: string;
  preconditions: string[];
  steps: string[];
  expected_result: string;
}

export interface GoldenPromoteResult {
  promoted: number;
  refreshed: number;
  skipped: { test_case_id: string; reason: string }[];
}

/** The summary and one page. `gapsOnly` lists only golden cases no fresh score covers. Needs `GoldenDataset.view`. */
export const listGoldenCases = (projectId: string, { limit = 50, offset = 0, gapsOnly = false } = {}) =>
  api<GoldenCaseList>(`${cases(projectId)}?limit=${limit}&offset=${offset}${gapsOnly ? '&gaps_only=true' : ''}`);

/** A CSV with the import headers and one example row. A plain link, the login cookie goes with it. */
export const goldenTemplateUrl = (projectId: string) => `${cases(projectId)}/template.csv`;

/** Parses a .csv, .xlsx, .json, .pdf or .docx of at most 10 MB. Stores nothing. Needs `GoldenDataset.create`. */
export function previewGoldenImport(projectId: string, file: File) {
  const body = new FormData();
  body.append('file', file);
  return api<GoldenImportPreview>(`${cases(projectId)}/import/preview`, { method: 'POST', body });
}

/** The Jira issues a JQL query finds, one golden case each, read by the LLM. Stores nothing. Needs `GoldenDataset.create`. */
export const previewGoldenJiraImport = (projectId: string, jql: string) =>
  api<GoldenImportPreview>(`${cases(projectId)}/import/jira/preview`, { method: 'POST', json: { jql } });

export type GoldenImportSource = 'upload' | 'jira';

/**
 * Stores previewed rows, as the tester left them. Merge updates cases with the same ref id;
 * replace deletes every case first. The backend checks every row again and skips the invalid ones.
 */
export const confirmGoldenImport = (
  projectId: string, { mode, source, sourceRef, rows }: { mode: 'merge' | 'replace'; source: GoldenImportSource; sourceRef: string; rows: GoldenRow[] },
) =>
  api<GoldenImportResult>(`${cases(projectId)}/import/confirm`, {
    method: 'POST',
    json: {
      mode, source, source_ref: sourceRef,
      rows: rows.map(({ errors: _errors, ...row }) => ({ ...row, ref_id: row.ref_id?.trim() || null })),
    },
  });

/** Needs `GoldenDataset.create`. */
export const addGoldenCase = (projectId: string, input: GoldenCaseInput) =>
  api<GoldenCase>(cases(projectId), { method: 'POST', json: input });

/** Needs `GoldenDataset.edit`. A ref id another golden case uses answers 409. */
export const updateGoldenCase = (projectId: string, goldenId: string, input: GoldenCaseInput) =>
  api<GoldenCase>(`${cases(projectId)}/${encodeURIComponent(goldenId)}`, { method: 'PUT', json: input });

/** Needs `GoldenDataset.delete`. */
export const deleteGoldenCase = (projectId: string, goldenId: string) =>
  api<void>(`${cases(projectId)}/${encodeURIComponent(goldenId)}`, { method: 'DELETE' });

/** Frozen copies of the approved test cases among `testCaseIds`. Needs `GoldenDataset.create`. */
export const promoteToGolden = (projectId: string, testCaseIds: string[]) =>
  api<GoldenPromoteResult>(`${cases(projectId)}/promote`, { method: 'POST', json: { test_case_ids: testCaseIds } });

/** Needs `GoldenDataset.delete`. */
export const deleteAllGoldenCases = (projectId: string) =>
  api<{ deleted: number }>(`${cases(projectId)}?confirm=true`, { method: 'DELETE' });

/** Scores test cases whose score is missing or stale, or all of them with `rescoreAll`. 409 while one is going. */
export const startGoldenScoring = (projectId: string, rescoreAll = false) =>
  api<{ run_id: string; total: number }>(`${at(projectId)}/golden-scoring-runs`, { method: 'POST', json: { rescore_all: rescoreAll } });

export const getGoldenScoringRun = (projectId: string, runId: string) =>
  api<GoldenScoringRun>(`${at(projectId)}/golden-scoring-runs/${encodeURIComponent(runId)}`);
