import { z } from 'zod';
import type { Me } from '@/lib/api/auth';
import type { Project, ProjectSettings } from '@/lib/api/projects';
import type { Permission, PermissionMatrix, Refinement, Settings, SettingsUpdate, StorageStatus } from '@/lib/api/settings';
import { formatBytes } from '@/lib/documents';
import { type Need, can } from '@/lib/permissions';

// Master Settings (spec 0014, task 11): the rules of the old Settings view in
// the old UI's `js/app.js` (deleted at cutover), without the DOM.

export interface SettingsTab {
  id: string;
  label: string;
  /** All of them, the permissions of the routes the tab reads. */
  needs: Need[];
  /** Opens the tab even without `needs`, for a part of it only this one may see. */
  orNeeds?: Need;
}

export const SETTINGS_TABS: SettingsTab[] = [
  { id: 'general', label: 'General Settings', needs: ['Settings.view'] },
  { id: 'external-tools', label: 'External Tools', needs: ['Settings.view'] },
  { id: 'project', label: 'Project Settings', needs: ['Settings.view'] },
  { id: 'rbac', label: 'Access Rights (RBAC)', needs: ['Roles.view', 'Permissions.view'] },
  { id: 'users', label: 'User Management', needs: ['Users.view'] },
  { id: 'audit', label: 'Audit Logs', needs: ['Settings.view'] },
  // The demo reset needs Settings.edit (spec 0014, AC-10). The storage card is for
  // Admin and Superadmin only (spec 0026, AC-19). The tab shows each part to whoever may see it.
  { id: 'admin', label: 'Admin Controls', needs: ['Settings.edit'], orNeeds: 'Admin' },
];

export const settingsTab = (id: string) => SETTINGS_TABS.find((tab) => tab.id === id) ?? null;
export const canOpenTab = (user: Pick<Me, 'role' | 'permissions'>, tab: SettingsTab) =>
  tab.needs.every((need) => can(user, need)) || (!!tab.orNeeds && can(user, tab.orNeeds));

/** A project is deleted only after its name is typed. Outer spaces and letter case don't count. */
export const confirmsDelete = (typed: string, name: string) => {
  const plain = (text: string) => text.trim().toLowerCase();
  return plain(typed) !== '' && plain(typed) === plain(name);
};

// ── General settings ────────────────────────────────────────────────

export const LLM_PROVIDERS = [
  ['openai', 'OpenAI'], ['groq', 'Groq'], ['nvidia', 'Nvidia Integrate'], ['gemini', 'Gemini'], ['ollama', 'Ollama / Local LLM'],
  ['anthropic', 'Anthropic Claude'],
] as const;
export const WORKFLOW_MODES = [['sequential', 'Sequential Process'], ['parallel', 'Parallel Branches'], ['langgraph', 'LangGraph Orchestrated']] as const;
export const HUMAN_REVIEW = [['true', 'Enable Manual Review'], ['false', 'Fully Automated (Auto-Approve)']] as const;
export const BROWSERS = [['chromium', 'Chromium (Chrome)'], ['firefox', 'Firefox'], ['webkit', 'WebKit (Safari)']] as const;
export const HEADLESS = [['true', 'Headless (Background)'], ['false', 'Headed (Visual Screen)']] as const;
export const RAG_ENABLED = [['true', 'Active (Use RAG context)'], ['false', 'Inactive (Direct LLM generation)']] as const;
export const RAG_PROVIDERS = [['ragflow', 'RAGFlow Platform'], ['qdrant', 'Qdrant DB'], ['chroma', 'Chroma DB (Local)']] as const;
export const TRUE_FALSE = [['true', 'True'], ['false', 'False']] as const;

export const LLM_ROLE_LABELS: Record<string, string> = {
  generation: 'Generation (test data and scripts)',
  analysis: 'Analysis (all other agents)',
  chat: 'Chat assistant',
  retrieval: 'Retrieval (knowledge grading and query rewrites)',
};

const fraction = (label: string) => z.number({ error: `${label} must be a number.` })
  .min(0, `${label} must be from 0 to 1.`).max(1, `${label} must be from 0 to 1.`);
const yesNo = z.enum(['true', 'false']);
const whole = (label: string, min: number, max: number) => z.number({ error: `${label} must be a number.` })
  .int(`${label} must be a whole number.`).min(min, `${label} must be from ${min} to ${max}.`).max(max, `${label} must be from ${min} to ${max}.`);
