"""
The failure analysis section of a run's HTML reports (spec 0024, AC-5).

A failed run's report shows its saved category and root cause. While the
background analysis has not landed yet (`analysis_status = pending`) it says
"Analysis running" instead of an empty category. Passed and skipped runs, and
failed runs saved before spec 0024 with no category, get no section.
"""

from __future__ import annotations

import html

from backend.models.execution_result import AnalysisStatus, ExecutionResult

ANALYSIS_RUNNING_TEXT = "Analysis running"
FALLBACK_TAG = "Fallback analysis"


def _value(item) -> str | None:
    return getattr(item, "value", item)


def failure_analysis_template_context(result: ExecutionResult | None) -> dict | None:
    """The plain values the section shows, or None to hide it."""
    if result is None or _value(result.status) not in ("failed", "error"):
        return None
    status = _value(getattr(result, "analysis_status", None))
    if status == AnalysisStatus.PENDING.value:
        return {"running": True, "running_text": ANALYSIS_RUNNING_TEXT}
    if not result.failure_category:
        return None
    confidence = result.confidence
    return {
        "running": False,
        "category": result.failure_category,
        "root_cause": result.root_cause_summary or "",
        "confidence": None if confidence is None else f"{round(float(confidence) * 100)}%",
        "fallback": status == AnalysisStatus.FALLBACK.value,
        "fallback_text": FALLBACK_TAG,
    }


def failure_analysis_html_section(result: ExecutionResult | None) -> str:
    """The legacy engine's section, escaped HTML. Empty when hidden."""
    context = failure_analysis_template_context(result)
    if context is None:
        return ""
    if context["running"]:
        body = f'<p role="status">{html.escape(context["running_text"])}</p>'
    else:
        tag = f' <span class="tag">{html.escape(context["fallback_text"])}</span>' if context["fallback"] else ""
        confidence = (
            f'<div style="color: #94a3b8;">Confidence {html.escape(context["confidence"])}</div>'
            if context["confidence"] else ""
        )
        body = (
            f'<div><strong>{html.escape(context["category"])}</strong>{tag}</div>'
            f"{confidence}"
            f'<p style="line-height: 1.6;">{html.escape(context["root_cause"])}</p>'
        )
    return (
        '<div class="summary-card" id="failure-analysis">'
        '<div class="summary-title">Failure Analysis</div>'
        f"{body}</div>"
    )
