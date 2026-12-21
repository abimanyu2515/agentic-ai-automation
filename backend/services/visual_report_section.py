"""
The Visual Regression section of execution reports (spec 0013, AC-11).

Both report engines use these helpers, so the HTML, PDF, and JUnit outputs agree:
- `get_visual_report_by_execution` loads the run's report (never raises).
- `visual_template_context` is the data `components/visual_section.html` renders
  in the professional template. Its PDF comes from that HTML.
- `visual_html_section` and `draw_visual_pdf` are the legacy engine's HTML
  block and PDF page.
- `append_visual_junit` adds `testsuite name="visual"`, with one testcase per
  compared page. A changed page that is not approved is a `<failure>`.

Visual regression is off by default, so a run with no visual report gets no
section at all. The gate shown is the live one (reviews made after the run count).
"""

from __future__ import annotations

import base64
import html
import io
import logging
import xml.etree.ElementTree as ET
from uuid import UUID

from backend.models.run_file import KIND_VISUAL_DIFF, OWNER_VISUAL_REPORT
from backend.models.visual import (
    VisualPageStatus,
    VisualReport,
    VisualReportStatus,
    VisualReview,
    compute_gate,
)

logger = logging.getLogger(__name__)

_GATE_COLORS = {"PASS": "#10b981", "WARN": "#f59e0b", "BLOCKED": "#ef4444", "NOT_SCANNED": "#94a3b8"}
_PDF_GATE_COLORS = {
    "PASS": (0.06, 0.6, 0.4), "WARN": (0.75, 0.45, 0.02),
    "BLOCKED": (0.8, 0.15, 0.15), "NOT_SCANNED": (0.4, 0.45, 0.5),
}
_STATUS_TEXT = {
    "new": "new baseline", "unchanged": "unchanged", "changed": "changed", "error": "error", "skipped": "skipped",
}
_VERDICT_TEXT = {
    "likely_bug": "likely a bug", "intended_change": "looks intended", "noise": "probably noise", "unknown": "unsure",
}
MAX_TABLE_ROWS = 50
MAX_THUMBNAILS = 6
THUMB_WIDTH = 480
NOTE = "AI triage is a hint for reviewers. It never approves a change or changes the gate."


def get_visual_report_by_execution(project_id: UUID, execution_id: UUID, service=None) -> VisualReport | None:
    """The run's visual report, or None. A lookup error never breaks a report."""
    try:
        if service is None:
            from backend.services.visual_regression_service import VisualRegressionService

            service = VisualRegressionService()
        return service.report_for_execution(project_id, execution_id)
    except Exception:
        logger.exception("Visual report lookup failed: execution_id=%s", execution_id)
        return None


def _thumbnail(data: bytes) -> bytes | None:
    try:
        from PIL import Image

        with Image.open(io.BytesIO(data)) as source:
            image = source.convert("RGB")
        if image.height > image.width * 2:
            image = image.crop((0, 0, image.width, image.width * 2))
        if image.width > THUMB_WIDTH:
            image = image.resize((THUMB_WIDTH, max(1, round(image.height * THUMB_WIDTH / image.width))))
        buffer = io.BytesIO()
        image.save(buffer, format="PNG", optimize=True)
        return buffer.getvalue()
    except Exception:
        return None


def visual_template_context(report: VisualReport | None, service=None, *, thumbnails: bool = True) -> dict | None:
    """Plain data for templates and the other renderers; None when the run has no visual report."""
    if report is None:
        return None
    status, reason = compute_gate(report)
    rows = []
    thumbs = 0
    for page in report.pages:
        row = {
            "path": page.path_key,
            "status": _STATUS_TEXT.get(page.status.value, page.status.value),
            "change": f"{page.changed_ratio * 100:.2f}%" if page.status == VisualPageStatus.CHANGED else "",
            "review": page.review.value if page.review else "",
            "verdict": _VERDICT_TEXT.get(page.ai_verdict.value, "") if page.ai_verdict else "",
            "summary": page.ai_summary,
            "error": page.error or "",
            "diff_data_uri": None,
        }
        if thumbnails and page.status == VisualPageStatus.CHANGED and page.diff_file and thumbs < MAX_THUMBNAILS:
            try:
                if service is None:
                    from backend.services.visual_regression_service import VisualRegressionService

                    service = VisualRegressionService()
                data = _thumbnail(service.read_image(service.image(report.project_id, report.id, "diff", page.page_id)))
                if data:
                    row["diff_data_uri"] = "data:image/png;base64," + base64.b64encode(data).decode("ascii")
                    thumbs += 1
            except Exception:
                logger.debug("Diff thumbnail skipped", exc_info=True)
        rows.append(row)
    counts = {key: int(report.counts.get(key, 0)) for key in ("changed", "new", "unchanged", "error", "skipped")}
    captured = report.status == VisualReportStatus.SUCCEEDED
    # Spec 0026: said once, in place of the images that are gone.
    removed = None
    if service is not None and any(p.diff_file for p in report.pages) and not thumbs:
        removed = service.run_files.removed_note(report.id, KIND_VISUAL_DIFF, OWNER_VISUAL_REPORT)
    return {
        "gate_status": status.value,
        "gate_reason": reason,
        "gate_mode": report.gate_mode.value,
        "gate_color": _GATE_COLORS.get(status.value, "#94a3b8"),
        "captured": captured,
        "not_captured_text": "The screenshots could not be captured for this run. The test result is not affected.",
        "viewport": report.viewport,
        "threshold_percent": report.threshold_percent,
        "counts": counts,
        "pages": rows[:MAX_TABLE_ROWS],
        "more_pages": max(0, len(rows) - MAX_TABLE_ROWS),
        "images_note": f"Visual images were {removed}." if removed else None,
        "note": NOTE,
    }