const between = (label: string, min: number, max: number) => z.number({ error: `${label} must be a number.` })
  .min(min, `${label} must be from ${min} to ${max}.`).max(max, `${label} must be from ${min} to ${max}.`);

export const REFINEMENT_ENABLED = [['true', 'On: score and refine before review'], ['false', 'Off: send output to review as generated']] as const;
export const FEEDBACK_IN_PROMPTS = [['true', 'Learn from reviewer feedback'], ['false', 'Do not add feedback to prompts']] as const;

/** Spec 0028 defaults, for a server that does not send `refinement` yet. */
export const REFINEMENT_DEFAULTS: Refinement = {
  enabled: true, target_score: 95, max_iterations: 3, min_gain: 1, time_budget_seconds: 240,
  artifacts: { scenarios: true, test_cases: true, bug_reports: true, scripts: true },
  feedback_in_prompts: true, feedback_examples: 8, feedback_retention_per_project: 500,
};

export const generalSchema = z.object({
  llmProvider: z.string().min(1, 'Choose an LLM provider.'),
  llmModel: z.string().trim(),
  llmTemperature: fraction('Temperature'),
  llmKey: z.string(),
  llmBase: z.string().trim(),
  workflowMode: z.string().min(1),
  humanReview: yesNo,
  evaluationThreshold: fraction('The evaluation threshold'),
  duplicateThreshold: fraction('The duplicate threshold'),
  rejectionFloor: fraction('The rejection floor'),
  refineEnabled: yesNo,
  refineTarget: between('The target score', 1, 100),
  refineIterations: whole('The retry limit', 0, 10),
  refineMinGain: between('The minimum gain', 0, 100),
  refineBudget: between('The time budget', 1, 3600),
  refineScenarios: yesNo,
  refineTestCases: yesNo,
  refineBugReports: yesNo,
  refineScripts: yesNo,
  feedbackInPrompts: yesNo,
  feedbackExamples: whole('The number of feedback examples', 0, 50),
  feedbackRetention: whole('The feedback kept per project', 10, 10000),
  browserType: z.string().min(1),
  headless: yesNo,
  ragEnabled: yesNo,
  ragProvider: z.string().min(1),
  ragBase: z.string().trim(),
  ragKey: z.string().trim(),
  jiraBaseUrl: z.string().trim(),
  jiraEmail: z.string().trim(),
  jiraToken: z.string(),
  jiraProjectKey: z.string().trim(),
  jiraIssueType: z.string().trim(),
  jiraStatuses: z.string(),
  jiraVerifySsl: yesNo,
});
export type GeneralValues = z.infer<typeof generalSchema>;

/** The form, filled from `GET /settings` with the old view's defaults. Keys are never shown. */
export function generalValues(settings: Settings): GeneralValues {
  const jira = settings.jira;
  const refine = settings.refinement ?? REFINEMENT_DEFAULTS;
  const flag = (value: boolean) => (value ? 'true' : 'false');
  return {
    llmProvider: settings.llm.provider || 'openai',
    llmModel: settings.llm.model || '',
    llmTemperature: settings.llm.temperature ?? 0.2,
    llmKey: '',
    llmBase: settings.llm.api_base || '',
    workflowMode: settings.workflow.mode || 'sequential',
    humanReview: settings.workflow.human_review_enabled ? 'true' : 'false',
    evaluationThreshold: settings.workflow.evaluation_threshold ?? 0.75,
    duplicateThreshold: settings.evaluation.duplicate_similarity_threshold ?? 0.75,
    rejectionFloor: settings.evaluation.relevance_rejection_threshold ?? 0.3,
    refineEnabled: flag(refine.enabled),
    refineTarget: refine.target_score,
    refineIterations: refine.max_iterations,
    refineMinGain: refine.min_gain,
    refineBudget: refine.time_budget_seconds,
    refineScenarios: flag(refine.artifacts.scenarios),
    refineTestCases: flag(refine.artifacts.test_cases),
    refineBugReports: flag(refine.artifacts.bug_reports),
    refineScripts: flag(refine.artifacts.scripts),
    feedbackInPrompts: flag(refine.feedback_in_prompts),
    feedbackExamples: refine.feedback_examples,
    feedbackRetention: refine.feedback_retention_per_project,
    browserType: settings.browser.type || 'chromium',
    headless: settings.browser.headless ? 'true' : 'false',
    ragEnabled: settings.rag.enabled ? 'true' : 'false',
    ragProvider: settings.rag.vector_db_provider || 'chroma',
    ragBase: settings.rag.ragflow_api_base || 'http://localhost:9380',
    ragKey: '',
    jiraBaseUrl: jira?.base_url ?? '',
    jiraEmail: jira?.email ?? '',
    jiraToken: jira?.api_token ?? '',
    jiraProjectKey: jira?.project_key || 'QA',
    jiraIssueType: jira?.default_issue_type || 'Story',
    jiraStatuses: (jira?.resolved_statuses ?? []).join(', '),
    jiraVerifySsl: jira?.verify_ssl === false ? 'false' : 'true',
  };
}

