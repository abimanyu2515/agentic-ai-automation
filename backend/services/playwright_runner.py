"""
The only module allowed to invoke the Playwright CLI directly. Mirrors
LLMService's role for the LLM-calling agents: ExecutionAgent calls this,
never subprocess/npx directly.

What's actually verified here, against a real local Playwright
installation (v1.61.1), not assumed from memory:
- The --reporter=json structure this parses against
- Exit codes (0 if everything passed, non-zero if anything failed)
- --trace=on producing a discoverable attachment in that JSON
- The process-tree-kill fix below, against a real multi-level process
  tree (POSIX) - spawned a child that itself spawned a grandchild, and
  confirmed a naive kill() leaves the grandchild running while killing
  the whole process group correctly reaches it.

What's NOT independently verified: the Windows taskkill /T path (this
sandbox has no Windows environment), and real browser-driven execution
(page.goto, clicking, actual screenshots/video) - needs a real browser
binary, which needs network access to download.

screenshot_path/video_path come from a companion playwright.config.ts
(use: { screenshot, video }) - not simple CLI flags in this Playwright
version, unlike --trace which is. trace_path is the one field of the
three confirmed to populate correctly end to end.

IMPORTANT FAILURE-MODE DESIGN: this class raises PlaywrightRunnerError
only for setup problems that make EVERY future call fail identically
(npx missing) - failing loud and fast there is correct, since nothing
downstream can work either. Anything that goes wrong DURING an actual
run attempt (timeout, a crash mid-execution, unparseable output) returns
a PlaywrightRunResult(status="error", ...) instead of raising. That's a
deliberate choice, not an oversight: if running test case #2 out of 5
blows up, ExecutionAgent's loop needs to keep going for #3, #4, #5
rather than losing all of them because one had a problem. Silently
matches what happens in real Windows use - a single hung browser
shouldn't take down an entire batch's results.
"""

import json
import os
import platform
import queue
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable

from pydantic import BaseModel

from backend.services.script_environment import script_environment
from backend.services.script_safety import ScriptSafetyUnavailable, check_script
from backend.services.workspace_paths import ARTIFACTS_ROOT, ENGINE_ROOT, FRONTEND_ROOT

_HARVEST_SESSION_MODULE = ENGINE_ROOT / "object-harvest-session"
_A11Y_SESSION_MODULE = ENGINE_ROOT / "a11y-scan-session"
_VISUAL_CAPTURE_MODULE = ENGINE_ROOT / "visual-capture"
# Room left after the axe budget for opening and closing the scan pages.
_A11Y_HOOK_MARGIN_MS = 20000

_ANSI_ESCAPE = re.compile(r"\x1b\[[0-9;]*m")
_IS_WINDOWS = platform.system() == "Windows"


def _strip_ansi(text: str) -> str:
    """Playwright's JSON reporter still embeds terminal color codes
    (meant for the 'list'/'line' reporters) inside error message text -
    confirmed by actually running a failing test, not assumed."""
    return _ANSI_ESCAPE.sub("", text)


_CONFIG_TEMPLATE = """\
import {{ defineConfig }} from '@playwright/test';
export default defineConfig({{
  use: {{
    browserName: 'chromium',
    headless: {headless_js},
    launchOptions: {{
      slowMo: 1000,
      args: ['--disable-blink-features=AutomationControlled']
    }},
    screenshot: 'only-on-failure',
    video: '{video}',
    {storage_state_config}
  }},
  reporter: [
    ['line'],
    ['json', {{ outputFile: 'report.json' }}]
  ],
  outputDir: '{output_dir}',
  timeout: {timeout_ms},
}});
"""

# Playwright statuses that map directly; anything else (a CLI crash, a
# file that fails to even load) gets treated as "error" rather than
# guessed at.
_KNOWN_STATUSES = {"passed", "failed", "skipped"}

# Per-test cap on error text when a run has several tests, so 20 failing
# datasets do not each contribute a full Playwright call log.
_MAX_TEST_ERROR_CHARS = 1000


