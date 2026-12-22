import os
from pathlib import Path
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.repository.project_repository import JSONProjectRepository, get_project_repository
import backend.repository.project_repository as repo_module

TEST_STORE_PATH = Path(__file__).parent / "test_project_store.json"


@pytest.fixture(autouse=True)
def setup_test_db():
    # Clean up test JSON DB if it exists
    if TEST_STORE_PATH.exists():
        os.remove(TEST_STORE_PATH)
    
    # Point active project repository to our test DB file
    orig_repo = repo_module._active_project_repo
    test_repo = JSONProjectRepository(file_path=TEST_STORE_PATH)
    repo_module._active_project_repo = test_repo
    
    yield
    
    # Restore original repository and clean up test JSON DB after test
    repo_module._active_project_repo = orig_repo
    if TEST_STORE_PATH.exists():
        os.remove(TEST_STORE_PATH)


@pytest.fixture
def client():
    return TestClient(app)


def _seed_chain(client, name="Chain Proj"):
    """A real project -> requirement -> scenario -> test case chain. Data
    changing routes check that each record belongs to the project (spec 0009, AC-4)."""
    from backend.models.scenario import Scenario
    from backend.models.test_case import TestCase

    response = client.post(
        "/api/v1/projects",
        json={"name": name, "description": "d", "framework": "playwright",
              "target_url": f"https://{name.lower().replace(' ', '-')}.example.com"},
    )
    assert response.status_code == 201
    project_id = response.json()["id"]
    response = client.post(
        f"/api/v1/projects/{project_id}/requirements",
        json={"title": "REQ", "description": "d", "priority": "high", "business_domain": "general"},
    )
    requirement_id = response.json()["id"]
    repo = get_project_repository()
    scenario = Scenario(requirement_id=requirement_id, scenario_name="S", description="d", approved=True)
    repo.save_scenarios([scenario])
    case = TestCase(
        scenario_id=scenario.id, title="T", steps=["Step 1"], expected_result="Done",
        evaluation_status="approved", confidence=1.0,
        playwright_script="await page.goto('https://google.com');",
    )
    repo.save_test_cases([case])
    return project_id, requirement_id, scenario.id, case.id


def test_create_and_list_projects(client):
    # Check initially empty
    response = client.get("/api/v1/projects")
    assert response.status_code == 200
    assert response.json() == []

    # Create a project
    response = client.post("/api/v1/projects", json={"name": "Test Project", "description": "Desc", "framework": "playwright", "target_url": "https://test-project.example.com"})
    assert response.status_code == 201
    proj = response.json()
    assert proj["name"] == "Test Project"
    assert proj["description"] == "Desc"
    assert "id" in proj
    assert proj["is_safe_test_environment"] is False

    # Check listed
    response = client.get("/api/v1/projects")
    assert response.status_code == 200
    projs = response.json()
    assert len(projs) == 1
    assert projs[0]["id"] == proj["id"]


def test_project_safe_environment_can_be_changed_in_settings(client):
    created = client.post(
        "/api/v1/projects",
        json={
            "name": "Safe Test Project",
            "description": "staging",
            "framework": "playwright",
            "target_url": "https://staging.example.test",
        },
    )
    project_id = created.json()["id"]

    updated = client.put(
        f"/api/v1/projects/{project_id}",
        json={"is_safe_test_environment": True},
    )

    assert updated.status_code == 200
    assert updated.json()["is_safe_test_environment"] is True


def test_credential_migration_rolls_back_failed_repository_session(monkeypatch):
    from backend import main

    class FailingRepository:
        rolled_back = False

        def list_projects(self):
            raise RuntimeError("database query failed")

        def rollback(self):
            self.rolled_back = True

    class FakeVaultService:
        pass

    repo = FailingRepository()
    monkeypatch.setattr(repo_module, "_active_project_repo", repo)
    monkeypatch.setattr(
        "backend.services.vault_service.VaultService",
        FakeVaultService,
    )

    with pytest.raises(RuntimeError, match="database query failed"):
        main.migrate_credentials_to_vault()

    assert repo.rolled_back


def test_generate_test_data_script_endpoint(client, monkeypatch):
    from backend.main import workflow_service
    from types import SimpleNamespace

    project_id, requirement_id, _, test_case_id = _seed_chain(client)
    monkeypatch.setattr(
        workflow_service,
        "generate_test_data_script_for_test_case",
        lambda requested_project_id, requested_requirement_id, requested_test_case_id: (
            SimpleNamespace(id=test_case_id)
        ),
    )

    response = client.post(
        f"/api/v1/projects/{project_id}/requirements/{requirement_id}"
        f"/testcases/{test_case_id}/generate-testdata-script"
    )

    assert response.status_code == 200
    assert response.json() == {"test_case_ids": [str(test_case_id)]}