/** What the old view saved. The RAGFlow key goes only when a new one was typed (spec 0006). */
export function settingsUpdate(values: GeneralValues): SettingsUpdate {
  return {
    llm: {
      provider: values.llmProvider,
      model: values.llmModel,
      temperature: values.llmTemperature,
      api_key: values.llmKey || null,
      api_base: values.llmBase || null,
    },
    workflow: {
      mode: values.workflowMode,
      human_review_enabled: values.humanReview === 'true',
      evaluation_threshold: values.evaluationThreshold,
    },
    browser: { type: values.browserType, headless: values.headless === 'true' },
    evaluation: {
      duplicate_similarity_threshold: values.duplicateThreshold,
      relevance_rejection_threshold: values.rejectionFloor,
    },
    // Sent every time: PUT /settings replaces the whole override file.
    refinement: {
      enabled: values.refineEnabled === 'true',
      target_score: values.refineTarget,
      max_iterations: values.refineIterations,
      min_gain: values.refineMinGain,
      time_budget_seconds: values.refineBudget,
      artifacts: {
        scenarios: values.refineScenarios === 'true',
        test_cases: values.refineTestCases === 'true',
        bug_reports: values.refineBugReports === 'true',
        scripts: values.refineScripts === 'true',
      },
      feedback_in_prompts: values.feedbackInPrompts === 'true',
      feedback_examples: values.feedbackExamples,
      feedback_retention_per_project: values.feedbackRetention,
    },
    rag: {
      enabled: values.ragEnabled === 'true',
      vector_db_provider: values.ragProvider,
      ragflow_api_base: values.ragBase,
      ...(values.ragKey ? { ragflow_api_key: values.ragKey } : {}),
    },
    jira: {
      base_url: values.jiraBaseUrl || 'https://your-domain.atlassian.net',
      email: values.jiraEmail,
      api_token: values.jiraToken,
      project_key: values.jiraProjectKey || 'QA',
      default_issue_type: values.jiraIssueType || 'Story',
      verify_ssl: values.jiraVerifySsl === 'true',
      resolved_statuses: values.jiraStatuses.split(',').map((status) => status.trim()).filter(Boolean),
    },
  };
}

// ── External tools ──────────────────────────────────────────────────

/** The tools of the old list, with the name and address each one starts with. */
export const EXTERNAL_TOOLS = [
  { type: 'adio', label: 'Adio', name: 'Adio Integration', url: 'https://api.adio.com' },
  { type: 'langsmith', label: 'LangSmith', name: 'LangSmith Tracing', url: 'https://api.smith.langchain.com' },
  { type: 'ragflow', label: 'RAGFlow', name: 'RAGFlow Knowledge Base', url: 'http://localhost:9380' },
  { type: 'jira', label: 'JIRA', name: 'JIRA Integration', url: 'https://your-domain.atlassian.net' },
  { type: 'custom', label: 'Custom Tool', name: '', url: '' },
] as const;

export const externalToolSchema = z.object({
  tool_name: z.string().trim().min(1, 'Tool name is required.'),
  api_key: z.string().min(1, 'API key is required.'),
  api_url: z.string().trim().min(1, 'API URL is required.'),
  description: z.string(),
});

// ── Access rights ───────────────────────────────────────────────────

export const ACTIONS = ['view', 'create', 'edit', 'delete', 'approve'] as const;

