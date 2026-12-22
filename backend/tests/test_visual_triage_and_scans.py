"""Visual regression AI triage (AC-5), standalone checks (AC-9), and report sections (AC-11)."""

import json
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest

from backend.models.accessibility import GateStatus
from backend.models.visual import (
    VisualPageStatus,
    VisualReportStatus,
    VisualTriage,
    VisualVerdict,
    compute_gate,
    page_hash,
)
from backend.services.visual_regression_service import VisualRegressionService
from backend.services.visual_scan_service import VisualScanConflict, VisualScanInvalid, VisualScanService
from backend.services.visual_triage_service import VisualTriageService
from backend.tests.test_visual_regression import ON, _capture, _result, png, repo, world  # noqa: F401


@pytest.fixture
def visual(tmp_path, offline_visual_store):
    return VisualRegressionService(repo=offline_visual_store, storage_root=tmp_path / "store", audit=lambda *a, **_feed: None)


def _changed_report(visual, world, tmp_path):
    for image in (png(), png(box=(10, 10, 50, 50, (255, 0, 0)))):
        run_dir = tmp_path / f"run-{uuid4()}"
        report = visual.process(world.project.id, _result(world.case), _capture(run_dir, {"/": image}), run_dir=run_dir)
    return report


# ---------------------------------------------------------------- AI triage (AC-5)