def test_generate_test_data_endpoint_reports_matching_script_readiness(client, monkeypatch):
    from backend.main import workflow_service
    from types import SimpleNamespace

    project_id, requirement_id, _, test_case_id = _seed_chain(client)
    report = {"sample_dataset": {"rows": [{"test_data_id": "TD-001"}]}}
    monkeypatch.setattr(
        workflow_service,
        "generate_test_data_for_test_case",
        lambda requested_project_id, requested_requirement_id, requested_test_case_id: (
            report,
            SimpleNamespace(id=test_case_id, playwright_script="matching script"),
        ),
    )

    response = client.post(
        f"/api/v1/projects/{project_id}/requirements/{requirement_id}"
        f"/testcases/{test_case_id}/generate-testdata"
    )

    assert response.status_code == 200
    assert response.json() == {
        "test_data_report": report,
        "test_case_ids": [str(test_case_id)],
        "script_ready": True,
    }


def test_get_test_cases_includes_persisted_test_data_sets(client, monkeypatch):
    from backend.main import project_service
    from backend.models.scenario import Scenario
    from backend.models.test_case import TestCase

    test_case = TestCase(
        scenario_id=uuid4(),
        title="Login rejects invalid username",
        steps=["Enter invalid username", "Submit"],
        expected_result="Username is rejected",
        test_data_sets=[
            {"username": f"invalid-user-{index:02d}", "password": "vault-managed"}
            for index in range(1, 21)
        ],
    )
    monkeypatch.setattr(
        project_service,
        "get_test_cases_for_project",
        lambda project_id: [test_case],
    )

    # Spec 0020, AC-2: reads need a real project.
    project = get_project_repository().create_project(name="Data sets", description="d", target_url="https://data.example.com")
    response = client.get(f"/api/v1/projects/{project.id}/testcases")

    assert response.status_code == 200
    assert response.json()[0]["test_data_sets"] == test_case.test_data_sets


def test_grounded_validation_requires_confirmation(client, monkeypatch):
    from backend.main import grounded_playwright_service

    def should_not_reserve(*args):
        raise AssertionError("validation should not be reserved without confirmation")

    monkeypatch.setattr(grounded_playwright_service, "reserve_batch", should_not_reserve)
    response = client.post(
        f"/api/v1/projects/{uuid4()}/testcases/validate-scripts",
        json={"test_case_ids": [str(uuid4())], "confirmed_safe_test_run": False},
    )

    assert response.status_code == 400
    assert "safe test environment" in response.json()["detail"]


def test_grounded_validation_queues_confirmed_batch(client, monkeypatch):
    from types import SimpleNamespace
    from backend.main import grounded_playwright_service, project_service

    project_id = uuid4()
    test_case_id = uuid4()
    queued = []
    monkeypatch.setattr(
        project_service,
        "get_project",
        lambda requested_project_id: SimpleNamespace(
            id=requested_project_id,
            owner_id=None,
        ),
    )
    monkeypatch.setattr(
        grounded_playwright_service,
        "reserve_batch",
        lambda requested_project_id, test_case_ids: [SimpleNamespace(id=test_case_id)],
    )
    monkeypatch.setattr(
        grounded_playwright_service,
        "run_reserved_batch",
        lambda requested_project_id, test_case_ids: queued.append(
            (requested_project_id, test_case_ids)
        ),
    )

    response = client.post(
        f"/api/v1/projects/{project_id}/testcases/validate-scripts",
        json={"test_case_ids": [str(test_case_id)], "confirmed_safe_test_run": True},
    )

    assert response.status_code == 202
    assert response.json() == {
        "status": "started",
        "test_case_ids": [str(test_case_id)],
    }
    assert queued == [(project_id, [test_case_id])]


