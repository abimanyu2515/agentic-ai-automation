import { api } from './client';

// The object repository (specs 0004 and 0011), for its page (spec 0014, task 9).
// Types are written by hand from `backend/schemas/object_repository_dto.py`.

export type Health = 'healthy' | 'needs_review' | 'broken' | 'missing';
export type HealStatus = 'applied' | 'suggested' | 'accepted' | 'rejected' | 'reverted';
export type HealDecision = 'accept' | 'reject' | 'revert';

export interface LocatorOptions {
  /** The accessible name, for the `role` strategy. */
  name?: string;
  /** For `role`, `label`, and `text`. */
  exact?: boolean;
}

export interface LocatorInput {
  strategy: string;
  value: string;
  options: LocatorOptions;
}

export interface Locator extends LocatorInput {
  id: string;
  position: number;
  success_count: number;
  failure_count: number;
  last_succeeded_at: string | null;
}

export interface HealthCounts {
  healthy: number;
  needs_review: number;
  broken: number;
  missing: number;
}

export interface DetectionScore {
  /** Null until a test run has looked up an element of the page. */
  percent: number | null;
  successes: number;
  lookups: number;
}

export interface ObjectPage {
  id: string;
  project_id: string;
  name: string;
  url_pattern: string;
  last_scanned_at: string | null;
  created_at: string;
  updated_at: string;
  counts: HealthCounts | null;
  score: DetectionScore | null;
}

export interface Heal {
  id: string;
  element_id: string;
  /** `page.element`. */
  key: string;
  status: HealStatus | string;
  method: 'deterministic' | 'llm' | string;
  /** From 0 to 1. */
  confidence: number;
  old_locators: Partial<LocatorInput>[];
  new_locators: Partial<LocatorInput>[];
  reason: string;
  evidence_source: string;
  execution_id: string | null;
  test_case_id: string | null;
  created_at: string;
  decided_by: string | null;
  decided_at: string | null;
}

export interface ObjectElement {
  id: string;
  page_id: string;
  key: string;
  name: string;
  element_type: string;
  description: string | null;
  health: Health | string;
  manually_edited: boolean;
  last_used_at: string | null;
  last_execution_id: string | null;
  last_locator_index: number | null;
  failure_count: number;
  consecutive_failed_runs: number;
  created_at: string;
  updated_at: string;
  locators: Locator[];
  latest_heal: Heal | null;
}

export interface ElementInput {
  name: string;
  element_type: string;
  description: string | null;
  locators: LocatorInput[];
}

export interface Scan {
  scan_id: string;
  status: 'queued' | 'running' | 'succeeded' | 'failed' | string;
  pages_scanned: number;
  added: number;
  updated: number;
  marked_missing: number;
  error: string | null;
}

const at = (projectId: string) => `/api/v1/projects/${encodeURIComponent(projectId)}/object-repository`;
const id = encodeURIComponent;

/** The actions this user may take here: `view`, `create`, `edit`, `delete`. */
export const getObjectPermissions = (projectId: string) => api<{ actions: string[] }>(`${at(projectId)}/permissions`);

// FastAPI allows at most 200 pages and 500 elements per request, as the old view asked.
export const listObjectPages = (projectId: string) =>
  api<{ pages: ObjectPage[]; total: number }>(`${at(projectId)}/pages?limit=200&offset=0`);

export const createObjectPage = (projectId: string, page: { name: string; url_pattern: string }) =>
  api<ObjectPage>(`${at(projectId)}/pages`, { method: 'POST', json: page });

export const deleteObjectPage = (projectId: string, pageId: string) =>
  api<{ elements_deleted: number; referencing_test_cases: number }>(`${at(projectId)}/pages/${id(pageId)}`, { method: 'DELETE' });

export const listObjectElements = (projectId: string, pageId: string) =>
  api<{ elements: ObjectElement[]; total: number }>(`${at(projectId)}/pages/${id(pageId)}/elements?limit=500&offset=0`);

export const createObjectElement = (projectId: string, pageId: string, element: ElementInput) =>
  api<ObjectElement>(`${at(projectId)}/pages/${id(pageId)}/elements`, { method: 'POST', json: element });

/** A rename rewrites the scripts that use the old key, and says how many. */
export const updateObjectElement = (projectId: string, elementId: string, element: ElementInput) =>
  api<{ element: ObjectElement; scripts_rewritten: number }>(`${at(projectId)}/elements/${id(elementId)}`, { method: 'PATCH', json: element });

export const deleteObjectElement = (projectId: string, elementId: string) =>
  api<{ referencing_test_cases: number }>(`${at(projectId)}/elements/${id(elementId)}`, { method: 'DELETE' });

export const startObjectScan = (projectId: string) => api<{ scan_id: string }>(`${at(projectId)}/scan`, { method: 'POST' });
export const getObjectScan = (projectId: string, scanId: string) => api<Scan>(`${at(projectId)}/scan/${id(scanId)}`);

/** Newest first. */
export const listHeals = (projectId: string, status: HealStatus) => api<Heal[]>(`${at(projectId)}/heals?status=${status}`);

/** The answer differs per decision, and the page reloads anyway, so it is not read. */
export const decideHeal = (projectId: string, healId: string, decision: HealDecision) =>
  api<unknown>(`${at(projectId)}/heals/${id(healId)}/${decision}`, { method: 'POST' });
