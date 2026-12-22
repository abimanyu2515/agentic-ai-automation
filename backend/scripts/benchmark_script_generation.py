"""Script generation benchmark (spec 0025, AC-18).

Generates a script for each case in `benchmark_cases.json` with the code as it is
now, then runs every script 3 times without healing. Run it before and after a
change to the page reader and compare the two results.

    python -m backend.scripts.benchmark_script_generation --label baseline
    python -m backend.scripts.benchmark_script_generation --set-login adactin

Projects, test cases, and scripts live in their own JSON store under
`data/benchmark/`, never in the application's database. Adactin needs a test
account, saved in the vault with --set-login. A case that can't run because its
login is missing, or because its site can't be opened twice, makes the benchmark
incomplete, not passed.
"""

from __future__ import annotations

import argparse
import getpass
import json
import logging
import shutil
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID

import backend.repository.project_repository as repository_module
from backend.agents.script_generator_agent import generate_accurate_test_script  # noqa: F401 - loaded up front, so edits during a run change nothing
from backend.models.project import Project
from backend.models.requirement import Requirement
from backend.models.scenario import Scenario
from backend.models.test_case import EvaluationStatus, TestCase
from backend.repository.project_repository import JSONProjectRepository
from backend.services.agent_activity import activity_sink
from backend.services.approval_service import approve
from backend.services.llm import LLMServiceError
from backend.services.object_repository_service import ObjectRepositoryService
from backend.services.playwright_runner import ARTIFACTS_ROOT, PlaywrightRunner
from backend.services.vault_service import VaultService
from backend.services.workflow_service import WorkflowService

CASES_PATH = Path(__file__).with_name("benchmark_cases.json")
OUTPUT_ROOT = Path(__file__).resolve().parents[2] / "data" / "benchmark"
RUNS_PER_SCRIPT = 3
PASS_BAR = 8
LLM_ATTEMPTS = 3
AMBIGUOUS = "strict mode violation"


def load_sites() -> list[dict]:
    return json.loads(CASES_PATH.read_text(encoding="utf-8"))["sites"]


def site_opens(url: str) -> bool:
    """Whether the site answers at all. An HTTP error page still counts as an answer."""
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=30):
            return True
    except urllib.error.HTTPError:
        return True
    except OSError:
        return False


def seed_store(path: Path, sites: list[dict]) -> JSONProjectRepository:
    """A fresh store with one safe test project per site, and its approved test cases."""
    path.unlink(missing_ok=True)
    repo = JSONProjectRepository(path)
    raw = repo._read_raw()
    for site in sites:
        project = Project(
            id=UUID(site["project_id"]), name=site["name"], target_url=site["target_url"],
            is_safe_test_environment=True,
        )
        for case in site["cases"]:
            requirement = Requirement(
                title=case["title"], description=f"{case['title']}. {case['expected_result']}.",
            )
            project.requirements.append(requirement.id)
            scenario = Scenario(
                requirement_id=requirement.id, scenario_name=case["title"], description=case["expected_result"],
                approved=True, reviewer="benchmark",
            )
            test_case = TestCase(
                id=UUID(case["id"]), scenario_id=scenario.id, title=case["title"], steps=case["steps"],
                expected_result=case["expected_result"], evaluation_status=EvaluationStatus.APPROVED,
            )
            approve(test_case, "benchmark")
            for kind, item in (("requirements", requirement), ("scenarios", scenario), ("test_cases", test_case)):
                raw[kind][str(item.id)] = item.model_dump(mode="json")
        # create_project would choose a new id, and the vault entry needs a fixed one.
        raw["projects"].append(project.model_dump(mode="json"))
    repo._write_raw(raw)
    return repo


def run_case(repo, site: dict, case: dict) -> dict:
    project_id = UUID(site["project_id"])
    test_case = repo.get_test_case(UUID(case["id"]))
    steps: list[str] = []
    result = {"site": site["key"], "case": case["title"], "runs": [], "ambiguous": False, "error": None}
    started = time.time()
    try:
        for attempt in range(1, LLM_ATTEMPTS + 1):
            try:
                with activity_sink(lambda agent, message, ai: steps.append(f"{agent}: {message}")):
                    saved = WorkflowService().generate_playwright_script(project_id, test_case.id)
                break
            except LLMServiceError:
                # A provider outage says nothing about the script; try again.
                if attempt == LLM_ATTEMPTS:
                    raise
                steps.append(f"Benchmark: the LLM provider failed, attempt {attempt}")
                time.sleep(30)
    except Exception as exc:
        result.update(error=f"{type(exc).__name__}: {exc}"[:500], activity=steps, seconds=round(time.time() - started))
        return result
    result.update(
        seconds=round(time.time() - started),
        validation=getattr(saved.script_validation_status, "value", saved.script_validation_status),
        attempts=saved.script_validation_attempts,
        diagnostic=saved.script_validation_diagnostic,
        script=saved.playwright_script,
        activity=steps,
    )
    rendered = ObjectRepositoryService(project_repo=repo).render_for_test_case(saved) or saved.playwright_script
    for _ in range(RUNS_PER_SCRIPT):
        run_id = f"benchmark-{test_case.id}"
        run = PlaywrightRunner().run(
            rendered, run_id=run_id, project_id=str(project_id), headless=True, target_url=site["target_url"],
        )
        shutil.rmtree(ARTIFACTS_ROOT / run_id, ignore_errors=True)
        error = run.error_message or ""
        result["ambiguous"] = result["ambiguous"] or AMBIGUOUS in error
        result["runs"].append({"status": run.status, "error": error[:600]})
    return result


