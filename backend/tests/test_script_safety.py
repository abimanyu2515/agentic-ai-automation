"""The script safety rules and the Python wrapper around them (spec 0014)."""

import hashlib
import shutil
import subprocess
from pathlib import Path

import pytest

from backend.services import script_safety
from backend.services.object_repository_script import _JS_HELPER, render_script
from backend.services.workspace_paths import ENGINE_ROOT, FRONTEND_ROOT
from backend.services.script_safety import (
    ScriptSafetyUnavailable,
    check_script,
    check_scripts,
    is_playwright_script,
)

WORKSPACE = FRONTEND_ROOT
pytestmark = pytest.mark.skipif(
    shutil.which("node") is None or not (WORKSPACE / "node_modules" / "typescript").exists(),
    reason="the Playwright workspace is not installed",
)

IMPORT = "import { test, expect } from '@playwright/test';\n"

# (rule, script body). The import line comes first, so the body starts on line 2.
UNSAFE = [
    # Modules
    ("blocked-import", "import fs from 'node:fs';"),
    ("blocked-import", "import * as cp from \"child_process\";"),
    ("blocked-import", "import { chromium } from '@playwright/test';"),
    ("blocked-import", "import * as pw from '@playwright/test';"),
    ("blocked-import", "import { test as process } from '@playwright/test';"),
    ("blocked-import", "export * from 'fs';"),
    ("blocked-import", "await import('fs');"),
    ("blocked-import", "console.log(import.meta.url);"),
    ("blocked-global", "const fs = require('fs');"),
    ("blocked-global", "module.constructor;"),
    # Environment
    ("process-access", "console.log(process.env.OPENAI_API_KEY);"),
    ("process-access", "console.log(process.env);"),
    ("process-access", "const { env } = process;"),
    ("process-access", "const { TARGET_URL, ...rest } = process.env;"),
    ("process-access", "process.env[name];"),
    ("process-access", "const holder = { process };"),
    ("blocked-global", "globalThis.process;"),
    ("blocked-global", "global.process;"),
    # Names that exist only for the type checker are the real globals at run time
    ("process-access", "declare const process: any; process.env.SECRET;"),
    ("process-access", "function process(): any; process.env.SECRET;"),
    ("process-access", "const enum process { A } process.env.SECRET;"),
    ("process-access", "{ const process = { env: {} }; } process.env.SECRET;"),
    ("process-access", "function f(a = process.env.SECRET) { var process; }"),
    ("blocked-syntax", "namespace process { export type A = string }"),
    ("blocked-syntax", "with (console) { log(1) }"),
    # Running code from text
    ("blocked-global", "eval('1');"),
    ("blocked-global", "new Function('return 1')();"),
    ("code-escape", "(() => {}).constructor('return process')();"),
    ("code-escape", "(() => {})['const' + 'ructor'];"),
    ("code-escape", "(() => {})[`constructor`];"),
    ("code-escape", "const { constructor: F } = () => {};"),
    ("code-escape", "let F; ({ constructor: F } = () => {});"),
    ("blocked-global", "constructor.constructor('return process')();"),
    ("blocked-global", "Object.getPrototypeOf(async () => {});"),
    ("blocked-global", "const O = Object;"),
    ("blocked-global", "Reflect.get(page, 'x');"),
    # Files
    ("file-access", "await page.setInputFiles('#file', 'C:/secret.txt');"),
    ("file-access", "await page.locator('#f').setInputFiles('C:/secret.txt');"),
    ("file-access", "await page.locator('#f').setInputFiles(somePath);"),
    ("file-access", "await page.locator('#f').setInputFiles('C:/s', { name: 'a' });"),
    ("file-access", "await chooser.setFiles(['C:/secret.txt']);"),
    ("indirect-call", "const upload = locator.setInputFiles;"),
    ("indirect-call", "await locator.setInputFiles.call(locator, 'C:/secret.txt');"),
    ("file-access", "await page.screenshot({ path: 'C:/x.png' });"),
    ("file-access", "await page.screenshot({ path: '../x.png' });"),
    ("file-access", "await page.screenshot({ path: 'shots/x.png' });"),
    ("file-access", "await page.screenshot({ path: 'next.config.mjs' });"),
    ("file-access", "await page.screenshot({ path: name + '.png' });"),
    ("file-access", "await page.pdf({ path: 'x.png' });"),
    ("file-access", "await page.screenshot(options);"),
    ("file-access", "await page.screenshot({ ...options });"),
    ("file-access", "await page.addScriptTag({ path: 'C:/secret.txt' });"),
    ("file-access", "await route.fulfill({ path: 'C:/secret.txt' });"),
    ("file-access", "await download.saveAs('C:/x');"),
    ("file-access", "await page.goto('file:///C:/secret.txt');"),
    ("file-access", "await page.goto('fi' + 'le:///C:/secret.txt');"),
    ("file-access", "test.use({ storageState: 'state.json' });"),
    # Browsers and Playwright internals
    ("custom-browser", "await page.context().browser().browserType().launch({});"),
    ("custom-browser", "test.use({ launchOptions: { executablePath: 'cmd.exe' } });"),
    ("custom-browser", "await page.context().newCDPSession(page);"),
    ("internal-property", "page._platform.fs();"),
    ("blocked-global", "JSON.stringify(page, (key, value) => value);"),
    # The server's network, and the runner's own names
    ("blocked-global", "await fetch('http://127.0.0.1:8000/api/v1/settings');"),
    ("blocked-global", "__runnerFs.readFileSync('x');"),
    ("blocked-global", "console.log(__dirname);"),
]

