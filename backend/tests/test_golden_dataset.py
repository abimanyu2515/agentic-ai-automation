"""Golden dataset per project (spec 0014, AC-24 to AC-27)."""
import io
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

import backend.main as main_module
import backend.repository.project_repository as repo_module
from backend.main import app
from backend.repository.project_repository import JSONProjectRepository
from backend.services import golden_dataset_service as gds
from backend.services.golden_dataset_service import GoldenDatasetError, GoldenDatasetService

CSV = (
    "ref_id,title,steps,expected_result\n"
    'TC-1,Login with valid user,"1. Open the login page\n2. Enter valid credentials\n3. Click sign in",Dashboard is shown\n'
    "tc-2,Search a room,Open search | Pick dates | Click search,Rooms are listed\n"
)


# ------------------------------------------------------------ parsing


def test_csv_parser_reads_steps_headers_and_row_ids():
    data = (
        "﻿Expected_Result,TITLE,Steps,ref_id,extra\r\n"
        "Done,First,1) A | 2) B,,x\r\n"
        ",,,,\r\n"
        ",,,TC-9,x\r\n"
        "Ok,Third,C,,x\r\n"
    ).encode("utf-8")
    cases = gds.parse_csv(data)
    assert [c["ref_id"] for c in cases] == ["ROW-1", "ROW-3"]
    assert cases[0] == {"ref_id": "ROW-1", "title": "First", "steps": ["A", "B"], "expected_result": "Done"}


def test_csv_parser_splits_multiline_steps():
    cases = gds.parse_csv(CSV.encode())
    assert cases[0]["steps"] == ["Open the login page", "Enter valid credentials", "Click sign in"]
    assert cases[1]["steps"] == ["Open search", "Pick dates", "Click search"]


@pytest.mark.parametrize("header", ["ref_id,title,steps\n", "ref_id,title,steps,expected_result,title\n", ""])
def test_csv_parser_needs_each_column_once(header):
    with pytest.raises(GoldenDatasetError) as err:
        gds.parse_csv((header + "a,b,c,d\n").encode())
    assert err.value.status_code == 422
    assert "ref_id, title, steps, expected_result" in err.value.detail


def test_csv_must_be_utf8():
    with pytest.raises(GoldenDatasetError) as err:
        gds.parse_csv("ref_id,title\n\xff\xfe".encode("latin-1"))
    assert err.value.status_code == 415


def test_pdf_must_start_with_pdf_marker():
    with pytest.raises(GoldenDatasetError) as err:
        gds.parse_pdf(b"hello")
    assert err.value.status_code == 415


def test_broken_pdf_is_422():
    with pytest.raises(GoldenDatasetError) as err:
        gds.parse_pdf(b"%PDF-1.4 not really")
    assert err.value.status_code == 422
    assert err.value.detail == "Could not read this PDF"


# ------------------------------------------------------------ matching


GOLDEN = [
    {"ref_id": "TC-1", "title": "Login with valid user", "steps": ["Open login", "Sign in"], "expected_result": "Dashboard"},
    {"ref_id": " tc-1 ", "title": "Duplicate", "steps": ["x"], "expected_result": "y"},
    {"ref_id": "TC-2", "title": "Search a room", "steps": ["Open search", "Click search"], "expected_result": "Rooms"},
]


def test_exact_ref_id_is_trimmed_uppercased_and_first_wins():
    result = gds.compare({"test_case_ref_id": "  tc-1", "title": "zzz", "steps": [], "expected_result": ""}, GOLDEN)
    assert result["match_found"] is True
    assert result["golden_test_case"] == {"ref_id": "TC-1", "title": "Login with valid user"}


def test_fuzzy_match_runs_without_ref_id():
    result = gds.compare(
        {"test_case_ref_id": None, "title": "Search a room", "steps": ["Open search", "Click search"], "expected_result": "Rooms"},
        GOLDEN,
    )
    assert result["golden_test_case"]["ref_id"] == "TC-2"
    assert result["similarity_percentage"] == 100.0


def test_no_match_is_zero_never_made_up():
    result = gds.compare({"test_case_ref_id": "US9-TC9", "title": "qqqq", "steps": ["wwww"], "expected_result": "e"}, GOLDEN)
    assert result == {"match_found": False, "similarity_percentage": 0.0}


