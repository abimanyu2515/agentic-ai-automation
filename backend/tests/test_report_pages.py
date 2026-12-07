"""Spec 0014, task 8: reports open in the app with scripts off (AC-9), and their
links come from settings, not a fixed address."""
from types import SimpleNamespace
from uuid import uuid4

from fastapi.testclient import TestClient

from backend.models.execution_result import ExecutionResult, ExecutionStatus

CSP = "script-src 'none'; object-src 'none'; base-uri 'self'"


def test_run_html_report_turns_scripts_off(tmp_path, sign_in, monkeypatch):
    import backend.main as main
    import backend.repository.project_repository as repo_module
    from backend.repository.project_repository import JSONProjectRepository

    # A real project and run, so the route's project and ownership checks (spec 0020) pass.
    store = JSONProjectRepository(tmp_path / "store.json")
    monkeypatch.setattr(repo_module, "_active_project_repo", store)
    project_id = store.create_project("Shop", "", framework="playwright", target_url="https://shop.example.test").id
    run = ExecutionResult(test_case_id=uuid4(), status=ExecutionStatus.PASSED)
    store.save_execution_result(project_id, run)
    viewer = sign_in("Superadmin")

    report = tmp_path / "report.html"
    report.write_text("<html><body><script>alert(1)</script></body></html>", encoding="utf-8")
    repo = SimpleNamespace(get_report_by_execution=lambda execution_id: {"html_path": str(report)})
    monkeypatch.setattr(type(main.project_service), "repo", property(lambda self: repo))

    response = TestClient(main.app).get(f"/api/v1/projects/{project_id}/executions/{run.id}/html", headers=viewer.headers)

    assert response.status_code == 200
    assert response.headers["content-security-policy"] == CSP


def test_batch_html_report_turns_scripts_off(tmp_path, sign_in, monkeypatch):
    import backend.repository.project_repository as repo_module
    from backend.main import app
    from backend.repository.project_repository import JSONProjectRepository
    from backend.services.report_service import ReportService

    monkeypatch.setattr(repo_module, "_active_project_repo", JSONProjectRepository(tmp_path / "store.json"))
    project_id = repo_module._active_project_repo.create_project(
        "Shop", "", framework="playwright", target_url="https://shop.example.test",
    ).id
    viewer = sign_in("Superadmin")
    monkeypatch.setattr(ReportService, "compile_combined_batch_report_html", lambda self, project, batch: "<p>ok</p>")

    response = TestClient(app).get(f"/api/v1/projects/{project_id}/batches/{uuid4()}/html", headers=viewer.headers)

    assert response.status_code == 200
    assert response.headers["content-security-policy"] == CSP


def test_run_report_has_no_script_and_links_to_the_app_from_settings(tmp_path, monkeypatch):
    from backend.config.settings import get_settings
    from backend.models.test_case import TestCase
    from backend.repository.project_repository import JSONProjectRepository
    from backend.services import report_service as report_module
    from backend.services.report_service import ReportService

    repo = JSONProjectRepository(tmp_path / "store.json")
    project = repo.create_project("Shop", "", framework="playwright", target_url="https://shop.example.test")
    case = TestCase(scenario_id=uuid4(), title="<script>alert(1)</script>", steps=["s"], expected_result="e")
    repo.save_test_cases([case])
    run = ExecutionResult(test_case_id=case.id, status=ExecutionStatus.FAILED, error_message="boom")
    repo.save_execution_result(project.id, run)

    monkeypatch.setattr(get_settings().playwright, "workspace_url", "http://app.example.test:4000/")
    monkeypatch.setattr(report_module, "PUBLIC_ARTIFACTS_ROOT", tmp_path / "artifacts")
    monkeypatch.setattr(ReportService, "enrich_steps_with_llm", lambda self, steps, *args: steps)
    service = ReportService(repo=repo)
    monkeypatch.setattr(service, "reports_dir", tmp_path / "reports", raising=False)

    info = service.compile_reports(project.id, run)
    html_text = open(info["html_path"], encoding="utf-8").read()

    assert "<script" not in html_text.lower()
    assert "rerun" not in html_text.lower()
    assert f'href="http://app.example.test:4000/execution/{run.id}"' in html_text
    assert "localhost:3000" not in html_text



def _professional_context(**change):
    from datetime import datetime, timezone

    from backend.models.professional_report import ExecutiveSummary, ProfessionalReportContext, ValidationStatus

    now = datetime.now(timezone.utc)
    values = dict(
        execution_id=str(uuid4()), test_case_id=str(uuid4()), test_case_title="t", test_case_description="",
        expected_result="", website_url="https://shop.example.test", execution_status=ValidationStatus.FAIL,
        execution_duration_seconds=1.0, browser_version=None, started_at=now, finished_at=now,
        executive_summary=ExecutiveSummary(narrative="n", achievements=[], critical_issues=[], business_rule_compliance="", recommendations=[]),
        validations=[], business_rules=[], evidence=[],
        total_validations=0, passed_count=0, failed_count=0, warning_count=0, info_count=0,
    )
    return ProfessionalReportContext(**{**values, **change})


def _render(context, tmp_path):
    from backend.services.professional_report_generator import ProfessionalReportGenerator

    return ProfessionalReportGenerator().generate_html(context, tmp_path / "report.html").read_text(encoding="utf-8")


def test_professional_report_links_to_the_app_from_settings(tmp_path, monkeypatch):
    """The professional engine is the one most installs run (REPORT_ENGINE=professional)."""
    from backend.config.settings import get_settings
    from backend.services.report_service import run_page_url

    monkeypatch.setattr(get_settings().playwright, "workspace_url", "http://app.example.test:4000/")
    execution_id = str(uuid4())
    context = _professional_context(
        execution_id=execution_id, test_case_title="<script>alert(1)</script>", run_page_url=run_page_url(execution_id),
    )

    html_text = _render(context, tmp_path)

    assert f'href="http://app.example.test:4000/execution/{execution_id}"' in html_text
    assert ">Open the run</a>" in html_text
    assert "<script>alert(1)</script>" not in html_text
    assert "rerun" not in html_text.lower()


def test_professional_report_without_a_link_hides_it(tmp_path):
    assert "Open the run" not in _render(_professional_context(), tmp_path)


def test_professional_engine_fills_the_link_from_settings(tmp_path, monkeypatch):
    from backend.config.report_config import ReportConfig
    from backend.config.settings import get_settings
    from backend.repository.project_repository import JSONProjectRepository
    from backend.services import execution_analyzer
    from backend.services.report_service import ReportService

    repo = JSONProjectRepository(tmp_path / "store.json")
    project = repo.create_project("Shop", "", framework="playwright", target_url="https://shop.example.test")
    run = ExecutionResult(test_case_id=uuid4(), status=ExecutionStatus.FAILED, error_message="boom")
    monkeypatch.setattr(get_settings().playwright, "workspace_url", "http://app.example.test:4000")
    monkeypatch.setattr(ReportConfig, "PROFESSIONAL_REPORT_DIR", str(tmp_path / "reports"))
    monkeypatch.setattr(
        execution_analyzer.ExecutionAnalyzer, "analyze_execution",
        lambda self, *args, **kwargs: _professional_context(execution_id=str(run.id)),
    )

    info = ReportService(repo=repo)._compile_professional_reports(project.id, run)
    html_text = open(info["html_path"], encoding="utf-8").read()

    assert f'href="http://app.example.test:4000/execution/{run.id}"' in html_text