def visual_html_section(report: VisualReport | None) -> str:
    """The legacy HTML report's Visual Regression section (dark theme, every value escaped)."""
    ctx = visual_template_context(report)
    if ctx is None:
        return ""
    e = lambda value: html.escape("" if value is None else str(value))
    out = [
        "<h2>Visual Regression</h2><div class='summary-card' style='margin-top:12px;'>",
        "<div style='display:flex;align-items:center;gap:12px;margin-bottom:12px;'>",
        f"<span style='background:{ctx['gate_color']};color:#0f172a;font-weight:700;padding:4px 12px;border-radius:6px;'>{e(ctx['gate_status'])}</span>",
        f"<span style='color:#94a3b8;font-size:0.85rem;'>gate mode: {e(ctx['gate_mode'])}</span></div>",
    ]
    if not ctx["captured"]:
        out.append(f"<p style='color:#cbd5e1;'>{e(ctx['not_captured_text'])}</p></div>")
        return "".join(out)
    c = ctx["counts"]
    out.append(
        f"<p style='color:#cbd5e1;'>{c['changed']} changed · {c['new']} new · {c['unchanged']} unchanged · "
        f"{c['error'] + c['skipped']} not compared. Viewport {e(ctx['viewport'])}.</p>"
    )
    if ctx["pages"]:
        cell = "padding:6px;border-top:1px solid #334155;"
        rows = "".join(
            f"<tr><td style='{cell}word-break:break-all;'><code>{e(r['path'])}</code></td>"
            f"<td style='{cell}'>{e(r['status'])}{(' (' + e(r['review']) + ')') if r['review'] else ''}</td>"
            f"<td style='{cell}'>{e(r['change'] or r['error'])}</td>"
            f"<td style='{cell}'>{e(r['verdict'])}{('<br><span style=\"color:#94a3b8;\">' + e(r['summary']) + '</span>') if r['summary'] else ''}"
            + (f"<br><img src='{r['diff_data_uri']}' alt='Changed pixels of {e(r['path'])}' style='max-width:320px;margin-top:6px;border:1px solid #334155;'>" if r["diff_data_uri"] else "")
            + "</td></tr>"
            for r in ctx["pages"]
        )
        out.append(
            "<table style='width:100%;border-collapse:collapse;color:#cbd5e1;font-size:0.85rem;'>"
            "<caption style='text-align:left;color:#94a3b8;padding-bottom:6px;'>Captured pages</caption><thead><tr>"
            + "".join(f"<th scope='col' style='text-align:left;padding:6px;'>{h}</th>" for h in ("Page", "Result", "Change", "AI triage"))
            + f"</tr></thead><tbody>{rows}</tbody></table>"
        )
    if ctx["images_note"]:
        out.append(f"<p style='color:#cbd5e1;font-size:0.85rem;margin:12px 0 0;'>{e(ctx['images_note'])}</p>")
    out.append(f"<p style='color:#94a3b8;font-size:0.85rem;margin:12px 0 0;'>{e(ctx['note'])}</p></div>")
    return "".join(out)