# ------------------------------------------------------------ routes


@pytest.fixture
def api(tmp_path, monkeypatch):
    repo = JSONProjectRepository(file_path=tmp_path / "golden_store.json")
    monkeypatch.setattr(repo_module, "_active_project_repo", repo)
    service = GoldenDatasetService(repo=repo, storage_root=tmp_path / "projects")
    monkeypatch.setattr(main_module, "golden_dataset_service", service)
    client = TestClient(app)
    response = client.post(
        "/api/v1/projects",
        json={"name": "Hotel", "description": "d", "framework": "playwright", "target_url": f"https://{uuid4().hex}.example.com"},
    )
    assert response.status_code == 201, response.text
    return SimpleNamespace(client=client, repo=repo, service=service, project_id=response.json()["id"], root=tmp_path / "projects")


def _put(api, name="golden.csv", data=CSV.encode()):
    return api.client.put(
        f"/api/v1/projects/{api.project_id}/golden-dataset",
        files={"file": (name, data, "application/octet-stream")},
    )


def test_upload_shows_on_project_and_comparison_works(api):
    response = _put(api)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["filename"] == "golden.csv" and body["format"] == "csv" and body["case_count"] == 2

    project = api.client.get(f"/api/v1/projects/{api.project_id}").json()
    assert project["golden_dataset"]["case_count"] == 2
    assert (api.root / api.project_id / "golden_dataset" / "golden.csv").exists()

    comparison = api.client.get(f"/api/v1/projects/{api.project_id}/testcases/golden-dataset-comparison")
    assert comparison.status_code == 200
    assert comparison.json() == {}  # no test cases yet, and never a test case lookup error


def test_comparison_without_golden_file_is_empty(api):
    response = api.client.get(f"/api/v1/projects/{api.project_id}/testcases/golden-dataset-comparison")
    assert response.status_code == 200
    assert response.json() == {}
    assert api.client.get(f"/api/v1/projects/{api.project_id}").json()["golden_dataset"] is None


@pytest.mark.parametrize(
    "name,data,code",
    [
        ("golden.txt", CSV.encode(), 415),
        ("golden", CSV.encode(), 415),
        ("golden.pdf", CSV.encode(), 415),
        ("golden.csv", b"ref_id,title,steps,expected_result\n", 422),
    ],
)
def test_bad_upload_keeps_the_earlier_file(api, name, data, code):
    assert _put(api).status_code == 200
    response = _put(api, name, data)
    assert response.status_code == code, response.text
    project = api.client.get(f"/api/v1/projects/{api.project_id}").json()
    assert project["golden_dataset"]["filename"] == "golden.csv"
    folder = api.root / api.project_id / "golden_dataset"
    assert sorted(p.name for p in folder.iterdir()) == ["golden.csv"]


def test_too_big_is_413(api, monkeypatch):
    monkeypatch.setattr(gds, "MAX_BYTES", 10)
    response = _put(api)
    assert response.status_code == 413
    assert api.client.get(f"/api/v1/projects/{api.project_id}").json()["golden_dataset"] is None


def test_failed_save_restores_the_earlier_file(api, monkeypatch):
    assert _put(api).status_code == 200
    folder = api.root / api.project_id / "golden_dataset"
    before = (folder / "golden.csv").read_bytes()

    def boom(project):
        raise RuntimeError("disk full")

    monkeypatch.setattr(api.repo, "update_project", boom)
    response = _put(api, data=(CSV + "TC-3,Third,Step,Done\n").encode())
    assert response.status_code == 500
    assert (folder / "golden.csv").read_bytes() == before
    assert sorted(p.name for p in folder.iterdir()) == ["golden.csv"]


def test_remove_clears_fields_and_file_and_repeats_safely(api):
    assert _put(api).status_code == 200
    for _ in range(2):
        response = api.client.delete(f"/api/v1/projects/{api.project_id}/golden-dataset")
        assert response.status_code == 204
    assert api.client.get(f"/api/v1/projects/{api.project_id}").json()["golden_dataset"] is None
    assert not (api.root / api.project_id / "golden_dataset" / "golden.csv").exists()


