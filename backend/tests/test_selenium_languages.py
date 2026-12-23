"""Spec 0029: Selenium scripts in several languages, checked and run like Playwright."""

from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from backend.services import selenium_safety
from backend.services.object_repository_script import render_script, strip_block
from backend.services.playwright_runner import PlaywrightRunResult
from backend.services.script_language import (
    detect_script_language,
    normalize_selenium_language,
    resolve_selenium_language,
)
from backend.services.script_runner import ScriptRunner
from backend.services.script_safety import ScriptSafetyUnavailable, UnsafeScriptError, require_safe_to_save
from backend.services.selenium_runners import common
from backend.services.selenium_runners.python_runner import PythonSeleniumRunner

PLAYWRIGHT = "import { test, expect } from '@playwright/test';\n\ntest('x', async ({ page }) => {\n  await page.goto('/');\n});\n"
PYTHON = '''import os
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC

BASE_URL = os.environ.get("TARGET_URL", "")


def test_login(driver):
    driver.get(BASE_URL)
    WebDriverWait(driver, 15).until(EC.visibility_of_element_located((By.ID, "u"))).send_keys(os.getenv("TARGET_USERNAME"))
    orx(driver, "login.submit").click()
    assert "dashboard" in driver.current_url
'''
JAVA = "import harness.SeleniumHarness;\nimport org.openqa.selenium.WebDriver;\n\npublic class LoginTest {}\n"
JAVASCRIPT = "const { By } = require('selenium-webdriver');\n\ndescribe('x', function () { it('y', async function () { await driver.get(''); }); });\n"
CSHARP = "using Harness;\nusing OpenQA.Selenium;\n\npublic class LoginTests : SeleniumTest {}\n"
GHERKIN = "Feature: Login\n  Scenario: ok\n    Given a user\n"


# Which language a script is in


@pytest.mark.parametrize("script, kind", [
    (PLAYWRIGHT, "playwright"), (PYTHON, "python"), (JAVA, "java"),
    (JAVASCRIPT, "javascript"), (CSHARP, "csharp"), (GHERKIN, "cucumber"), ("", "playwright"),
])
def test_the_language_is_read_from_the_script_text(script, kind):
    assert detect_script_language(script) == kind


def test_a_selenium_javascript_script_is_never_taken_for_playwright():
    assert detect_script_language(JAVASCRIPT + "\n// webdriver.\n") == "javascript"


@pytest.mark.parametrize("value, expected", [
    ("Java", "java"), ("c#", "csharp"), ("js", "javascript"), ("ruby", "python"), (None, "python"),
])
def test_unknown_languages_fall_back_to_python(value, expected):
    assert normalize_selenium_language(value) == expected


def test_the_test_case_choice_counts_only_while_the_project_switch_is_on():
    off = SimpleNamespace(selenium_language="java", selenium_language_per_test_case=False)
    on = SimpleNamespace(selenium_language="java", selenium_language_per_test_case=True)

    assert resolve_selenium_language(off, "csharp") == "java"
    assert resolve_selenium_language(on, "csharp") == "csharp"
    assert resolve_selenium_language(on, None) == "java"


# Python safety rules (AC-4)


def test_an_ordinary_selenium_python_script_passes():
    assert selenium_safety.check(PYTHON, "python").safe


def test_the_rendered_object_repository_block_passes_the_rules():
    rendered = render_script(PYTHON, {"login.submit": [{"strategy": "css", "value": "#go"}]}, 5000)

    assert "__import__" not in rendered
    assert selenium_safety.check(rendered, "python").safe
    assert strip_block(rendered).strip() == PYTHON.strip()


@pytest.mark.parametrize("script, rule", [
    ("import subprocess", "import"),
    ("from os import system", "import"),
    ("import os\nos.system('dir')", "module"),
    ("import os\nalias = os", "module"),
    ("import os as o\no.remove('x')", "module"),
    ("open('secrets.txt')", "builtin"),
    ("eval('1')", "builtin"),
    ("getattr(object, 'x')", "builtin"),
    ("().__class__.__bases__", "dunder"),
    ("from selenium import webdriver\nwebdriver.Chrome()", "driver"),
    ("from selenium.webdriver import Remote", "import"),
    ("def test_x(driver):\n    driver.save_screenshot('x.png')", "driver"),
    ("def make(Service):\n    return Service(executable_path='x')", "driver"),
    ("import pytest\npytest.main([])", "module"),
    ("from . import thing", "import"),
    ("from selenium.webdriver.common.by import *", "import"),
    ("def broken(:\n", "syntax"),
])
def test_unsafe_python_is_refused(script, rule):
    result = selenium_safety.check(script, "python")

    assert not result.safe
    assert rule in {violation.rule for violation in result.violations}