class PlaywrightRunResult(BaseModel):
    """Raw result from actually running a script. No knowledge of which
    TestCase this came from - ExecutionAgent attaches that."""

    status: str  # "passed" | "failed" | "skipped" | "error"
    duration_seconds: float = 0.0
    error_message: str | None = None
    screenshot_path: str | None = None
    video_path: str | None = None
    trace_path: str | None = None
    stdout_lines: list[str] = []  # Capture console output for timeline extraction
    # Step screenshots this attempt took, in the order they were taken.
    step_screenshots: list[str] = []
    # Spec 0014, AC-6: the script was refused before it started. Final: never
    # retried, healed, analysed by the LLM, or reported as a bug.
    blocked: bool = False
    # How many tests started, so a caller can tell a failed test from a run where
    # the script never loaded (spec 0025, AC-11). Skipped tests don't count.
    tests_run: int = 0


class PlaywrightRunnerError(Exception):
    """Raised ONLY for setup problems where every future call would fail
    identically (npx not found). Never raised for a single run attempt
    going wrong - see the module docstring for why that distinction
    matters."""


def _kill_process_tree(pid: int) -> None:
    """Kill a process and everything it spawned, not just the direct
    child. A plain process.kill() only kills the top-level process
    (npx.CMD / the shell wrapper) - npx spawns node, which spawns the
    Playwright runner, which spawns an actual browser. If only the
    top-level process dies, the browser keeps running and keeps its
    output pipes open, so the next communicate() call waits forever for
    pipes that will never close. This is the exact bug that required a
    manual Ctrl+C in a real run - see playwright_runner's history."""
    if _IS_WINDOWS:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True)
    else:
        try:
            os.killpg(pid, 9)  # SIGKILL the whole process group
        except (ProcessLookupError, PermissionError):
            pass


def _step_screenshots(folder: Path) -> list[str]:
    """The PNGs in `folder`, oldest first."""
    try:
        return [str(path) for path in sorted(folder.glob("*.png"), key=lambda p: (p.stat().st_mtime, p.name))]
    except OSError:
        return []