def test_missing_file_is_409(api):
    assert _put(api).status_code == 200
    (api.root / api.project_id / "golden_dataset" / "golden.csv").unlink()
    api.service._drop_cache(api.repo.get_project(__import__("uuid").UUID(api.project_id)).id)
    response = api.client.get(f"/api/v1/projects/{api.project_id}/testcases/golden-dataset-comparison")
    assert response.status_code == 409
    assert response.json()["detail"] == "Golden file could not be read, upload it again"


def test_replacing_with_other_format_removes_the_old_one(api, monkeypatch):
    assert _put(api).status_code == 200
    monkeypatch.setattr(gds, "parse_pdf", lambda data: [{"ref_id": "TC-1", "title": "t", "steps": ["s"], "expected_result": "e"}])
    response = _put(api, "ref.PDF", b"%PDF-1.4")
    assert response.status_code == 200, response.text
    folder = api.root / api.project_id / "golden_dataset"
    assert sorted(p.name for p in folder.iterdir()) == ["golden.pdf"]


def test_cache_follows_uploaded_at(api):
    from uuid import UUID

    assert _put(api).status_code == 200
    project = api.repo.get_project(UUID(api.project_id))
    first = api.service.golden_cases(project)
    assert api.service.golden_cases(project) is first
    assert _put(api, data=(CSV + "TC-3,Third,Step,Done\n").encode()).status_code == 200
    project = api.repo.get_project(UUID(api.project_id))
    assert len(api.service.golden_cases(project)) == 3


def test_comparison_scores_each_test_case_and_filters_by_requirement(api):
    from uuid import UUID

    from backend.models.scenario import Scenario
    from backend.models.test_case import TestCase

    project_id = UUID(api.project_id)
    req_a = api.repo.create_requirement(project_id, "A", "a", "high", "general")
    req_b = api.repo.create_requirement(project_id, "B", "b", "high", "general")
    sc_a = Scenario(requirement_id=req_a.id, scenario_name="Login", description="d", path_type="happy_path")
    sc_b = Scenario(requirement_id=req_b.id, scenario_name="Search", description="d", path_type="happy_path")
    api.repo.save_scenarios([sc_a, sc_b])
    tc_a = TestCase(scenario_id=sc_a.id, test_case_ref_id="tc-1", title="Login with valid user",
                    steps=["Open the login page", "Enter valid credentials", "Click sign in"], expected_result="Dashboard is shown")
    tc_b = TestCase(scenario_id=sc_b.id, test_case_ref_id="US9-TC9", title="zzzz", steps=["qqqq"], expected_result="x")
    api.repo.save_test_cases([tc_a, tc_b])
    assert _put(api).status_code == 200

    url = f"/api/v1/projects/{api.project_id}/testcases/golden-dataset-comparison"
    everything = api.client.get(url).json()
    assert everything[str(tc_a.id)]["match_found"] is True
    assert everything[str(tc_a.id)]["similarity_percentage"] == 100.0
    assert everything[str(tc_a.id)]["golden_test_case"]["ref_id"] == "TC-1"
    assert everything[str(tc_b.id)] == {"match_found": False, "similarity_percentage": 0.0}

    only_a = api.client.get(url, params={"requirement_id": str(req_a.id)}).json()
    assert list(only_a) == [str(tc_a.id)]

    # AC-27: an edit shows on the next load.
    tc_a.title = "Something else entirely"
    api.repo.save_test_cases([tc_a])
    assert api.client.get(url).json()[str(tc_a.id)]["similarity_percentage"] < 100.0


def test_project_delete_cleanup_keeps_the_golden_file(tmp_path):
    from backend.services.knowledge_service import KnowledgeService

    project = SimpleNamespace(id=uuid4(), rag_dataset_id=None)
    folder = tmp_path / str(project.id)
    (folder / "documents" / "d1").mkdir(parents=True)
    (folder / "documents" / "d1" / "spec.md").write_text("x")
    (folder / "golden_dataset").mkdir()
    (folder / "golden_dataset" / "golden.csv").write_text(CSV)
    settings = SimpleNamespace(rag=SimpleNamespace(storage_root=str(tmp_path)))
    KnowledgeService(settings=settings, indexer=SimpleNamespace()).project_deleted(project)
    assert [p.name for p in folder.iterdir()] == ["golden_dataset"]
    assert (folder / "golden_dataset" / "golden.csv").exists()