def draw_visual_pdf(add_page, report: VisualReport | None) -> None:
    """Adds the legacy PDF's Visual Regression page(s); nothing when there is no report."""
    ctx = visual_template_context(report)
    if ctx is None:
        return
    import fitz

    page = add_page("Visual Regression")
    page.insert_text(fitz.Point(30, 90), "Visual Regression", fontsize=18, color=(0.1, 0.2, 0.4), fontname="helvetica-bold")
    page.draw_line(fitz.Point(30, 100), fitz.Point(565, 100), color=(0.2, 0.5, 0.9), width=2)
    color = _PDF_GATE_COLORS.get(ctx["gate_status"], (0.4, 0.45, 0.5))
    page.draw_rect(fitz.Rect(30, 115, 170, 145), color=color, fill=color, width=0)
    page.insert_text(fitz.Point(40, 135), f"GATE: {ctx['gate_status']}", fontsize=10, color=(1, 1, 1), fontname="helvetica-bold")
    page.insert_text(fitz.Point(185, 135), f"Gate mode: {ctx['gate_mode']}", fontsize=9, color=(0.3, 0.3, 0.3), fontname="helvetica")
    y = 170
    if not ctx["captured"]:
        page.insert_textbox(fitz.Rect(30, y, 565, y + 40), ctx["not_captured_text"], fontsize=9, fontname="helvetica", color=(0.2, 0.2, 0.2))
        return
    c = ctx["counts"]
    page.insert_text(
        fitz.Point(30, y),
        f"{c['changed']} changed, {c['new']} new, {c['unchanged']} unchanged, {c['error'] + c['skipped']} not compared. Viewport {ctx['viewport']}.",
        fontsize=9, color=(0.2, 0.2, 0.2), fontname="helvetica",
    )
    y += 20
    for row in ctx["pages"]:
        diff_png = base64.b64decode(row["diff_data_uri"].split(",", 1)[1]) if row["diff_data_uri"] else None
        height = 40 + (170 if diff_png else 0)
        if y + height > 790:
            page = add_page("Visual Regression")
            y = 70
        page.draw_rect(fitz.Rect(30, y, 565, y + 16), color=(0.95, 0.96, 0.98), fill=(0.95, 0.96, 0.98))
        review = f" ({row['review']})" if row["review"] else ""
        page.insert_text(
            fitz.Point(36, y + 11), f"{row['path']}  ·  {row['status']}{review}  ·  {row['change'] or row['error']}"[:110],
            fontsize=8, color=(0.1, 0.2, 0.4), fontname="helvetica-bold",
        )
        text = f"AI: {row['verdict']}. {row['summary']}" if row["verdict"] else ""
        if text:
            page.insert_textbox(fitz.Rect(36, y + 19, 559, y + 38), text[:300], fontsize=7.5, fontname="helvetica", color=(0.15, 0.15, 0.15))
        if diff_png:
            try:
                page.insert_image(fitz.Rect(36, y + 40, 300, y + 205), stream=diff_png, keep_proportion=True)
            except Exception:
                logger.debug("Diff thumbnail not drawn", exc_info=True)
        y += height
    note = f"{ctx['images_note']} {NOTE}" if ctx["images_note"] else NOTE
    page.insert_text(fitz.Point(30, min(y + 8, 800)), note, fontsize=8, color=(0.4, 0.4, 0.4), fontname="helvetica-oblique")


def append_visual_junit(parent: ET.Element, report: VisualReport | None) -> ET.Element | None:
    """Adds `testsuite name="visual"` under a `testsuites` element; nothing without a report."""
    if report is None:
        return None
    suite = ET.SubElement(parent, "testsuite", name="visual")
    tests = failures = skipped = 0
    if report.status != VisualReportStatus.SUCCEEDED:
        case = ET.SubElement(suite, "testcase", name="visual capture", classname="visual")
        ET.SubElement(case, "skipped", message=f"Not captured: {report.error or 'capture_error'}")
        tests, skipped = 1, 1
    else:
        for page in report.pages:
            case = ET.SubElement(suite, "testcase", name=page.path_key, classname="visual")
            tests += 1
            if page.status in (VisualPageStatus.ERROR, VisualPageStatus.SKIPPED):
                ET.SubElement(case, "skipped", message=f"Not compared: {page.error or page.status.value}")
                skipped += 1
            elif page.blocks_gate and report.gate_mode.value != "off":
                review = page.review.value if page.review else VisualReview.PENDING.value
                failure = ET.SubElement(
                    case, "failure", type="visual",
                    message=f"{page.changed_ratio * 100:.2f}% of pixels changed ({review})",
                )
                failure.text = page.ai_summary or "Changed since the approved baseline."
                failures += 1
    suite.set("tests", str(tests))
    suite.set("failures", str(failures))
    suite.set("errors", "0")
    suite.set("skipped", str(skipped))
    return suite


def with_live_visual_junit(junit_xml: bytes, report: VisualReport | None) -> bytes:
    """The saved JUnit file with its visual suite rebuilt from the live report.

    The file is written when the run ends, but reviews happen later (AC-7), so
    the visual suite is rebuilt on every download. Without a live report the
    saved file is returned as it is."""
    if report is None:
        return junit_xml
    try:
        root = ET.fromstring(junit_xml)
    except ET.ParseError:
        logger.exception("Saved JUnit file could not be parsed: report_id=%s", report.id)
        return junit_xml
    if root.tag != "testsuites":
        return junit_xml
    for suite in root.findall("testsuite[@name='visual']"):
        root.remove(suite)
    append_visual_junit(root, report)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)