class PlaywrightRunner:
    def __init__(
        self,
        timeout_seconds: int = 60,
        a11y_scan: bool = False,
        visual_settings: dict | None = None,
        trusted_script: bool = False,
    ):
        self.timeout_seconds = timeout_seconds
        # Spec 0021, AC-1: only real executions scan; script validation runs don't.
        self.a11y_scan = a11y_scan
        # Spec 0013, AC-1: the run's capture settings (`VisualRegressionService.runner_settings`),
        # or None when the run takes no screenshots.
        self.visual_settings = visual_settings
        # Spec 0014, AC-9: only for the platform's own scan templates, never for a stored script.
        self.trusted_script = trusted_script

    def run(self, script: str, run_id: str, *args, **kwargs) -> PlaywrightRunResult:
        result = self._run(script, run_id, *args, **kwargs)
        # Also for a timeout or a crash: the steps before it are evidence too.
        result.step_screenshots = _step_screenshots(ARTIFACTS_ROOT / run_id / "screenshots")
        return result

    def _run(
        self,
        script: str,
        run_id: str,
        on_log: Callable[[str], None] | None = None,
        storage_state_path: str | None = None,
        project_id: str | None = None,
        headless: bool | None = None,
        target_url: str | None = None,
        record_video: bool = False,
        grep: str | None = None,
    ) -> PlaywrightRunResult:
        """`grep` is a regular expression; only tests whose title matches it run."""
        npx = shutil.which("npx")
        if npx is None:
            raise PlaywrightRunnerError(
                "npx not found on PATH - Node.js and npm must be installed, "
                "and @playwright/test must be installed in this project "
                "(npm install --save-dev @playwright/test)."
            )

        # Resolve headless configuration dynamically from settings
        if headless is None:
            try:
                from backend.config.settings import get_settings
                headless = get_settings().playwright.headless
            except Exception:
                headless = True

        run_dir = ARTIFACTS_ROOT / run_id
        run_dir.mkdir(parents=True, exist_ok=True)

        # Last run's harvest must not be ingested again.
        harvest_path = run_dir / "harvest.json"
        if harvest_path.exists():
            try:
                harvest_path.unlink()
            except OSError:
                pass

        # Same for the last run's accessibility results (spec 0021, AC-1).
        a11y_path = run_dir / "a11y.json"
        if a11y_path.exists():
            try:
                a11y_path.unlink()
            except OSError:
                pass

        # And the last run's visual capture (spec 0013, AC-1).
        visual_path = run_dir / "visual.json"
        if visual_path.exists():
            try:
                visual_path.unlink()
            except OSError:
                pass
        shutil.rmtree(run_dir / "visual-shots", ignore_errors=True)

        report_path = run_dir / "report.json"
        if report_path.exists():
            try:
                report_path.unlink()
            except OSError:
                pass

        # Clean screenshots folder
        screenshots_dir = run_dir / "screenshots"
        if screenshots_dir.exists():
            try:
                shutil.rmtree(screenshots_dir)
            except Exception:
                pass
        screenshots_dir.mkdir(parents=True, exist_ok=True)

        # After the cleanup above, so a refused run leaves no results of an earlier one.
        if self.trusted_script:
            spec_content = script
        else:
            try:
                safety = check_script(script)
                refusal = None if safety.safe else safety.message
            except ScriptSafetyUnavailable as exc:
                refusal = f"Script not run: {exc}"
            if refusal:
                if on_log:
                    on_log(refusal)
                return PlaywrightRunResult(status="error", error_message=refusal, blocked=True)
            spec_content = safety.guarded

        # Inject the automatic screenshot wrapper block
        screenshot_wrapper = """
import { test as __runnerTest } from '@playwright/test';
import * as __runnerPath from 'path';
import * as __runnerFs from 'fs';

const __runnerScreenshotsDir = __runnerPath.join(__dirname, 'screenshots');

// The Locator prototype and console.log are shared by every test in the
// worker, so they are patched once and read the running test from here.
// Patching them in each beforeEach stacked one wrapper per test.
let __runnerCurrent: { page: any; stepIndex: number; lastTimelineMessage: string } | null = null;
let __runnerPatched = false;

const __runnerSanitizeFilename = (str) => {
  return str.toLowerCase()
    .replace(/[^a-z0-9]+/g, '_')
    .replace(/^_+|_+$/g, '');
};

const __runnerTakeStepScreenshot = async (actionName: string) => {
  const current = __runnerCurrent;
  if (!current) return;
  current.stepIndex++;
  const cleanDesc = __runnerSanitizeFilename(current.lastTimelineMessage || actionName);
  current.lastTimelineMessage = '';
  const filename = `step-${String(current.stepIndex).padStart(2, '0')}-${cleanDesc}.png`;
  const filepath = __runnerPath.join(__runnerScreenshotsDir, filename);
  try {
    await current.page.waitForTimeout(300);
    await current.page.screenshot({ path: filepath });
    console.log(`[Timeline] Screenshot: ${filename}`);
  } catch (e) {
    // Ignore screenshot errors
  }
};

// Object repository harvest (spec 0004): each distinct path the page settles
// on is snapshotted once and appended to harvest.json for the backend.
const __objrepoHarvestFile = __runnerPath.join(__dirname, 'harvest.json');
const __objrepoHarvestSettings = {
  enabled: process.env.OBJREPO_HARVEST === '1',
  maxPages: Number(process.env.OBJREPO_HARVEST_MAX_PAGES) || 20,
  budgetMs: Number(process.env.OBJREPO_HARVEST_BUDGET_MS) || 5000,
};
const __objrepoReadHarvest = (): any[] => {
  try {
    const list = JSON.parse(__runnerFs.readFileSync(__objrepoHarvestFile, 'utf8'));
    return Array.isArray(list) ? list : [];
  } catch (e) {
    return [];
  }
};
// Per worker; seeded from the file so a restarted worker skips taken paths.
const __objrepoHarvested = new Set<string>(__objrepoReadHarvest().map((s) => s && s.url).filter(Boolean));
let __objrepoHarvest: { stop(): Promise<void> } | null = null;

// Accessibility scan (spec 0021): URLs are only recorded during the test, then
// scanned with axe in afterEach on a timeout of its own, into a11y.json.
const __a11yFile = __runnerPath.join(__dirname, 'a11y.json');
const __a11ySettings = {
  enabled: process.env.A11Y_SCAN === '1',
  tags: String(process.env.A11Y_TAGS || 'wcag2a,wcag2aa,wcag21a,wcag21aa,wcag22aa').split(',').filter(Boolean),
  maxPages: Number(process.env.A11Y_MAX_PAGES) || 10,
  budgetMs: Number(process.env.A11Y_PAGE_BUDGET_MS) || 30000,
  maxNodesPerRule: Number(process.env.A11Y_MAX_NODES) || 50,
  // Element screenshots of critical and serious violations (spec 0021, AC-7).
  maxShots: process.env.A11Y_MAX_SHOTS === undefined ? 10 : Number(process.env.A11Y_MAX_SHOTS) || 0,
  shotDir: __runnerPath.join(__dirname, 'a11y-shots'),
};
let __a11yRecorder: { stop(): string[] } | null = null;

// Visual regression capture (spec 0013): the same recorded URLs get a full page
// screenshot before the accessibility scan, into visual.json and visual-shots/.
const __visualFile = __runnerPath.join(__dirname, 'visual.json');
const __visualSettings = {
  enabled: process.env.VISUAL_CAPTURE === '1',
  width: Number(process.env.VISUAL_W) || 1280,
  height: Number(process.env.VISUAL_H) || 800,
  maxPages: Number(process.env.VISUAL_MAX_PAGES) || 10,
  budgetMs: Number(process.env.VISUAL_BUDGET_MS) || 30000,
  maskSelectors: (() => {
    try {
      const list = JSON.parse(process.env.VISUAL_MASKS || '[]');
      return Array.isArray(list) ? list.map(String) : [];
    } catch (e) {
      return [];
    }
  })(),
  shotDir: __runnerPath.join(__dirname, 'visual-shots'),
};

__runnerTest.beforeEach(async ({ page }) => {
  if (!__runnerFs.existsSync(__runnerScreenshotsDir)) {
    __runnerFs.mkdirSync(__runnerScreenshotsDir, { recursive: true });
  }

  // Numbering goes on across tests, so one dataset's screenshots don't replace another's.
  __runnerCurrent = { page, stepIndex: __runnerFs.readdirSync(__runnerScreenshotsDir).length, lastTimelineMessage: '' };

  if (__objrepoHarvestSettings.enabled) {
    try {
      __objrepoHarvest = __objrepoStartHarvest({
        page,
        source: __objrepoHarvestSource,
        settings: __objrepoHarvestSettings,
        harvested: __objrepoHarvested,
        redact: [process.env.TARGET_USERNAME, process.env.TARGET_PASSWORD],
        onSnapshot: (snapshot) => {
          try {
            const list = __objrepoReadHarvest();
            list.push(snapshot);
            __runnerFs.writeFileSync(__objrepoHarvestFile, JSON.stringify(list));
          } catch (e) {
            console.warn('[OBJREPO-HARVEST] Could not write harvest.json');
          }
        },
      });
    } catch (e) {
      __objrepoHarvest = null;
    }
  }

  if (__a11ySettings.enabled || __visualSettings.enabled) {
    try {
      __a11yRecorder = __a11yStartRecorder(page);
    } catch (e) {
      __a11yRecorder = null;
    }
  }

  // Each test gets a new page, so goto is wrapped per test.
  const origGoto = page.goto.bind(page);
  page.goto = async (url, options) => {
    const res = await origGoto(url, options);
    await __runnerTakeStepScreenshot('goto');
    return res;
  };

  if (__runnerPatched) return;
  __runnerPatched = true;

  const origConsoleLog = console.log;
  console.log = function(...args) {
    origConsoleLog(...args);
    const msg = args.join(' ');
    if (msg.startsWith('[Timeline]') && !msg.startsWith('[Timeline] Screenshot:') && __runnerCurrent) {
      __runnerCurrent.lastTimelineMessage = msg.replace('[Timeline]', '').trim();
    }
  };

  const LocatorProto = Object.getPrototypeOf(page.locator('body'));

  const origLocClick = LocatorProto.click;
  LocatorProto.click = async function(options) {
    const res = await origLocClick.call(this, options);
    await __runnerTakeStepScreenshot('click');
    return res;
  };

  const origLocFill = LocatorProto.fill;
  LocatorProto.fill = async function(value, options) {
    const res = await origLocFill.call(this, value, options);
    await __runnerTakeStepScreenshot('fill');
    return res;
  };

  const origLocSelectOption = LocatorProto.selectOption;
  LocatorProto.selectOption = async function(values, options) {
    const res = await origLocSelectOption.call(this, values, options);
    await __runnerTakeStepScreenshot('selectOption');
    return res;
  };
});

__runnerTest.afterEach(async ({ page }, testInfo) => {
  const harvest = __objrepoHarvest;
  __objrepoHarvest = null;
  if (harvest) await harvest.stop().catch(() => {});

  const recorder = __a11yRecorder;
  __a11yRecorder = null;
  if (!recorder) return;
  let urls: string[] = [];
  try {
    urls = recorder.stop();
  } catch (e) {
    urls = [];
  }
  // Each pass gets its own time on top of the test's, so it never times the test out.
  testInfo.setTimeout(
    testInfo.timeout
    + (__a11ySettings.enabled ? __a11ySettings.budgetMs + __A11Y_HOOK_MARGIN_MS : 0)
    + (__visualSettings.enabled ? __visualSettings.budgetMs + __A11Y_HOOK_MARGIN_MS : 0),
  );
  if (__visualSettings.enabled) {
    try {
      const visual = await __visualCapturePages({
        context: page.context(),
        urls,
        settings: __visualSettings,
        previous: __visualReadFile(__visualFile, __visualSettings),
      });
      __visualWriteFile(__visualFile, visual);
    } catch (e) {
      const failed = __visualReadFile(__visualFile, __visualSettings);
      failed.status = 'failed';
      failed.error = 'capture_error';
      __visualWriteFile(__visualFile, failed);
    }
  }
  if (!__a11ySettings.enabled) return;
  try {
    const report = await __a11yScanPages({
      context: page.context(),
      urls,
      settings: __a11ySettings,
      previous: __a11yReadFile(__a11yFile, __a11ySettings.tags),
      redact: [process.env.TARGET_USERNAME, process.env.TARGET_PASSWORD],
    });
    __a11yWriteFile(__a11yFile, report);
  } catch (e) {
    const failed = __a11yReadFile(__a11yFile, __a11ySettings.tags);
    failed.status = 'failed';
    failed.error = 'scan_error';
    __a11yWriteFile(__a11yFile, failed);
  }
});
"""
        harvest_module = os.path.relpath(_HARVEST_SESSION_MODULE, run_dir).replace("\\", "/")
        if not harvest_module.startswith("."):
            harvest_module = "./" + harvest_module
        a11y_module = os.path.relpath(_A11Y_SESSION_MODULE, run_dir).replace("\\", "/")
        if not a11y_module.startswith("."):
            a11y_module = "./" + a11y_module
        visual_module = os.path.relpath(_VISUAL_CAPTURE_MODULE, run_dir).replace("\\", "/")
        if not visual_module.startswith("."):
            visual_module = "./" + visual_module
        harvest_header = (
            f"import {{ startHarvest as __objrepoStartHarvest }} from {json.dumps(harvest_module)};\n"
            f"const __objrepoHarvestSource = {self._harvest_source_literal()};\n"
            "import { startA11yRecorder as __a11yStartRecorder, scanPages as __a11yScanPages, "
            "readA11yFile as __a11yReadFile, writeA11yFile as __a11yWriteFile } "
            f"from {json.dumps(a11y_module)};\n"
            f"const __A11Y_HOOK_MARGIN_MS = {_A11Y_HOOK_MARGIN_MS};\n"
            "import { capturePages as __visualCapturePages, readVisualFile as __visualReadFile, "
            "writeVisualFile as __visualWriteFile } "
            f"from {json.dumps(visual_module)};\n"
        )
        spec_content = harvest_header + screenshot_wrapper + "\n" + spec_content

        if storage_state_path:
            escaped_state_path = storage_state_path.replace("\\", "/")
            spec_content += f"\n\ntest.afterEach(async ({{ page }}) => {{\n  try {{\n    await page.context().storageState({{ path: '{escaped_state_path}' }});\n  }} catch (e) {{\n    console.error('Failed to save storage state:', e);\n  }}\n}});\n"
        
        # Node reads the spec as UTF-8; the Windows default (cp1252) would turn
        # characters such as » into U+FFFD at run time.
        (run_dir / "test.spec.ts").write_text(spec_content, encoding="utf-8")
        config_path = run_dir / "playwright.config.ts"

        storage_state_config = ""
        if storage_state_path and os.path.exists(storage_state_path):
            escaped_path = storage_state_path.replace("\\", "/")
            storage_state_config = f"storageState: '{escaped_path}',"

        config_path.write_text(
            _CONFIG_TEMPLATE.format(
                output_dir=str(run_dir / "test-results").replace("\\", "/"),
                timeout_ms=self.timeout_seconds * 1000,
                storage_state_config=storage_state_config,
                headless_js="true" if headless else "false",
                # Set per test case; validation runs and scans never record.
                video="on" if record_video else "off",
            ),
            encoding="utf-8",
        )

        a11y_env = self._a11y_env() if self.a11y_scan else {"A11Y_SCAN": "0"}
        visual_env = self._visual_env(self.visual_settings)
        hard_timeout = self.timeout_seconds + 15
        if a11y_env.get("A11Y_SCAN") == "1":
            # The afterEach scan runs past the test timeout by at most its budget.
            hard_timeout += (int(a11y_env["A11Y_PAGE_BUDGET_MS"]) + _A11Y_HOOK_MARGIN_MS) // 1000
        if visual_env.get("VISUAL_CAPTURE") == "1":
            hard_timeout += (int(visual_env["VISUAL_BUDGET_MS"]) + _A11Y_HOOK_MARGIN_MS) // 1000
        args = [npx, "playwright", "test", "--config", str(config_path), "--trace=on"]
        if grep:
            args += ["--grep", grep]
        
        # Spec 0014, AC-1: the script never sees the server's own environment,
        # only system basics, the run's settings and the project's credentials.
        child_env = script_environment()
        child_env.update(self._harvest_env())
        child_env.update(a11y_env)
        child_env.update(visual_env)
        # Spec 0001, AC-4: TARGET_URL comes only from the run's project snapshot,
        # never from a global value inherited from the server's environment.
        child_env.pop("TARGET_URL", None)
        if target_url:
            child_env["TARGET_URL"] = target_url
        if project_id:
            try:
                from backend.services.vault_service import VaultService
                username, password = VaultService().get_credentials(project_id)
                if username:
                    child_env["TARGET_USERNAME"] = username
                if password:
                    child_env["TARGET_PASSWORD"] = password
            except Exception as e:
                if on_log:
                    on_log(f"[Warning] Failed to load credentials from vault: {e}")

        popen_kwargs = {
            "cwd": FRONTEND_ROOT,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.STDOUT,
            "text": True,
            # Node writes UTF-8. Without this, Windows decodes with cp1252 and the
            # reader thread dies on Playwright's symbols, losing the run's output.
            "encoding": "utf-8",
            "errors": "replace",
            "env": child_env
        }
        if _IS_WINDOWS:
            popen_kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            popen_kwargs["start_new_session"] = True

        process = subprocess.Popen(args, **popen_kwargs)

        q = queue.Queue()
        def enqueue_output(out, q):
            for line in iter(out.readline, ''):
                q.put(line)
            out.close()

        t = threading.Thread(target=enqueue_output, args=(process.stdout, q))
        t.daemon = True
        t.start()

        start_time = time.time()
        stdout_lines = []

        while True:
            elapsed = time.time() - start_time
            if elapsed > hard_timeout:
                _kill_process_tree(process.pid)
                return PlaywrightRunResult(
                    status="error",
                    duration_seconds=float(hard_timeout),
                    error_message=f"Playwright did not finish within {hard_timeout}s and was force-killed.",
                    stdout_lines=stdout_lines,
                    tests_run=_tests_started(stdout_lines),
                )

            try:
                line = q.get_nowait()
            except queue.Empty:
                if process.poll() is not None:
                    break
                time.sleep(0.05)
                continue

            line_str = line.strip()
            if line_str:
                stdout_lines.append(line_str)
                if on_log:
                    on_log(line_str)

        while not q.empty():
            try:
                line = q.get_nowait()
                line_str = line.strip()
                if line_str:
                    stdout_lines.append(line_str)
                    if on_log:
                        on_log(line_str)
            except queue.Empty:
                break

        if not report_path.exists():
            err_msg = "\n".join(stdout_lines[-5:]) if stdout_lines else "No output"
            return PlaywrightRunResult(
                status="error",
                error_message=f"Playwright did not produce report.json. Last output: {err_msg}",
                stdout_lines=stdout_lines,
            )

        try:
            report = json.loads(report_path.read_text(encoding="utf-8"))
        except Exception as exc:
            return PlaywrightRunResult(
                status="error",
                error_message=f"Failed to read report.json: {exc}",
                stdout_lines=stdout_lines,
            )

        return self._parse_report(report, stdout_lines)

    @staticmethod
    def _harvest_env() -> dict[str, str]:
        """Harvest settings for the generated spec; any failure means off."""
        try:
            from backend.config.settings import get_settings

            config = get_settings().object_repository
            return {
                "OBJREPO_HARVEST": "1" if config.harvest_enabled else "0",
                "OBJREPO_HARVEST_MAX_PAGES": str(config.harvest_max_pages),
                "OBJREPO_HARVEST_BUDGET_MS": str(config.harvest_page_budget_ms),
            }
        except Exception:
            return {"OBJREPO_HARVEST": "0"}

    @staticmethod
    def _a11y_env() -> dict[str, str]:
        """Accessibility scan settings for the generated spec; any failure means off."""
        try:
            from backend.config.settings import get_settings

            config = get_settings().accessibility
            if not config.enabled:
                return {"A11Y_SCAN": "0"}
            return {
                "A11Y_SCAN": "1",
                "A11Y_TAGS": ",".join(config.wcag_tags),
                "A11Y_MAX_PAGES": str(config.max_pages),
                "A11Y_PAGE_BUDGET_MS": str(config.page_budget_ms),
                "A11Y_MAX_SHOTS": str(config.max_element_screenshots),
                "A11Y_MAX_NODES": str(config.max_nodes_per_rule),
            }
        except Exception:
            return {"A11Y_SCAN": "0"}

    @staticmethod
    def _visual_env(settings: dict | None) -> dict[str, str]:
        """Visual capture settings for the generated spec (spec 0013); None means off."""
        if not settings or not settings.get("enabled"):
            return {"VISUAL_CAPTURE": "0"}
        try:
            return {
                "VISUAL_CAPTURE": "1",
                "VISUAL_W": str(int(settings["viewport_width"])),
                "VISUAL_H": str(int(settings["viewport_height"])),
                "VISUAL_MAX_PAGES": str(int(settings["max_pages"])),
                "VISUAL_BUDGET_MS": str(int(settings["page_budget_ms"])),
                "VISUAL_MASKS": json.dumps(list(settings.get("mask_selectors") or [])),
            }
        except (KeyError, TypeError, ValueError):
            return {"VISUAL_CAPTURE": "0"}

    @staticmethod
    def _harvest_source_literal() -> str:
        """The shared extractor as a string literal; an empty one if unreadable."""
        try:
            from backend.services.object_repository_harvest import extractor_source

            return json.dumps(extractor_source())
        except Exception:
            return json.dumps("() => ({ elements: [] })")

    def _parse_report(self, report: dict, stdout_lines: list[str]) -> PlaywrightRunResult:
        # Data-driven scripts wrap each dataset in test.describe(row.id),
        # which nests its tests one suite deeper than the file's own suite.
        tests = [
            test
            for file_suite in report.get("suites", [])
            for test in _collect_tests(file_suite, ())
        ]

        if not tests:
            # The file loaded but no test() was found in it - almost
            # always a syntax error or malformed script, not a real
            # pass/fail verdict.
            errors = report.get("errors", [])
            message = errors[0].get("message") if errors else "No test found in the generated script"
            return PlaywrightRunResult(status="error", error_message=_strip_ansi(str(message)), stdout_lines=stdout_lines)

        statuses = [status for _, status, _ in tests]
        if "failed" in statuses:
            status = "failed"
        elif "error" in statuses:
            status = "error"
        elif all(item == "skipped" for item in statuses):
            status = "skipped"
        else:
            status = "passed"

        unsuccessful = [test for test in tests if test[1] in {"failed", "error"}]
        if len(tests) == 1:
            message = tests[0][2].get("error", {}).get("message")
            error_message = _strip_ansi(message) if message else None
        else:
            # One line per failing dataset, so the run shows which rows failed.
            error_message = "\n\n".join(
                f"{' > '.join(title) or 'test'}: "
                + _strip_ansi(
                    result.get("error", {}).get("message") or f"status {result.get('status')}"
                )[:_MAX_TEST_ERROR_CHARS]
                for title, _, result in unsuccessful
            ) or None
            if error_message:
                error_message = f"{len(unsuccessful)} of {len(tests)} tests did not pass.\n\n{error_message}"

        # The evidence should match the error: take it from the first test that did not pass.
        evidence = (unsuccessful or tests)[0][2]
        attachments = {a["name"]: a.get("path") for a in evidence.get("attachments", [])}

        return PlaywrightRunResult(
            status=status,
            duration_seconds=sum(result.get("duration", 0) for _, _, result in tests) / 1000.0,
            error_message=error_message,
            screenshot_path=attachments.get("screenshot"),
            video_path=_test_page_video(evidence.get("attachments", [])),
            trace_path=attachments.get("trace"),
            stdout_lines=stdout_lines,
            tests_run=sum(item != "skipped" for item in statuses),
        )