SAFE = [
    """test('login', async ({ page }) => {
  await page.goto(process.env.TARGET_URL!);
  await page.getByLabel('User').fill(process.env['TARGET_USERNAME'] || '');
  await page.getByLabel('Password').fill(process.env.TARGET_PASSWORD as string);
  await expect(page).toHaveURL(/home/);
});""",
    "const { TARGET_URL } = process.env;",
    "const rows = [{ _note: 'x' }];",
    """const rows = [{ name: 'a', _id: 2, path: '/x' }];
for (const row of rows) {
  test(`row ${row['name']}`, async ({ page }) => {
    for (const key of Object.keys(row)) await page.getByLabel(key).fill(String(row[key]));
  });
}""",
    "await page.evaluate(() => { window.scrollTo(0, 1); localStorage.clear(); return fetch('/x'); });",
    "await page.locator('#f').setInputFiles({ name: 'a', mimeType: 't', buffer: Buffer.from('x') });",
    "const file = { name: 'a', mimeType: 't', buffer: Buffer.from('x') }; await page.locator('#f').setInputFiles([file]);",
    "await page.locator('#f').setInputFiles([]);",
    "await page.screenshot(); await page.screenshot({ fullPage: true });",
    "await page.screenshot({ path: 'login-page 1.png', fullPage: true });",
    "await page.route('**/api', (route) => route.fulfill({ status: 200, body: '{}' }));",
    "await page.context().addCookies([{ name: 'a', value: 'b', domain: 'x', path: '/' }]);",
    "class LoginPage { constructor(private page: any) {} async open() { await this.page.goto('/'); } }",
    "test.describe.configure({ mode: 'serial' }); test.use({ screenshot: 'only-on-failure' });",
    "type Env = typeof process; interface Thing { constructor: string }",
    # An ordinary mistake is left to fail at run time, where it can be healed.
    "await page.goto(baseUrlThatWasNeverDeclared);",
]


def test_every_unsafe_script_is_blocked_by_the_expected_rule():
    results = check_scripts([IMPORT + body for _, body in UNSAFE])
    wrong = [
        (rule, body, [str(v) for v in result.violations])
        for (rule, body), result in zip(UNSAFE, results)
        if result.safe or rule not in {v.rule for v in result.violations}
    ]
    assert wrong == []