class RecordingLLM:
    def __init__(self, answer=None, error=None):
        self.answer, self.error, self.calls = answer, error, []

    def structured_generate(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return self.answer


def test_triage_sends_cropped_images_and_saves_the_verdict(visual, world, tmp_path):
    report = _changed_report(visual, world, tmp_path)
    llm = RecordingLLM(VisualTriage(verdict=VisualVerdict.LIKELY_BUG, summary="The header lost its background."))
    visual._triage = VisualTriageService(llm_service=llm, settings=visual.settings)
    triaged = visual.triage_saved(report.id)
    page = triaged.pages[0]
    assert page.ai_verdict == VisualVerdict.LIKELY_BUG and "header" in page.ai_summary
    call = llm.calls[0]
    assert len(call["images"]) == 3 and all(img.startswith(b"\x89PNG") for img in call["images"])
    assert call["response_model"] is VisualTriage and "<input>" in call["user"]
    # The verdict never changes the gate.
    assert compute_gate(triaged) == (GateStatus.WARN, "unreviewed_changes")


def test_a_triage_failure_leaves_unknown_and_the_gate_alone(visual, world, tmp_path):
    report = _changed_report(visual, world, tmp_path)
    visual._triage = VisualTriageService(llm_service=RecordingLLM(error=RuntimeError("no vision")), settings=visual.settings)
    page = visual.triage_saved(report.id).pages[0]
    assert page.ai_verdict == VisualVerdict.UNKNOWN and page.ai_summary == ""
    assert compute_gate(visual.repo.get(report.id))[0] == GateStatus.WARN


def test_triage_keeps_a_review_made_while_it_ran(visual, world, tmp_path):
    report = _changed_report(visual, world, tmp_path)

    class ReviewingTriage:
        def triage(self, page, images):
            visual.approve(world.project.id, report.id, page.page_id, None)
            return VisualTriage(verdict=VisualVerdict.INTENDED_CHANGE, summary="New copy")

    visual._triage = ReviewingTriage()
    saved = visual.triage_saved(report.id)
    assert saved.pages[0].review.value == "approved" and saved.pages[0].ai_verdict == VisualVerdict.INTENDED_CHANGE


def _with_visual_config(visual, **changes):
    settings = visual.settings
    visual._settings = settings.model_copy(update={"visual": settings.visual.model_copy(update=changes)})


def test_triage_off_calls_no_model(visual, world, tmp_path):
    # covers: AC-5 (`visual.ai_triage=false` turns triage off)
    report = _changed_report(visual, world, tmp_path)
    llm = RecordingLLM(VisualTriage(verdict=VisualVerdict.NOISE))
    visual._triage = VisualTriageService(llm_service=llm, settings=visual.settings)
    _with_visual_config(visual, ai_triage=False)

    assert visual.triage_saved(report.id) is None
    assert llm.calls == [] and visual.repo.get(report.id).pages[0].ai_verdict is None


def test_triage_sends_only_the_largest_changes_up_to_the_page_limit(visual, world, tmp_path):
    # covers: AC-5 (top max_llm_pages changed pages, largest change first)
    for images in ({"/small": png(), "/big": png()},
                   {"/small": png(box=(0, 0, 20, 20, (0, 0, 0))), "/big": png(color=(0, 0, 0))}):
        run_dir = tmp_path / f"run-{uuid4()}"
        report = visual.process(world.project.id, _result(world.case), _capture(run_dir, images), run_dir=run_dir)
    llm = RecordingLLM(VisualTriage(verdict=VisualVerdict.INTENDED_CHANGE, summary="Restyled"))
    visual._triage = VisualTriageService(llm_service=llm, settings=visual.settings)
    _with_visual_config(visual, max_llm_pages=1)

    triaged = visual.triage_saved(report.id)

    verdicts = {p.path_key: p.ai_verdict for p in triaged.pages}
    assert len(llm.calls) == 1
    assert verdicts == {"/small": None, "/big": VisualVerdict.INTENDED_CHANGE}


def test_triage_of_a_missing_report_returns_none(visual):
    assert visual.triage_saved(uuid4()) is None


def test_structured_generate_sends_images_as_content_parts(monkeypatch):
    from backend.services import llm as llm_module

    assert llm_module._user_content("hi", None) == "hi"
    parts = llm_module._user_content("hi", [b"\x89PNGdata"])
    assert parts[0] == {"type": "text", "text": "hi"}
    assert parts[1]["type"] == "image_url" and parts[1]["image_url"]["url"].startswith("data:image/png;base64,")


# ---------------------------------------------------------------- standalone checks (AC-9)


class FakeRunner:
    def __init__(self, root, pages):
        self.root, self.pages, self.calls = root, pages, []

    def run(self, script, run_id, **kwargs):
        self.calls.append((script, run_id, kwargs))
        run_dir = self.root / run_id
        _capture(run_dir, self.pages)
        return SimpleNamespace(status="passed")


@pytest.fixture
def scans(tmp_path, monkeypatch, visual, repo, world):
    import backend.services.playwright_runner as runner_module

    monkeypatch.setattr(runner_module, "ARTIFACTS_ROOT", tmp_path / "artifacts")
    runner = FakeRunner(tmp_path / "artifacts", {"/": png(), "/cart": png()})
    launched = []
    audits = []
    lister = SimpleNamespace(scan_pages=lambda project_id: [{"url": "https://shop.example.test/", "source": "target_url"}])
    service = VisualScanService(
        visual_service=visual, project_repo=repo, runner_factory=lambda: runner,
        audit=lambda *args, **_feed: audits.append(args), launcher=launched.append, page_lister=lister,
    )
    VisualScanService._pending.clear()
    return SimpleNamespace(service=service, runner=runner, launched=launched, audits=audits, **vars(world))


def test_a_standalone_check_runs_to_the_end(scans):
    report = scans.service.start(scans.project.id, ["/", "/cart"], user_id=uuid4())
    assert report.status == VisualReportStatus.QUEUED and scans.audits
    scans.service.launch(report.id)
    scans.launched[0]()
    done = scans.service.repo.get(report.id)
    assert done.status == VisualReportStatus.SUCCEEDED and done.source.value == "scan"
    assert [p.status for p in done.pages] == [VisualPageStatus.NEW, VisualPageStatus.NEW]
    script, run_id, kwargs = scans.runner.calls[0]
    assert "runStandaloneVisualCheck" in script and run_id == f"visual_scan_{report.id}"
    assert kwargs["target_url"] == "https://shop.example.test"
    scan_input = json.loads((scans.runner.root / run_id / "scan-input.json").read_text())
    assert scan_input["urls"] == ["https://shop.example.test/", "https://shop.example.test/cart"]


def test_standalone_check_rules(scans, repo):
    with pytest.raises(VisualScanInvalid):
        scans.service.start(scans.project.id, ["https://evil.example.test/"])
    with pytest.raises(VisualScanConflict):
        scans.service.start(scans.project.id, ["/"], include_login=True)
    scans.service.start(scans.project.id, ["/"])
    with pytest.raises(VisualScanConflict):
        scans.service.start(scans.project.id, ["/"])
    assert scans.service.scan_pages(scans.project.id)[0]["source"] == "target_url"


def test_stale_checks_are_closed_as_timeout(scans):
    report = scans.service.start(scans.project.id, ["/"])
    stored = scans.service.repo.get(report.id)
    stored.created_at = datetime.now(timezone.utc) - timedelta(hours=1)
    scans.service.repo.save(stored)
    assert scans.service.expire_stale(scans.project.id) == 1
    closed = scans.service.repo.get(report.id)
    assert closed.status == VisualReportStatus.FAILED and closed.error == "timeout"
    assert compute_gate(closed) == (GateStatus.NOT_SCANNED, "timeout")


def test_start_route_returns_202_and_409(scans):
    from fastapi.testclient import TestClient

    from backend.main import app, get_visual_scan_service

    app.dependency_overrides[get_visual_scan_service] = lambda: scans.service
    try:
        client = TestClient(app)
        route = f"/api/v1/projects/{scans.project.id}/visual/scans"
        first = client.post(route, json={"paths": ["/"]})
        assert first.status_code == 202 and first.json()["status"] == "queued"
        assert client.post(route, json={"paths": ["/"]}).status_code == 409
        assert client.get(f"/api/v1/projects/{scans.project.id}/visual/scan-pages").json()["max_pages"] >= 1
    finally:
        app.dependency_overrides.pop(get_visual_scan_service, None)


# ---------------------------------------------------------------- report sections (AC-11)


def test_report_sections_show_the_live_gate_and_diffs(visual, world, tmp_path):
    from backend.services import visual_report_section as section

    report = _changed_report(visual, world, tmp_path)
    ctx = section.visual_template_context(report, service=visual)
    assert ctx["gate_status"] == "WARN" and ctx["counts"]["changed"] == 1
    assert ctx["pages"][0]["diff_data_uri"].startswith("data:image/png;base64,")
    assert section.visual_template_context(None) is None and section.visual_html_section(None) == ""

    assert "Visual Regression" in section.visual_html_section(report)
    root = ET.Element("testsuites")
    suite = section.append_visual_junit(root, report)
    assert suite.get("name") == "visual" and suite.get("failures") == "1"
    assert section.append_visual_junit(ET.Element("testsuites"), None) is None

    visual.approve(world.project.id, report.id, report.pages[0].page_id, None)
    approved = visual.repo.get(report.id)
    assert section.append_visual_junit(ET.Element("testsuites"), approved).get("failures") == "0"
    assert section.visual_template_context(approved, service=visual)["gate_status"] == "PASS"


def test_junit_download_shows_the_live_review_state(visual, world, repo, tmp_path, monkeypatch):
    """AC-7, AC-11: a page approved after the run is no longer a JUnit failure."""
    from fastapi.testclient import TestClient

    from backend import main
    from backend.services import visual_report_section as section

    report = _changed_report(visual, world, tmp_path)
    # Spec 0020, AC-3: the route serves only this project's own execution.
    repo.save_execution_result(world.project.id, _result(world.case).model_copy(update={"id": report.execution_id}))
    root = ET.Element("testsuites")
    ET.SubElement(root, "testsuite", name="functional", tests="1", failures="0")
    section.append_visual_junit(root, report)
    junit_path = tmp_path / "junit.xml"
    ET.ElementTree(root).write(str(junit_path), encoding="utf-8", xml_declaration=True)

    monkeypatch.setattr(main.project_service.repo, "get_report_by_execution",
                        lambda execution_id: {"junit_path": str(junit_path)})
    live = {"report": report}
    monkeypatch.setattr(section, "get_visual_report_by_execution",
                        lambda project_id, execution_id, service=None: live["report"])
    client = TestClient(main.app)
    route = f"/api/v1/projects/{world.project.id}/executions/{report.execution_id}/junit"

    def suites():
        response = client.get(route)
        assert response.status_code == 200
        return {s.get("name"): s for s in ET.fromstring(response.content).findall("testsuite")}

    assert suites()["visual"].get("failures") == "1"

    visual.approve(world.project.id, report.id, report.pages[0].page_id, None)
    live["report"] = visual.repo.get(report.id)
    after = suites()
    assert after["visual"].get("failures") == "0"
    assert after["functional"] is not None and len(ET.parse(junit_path).getroot().findall("testsuite")) == 2

    # A failed live lookup keeps the suite the run wrote, never drops it.
    live["report"] = None
    assert suites()["visual"].get("failures") == "1"


def test_legacy_pdf_section_draws_without_errors(visual, world, tmp_path):
    import fitz

    from backend.services import visual_report_section as section

    report = _changed_report(visual, world, tmp_path)
    doc = fitz.open()
    section.draw_visual_pdf(lambda title: doc.new_page(), report)
    assert doc.page_count >= 1 and "Visual Regression" in doc[0].get_text()
