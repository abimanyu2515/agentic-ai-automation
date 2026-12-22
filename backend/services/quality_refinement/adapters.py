"""What the refinement loop needs to know about each kind of generated output (spec 0028).

An adapter says how an item is shown to the judge and the refiner (`describe`),
how a refined answer becomes a new version (`apply`), and when that version is
still acceptable (`is_valid`). `apply` returns a new object and never changes
the item it is given, so a rejected version leaves nothing behind.

Only content fields are refined. Ids, links, priority, approval, and review
fields are copied from the original as they are.
"""

from __future__ import annotations

import re
from typing import Any, Callable

from pydantic import BaseModel, Field

from backend.models.quality import ArtifactType

PROMPT_DIR = "agents/quality_refinement"
PATH_TYPES = ("happy_path", "negative", "edge_case")
SEVERITIES = ("critical", "major", "minor", "trivial")
PRIORITIES = ("highest", "high", "medium", "low")


def _lines(items) -> str:
    return "\n".join(f"  - {item}" for item in items) or "  - (none)"


class RefinementAdapter:
    artifact: ArtifactType
    settings_key: str
    noun: str
    provenance_key: str
    refine_model: type[BaseModel] | None = None

    @property
    def judge_prompt(self) -> str:
        return f"{PROMPT_DIR}/{self.artifact.value}_judge.md"

    @property
    def refine_prompt(self) -> str:
        return f"{PROMPT_DIR}/{self.artifact.value}_refine.md"

    def prompt_variables(self, variables: dict[str, str]) -> dict[str, str]:
        return dict(variables)

    def describe(self, item) -> str:
        raise NotImplementedError

    def call_refine(self, llm, prompt: str, timeout: int):
        return llm.structured_generate(
            user=prompt, response_model=self.refine_model, timeout=timeout, max_retries=2,
        )

    def apply(self, item, refined) -> Any:
        raise NotImplementedError

    def is_valid(self, original, candidate) -> bool:
        return True

    verify_gap = "The refined version failed its check, so it was not used"

    def verify(self, candidate) -> bool:
        """A slower check, run only on a version that scored better. True by default."""
        return True


# ---------------------------------------------------------------- scenarios

class _RefinedScenario(BaseModel):
    scenario_name: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=600)
    path_type: str
    tags: list[str] = Field(default_factory=list)


class ScenarioAdapter(RefinementAdapter):
    artifact = ArtifactType.SCENARIO
    settings_key = "scenarios"
    noun = "scenario"
    provenance_key = "content"
    refine_model = _RefinedScenario

    def __init__(self, requirement):
        self.requirement = requirement

    def prompt_variables(self, variables):
        details = [
            *(f"Acceptance criterion: {item}" for item in getattr(self.requirement, "acceptance_criteria", None) or []),
            *(f"Business rule: {item}" for item in getattr(self.requirement, "business_rules", None) or []),
        ]
        return {
            "requirement_title": self.requirement.title,
            "requirement_description": self.requirement.description,
            "requirement_details": "\n".join(details) or "(none given)",
            **variables,
        }

    def describe(self, scenario) -> str:
        tags = ", ".join(scenario.tags) or "(none)"
        return (
            f"Name: {scenario.scenario_name}\nPath type: {scenario.path_type}\n"
            f"Priority: {getattr(scenario.priority, 'value', scenario.priority)}\nTags: {tags}\n"
            f"Description: {scenario.description}"
        )

    def apply(self, scenario, refined: _RefinedScenario):
        path_type = refined.path_type.strip().lower()
        return scenario.model_copy(update={
            "scenario_name": refined.scenario_name.strip(),
            "description": refined.description.strip(),
            "path_type": path_type if path_type in PATH_TYPES else scenario.path_type,
            "tags": [tag.strip() for tag in refined.tags if tag and tag.strip()][:10],
        })

    def is_valid(self, original, candidate) -> bool:
        return bool(candidate.scenario_name and candidate.description)


# ---------------------------------------------------------------- test cases