def test_ordinary_scripts_are_allowed():
    results = check_scripts([IMPORT + body for body in SAFE])
    assert [result.message for result in results if not result.safe] == []


def test_a_violation_names_the_line_and_the_rule():
    result = check_script(IMPORT + "\nconst fs = require('fs');")
    assert [(v.line, v.rule) for v in result.violations] == [(3, "blocked-global")]
    assert "line 3" in result.message and "[blocked-global]" in result.message


def test_type_imports_from_playwright_are_allowed():
    script = "import { test, expect, type Page, Locator } from '@playwright/test';\nfunction f(page: Page, l: Locator) {}"
    assert check_script(script).safe


def test_rendered_object_repository_scripts_are_allowed_and_keep_their_helper():
    stored = IMPORT + "test('a', async ({ page }) => { await (await orx(page, 'login.user')).fill('x'); });"
    rendered = render_script(stored, {"login.user": [{"strategy": "css", "value": "#eval(user)"}]}, 5000)
    result = check_script(rendered)
    assert result.safe, result.message
    assert result.guarded == rendered
    assert check_script(rendered.replace("\n", "\r\n")).safe


def test_the_scanner_knows_the_current_object_repository_helper():
    """When this fails, put the new hash in ORX_HELPER_SHA256 in script-safety.js."""
    source = (ENGINE_ROOT / "script-safety.js").read_text(encoding="utf-8")
    assert hashlib.sha256(_JS_HELPER.encode("utf-8")).hexdigest() in source


def test_code_hidden_in_a_fake_object_repository_block_is_blocked():
    stored = IMPORT + "await (await orx(page, 'login.user')).click();"
    rendered = render_script(stored, {}, 5000)
    tampered = rendered.replace("// </object-repository>", "require('fs');\n// </object-repository>")
    assert not check_script(tampered).safe


def _run_guarded(body: str) -> str:
    result = check_script(body)
    assert result.safe, result.message
    assert result.guarded.count("\n") == body.count("\n"), "line numbers in errors must not move"
    process = subprocess.run(
        [shutil.which("node"), "--input-type=module", "-e", result.guarded], capture_output=True, text=True, timeout=30,
    )
    return process.stdout + process.stderr


def test_computed_names_still_work_for_plain_data():
    output = _run_guarded(
        "const data = { a: { x: 5 } }; const list = [7]; let k = 'a', j = 'x', i = 0;\n"
        "data[k][j] += 1; const copy = { [k]: 1 };\n"
        "console.log(JSON.stringify([data[k][j], list[i], copy, Object.entries(data)]));"
    )
    assert '[6,7,{"a":1},[["a",{"x":6}]]]' in output


@pytest.mark.parametrize("body", [
    "const key = ['construct', 'or'].join(''); (() => {})[key]('return 1')();",
    "const key = { toString: () => ['construct', 'or'].join('') }; (() => {})[key];",
    "const key = ['set', 'InputFiles'].join(''); ({})[key];",
    "Object.values({ _platform: { fs: 1 } });",
])
def test_names_built_at_run_time_are_stopped_when_the_script_runs(body):
    assert "Unsafe script blocked: property" in _run_guarded(body)


def test_the_check_fails_closed(monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(script_safety.shutil, "which", lambda name: None)
        with pytest.raises(ScriptSafetyUnavailable):
            check_scripts(["test"])
    with monkeypatch.context() as patch:
        patch.setattr(script_safety, "_CLI", ENGINE_ROOT / "missing.js")
        with pytest.raises(ScriptSafetyUnavailable):
            check_scripts(["test"])

    def slow(*args, **kwargs):
        raise subprocess.TimeoutExpired("node", 1)

    monkeypatch.setattr(script_safety.subprocess, "run", slow)
    with pytest.raises(ScriptSafetyUnavailable):
        check_scripts(["test"])


def test_selenium_and_cucumber_scripts_are_recognised():
    assert not is_playwright_script("from selenium import webdriver")
    assert not is_playwright_script("Feature: Login\n  Scenario: ok")
    assert is_playwright_script(IMPORT)