def _tests_started(stdout_lines: list[str]) -> int:
    """The number in Playwright's "Running 1 test using 1 worker", for a run killed before its report."""
    for line in stdout_lines:
        match = re.search(r"\bRunning (\d+) tests? using\b", _strip_ansi(line))
        if match:
            return int(match.group(1))
    return 0


def _test_page_video(attachments: list[dict]) -> str | None:
    """The test's own page video. The accessibility and visual hooks open more
    pages in the test's context, and each records a video too. Playwright names
    them in page order (video.webm is the first page, the test's) but attaches
    each one when its save finishes, so the attachment order is a race."""
    videos = [a.get("path") for a in attachments if a.get("name") == "video" and a.get("path")]
    for path in videos:
        if Path(path).name == "video.webm":
            return path
    return videos[0] if videos else None


def _collect_tests(suite: dict, titles: tuple[str, ...]) -> list[tuple[tuple[str, ...], str, dict]]:
    """(title path, status, final result) for every test in suite and the
    suites nested in it. titles excludes the file suite's own title."""
    collected = []
    for spec in suite.get("specs", []):
        for test in spec.get("tests", []):
            results = test.get("results", [])
            if not results:
                continue
            # With retries, the last attempt is the verdict.
            result = results[-1]
            status = result.get("status")
            if status not in _KNOWN_STATUSES:
                # e.g. "timedOut" or "interrupted" - real Playwright statuses
                # this hasn't been specifically mapped for; don't guess.
                status = "error"
            collected.append(((*titles, spec.get("title", "")), status, result))
    for child in suite.get("suites", []):
        collected.extend(_collect_tests(child, (*titles, child.get("title", ""))))
    return collected