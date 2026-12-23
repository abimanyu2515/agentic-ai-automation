"""Platform harness for Selenium Python scripts (spec 0029).

Copied next to the script for each run. Written by the platform, never by a
model, so it is not checked by the script rules. It supplies the `driver`
fixture, takes a screenshot after each navigation, click, and typed value,
and one more when a test fails. On a failure it also saves the page's elements
to `failure-page.json` (spec 0029, for script repair), using the platform's
element extractor, which never reads a field's value.
"""

import json
import os
import re
import time
from pathlib import Path

import pytest
from selenium import webdriver
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.remote.webelement import WebElement

_RUN_DIR = Path(os.environ.get("SELENIUM_RUN_DIR") or Path(__file__).parent)
_SHOTS = _RUN_DIR / "screenshots"
_HEADLESS = os.environ.get("SELENIUM_HEADLESS", "1") == "1"
_state = {"driver": None, "step": 0}


def _shot(label: str, name: str | None = None) -> None:
    driver = _state["driver"]
    if driver is None:
        return
    if name is None:
        _state["step"] += 1
        clean = re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_") or "step"
        name = f"step-{_state['step']:02d}-{clean}.png"
    try:
        _SHOTS.mkdir(parents=True, exist_ok=True)
        time.sleep(0.3)
        driver.save_screenshot(str(_SHOTS / name))
        print(f"[Timeline] Screenshot: {name}", flush=True)
    except Exception:
        pass


def _wrap(cls, method: str, label: str) -> None:
    original = getattr(cls, method)

    def wrapped(self, *args, **kwargs):
        result = original(self, *args, **kwargs)
        _shot(label)
        return result

    setattr(cls, method, wrapped)


_wrap(WebDriver, "get", "goto")
_wrap(WebElement, "click", "click")
_wrap(WebElement, "send_keys", "fill")
_wrap(WebElement, "clear", "clear")


def _options() -> webdriver.ChromeOptions:
    options = webdriver.ChromeOptions()
    if _HEADLESS:
        options.add_argument("--headless=new")
    options.add_argument("--window-size=1280,800")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--no-first-run")
    options.add_argument("--no-default-browser-check")
    return options


@pytest.fixture
def driver():
    browser = webdriver.Chrome(options=_options())
    _state["driver"] = browser
    try:
        yield browser
    finally:
        _state["driver"] = None
        try:
            browser.quit()
        except Exception:
            pass


def _failure_page() -> None:
    driver, extractor = _state["driver"], os.environ.get("SELENIUM_EXTRACTOR")
    if driver is None or not extractor:
        return
    try:
        source = Path(extractor).read_text(encoding="utf-8")
        snapshot = driver.execute_script("return (\n" + source + "\n)(arguments[0]);", {"maxElements": 300})
        if isinstance(snapshot, dict):
            (_RUN_DIR / "failure-page.json").write_text(json.dumps([snapshot]), encoding="utf-8")
    except Exception:
        pass


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    if report.when == "call" and report.failed:
        _shot("failure", "failure.png")
        _failure_page()