def test_grounded_validation_requires_non_admin_project_assignment(monkeypatch):
    from types import SimpleNamespace
    from fastapi import BackgroundTasks, HTTPException
    from backend.database.db_models import ProjectUserDB
    from backend.main import ScriptValidationBatchRequest, project_service, validate_project_scripts

    project_id = uuid4()
    monkeypatch.setattr(
        project_service,
        "get_project",
        lambda requested_project_id: SimpleNamespace(
            id=requested_project_id,
            owner_id=uuid4(),
        ),
    )

    class EmptyQuery:
        def filter(self, *args):
            return self

        def first(self):
            return None

    class EmptyDatabase:
        def query(self, model):
            assert model is ProjectUserDB.id
            return EmptyQuery()

    with pytest.raises(HTTPException) as error:
        validate_project_scripts(
            project_id=project_id,
            payload=ScriptValidationBatchRequest(
                test_case_ids=[uuid4()],
                confirmed_safe_test_run=True,
            ),
            background_tasks=BackgroundTasks(),
            user=SimpleNamespace(id=uuid4(), role="Tester"),
            db=EmptyDatabase(),
            authorized=True,
        )

    assert error.value.status_code == 403


def test_create_and_get_requirements(client):
    # Create project
    response = client.post("/api/v1/projects", json={"name": "Test Proj", "description": "A test requirement project", "framework": "playwright", "target_url": "https://requirements.example.com"})
    proj_id = response.json()["id"]

    # Create requirement
    response = client.post(
        f"/api/v1/projects/{proj_id}/requirements",
        json={
            "title": "Req Title",
            "description": "Req Desc",
            "priority": "high",
            "business_domain": "finance"
        }
    )
    assert response.status_code == 201
    req = response.json()
    assert req["title"] == "Req Title"
    assert req["description"] == "Req Desc"

    # Get requirements
    response = client.get(f"/api/v1/projects/{proj_id}/requirements")
    assert response.status_code == 200
    reqs = response.json()
    assert len(reqs) == 1
    assert reqs[0]["title"] == "Req Title"
    assert reqs[0]["priority"] == "high"


def test_creating_several_requirements_keeps_every_one(client):
    response = client.post("/api/v1/projects", json={"name": "Many Reqs", "description": "Several manual requirements", "framework": "playwright", "target_url": "https://many-requirements.example.com"})
    proj_id = response.json()["id"]

    for title in ("Login", "Logout", "Search"):
        response = client.post(
            f"/api/v1/projects/{proj_id}/requirements",
            json={"title": title, "description": f"{title} desc", "priority": "medium", "business_domain": "general"},
        )
        assert response.status_code == 201

    reqs = client.get(f"/api/v1/projects/{proj_id}/requirements").json()
    assert sorted(r["title"] for r in reqs) == ["Login", "Logout", "Search"]
    assert len({r["requirement_id"] for r in reqs}) == 3


def test_get_and_write_settings(client, monkeypatch, request):
    # The route writes the real file, so a developer's saved settings are put back afterwards.
    override_path = Path(__file__).parent.parent / "config" / "override.yaml"
    saved = override_path.read_bytes() if override_path.exists() else None

    def restore():
        if saved is None:
            override_path.unlink(missing_ok=True)
        else:
            override_path.write_bytes(saved)

    request.addfinalizer(restore)
    # Temporarily remove env overrides so PUT settings can be verified
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)
    from backend.config.settings import get_settings
    get_settings.cache_clear()

    # Get settings
    response = client.get("/api/v1/settings")
    assert response.status_code == 200
    cfg = response.json()
    assert "llm" in cfg
    assert "workflow" in cfg

    # Write settings
    response = client.put(
        "/api/v1/settings",
        json={
            "llm": {
                "provider": "ollama",
                "model": "llama3.1",
                "temperature": 0.5
            }
        }
    )
    assert response.status_code == 200
    updated_cfg = response.json()["settings"]
    assert updated_cfg["llm"]["provider"] == "ollama"
    assert updated_cfg["llm"]["temperature"] == 0.5

    restore()
    get_settings.cache_clear()


def test_update_and_delete_project(client):
    # Create project
    response = client.post("/api/v1/projects", json={"name": "Temp Project", "description": "Temporary project description", "framework": "playwright", "target_url": "https://temp.example.com"})
    proj_id = response.json()["id"]

    # Update project
    response = client.put(f"/api/v1/projects/{proj_id}", json={"name": "Updated Title", "description": "Updated Desc"})
    assert response.status_code == 200
    updated = response.json()
    assert updated["name"] == "Updated Title"
    assert updated["description"] == "Updated Desc"

    # Delete project
    response = client.delete(f"/api/v1/projects/{proj_id}")
    assert response.status_code == 200
    assert response.json() == {"detail": "Project deleted successfully"}

    # Getting deleted project fails
    response = client.get(f"/api/v1/projects/{proj_id}")
    assert response.status_code == 404


