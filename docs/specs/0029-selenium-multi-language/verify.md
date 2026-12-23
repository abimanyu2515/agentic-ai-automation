# Verify: Selenium scripts in four languages · spec 0029 · 2026-12-22
_Steps derived from spec 0029 acceptance criteria. `/check verify` runs these; `/test` locks the durable ones._

Setup:
- `pip install -r requirements.txt` (adds `selenium`), Chrome installed. For Java: a JDK 17 or newer and Maven on PATH. For C#: the .NET 8 SDK on PATH. The first Java run and the first C# check download packages once. Run `alembic upgrade head` (PostgreSQL) or start on the JSON store, then start the backend and the app.
- One project with a target URL and a login, one approved test case (the login case).

## UI / manual
- [ ] Settings → Project → Selenium scripts: language Python, switch off → AC-1
- [ ] Test case → choose Selenium → no Language list → Generate Script → a pytest script with `def test_...(driver)` → AC-1
- [ ] Settings → turn the switch on → the language list is disabled → AC-2
- [ ] Test case → choose Selenium → Language list shows → pick a language → the script is in that language → AC-2
- [ ] Approve and click Run with self healing → the run passes or fails with step screenshots and the live log → AC-3
- [ ] Open the script in the workspace → the badge says Selenium · Python → Run → the batch page opens with the live log → AC-3
- [ ] Run Selected Batch with the case selected → backend batch result → AC-3
- [ ] Edit the script to `import subprocess` and save → 422 with the line and rule → AC-4
- [ ] Without `selenium` installed, run → the run shows "pytest and selenium are not installed" → AC-6
- [ ] A Playwright test case still generates and runs as before → AC-7
- [ ] Java: language Java → Generate Script → a JUnit 5 class with `@ExtendWith(SeleniumHarness.class)` and `void ...(WebDriver driver)` → approve → Run with self healing → passed or failed with step screenshots (the first Java run on a server also logs the Maven download) → AC-2, AC-3
- [ ] Java: edit the script to `import java.io.File;` and save → 422 with the line and rule → AC-4
- [ ] Java: a script that does not compile → the run ends as error with the javac lines → AC-3
- [ ] Java: without `javac` or `mvn` on PATH (first run) → the run shows a setup error naming the JDK or Maven → AC-6
- [ ] C#: language C# → Generate Script → an NUnit class deriving from `SeleniumTest` → approve → Run → passed or failed with step screenshots and a failure screenshot → AC-2, AC-3
- [ ] C#: edit the script to `using System.IO;` and save → 422 with the line and rule → AC-4
- [ ] C#: without `dotnet` on PATH → the run shows "the .NET 8 SDK was not found" → AC-6
- [ ] Selenium self healing: a Selenium case that fails for an automation reason (for example a changed button label) → Run with self healing → the indicator shows healed (repaired and rerun) or suggested, and the script heal appears in the script heals list for accept or revert → AC-7 amendment
- [ ] A failed Selenium run's folder (`frontend/artifacts/<test case id>/`) holds `failure-page.json` with the page's elements and no typed values, and no `harvest.json` → AC-7 amendment

## Automated
- [ ] `pytest -q backend/tests/test_selenium_languages.py` → detection, language rule, safety rules (the Java and C# rule tests skip without a JDK or the .NET SDK), dispatcher, JUnit parsing, environment, settings, refusal before any build, missing tools → AC-1, AC-2, AC-4, AC-5, AC-6
- [ ] `pytest -q backend/tests/test_compliance_docs.py` → Maven Central and NuGet listed
- [ ] `pytest -q backend/tests/test_selenium_repair.py` → repair candidates in each language, the repair prompt per language, apply and rerun, restore after a failed rerun, weakening and unsafe edits only suggested, failure page evidence → AC-7 amendment
- [ ] `pytest -q backend/tests/test_log_analysis.py -k "configured_time or timeout_setting"` → the analysis call gets the configured timeout → AC-7 amendment
- [ ] `pytest -q backend/tests/test_compliance_docs.py` → Selenium Manager listed
