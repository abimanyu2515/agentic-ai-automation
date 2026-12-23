// Which language a script is written in (spec 0029). Mirrors
// backend/services/script_language.py `detect_script_language`, which decides
// how FastAPI runs it; keep the two in step.

export type ScriptKind = 'playwright' | 'python' | 'java' | 'javascript' | 'csharp' | 'cucumber';

const JAVA = /^\s*(import\s+(static\s+)?org\.openqa\.selenium|import\s+(static\s+)?org\.junit|package\s+[\w.]+\s*;)/m;
const CSHARP = /^\s*using\s+(OpenQA\.Selenium|NUnit\.Framework)\b/m;
const JAVASCRIPT = /(require\(\s*['"]selenium-webdriver['"]\s*\)|from\s+['"]selenium-webdriver['"])/;
const PYTHON = /^\s*(from\s+selenium\b|import\s+selenium\b|import\s+pytest\b|from\s+pytest\b)/m;

export function scriptKind(script: string | null | undefined): ScriptKind {
  const text = script ?? '';
  if (text.includes('Feature:') && text.includes('Scenario')) return 'cucumber';
  if (JAVA.test(text)) return 'java';
  if (CSHARP.test(text)) return 'csharp';
  if (JAVASCRIPT.test(text)) return 'javascript';
  if (PYTHON.test(text) || (text.includes('webdriver.') && !text.includes('@playwright/test') && !text.includes('await '))) return 'python';
  return 'playwright';
}

/** Selenium scripts run on the backend; only Playwright runs in the workspace engine. */
export const runsOnBackend = (script: string | null | undefined) => {
  const kind = scriptKind(script);
  return kind !== 'playwright' && kind !== 'cucumber';
};

/** The Monaco editor language for a script. */
export const editorLanguage = (script: string | null | undefined) =>
  ({ playwright: 'typescript', python: 'python', java: 'java', javascript: 'javascript', csharp: 'csharp', cucumber: 'plaintext' } as const)[scriptKind(script)];

export const SCRIPT_KIND_LABEL: Record<ScriptKind, string> = {
  playwright: 'Playwright',
  python: 'Selenium · Python',
  java: 'Selenium · Java',
  javascript: 'Selenium · JavaScript',
  csharp: 'Selenium · C#',
  cucumber: 'Cucumber',
};