def test_get_activity_traces(client):
    # Create project
    response = client.post("/api/v1/projects", json={"name": "Trace Proj", "description": "Trace project description", "framework": "playwright", "target_url": "https://trace.example.com"})
    proj_id = response.json()["id"]

    # Get traces
    response = client.get(f"/api/v1/projects/{proj_id}/traces")
    assert response.status_code == 200
    trace_data = response.json()
    assert "total_tokens" in trace_data
    assert "traces" in trace_data


def test_project_with_line_of_business(client):
    # Create project with LOB
    response = client.post(
        "/api/v1/projects", 
        json={"name": "Finance Platform", "description": "LOB project", "line_of_business": "Banking", "framework": "playwright", "target_url": "https://finance.example.com"}
    )
    assert response.status_code == 201
    proj = response.json()
    assert proj["line_of_business"] == "Banking"

    # List projects checks LOB
    response = client.get("/api/v1/projects")
    assert response.status_code == 200
    projs = response.json()
    assert any(p["line_of_business"] == "Banking" for p in projs)


def test_notes_creation(client):
    _, _, sc_id, tc_id = _seed_chain(client, "Notes Proj")

    # Create scenario notes
    response = client.post(f"/api/v1/scenarios/{sc_id}/notes", json={"note": "Scenario remark content"})
    assert response.status_code == 200

    # Get scenario notes
    response = client.get(f"/api/v1/scenarios/{sc_id}/notes")
    assert response.status_code == 200
    notes = response.json()
    assert len(notes) == 1
    assert "Scenario remark content" in notes[0]

    # Create testcase notes
    response = client.post(f"/api/v1/testcases/{tc_id}/notes", json={"note": "Test case remark content"})
    assert response.status_code == 200

    # Get testcase notes
    response = client.get(f"/api/v1/testcases/{tc_id}/notes")
    assert response.status_code == 200
    tc_notes = response.json()
    assert len(tc_notes) == 1
    assert "Test case remark content" in tc_notes[0]


def test_scenario_replacement_and_rejection_cascades(client):
    # 1. Setup project & requirement
    response = client.post("/api/v1/projects", json={"name": "Cascade Proj", "description": "Cascade project description", "framework": "playwright", "target_url": "https://cascade.example.com"})
    proj_id = response.json()["id"]

    response = client.post(
        f"/api/v1/projects/{proj_id}/requirements",
        json={"title": "REQ-1: Auth Security", "description": "Strict passwords", "priority": "high", "business_domain": "general"}
    )
    req_id = response.json()["id"]

    # 2. Add a mock scenario and test case to verify cascaded deletion
    from backend.repository.project_repository import get_project_repository
    from backend.models.scenario import Scenario
    from backend.models.test_case import TestCase
    from uuid import uuid4

    repo = get_project_repository()
    sc_id = uuid4()
    scenario = Scenario(id=sc_id, requirement_id=req_id, scenario_name="Cascade Scenario", description="desc", approved=True)
    repo.save_scenarios([scenario])

    tc_id = uuid4()
    tc = TestCase(id=tc_id, scenario_id=sc_id, title="Child Test Case", steps=["Step 1"], expected_result="Done", evaluation_status="approved", confidence=1.0)
    repo.save_test_cases([tc])

    # 3. Reject scenario (approved = False) and check test case deletion
    response = client.put(f"/api/v1/projects/{proj_id}/scenarios/{sc_id}", json={"approved": False})
    assert response.status_code == 200
    assert response.json()["approved"] is False

    # Check child test case is deleted automatically from database
    tcs = repo.get_test_cases(sc_id)
    assert len(tcs) == 0

    # 4. Clear/Replace Scenarios test
    repo.save_scenarios([scenario])
    assert len(repo.get_scenarios(req_id)) == 1
    
    # Trigger replace mode clear via service
    from backend.services.workflow_service import WorkflowService
    ws = WorkflowService()
    ws.repo.clear_scenarios_for_requirement(req_id)
    assert len(repo.get_scenarios(req_id)) == 0


def test_create_project_empty_description_validation(client):
    # Test project creation with empty description (whitespaces)
    response = client.post("/api/v1/projects", json={"name": "Empty Desc Proj", "description": "   ", "framework": "playwright", "target_url": "https://empty.example.com"})
    assert response.status_code == 422
    assert response.json()["invalid_fields"]["description"] == "required"
    assert response.json()["message"] == "Project description cannot be empty."

    # Test project creation with missing description field
    response = client.post("/api/v1/projects", json={"name": "Missing Desc Proj", "framework": "playwright", "target_url": "https://missing.example.com"})
    assert response.status_code == 422


