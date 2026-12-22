import { api } from './client';

// Master Settings (spec 0014, task 11): the global settings, external tools,
// roles and permissions, users, audit logs, and the demo reset.

export interface LlmRole {
  provider: string;
  models: string[];
  max_concurrent: number;
  min_interval_seconds: number;
  cooldown_seconds: number;
  max_wait_seconds: number;
}

/** `GET /settings`. API keys are never sent back, except the Jira token. */
export interface Settings {
  llm: { provider: string; model: string; temperature: number; api_base: string | null };
  /** Read only, from `.env`. */
  llm_roles: Record<string, LlmRole> | null;
  workflow: { mode: string; human_review_enabled: boolean; evaluation_threshold: number };
  browser: { type: string; headless: boolean };
  rag: { enabled: boolean; vector_db_provider: string; ragflow_api_base: string; ragflow_api_key_set: boolean };
  evaluation: { duplicate_similarity_threshold: number; relevance_rejection_threshold: number };
  /** Score, refine, and rescore generated output before review (spec 0027). Missing from older servers. */
  refinement?: Refinement;
  jira: {
    base_url: string; email: string; api_token: string; project_key: string; default_issue_type: string;
    verify_ssl: boolean; resolved_statuses: string[];
  } | null;
}

export interface Refinement {
  enabled: boolean;
  /** 1 to 100. */
  target_score: number;
  /** 0 to 10; 0 scores only. */
  max_iterations: number;
  min_gain: number;
  time_budget_seconds: number;
  artifacts: { scenarios: boolean; test_cases: boolean; bug_reports: boolean; scripts: boolean };
  feedback_in_prompts: boolean;
  feedback_examples: number;
  feedback_retention_per_project: number;
}

/** What `PUT /settings` writes to `override.yaml`. It replaces the whole file. */
export interface SettingsUpdate {
  llm: { provider: string; model: string; temperature: number; api_key: string | null; api_base: string | null };
  workflow: Settings['workflow'];
  browser: Settings['browser'];
  evaluation: Settings['evaluation'];
  refinement: Refinement;
  /** `ragflow_api_key` only when a new one was typed (spec 0006). */
  rag: { enabled: boolean; vector_db_provider: string; ragflow_api_base: string; ragflow_api_key?: string };
  jira: NonNullable<Settings['jira']>;
}

export const getSettings = () => api<Settings>('/api/v1/settings');
export const saveSettings = (settings: SettingsUpdate) =>
  api<{ status: string; settings: Settings }>('/api/v1/settings', { method: 'PUT', json: settings });

export interface ExternalTool {
  id: string;
  tool_type: string;
  tool_name: string;
  api_url: string;
  description: string | null;
}

export interface NewExternalTool {
  tool_type: string;
  tool_name: string;
  api_key: string;
  api_url: string;
  description: string;
}

export const listExternalTools = () => api<ExternalTool[]>('/api/v1/external-tools');
export const saveExternalTool = (tool: NewExternalTool) => api<ExternalTool>('/api/v1/external-tools', { method: 'POST', json: tool });
export const deleteExternalTool = (toolId: string) =>
  api<unknown>(`/api/v1/external-tools/${encodeURIComponent(toolId)}`, { method: 'DELETE' });

export interface Role {
  id: string;
  name: string;
}

export interface Permission {
  id: string;
  module: string;
  action: string;
}

export interface PermissionMatrix {
  permissions: Permission[];
  role_permissions: { role_id: string; permission_id: string }[];
}

export const listRoles = () => api<Role[]>('/api/v1/admin/roles');
export const getPermissionMatrix = () => api<PermissionMatrix>('/api/v1/admin/permissions');
/** Replaces every permission of the role. */
export const saveRolePermissions = (roleId: string, permissionIds: string[]) =>
  api<unknown>('/api/v1/admin/permissions', { method: 'POST', json: { role_id: roleId, permission_ids: permissionIds } });

export interface AdminUser {
  id: string;
  email: string;
  full_name: string;
  role: string;
  is_active: boolean;
  created_at: string;
}

/** A sign up request waiting for an Admin (spec 0027). */
export interface PendingUser {
  id: string;
  email: string;
  full_name: string | null;
  email_verified: boolean;
  /** How they signed up: `email`, `google`, `github`. */
  providers: string[];
  created_at: string;
}

const user = (userId: string) => `/api/v1/admin/users/${encodeURIComponent(userId)}`;

export const listUsers = () => api<AdminUser[]>('/api/v1/admin/users');
export const listPendingUsers = () => api<PendingUser[]>('/api/v1/admin/users/pending');
export const approveUser = (userId: string, role: string) =>
  api<{ role: string }>(`${user(userId)}/approve`, { method: 'POST', json: { role } });
export const rejectUser = (userId: string) => api(`${user(userId)}/reject`, { method: 'POST' });
export const setUserActive = (userId: string, isActive: boolean) =>
  api<unknown>(`${user(userId)}/status`, { method: 'PUT', json: { is_active: isActive } });
export const resetUserPassword = (userId: string, password: string) =>
  api<unknown>(`${user(userId)}/password`, { method: 'PUT', json: { password } });
/** Gives the user a role in one project. */
export const assignProjectUser = (projectId: string, userId: string, roleId: string) =>
  api<unknown>(`/api/v1/projects/${encodeURIComponent(projectId)}/users`, { method: 'POST', json: { user_id: userId, role_id: roleId } });

export interface AuditLog {
  id: string;
  user_email: string;
  project_id: string | null;
  action: string;
  module: string;
  field_changes: unknown;
  timestamp: string;
}

/** The latest 100. */
export const listAuditLogs = () => api<AuditLog[]>('/api/v1/admin/audit-logs');

/** `GET /settings/storage` (spec 0026, AC-19): Admin and Superadmin only. */
export interface StorageStatus {
  provider: 'local' | 'supabase';
  database: 'local' | 'supabase';
  used_bytes: number;
  quota_bytes: number;
  pending: number;
  failed: number;
  /** Null until the first hourly check after a restart. */
  last_cleanup_at: string | null;
  last_cleanup_error: string | null;
}

export const getStorageStatus = () => api<StorageStatus>('/api/v1/settings/storage');

export const resetDemoData = () => api<{ detail?: string }>('/api/v1/admin/reset-demo-data', { method: 'POST' });

/** The LangSmith page: the LLM in use, and the project's recorded token usage per agent. */
export interface Traces {
  provider: string;
  model: string;
  total_tokens: number;
  estimated_cost_usd: number;
  traces: { agent: string; calls: number; latency_sec: number; tokens: number; cost: number }[];
}

export const getTraces = (projectId: string) => api<Traces>(`/api/v1/projects/${encodeURIComponent(projectId)}/traces`);