/**
 * The modules of the grid, in the order FastAPI lists them. The old grid had a
 * fixed list with an `Execution` module that does not exist, and no row for
 * Executions, Projects, ObjectRepository, or Knowledge, so saving it dropped
 * those permissions of the role.
 */
export function matrixModules(permissions: Permission[]): string[] {
  return [...new Set(permissions.map(({ module }) => module))];
}

export const permissionOf = (permissions: Permission[], module: string, action: string) =>
  permissions.find((p) => p.module.toLowerCase() === module.toLowerCase() && p.action.toLowerCase() === action.toLowerCase()) ?? null;

export const permissionIdsOf = (matrix: PermissionMatrix, roleId: string) =>
  new Set(matrix.role_permissions.filter(({ role_id }) => role_id === roleId).map(({ permission_id }) => permission_id));

// ── Users ───────────────────────────────────────────────────────────

/** The global roles a new user may get, as in the old form. */
export const USER_ROLES = ['Superadmin', 'Admin', 'Project Manager', 'Tester', 'Stakeholder'] as const;

/** The role a sign up request gets unless the Admin picks another (spec 0027): view only. */
export const DEFAULT_APPROVAL_ROLE: (typeof USER_ROLES)[number] = 'Stakeholder';

// ── Audit logs ──────────────────────────────────────────────────────

export function auditTone(action: string): 'success' | 'destructive' | 'warning' | 'secondary' {
  if (action === 'CREATE' || action === 'LOGIN') return 'success';
  if (action === 'DELETE') return 'destructive';
  if (action === 'UPDATE') return 'warning';
  return 'secondary';
}

/** The project name when the user can open it, else the start of its ID. "System" without one. */
export function auditProject(projectId: string | null, projects: Pick<Project, 'id' | 'name'>[]): string {
  if (!projectId) return 'System';
  return projects.find(({ id }) => id === projectId)?.name ?? `${projectId.split('-')[0]}…`;
}

export const auditChanges = (changes: unknown) => JSON.stringify(changes ?? null);

// ── Project settings ────────────────────────────────────────────────

export const GATE_MODES = {
  a11y: [['off', 'Off: always pass'], ['warn', 'Warn: flag serious problems'], ['block', 'Block: fail the gate on serious problems']],
  visual: [['off', 'Off: always pass'], ['warn', 'Warn: flag unreviewed changes'], ['block', 'Block: fail the gate on unreviewed or rejected changes']],
} as const;
/** Spec 0029: the languages Selenium scripts are written and run in. */
export const SELENIUM_LANGUAGES = [
  ['python', 'Python (pytest)'],
  ['java', 'Java (JUnit 5)'],
  ['javascript', 'JavaScript (Mocha)'],
  ['csharp', 'C# (NUnit)'],
] as const;
export const A11Y_SEVERITIES = [['serious', 'Serious and critical problems'], ['critical', 'Critical problems only']] as const;
export const MAX_MASKS = 20;

export const projectSettingsSchema = z.object({
  targetUrl: z.string().trim().min(1, 'Target URL is required.')
    .regex(/^https?:\/\/\S+$/i, { message: 'Enter a valid absolute HTTP or HTTPS URL.', abort: true }),
  username: z.string().trim(),
  password: z.string(),
  isSafe: z.boolean(),
  siteReader: z.boolean(),
  bugAutoSubmit: z.boolean(),
  bugConfidence: z.number({ error: 'Minimum triage confidence must be a number from 0 to 100.' })
    .min(0, 'Minimum triage confidence must be a number from 0 to 100.').max(100, 'Minimum triage confidence must be a number from 0 to 100.'),
  selfHealing: z.boolean(),
  seleniumLanguage: z.enum(['python', 'java', 'javascript', 'csharp']),
  seleniumPerTestCase: z.boolean(),
  a11yEnabled: z.boolean(),
  a11yGate: z.enum(['off', 'warn', 'block']),
  a11ySeverity: z.enum(['serious', 'critical']),
  visualEnabled: z.boolean(),
  visualGate: z.enum(['off', 'warn', 'block']),
  visualThreshold: z.number({ error: 'The visual change threshold must be a number from 0 to 100.' })
    .min(0, 'The visual change threshold must be a number from 0 to 100.').max(100, 'The visual change threshold must be a number from 0 to 100.'),
  masks: z.string().refine((text) => maskSelectors(text).length <= MAX_MASKS, `Use at most ${MAX_MASKS} mask selectors.`),
});
export type ProjectSettingsValues = z.infer<typeof projectSettingsSchema>;

