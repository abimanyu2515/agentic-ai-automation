"""
Self healing status for the live run view (spec 0011).

`summarize_healing(state)` turns a finished (or in progress) EXECUTE state into
one small dict the UI shows as the self healing indicator: what happened, why
healing was skipped when it was, and which locators and scripts changed, so the
tester knows where to look in the Object Repository and the Test Cases view.

A pure function of the state and the healing settings. Never raises.
"""

from __future__ import annotations

from backend.models.state import WorkflowState
from backend.services.script_safety import BLOCKED_SCRIPT

ENVIRONMENT_ISSUE = "Test Environment Issue"
PRODUCT_BUG = "Product Bug"
AUTOMATION_ISSUE = "Flaky Test / Automation Issue"
_FAILED = ("failed", "error")

# Outcome codes, in the order the UI ranks them.
OFF = "off"                  # healing is switched off for this run
NOT_NEEDED = "not_needed"    # the run passed
SKIPPED = "skipped"          # the run failed, but nothing could be healed
HEALED = "healed"            # a change was kept: its rerun passed
SUGGESTED = "suggested"      # changes wait in review, nothing kept automatically
REVERTED = "reverted"        # changes were tried, the rerun failed, they went back as suggestions

# How far a run is at each stage, in percent, for the live progress bar. The stages
# are the ones of the saved `HealingRun`, plus the two that close a run.
STAGE_PROGRESS = {
    "queued": 5,
    "running_test": 15,
    "analyzing": 40,
    "heal_locators": 55,
    "repair_script": 60,
    "rerun": 70,
    "verify_locators": 85,
    "verify_script": 85,
    "reporting": 90,
    "completed": 100,
}


def count_results(state: WorkflowState) -> dict:
    """Passed, failed and skipped tests by their latest result, so a passing rerun replaces the failure."""
    statuses = [_status(result) for result in state.latest_results()]
    return {
        "passed_count": statuses.count("passed"),
        "failed_count": sum(status in _FAILED for status in statuses),
        "skipped_count": statuses.count("skipped"),
    }


def _status(result) -> str:
    return str(getattr(result.status, "value", result.status) or "").lower()


def _skip_reason(state: WorkflowState, result, settings) -> str:
    from backend.services.log_analysis_service import ANALYSIS_FAILED_PREFIX

    category = result.failure_category or ""
    if (result.root_cause_summary or "").startswith(ANALYSIS_FAILED_PREFIX):
        return (
            "The failure analysis could not run (its LLM call failed), so the run was marked a "
            "Test Environment Issue and self healing was skipped. Check the analysis LLM settings "
            "and the backend log, then run it again."
        )
    if category == BLOCKED_SCRIPT:
        return "The script was blocked by the safety check before it ran. Fix or regenerate the script, then run it again."
    if category == ENVIRONMENT_ISSUE:
        return (
            "The failure analysis classified this run as a Test Environment Issue. "
            "Self healing fixes locators and scripts, not the environment, so nothing was changed."
        )
    if category == PRODUCT_BUG:
        return (
            "The failure analysis classified this run as a Product Bug. "
            "Self healing never changes a script to hide a product defect."
        )
    case = next((tc for tc in state.generated_test_cases if tc.id == result.test_case_id), None)
    if case is not None and not case.playwright_script:
        return "This test case has no stored script to repair."
    repair = settings.script_repair
    if category == AUTOMATION_ISSUE:
        if not repair.enabled:
            return "Script repair is switched off in the settings, and no object repository locator failed."
        if (result.confidence or 0.0) < repair.min_rca_confidence:
            return (
                f"The failure analysis confidence ({(result.confidence or 0.0):.0%}) is below the "
                f"{repair.min_rca_confidence:.0%} needed to repair the script, and no object repository locator failed."
            )
        if state.healing_note:
            return state.healing_note
        return "A locator failed but self healing found no confident match on the page."
    if not category:
        return "The failure analysis gave no category, so self healing had nothing to act on."
    return f"The failure analysis category ({category}) is not one self healing acts on."


def summarize_healing(state: WorkflowState) -> dict:
    """The indicator payload for one run. Never raises."""
    try:
        return _summarize(state)
    except Exception as exc:  # the indicator must never break a run
        return {
            "outcome": SKIPPED,
            "message": f"Self healing status is unavailable ({type(exc).__name__}).",
            "locator_heals": [],
            "script_heals": [],
        }


def _summarize(state: WorkflowState) -> dict:
    from backend.config.settings import get_settings

    settings = get_settings().object_repository.healing
    locator_heals = [
        {
            "heal_id": heal.get("heal_id"),
            "key": heal.get("key"),
            "status": heal.get("status"),
            "verified": heal.get("verified"),
            "method": heal.get("method"),
            "confidence": heal.get("confidence"),
            "old_main_locator": heal.get("old_main_locator"),
            "new_main_locator": heal.get("new_main_locator"),
        }
        for heal in state.heal_results
    ]
    script_heals = [
        {
            "script_heal_id": entry.get("script_heal_id"),
            "test_case_id": entry.get("test_case_id"),
            "status": entry.get("status"),
            "verified": entry.get("verified"),
            "rca_category": entry.get("rca_category"),
        }
        for entry in state.latest_script_heals()
    ]
    summary = {"outcome": SKIPPED, "message": "", "locator_heals": locator_heals, "script_heals": script_heals}

    if not state.healing_enabled:
        summary.update(outcome=OFF, message="Self healing is off for this project or in the settings.")
        return summary

    changes = locator_heals + script_heals
    if changes:
        kept = [c for c in changes if c["status"] == "applied" and c["verified"] == "passed"]
        tried = [c for c in changes if c["status"] == "applied" or c["verified"] == "failed"]
        loc_word = f"{len(locator_heals)} locator{'s' if len(locator_heals) != 1 else ''}"
        script_word = f"{len(script_heals)} script{'s' if len(script_heals) != 1 else ''}"
        what = " and ".join(w for w, n in ((loc_word, len(locator_heals)), (script_word, len(script_heals))) if n)
        if kept:
            summary.update(
                outcome=HEALED,
                message=f"Healed {what}; the rerun passed. The change is saved and shown in the "
                        f"{_where(locator_heals, script_heals)}.",
            )
        elif tried:
            summary.update(
                outcome=REVERTED,
                message=f"Tried healing {what}, but the rerun still failed. The change was put back and "
                        f"waits as a suggestion in the {_where(locator_heals, script_heals)}.",
            )
        else:
            summary.update(
                outcome=SUGGESTED,
                message=f"Found a possible fix for {what}, not confident enough to apply. Review the suggestion "
                        f"in the {_where(locator_heals, script_heals)}.",
            )
        return summary

    latest = state.latest_results()
    failed = [r for r in latest if _status(r) in _FAILED]
    if not latest or not failed:
        summary.update(outcome=NOT_NEEDED, message="The run passed, so nothing needed healing.")
        return summary

    summary.update(outcome=SKIPPED, message=_skip_reason(state, failed[0], settings))
    return summary


def _where(locator_heals: list, script_heals: list) -> str:
    places = []
    if locator_heals:
        places.append("Object Repository")
    if script_heals:
        places.append("Test Cases view")
    return " and ".join(places)