def test_a_language_without_rules_cannot_be_checked():
    with pytest.raises(ScriptSafetyUnavailable):
        selenium_safety.check(JAVA, "ruby")


def test_saving_an_unsafe_selenium_script_is_refused():
    with pytest.raises(UnsafeScriptError):
        require_safe_to_save("import subprocess\nimport pytest\n")
    require_safe_to_save(PYTHON)
    require_safe_to_save(GHERKIN)


# The dispatcher (AC-3)


class _Recorder:
    def __init__(self, status="passed"):
        self.calls = []
        self.status = status
        self.a11y_scan = False
        self.visual_settings = None
        self.timeout_seconds = 30

    def run(self, script, run_id, *args, **kwargs):
        self.calls.append((script, run_id, kwargs))
        return PlaywrightRunResult(status=self.status)


def test_each_script_goes_to_the_runner_for_its_language():
    playwright, python = _Recorder(), _Recorder("failed")
    runner = ScriptRunner(playwright=playwright, selenium={"python": python})

    assert runner.run(PLAYWRIGHT, "a", on_log=None).status == "passed"
    assert runner.run(PYTHON, "b", target_url="https://x.test").status == "failed"
    assert [call[1] for call in playwright.calls] == ["a"]
    assert python.calls[0][2]["target_url"] == "https://x.test"


def test_settings_set_on_the_dispatcher_reach_the_playwright_runner():
    playwright = _Recorder()
    runner = ScriptRunner(playwright=playwright)

    runner.a11y_scan = True
    runner.visual_settings = {"enabled": True}

    assert playwright.a11y_scan is True and playwright.visual_settings == {"enabled": True}
    assert runner.timeout_seconds == 30


def test_cucumber_and_languages_without_a_runner_end_as_blocked_runs():
    logs = []
    runner = ScriptRunner(playwright=_Recorder())

    cucumber = runner.run(GHERKIN, "c", on_log=logs.append)

    assert cucumber.blocked and cucumber.status == "error"
    assert logs and "Cucumber" in logs[0]


# Shared runner pieces


