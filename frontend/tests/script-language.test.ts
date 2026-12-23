import { describe, expect, it } from 'vitest';
import { editorLanguage, runsOnBackend, scriptKind } from '@/lib/script-language';

// Mirrors backend/tests/test_selenium_languages.py: the backend decides how a script runs.
describe('scriptKind (spec 0029)', () => {
  const cases: [string, string][] = [
    ["import { test } from '@playwright/test';\ntest('x', async ({ page }) => {});", 'playwright'],
    ['import os\nfrom selenium.webdriver.common.by import By\n', 'python'],
    ['import org.openqa.selenium.WebDriver;\npublic class T {}', 'java'],
    ["const { By } = require('selenium-webdriver');\n// webdriver.\n", 'javascript'],
    ['using OpenQA.Selenium;\npublic class T {}', 'csharp'],
    ['Feature: Login\n  Scenario: ok', 'cucumber'],
    ['', 'playwright'],
  ];

  it.each(cases)('reads the language from the text', (script, kind) => {
    expect(scriptKind(script)).toBe(kind);
  });

  it('sends Selenium to the backend and keeps Playwright and Cucumber here', () => {
    expect(runsOnBackend('import pytest\n')).toBe(true);
    expect(runsOnBackend("import { test } from '@playwright/test';")).toBe(false);
    expect(runsOnBackend('Feature: x\nScenario: y')).toBe(false);
  });

  it('picks the editor language', () => {
    expect(editorLanguage('using NUnit.Framework;\n')).toBe('csharp');
    expect(editorLanguage(null)).toBe('typescript');
  });
});