class _RefinedTestCase(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    preconditions: list[str] = Field(default_factory=list)
    steps: list[str] = Field(min_length=1)
    expected_result: str = Field(min_length=1)
    test_data: dict[str, str] = Field(default_factory=dict)


class TestCaseAdapter(RefinementAdapter):
    __test__ = False  # not a pytest class
    artifact = ArtifactType.TEST_CASE
    settings_key = "test_cases"
    noun = "test case"
    provenance_key = "steps"
    refine_model = _RefinedTestCase

    def __init__(self, requirement, scenarios: dict):
        self.requirement = requirement
        self.scenarios = scenarios

    def prompt_variables(self, variables):
        return {
            "requirement_title": self.requirement.title,
            "requirement_description": self.requirement.description,
            **variables,
        }

    def describe(self, test_case) -> str:
        scenario = self.scenarios.get(test_case.scenario_id)
        scenario_text = (
            f"{scenario.scenario_name} ({scenario.path_type}): {scenario.description}" if scenario else "(unknown)"
        )
        data = _lines(f"{key}: {value}" for key, value in test_case.test_data.items())
        return (
            f"Scenario: {scenario_text}\nTitle: {test_case.title}\n"
            f"Preconditions:\n{_lines(test_case.preconditions)}\n"
            f"Steps:\n" + "\n".join(f"  {i}. {step}" for i, step in enumerate(test_case.steps, start=1)) + "\n"
            f"Expected result: {test_case.expected_result}\nTest data:\n{data}"
        )

    def apply(self, test_case, refined: _RefinedTestCase):
        steps = [step.strip() for step in refined.steps if step and step.strip()]
        if not steps:
            return None
        return test_case.model_copy(update={
            "title": refined.title.strip(),
            "preconditions": [item.strip() for item in refined.preconditions if item and item.strip()],
            "steps": steps,
            "expected_result": refined.expected_result.strip(),
            "test_data": {str(k): str(v) for k, v in refined.test_data.items()},
        })

    def is_valid(self, original, candidate) -> bool:
        return bool(candidate.title and candidate.steps and candidate.expected_result)


# ---------------------------------------------------------------- bug reports

class _RefinedBugReport(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    summary: str
    steps_to_reproduce: list[str] = Field(min_length=1)
    expected_result: str
    actual_result: str
    severity: str
    priority: str


class BugReportAdapter(RefinementAdapter):
    """Refines the content dict of an LLM bug draft. The facts of the failure are
    given to both prompts; a refinement may only use those facts."""
    artifact = ArtifactType.BUG_REPORT
    settings_key = "bug_reports"
    noun = "bug report"
    provenance_key = "draft"
    refine_model = _RefinedBugReport

    def __init__(self, facts: str):
        self.facts = facts

    def prompt_variables(self, variables):
        return {"failure_facts": self.facts.replace("</failure_facts", "</ failure_facts"), **variables}

    def describe(self, draft: dict) -> str:
        return (
            f"Title: {draft.get('title', '')}\nSummary: {draft.get('summary', '')}\n"
            f"Steps to reproduce:\n"
            + "\n".join(f"  {i}. {step}" for i, step in enumerate(draft.get("steps_to_reproduce") or [], start=1))
            + f"\nExpected result: {draft.get('expected_result', '')}\n"
            f"Actual result: {draft.get('actual_result', '')}\n"
            f"Severity: {draft.get('severity', '')}\nPriority: {draft.get('priority', '')}"
        )

    def apply(self, draft: dict, refined: _RefinedBugReport) -> dict:
        severity, priority = refined.severity.strip().lower(), refined.priority.strip().lower()
        return {
            **draft,
            "title": refined.title.strip(),
            "summary": refined.summary.strip(),
            "steps_to_reproduce": [s.strip() for s in refined.steps_to_reproduce if s and s.strip()]
            or list(draft.get("steps_to_reproduce") or []),
            "expected_result": refined.expected_result.strip(),
            "actual_result": refined.actual_result.strip(),
            "severity": severity if severity in SEVERITIES else draft.get("severity"),
            "priority": priority if priority in PRIORITIES else draft.get("priority"),
        }

    def is_valid(self, original, candidate) -> bool:
        return bool(candidate.get("title") and candidate.get("steps_to_reproduce") and candidate.get("actual_result"))


# ---------------------------------------------------------------- scripts

# Template markers (__TEST_DATA_01__, __TEST_DATA_ID__, __TEST_TYPE__) and the
# environment variables a script reads must all survive a refinement.
_MARKER = re.compile(r"__[A-Z][A-Z0-9_]*__")
_ENV_NAME = re.compile(r"process\.env\.([A-Za-z_][A-Za-z0-9_]*)|process\.env\[\s*['\"]([^'\"]+)['\"]\s*\]")
_FENCE = re.compile(r"^```[a-zA-Z]*\s*\n(.*?)\n```\s*$", re.S)
REFINE_SYSTEM_PROMPT = (
    "You improve automated browser test scripts. Return only the complete corrected script as code, "
    "with no explanation and no Markdown fences."
)


def _env_names(script: str) -> set[str]:
    return {a or b for a, b in _ENV_NAME.findall(script)}


class ScriptAdapter(RefinementAdapter):
    """One test case's script. `postprocess` and `looks_valid` are the generating
    agent's own normalizer and format check, so a refined script meets the same
    rules as a first one. The safety check of spec 0014 must pass too."""
    artifact = ArtifactType.SCRIPT
    settings_key = "scripts"
    noun = "script"
    provenance_key = "script"

    def __init__(
        self,
        test_case,
        framework: str,
        postprocess: Callable[[str], str] = lambda code: code,
        looks_valid: Callable[[str], bool] = lambda code: True,
        safety_issues: Callable[[str], list[str]] | None = None,
        verify: Callable[[str], bool] | None = None,
    ):
        self.test_case = test_case
        self.framework = framework
        self.postprocess = postprocess
        self.looks_valid = looks_valid
        self._safety_issues = safety_issues
        self._verify = verify

    verify_gap = "The refined script failed its trial run on the live site, so it was not used"

    def verify(self, candidate: str) -> bool:
        """A recorded script's rewrite must pass a trial run (spec 0028, AC-8a)."""
        return self._verify(candidate) if self._verify is not None else True

    def prompt_variables(self, variables):
        tc = self.test_case
        return {
            "framework": self.framework,
            "test_case": (
                f"Title: {tc.title}\nPreconditions:\n{_lines(tc.preconditions)}\nSteps:\n"
                + "\n".join(f"  {i}. {step}" for i, step in enumerate(tc.steps, start=1))
                + f"\nExpected result: {tc.expected_result}"
            ),
            **variables,
        }

    def describe(self, script: str) -> str:
        issues = self.safety_issues(script)
        notes = "\nKnown static issues:\n" + _lines(issues) if issues else ""
        return f"<script>\n{script.replace('</script', '</ script')}\n</script>{notes}"

    def call_refine(self, llm, prompt: str, timeout: int) -> str:
        return llm.generate(system=REFINE_SYSTEM_PROMPT, user=prompt, timeout=timeout)

    def apply(self, script: str, raw: str) -> str | None:
        text = (raw or "").strip()
        fenced = _FENCE.match(text)
        code = fenced.group(1) if fenced else text
        if not code.strip():
            return None
        return self.postprocess(code)

    def safety_issues(self, script: str) -> list[str]:
        if self._safety_issues is not None:
            return self._safety_issues(script)
        if self.framework.lower() != "playwright":
            return []
        from backend.services.script_safety import ScriptSafetyUnavailable, safety_issues

        try:
            return safety_issues(script)
        except ScriptSafetyUnavailable:
            return []

    def is_valid(self, original: str, candidate: str) -> bool:
        if not self.looks_valid(candidate):
            return False
        if not set(_MARKER.findall(original)) <= set(_MARKER.findall(candidate)):
            return False
        if not _env_names(original) <= _env_names(candidate):
            return False
        return not self.safety_issues(candidate)