def test_postman_ingestion(client):
    # 1. Setup project
    response = client.post("/api/v1/projects", json={"name": "Postman Proj", "description": "Postman project description", "framework": "playwright", "target_url": "https://postman.example.com"})
    proj_id = response.json()["id"]

    # 2. Upload dummy Postman collection JSON
    postman_data = {
        "info": {
            "name": "Dummy Collection",
            "schema": "https://schema.getpostman.com/json/collection/v2.1.0/collection.json"
        },
        "item": [
            {
                "name": "Auth",
                "item": [
                    {
                        "name": "Login User",
                        "request": {
                            "method": "POST",
                            "header": [
                                {"key": "Content-Type", "value": "application/json"}
                            ],
                            "body": {
                                "mode": "raw",
                                "raw": '{"username": "user", "password": "pwd"}'
                            },
                            "url": {
                                "raw": "https://api.test.com/login"
                            },
                            "description": "Log in to retrieve bearer token."
                        }
                    }
                ]
            }
        ]
    }
    
    import json
    file_content = json.dumps(postman_data).encode("utf-8")
    
    response = client.post(
        f"/api/v1/projects/{proj_id}/requirements/import",
        files={"file": ("collection.json", file_content, "application/json")}
    )
    assert response.status_code == 200
    reqs = response.json()
    assert len(reqs) == 1
    assert reqs[0]["title"] == "API Request: Login User"
    assert "Postman Ingestion Source" in reqs[0]["description"]
    assert "https://api.test.com/login" in reqs[0]["description"]
    assert "Log in to retrieve bearer token." in reqs[0]["description"]


def test_batch_execution_endpoints(client):
    # 1. Setup project
    response = client.post("/api/v1/projects", json={"name": "Batch API Proj", "description": "Batch API project", "framework": "playwright", "target_url": "https://batch.example.com"})
    assert response.status_code == 201
    proj_id = response.json()["id"]

    # 2. Setup requirement and testcase
    from backend.repository.project_repository import get_project_repository
    from backend.models.scenario import Scenario
    from backend.models.test_case import TestCase
    from uuid import uuid4

    repo = get_project_repository()
    requirement_id = client.post(
        f"/api/v1/projects/{proj_id}/requirements",
        json={"title": "REQ", "description": "d", "priority": "high", "business_domain": "general"},
    ).json()["id"]
    sc_id = uuid4()
    scenario = Scenario(id=sc_id, requirement_id=requirement_id, scenario_name="API Scenario", description="desc", approved=True)
    repo.save_scenarios([scenario])

    tc_id = uuid4()
    tc = TestCase(
        id=tc_id, 
        scenario_id=sc_id, 
        title="API Test Case", 
        steps=["Step 1"], 
        expected_result="Done", 
        evaluation_status="approved", 
        confidence=1.0,
        playwright_script="await page.goto('https://google.com');"
    )
    repo.save_test_cases([tc])

    # 3. Trigger batch execution
    response = client.post(
        f"/api/v1/projects/{proj_id}/batches/execute",
        json=[str(tc_id)]
    )
    assert response.status_code == 200
    res = response.json()
    assert res["status"] == "started"
    assert "batch_id" in res
    batch_id = res["batch_id"]

    # 4. Read stream connection event
    response = client.get(f"/api/v1/projects/{proj_id}/batches/{batch_id}/stream")
    assert response.status_code == 200
    assert "Connecting" in response.text


@pytest.mark.parametrize(
    "log_level, expected",
    [(None, 20), ("WARNING", 30), ("debug", 10)],
    ids=["default-info", "warning", "lowercase-debug"],
)
def test_importing_the_app_applies_log_level_to_the_root_logger(log_level, expected):
    """Regression for /debug 2026-11-17: nothing configured logging, so under
    uvicorn the root logger stayed at WARNING and every app INFO line (for
    example "Knowledge sweep queued N document(s)") was dropped. Pytest installs
    its own handlers, which makes basicConfig a no op here, so this runs in a
    fresh interpreter."""
    import subprocess
    import sys

    env = {k: v for k, v in os.environ.items() if k != "LOG_LEVEL"}
    if log_level is not None:
        env["LOG_LEVEL"] = log_level
    result = subprocess.run(
        [sys.executable, "-c", "import logging, backend.main; print('ROOT_LEVEL=%s' % logging.getLogger().level)"],
        cwd=Path(__file__).resolve().parents[2],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr[-2000:]
    # Other libraries may print their own lines at DEBUG, so look for the marker.
    assert f"ROOT_LEVEL={expected}" in result.stdout.splitlines()