def _report(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "report.xml"
    path.write_text(f'<?xml version="1.0"?><testsuites><testsuite name="s">{body}</testsuite></testsuites>', encoding="utf-8")
    return path


def test_a_passing_report_is_passed(tmp_path):
    result = common.parse_junit(_report(tmp_path, '<testcase name="test_ok" time="1.5"/>'), ["line"])

    assert (result.status, result.tests_run, result.duration_seconds, result.error_message) == ("passed", 1, 1.5, None)


def test_one_failing_test_of_several_names_it(tmp_path):
    body = (
        '<testcase name="test_ok" time="1"/>'
        '<testcase name="test_bad" time="2"><failure message="assert 1 == 2">trace</failure></testcase>'
        '<testcase name="test_skip"><skipped/></testcase>'
    )
    result = common.parse_junit(_report(tmp_path, body), [])

    assert result.status == "failed" and result.tests_run == 2
    assert result.error_message.startswith("1 of 3 tests did not pass.")
    assert "test_bad: assert 1 == 2" in result.error_message


def test_a_setup_error_is_an_error_and_no_test_is_an_error(tmp_path):
    errored = common.parse_junit(_report(tmp_path, '<testcase name="t"><error message="fixture failed"/></testcase>'), [])
    empty = common.parse_junit(_report(tmp_path, ""), [])

    assert errored.status == "error" and "fixture failed" in errored.error_message
    assert empty.status == "error" and empty.error_message == "No test found in the generated script"


def test_the_script_gets_only_the_allowed_environment_the_url_and_the_vault_login(monkeypatch):
    from backend.services import vault_service

    monkeypatch.setenv("TARGET_URL", "https://global.example")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-secret")
    monkeypatch.setattr(vault_service.VaultService, "get_credentials", lambda self, project_id: ("ann", "pw"))

    env = common.run_environment(str(uuid4()), "https://project.example", True, None)

    assert env["TARGET_URL"] == "https://project.example"
    assert (env["TARGET_USERNAME"], env["TARGET_PASSWORD"], env["SELENIUM_HEADLESS"]) == ("ann", "pw", "1")
    assert "OPENAI_API_KEY" not in env


def test_without_a_project_url_no_global_url_leaks_in(monkeypatch):
    monkeypatch.setenv("TARGET_URL", "https://global.example")

    assert "TARGET_URL" not in common.run_environment(None, None, False, None)


def test_the_python_runner_refuses_an_unsafe_script_before_starting_anything(monkeypatch):
    from backend.services.selenium_runners import python_runner

    monkeypatch.setattr(python_runner, "_missing_packages", lambda python: None)
    started = []
    monkeypatch.setattr(common, "run_process", lambda *args, **kwargs: started.append(args))
    run_id = f"selenium-test-{uuid4().hex}"
    try:
        result = PythonSeleniumRunner().run("import socket\n", run_id)
    finally:
        import shutil

        shutil.rmtree(common.ARTIFACTS_ROOT / run_id, ignore_errors=True)

    assert result.blocked and "socket" in result.error_message
    assert started == []


def test_the_python_runner_reports_a_missing_selenium_install(monkeypatch):
    from backend.services.selenium_runners import python_runner

    monkeypatch.setattr(python_runner, "_missing_packages", lambda python: "pytest and selenium are not installed")

    with pytest.raises(common.SeleniumRunnerError, match="not installed"):
        PythonSeleniumRunner().run(PYTHON, "never-made")


# Project settings (AC-1, AC-2)


@pytest.fixture
def settings_client(sign_in):
    from fastapi.testclient import TestClient

    from backend import main

    project = main.project_service.create_project(
        name=f"Selenium {uuid4().hex}", description="d", framework="playwright", target_url=f"https://{uuid4().hex}.example.com",
    )
    client = TestClient(main.app)
    owner = sign_in("Superadmin")
    url = f"/api/v1/projects/{project.id}"
    return SimpleNamespace(
        get=lambda: client.get(url, headers=owner.headers),
        put=lambda body: client.put(url, json=body, headers=owner.headers),
    )


def test_projects_write_python_with_the_per_test_case_choice_off_by_default(settings_client):
    body = settings_client.get().json()

    assert (body["selenium_language"], body["selenium_language_per_test_case"]) == ("python", False)


def test_the_language_and_the_switch_are_saved(settings_client):
    saved = settings_client.put({"selenium_language": "java", "selenium_language_per_test_case": True}).json()

    assert (saved["selenium_language"], saved["selenium_language_per_test_case"]) == ("java", True)
    assert settings_client.get().json()["selenium_language"] == "java"
    # A save that leaves them out keeps them.
    assert settings_client.put({"name": "Renamed"}).json()["selenium_language_per_test_case"] is True


def test_an_unknown_language_is_refused(settings_client):
    assert settings_client.put({"selenium_language": "ruby"}).status_code == 422


# JavaScript (slice 2)

needs_node = pytest.mark.skipif(__import__("shutil").which("node") is None, reason="Node.js is not installed")

JS_OK = """const { By, Key, until } = require('selenium-webdriver');
const assert = require('assert');

const BASE_URL = process.env.TARGET_URL || '';

describe('Login', function () {
  it('logs in', async function () {
    await driver.get(BASE_URL);
    for (const value of ['a', 'b']) console.log(value);
    await driver.findElement(By.id('u')).sendKeys(process.env.TARGET_USERNAME, Key.ENTER);
    await driver.wait(until.titleIs('Dashboard'), 15000);
    assert.strictEqual(await driver.getTitle(), 'Dashboard');
  });
});
"""


@needs_node
def test_an_ordinary_selenium_javascript_script_passes():
    assert selenium_safety.check(JS_OK, "javascript").safe


@needs_node
@pytest.mark.parametrize("script, rule", [
    ("require('fs')", "module"),
    ("require('child_' + 'process')", "module"),
    ("const { Builder } = require('selenium-webdriver')", "driver"),
    ("const webdriver = require('selenium-webdriver');\nnew webdriver.Builder()", "driver"),
    ("import fs from 'fs'", "module"),
    ("import('fs')", "module"),
    ("process.exit(1)", "environment"),
    ("process.env.OPENAI_API_KEY", "environment"),
    ("eval('1')", "global"),
    ("new Function('return 1')", "global"),
    ("globalThis.x", "global"),
    ("fetch('http://example.test')", "global"),
    ("({}).constructor", "code-escape"),
    ("const key = 'a';\n({})[key]", "dynamic-key"),
    ("Object.getPrototypeOf({})", "code-escape"),
    ("function f(process) { return process.env }", "global"),
    ("with ({}) {}", "code-escape"),
    ("const = ;", "syntax"),
])
def test_unsafe_javascript_is_refused(script, rule):
    result = selenium_safety.check(script, "javascript")

    assert not result.safe
    assert rule in {violation.rule for violation in result.violations}


def test_javascript_scripts_go_to_the_javascript_runner():
    javascript = _Recorder()
    runner = ScriptRunner(playwright=_Recorder(), selenium={"javascript": javascript})

    runner.run(JAVASCRIPT, "j")

    assert [call[1] for call in javascript.calls] == ["j"]


# Java (slice 3)

needs_jdk = pytest.mark.skipif(
    __import__("shutil").which("javac") is None, reason="A JDK is not installed"
)

JAVA_OK = """import harness.SeleniumHarness;
import java.time.Duration;
import java.util.List;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.openqa.selenium.By;
import org.openqa.selenium.WebDriver;
import org.openqa.selenium.WebElement;
import org.openqa.selenium.support.ui.ExpectedConditions;
import org.openqa.selenium.support.ui.WebDriverWait;
import static org.junit.jupiter.api.Assertions.assertTrue;

@ExtendWith(SeleniumHarness.class)
public class LoginTest {
    @Test
    void logsIn(WebDriver driver) {
        driver.get(System.getenv("TARGET_URL"));
        driver.findElement(By.id("u")).sendKeys(System.getenv("TARGET_USERNAME"));
        List<WebElement> rows = new WebDriverWait(driver, Duration.ofSeconds(15))
            .until(ExpectedConditions.visibilityOfAllElementsLocatedBy(By.cssSelector("tr")));
        System.out.println(rows.size());
        assertTrue(driver.getTitle().contains("Dashboard"));
    }
}
"""


@needs_jdk
def test_an_ordinary_selenium_java_script_passes():
    result = selenium_safety.check(JAVA_OK, "java")

    assert result.safe, [str(violation) for violation in result.violations]


@needs_jdk
@pytest.mark.parametrize("script, rule", [
    ("import java.io.File;\nclass A {}", "import"),
    ("import org.openqa.selenium.chrome.ChromeDriver;\nclass A {}", "import"),
    ("import org.openqa.selenium.*;\nclass A {}", "import"),
    ("import static java.lang.Runtime.getRuntime;\nclass A {}", "import"),
    ("class A { void m() throws Exception { Runtime.getRuntime().exec(\"x\"); } }", "type"),
    ("class A { void m() { new java.io.File(\"x\").delete(); } }", "qualified"),
    ("class A { void m() { System.exit(1); } }", "system"),
    ("class A { void m() { System.setProperty(\"a\", \"b\"); } }", "system"),
    ("class A { Object m(Object o) { return o.getClass(); } }", "method"),
    ("class A { Object m() { return String.class; } }", "reflection"),
    ("class A { void m() { new Thread(() -> {}).start(); } }", "type"),
    ("class A { java.util.function.Supplier<Object> s = System::exit; }", "system"),
    ("class A { native void m(); }", "modifier"),
    ("package p;\nclass A {}", "package"),
    ("@ExtendWith(Other.class)\nclass A {}", "extension"),
    ("class A { void m( { }", "syntax"),
])
def test_unsafe_java_is_refused(script, rule):
    result = selenium_safety.check(script, "java")

    assert not result.safe
    assert rule in {violation.rule for violation in result.violations}


def test_java_and_csharp_scripts_go_to_their_runners():
    java, csharp = _Recorder(), _Recorder()
    runner = ScriptRunner(playwright=_Recorder(), selenium={"java": java, "csharp": csharp})

    runner.run(JAVA, "j")
    runner.run(CSHARP, "c")

    assert [call[1] for call in java.calls] == ["j"] and [call[1] for call in csharp.calls] == ["c"]


def test_every_language_has_a_runner():
    from backend.services.script_runner import _selenium_runner

    for language in ("python", "java", "javascript", "csharp"):
        assert _selenium_runner(language, 30).language == language


def test_the_java_file_is_named_after_the_public_class():
    from backend.services.selenium_runners.java_runner import class_name

    assert class_name(JAVA_OK) == "LoginTest"
    assert class_name("class Helper {}\npublic final class Main {}") == "Main"
    assert class_name("// nothing") == "GeneratedTest"


def test_junit_console_errors_count_as_failures_for_java_and_csharp(tmp_path):
    report = _report(tmp_path, '<testcase name="t"><error message="TimeoutException: waited 15s"/></testcase>')

    assert common.parse_junit(report, [], errors_are_failures=True).status == "failed"
    assert common.parse_junit(report, []).status == "error"


def test_compiler_messages_name_only_the_file(tmp_path):
    message = f"{tmp_path}{__import__('os').sep}TestScript.cs(3,1): error CS0103"

    assert common.relative_paths(message, tmp_path) == "TestScript.cs(3,1): error CS0103"


def _no_tools_started(monkeypatch):
    """Records every process a runner starts, and starts none."""
    from backend.services.selenium_runners import toolchain

    monkeypatch.setattr(toolchain, "java_tools", lambda: ("java", "javac"))
    monkeypatch.setattr(toolchain, "dotnet", lambda: "dotnet")
    started = []
    monkeypatch.setattr(common, "run_process", lambda *args, **kwargs: started.append(args))
    monkeypatch.setattr(toolchain, "cached_build", lambda *args, **kwargs: started.append(args))
    return started


@pytest.mark.parametrize("language, script", [
    ("java", "import org.openqa.selenium.WebDriver;\nimport java.net.Socket;\npublic class A {}"),
    ("csharp", "using OpenQA.Selenium;\nusing System.Net;\npublic class A {}"),
])
def test_the_java_and_csharp_runners_refuse_an_unsafe_script_before_building_anything(monkeypatch, language, script):
    from backend.services.selenium_runners.csharp_runner import CSharpSeleniumRunner
    from backend.services.selenium_runners.java_runner import JavaSeleniumRunner
    from backend.services.script_safety import ScriptSafetyResult, ScriptViolation

    started = _no_tools_started(monkeypatch)
    refusal = ScriptViolation(line=2, column=1, rule="import", message="not allowed")
    monkeypatch.setattr(selenium_safety, "check", lambda text, lang: ScriptSafetyResult(safe=False, violations=[refusal], guarded=text))
    runner = {"java": JavaSeleniumRunner, "csharp": CSharpSeleniumRunner}[language]()
    run_id = f"selenium-test-{uuid4().hex}"
    try:
        result = runner.run(script, run_id)
    finally:
        import shutil

        shutil.rmtree(common.ARTIFACTS_ROOT / run_id, ignore_errors=True)

    assert result.blocked and result.status == "error"
    assert started == []


def test_a_missing_jdk_or_dotnet_names_what_to_install(monkeypatch):
    from backend.services.selenium_runners import toolchain
    from backend.services.selenium_runners.csharp_runner import CSharpSeleniumRunner
    from backend.services.selenium_runners.java_runner import JavaSeleniumRunner

    monkeypatch.setattr(toolchain.shutil, "which", lambda name: None)

    with pytest.raises(common.SeleniumRunnerError, match="JDK"):
        JavaSeleniumRunner().run(JAVA, "never-made")
    with pytest.raises(common.SeleniumRunnerError, match=r"\.NET 8 SDK"):
        CSharpSeleniumRunner().run(CSHARP, "never-made")
    with pytest.raises(ScriptSafetyUnavailable, match="JDK"):
        selenium_safety.check(JAVA + "// unique: missing jdk\n", "java")
    with pytest.raises(ScriptSafetyUnavailable, match="NET"):
        selenium_safety.check(CSHARP + "// unique: missing dotnet\n", "csharp")


# C# (slice 4)

needs_dotnet = pytest.mark.skipif(__import__("shutil").which("dotnet") is None, reason="The .NET SDK is not installed")

CSHARP_OK = """using System;
using System.Linq;
using Harness;
using NUnit.Framework;
using OpenQA.Selenium;
using OpenQA.Selenium.Support.UI;

namespace GeneratedTests;

[TestFixture]
public class LoginTests : SeleniumTest
{
    [Test]
    public void LogsIn()
    {
        Driver.Navigate().GoToUrl(Environment.GetEnvironmentVariable("TARGET_URL"));
        Driver.FindElement(By.Id("u")).SendKeys(Environment.GetEnvironmentVariable("TARGET_USERNAME"));
        var rows = new WebDriverWait(Driver, TimeSpan.FromSeconds(15)).Until(d => d.FindElements(By.CssSelector("tr")));
        Console.WriteLine(rows.Count(row => row.Displayed));
        Assert.That(Driver.Title, Does.Contain("Dashboard"));
    }
}
"""


@needs_dotnet
def test_an_ordinary_selenium_csharp_script_passes():
    result = selenium_safety.check(CSHARP_OK, "csharp")

    assert result.safe, [str(violation) for violation in result.violations]


@needs_dotnet
@pytest.mark.parametrize("script, rule", [
    ("using System.IO;\nclass A {}", "using"),
    ("using static System.IO.File;\nclass A {}", "using"),
    ("using F = System.IO.File;\nclass A {}", "using"),
    ("global using System;\nclass A {}", "using"),
    ("class A { void M() { System.IO.File.Delete(\"x\"); } }", "qualified"),
    ("class A { void M() { global::System.IO.File.Delete(\"x\"); } }", "qualified"),
    ("namespace System { class A { void M() { IO.File.Delete(\"x\"); } } }", "namespace"),
    ("using System;\nclass A { void M() { Environment.Exit(1); } }", "environment"),
    ("using System;\nclass A { Action<int> f = Environment.Exit; }", "environment"),
    ("class A { object M() { return typeof(A); } }", "reflection"),
    ("class A { object M(object o) { return o.GetType(); } }", "name"),
    ("using System;\nclass A { object M() { return Activator.CreateInstance(null); } }", "name"),
    ("using OpenQA.Selenium;\nclass A { void M(IWebDriver d) { ((ITakesScreenshot)d).GetScreenshot(); } }", "name"),
    ("class A { unsafe void M() { } }", "unsafe"),
    ("class A { static extern void M(); }", "unsafe"),
    ("class A { void M() { dynamic x = 1; } }", "dynamic"),
    ("class A { void M( { }", "syntax"),
])
def test_unsafe_csharp_is_refused(script, rule):
    result = selenium_safety.check(script, "csharp")

    assert not result.safe
    assert rule in {violation.rule for violation in result.violations}


def test_the_csharp_filter_escapes_the_test_name():
    from backend.services.selenium_runners.csharp_runner import test_filter

    assert test_filter("TD-1A2B3C4D-01") == "Name~TD-1A2B3C4D-01"
    assert test_filter("a(b)|c=d") == r"Name~a\(b\)\|c\=d"


# The activity panel names what the scripts are written in


def test_the_script_writer_names_the_test_cases_framework_and_language():
    from backend.agents.playwright_agent import PlaywrightAgent

    agent = PlaywrightAgent.__new__(PlaywrightAgent)
    agent.selenium_language = "java"
    selenium = SimpleNamespace(automation_framework="Selenium")
    playwright = SimpleNamespace(automation_framework="playwright")

    # The project says Playwright; the test case chose Selenium, and no live evidence was given.
    assert agent._written_in([selenium], "playwright", None) == "Selenium Java (JUnit 5)"
    assert agent._written_in([selenium, playwright], "playwright", None) == "Playwright and Selenium Java (JUnit 5)"
    # With live page evidence the generator uses the project's framework, and so does the label.
    assert agent._written_in([selenium], "playwright", {"pages": []}) == "Playwright"