def passed(result: dict) -> bool:
    return len(result["runs"]) == RUNS_PER_SCRIPT and all(run["status"] == "passed" for run in result["runs"])


def summarize(results: list[dict], total: int) -> dict:
    """AC-18: 8 of 9 cases pass every run, no ambiguous selector, and no case left out."""
    good = sum(passed(result) for result in results)
    skipped = [result for result in results if result.get("skipped")]
    ambiguous = sum(bool(result["ambiguous"]) for result in results)
    complete = len(results) == total and not skipped
    return {
        "passed_cases": good, "cases": total, "ambiguous_cases": ambiguous, "complete": complete,
        "meets_bar": complete and good >= PASS_BAR and ambiguous == 0,
    }


def markdown(results: list[dict], summary: dict) -> str:
    lines = ["| Site | Case | Trial | Runs | Ambiguous | Seconds |", "|---|---|---|---|---|---|"]
    for result in results:
        runs = result.get("skipped") or result["error"] or ", ".join(run["status"] for run in result["runs"])
        lines.append(
            f"| {result['site']} | {result['case']} | {result.get('validation') or ''} | "
            f"{runs.splitlines()[0][:120]} | {'yes' if result['ambiguous'] else 'no'} | {result.get('seconds', '')} |"
        )
    lines.append("")
    lines.append(
        f"{summary['passed_cases']} of {summary['cases']} cases passed every run, "
        f"{summary['ambiguous_cases']} with an ambiguous selector. "
        + ("Complete." if summary["complete"] else "Incomplete.")
    )
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--label", default="run", help="name of the result file in data/benchmark/")
    parser.add_argument("--site", help="run one site only (the result is then incomplete)")
    parser.add_argument("--case", help="run only cases whose title contains this text (also incomplete)")
    parser.add_argument("--set-login", metavar="SITE", help="save a site's test account in the vault, then stop")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING)
    sites = load_sites()

    if args.set_login:
        site = next((site for site in sites if site["key"] == args.set_login), None)
        if site is None:
            parser.error(f"unknown site {args.set_login}")
        VaultService().set_credentials(site["project_id"], input("Username: ").strip(), getpass.getpass("Password: "))
        print(f"Saved the {site['key']} login in the vault.")
        return

    OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)
    # A fresh store, so object repository entries of an earlier benchmark can't help this one.
    repo = seed_store(OUTPUT_ROOT / f"{args.label}-store.json", sites)
    repository_module._active_project_repo = repo

    total = sum(len(site["cases"]) for site in sites)
    results: list[dict] = []
    later: list[tuple[int, dict, dict]] = []

    def save() -> dict:
        summary = summarize(results, total)
        (OUTPUT_ROOT / f"{args.label}.json").write_text(json.dumps({
            "label": args.label, "finished_at": datetime.now(timezone.utc).isoformat(),
            "summary": summary, "results": results,
        }, indent=2), encoding="utf-8")
        return summary

    def unopened(site: dict, case: dict, reason: str) -> dict:
        return {"site": site["key"], "case": case["title"], "runs": [], "ambiguous": False, "error": None, "skipped": reason}

    for site in sites:
        if args.site and site["key"] != args.site:
            continue
        for case in site["cases"]:
            if args.case and args.case.lower() not in case["title"].lower():
                continue
            if site["needs_login"] and not all(VaultService().get_credentials(site["project_id"])):
                results.append(unopened(site, case, "not run: no login saved"))
            elif not site_opens(site["target_url"]):
                later.append((len(results), site, case))
                results.append(unopened(site, case, "not run: site did not open"))
            else:
                results.append(run_case(repo, site, case))
            print(f"{site['key']} · {case['title']}: {[run['status'] for run in results[-1]['runs']] or results[-1]}", flush=True)
            save()
    for index, site, case in later:
        # The spec allows one rerun of a case whose site did not open.
        if site_opens(site["target_url"]):
            results[index] = run_case(repo, site, case)

    print(markdown(results, save()))


if __name__ == "__main__":
    main()