export const maskSelectors = (text: string) => text.split(/\r?\n/).map((line) => line.trim()).filter(Boolean);

/** The form, filled from the project with the old view's defaults. The password is never shown. */
export function projectSettingsValues(project: Project): ProjectSettingsValues {
  return {
    targetUrl: project.target_url ?? '',
    username: project.target_username ?? '',
    password: '',
    isSafe: project.is_safe_test_environment === true,
    siteReader: project.site_reader_enabled === true,
    bugAutoSubmit: project.bug_auto_submit === true,
    bugConfidence: Math.round((project.bug_auto_submit_min_confidence ?? 0.85) * 100),
    // Spec 0011: on when the answer predates the field.
    selfHealing: project.self_healing_enabled !== false,
    // Spec 0029: Python, with the per test case choice off, when the answer predates the fields.
    seleniumLanguage: project.selenium_language ?? 'python',
    seleniumPerTestCase: project.selenium_language_per_test_case === true,
    a11yEnabled: project.a11y_enabled !== false,
    a11yGate: project.a11y_gate_mode ?? 'warn',
    a11ySeverity: project.a11y_block_severity ?? 'serious',
    visualEnabled: project.visual_enabled === true,
    visualGate: project.visual_gate_mode ?? 'warn',
    visualThreshold: project.visual_threshold_percent ?? 0.1,
    masks: (project.visual_mask_selectors ?? []).join('\n'),
  };
}

export function projectSettings(values: ProjectSettingsValues): ProjectSettings {
  return {
    target_url: values.targetUrl,
    target_username: values.username,
    // Empty keeps the stored password: FastAPI changes it only when one is sent.
    target_password: values.password,
    is_safe_test_environment: values.isSafe,
    site_reader_enabled: values.siteReader,
    bug_auto_submit: values.bugAutoSubmit,
    bug_auto_submit_min_confidence: values.bugConfidence / 100,
    self_healing_enabled: values.selfHealing,
    selenium_language: values.seleniumLanguage,
    selenium_language_per_test_case: values.seleniumPerTestCase,
    a11y_enabled: values.a11yEnabled,
    a11y_gate_mode: values.a11yGate,
    a11y_block_severity: values.a11ySeverity,
    visual_enabled: values.visualEnabled,
    visual_gate_mode: values.visualGate,
    visual_threshold_percent: values.visualThreshold,
    visual_mask_selectors: maskSelectors(values.masks),
  };
}

// ---------------------------------------------------------------- storage card (spec 0026, AC-19)

export const STORAGE_PLACE = { local: 'Local disk', supabase: 'Supabase' } as const;
export const NO_CLEANUP_YET = 'Not yet since the last restart';

export interface StorageSummary {
  used: string;
  /** 0 to 100, for the bar. Can pass 100 only on the label. */
  percent: number;
  label: string;
  tone: 'ok' | 'warn' | 'full';
}

/** Space used against the quota. Above 80 percent a warning is logged, above 90 the oldest files go (AC-15). */
export function storageSummary(status: Pick<StorageStatus, 'used_bytes' | 'quota_bytes'>): StorageSummary {
  const exact = status.quota_bytes > 0 ? (status.used_bytes * 100) / status.quota_bytes : 0;
  const percent = Math.round(exact);
  return {
    used: `${formatBytes(status.used_bytes)} of ${formatBytes(status.quota_bytes)}`,
    percent: Math.min(100, Math.max(0, exact)),
    label: `${percent}%`,
    tone: exact > 90 ? 'full' : exact > 80 ? 'warn' : 'ok',
  };
}

export function lastCleanup(status: Pick<StorageStatus, 'last_cleanup_at' | 'last_cleanup_error'>): string {
  if (!status.last_cleanup_at) return NO_CLEANUP_YET;
  const date = new Date(status.last_cleanup_at);
  const when = Number.isNaN(date.getTime()) ? status.last_cleanup_at : date.toLocaleString();
  return status.last_cleanup_error ? `${when}. ${status.last_cleanup_error}` : when;
}
