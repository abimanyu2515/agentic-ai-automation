"""Golden dataset routes (spec 0023): the comparison read, the golden case
list, import preview and confirm, hand edits, the CSV template, promote,
and scoring runs.

Regression kept from the old route: the comparison path is registered before
GET /testcases/{test_case_id}, so it is never read as a test case id."""

import time
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

import backend.dependencies.auth_dependencies as auth_module
import backend.main as main_module
from backend.main import app
from backend.models.golden import GoldenSource, GoldenTestCase
from backend.models.test_case import TestCase
from backend.repository.golden_repository import InMemoryGoldenRepository, set_golden_repository
from backend.services.golden_scoring_jobs import GoldenScoringJobs, set_golden_scoring_jobs
from backend.services.golden_scoring_service import GoldenScoringService, ScoringConfig
from backend.tests.test_route_permissions import world  # noqa: F401  (fixture)

CSV = b'ref_id,title,steps,expected_result\nTC-1,Login works,"Open the login page\nSubmit",Dashboard shows\n'


def _base(project_id):
    return f"/api/v1/projects/{project_id}"


def _test_case(title="Login works", steps=("Open the login page", "Submit")):
    return TestCase(scenario_id=uuid4(), test_case_ref_id="US01-TC01", title=title, steps=list(steps),
                    expected_result="Dashboard shows")


class _Projects:
    def __init__(self, test_cases):
        self.test_cases = test_cases
        self.asked_for = []

    def get_test_cases_for_project(self, project_id):
        self.asked_for.append(project_id)
        return self.test_cases


class _Judge:
    def structured_generate(self, *, user, response_model, **kwargs):
        return response_model.model_validate({"best": "C1", "score": 88, "reason": "Same flow"})


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def golden(monkeypatch):
    """An in memory golden store, a stub judge, and a recorder for audit entries."""
    repo = InMemoryGoldenRepository()
    set_golden_repository(repo)
    audits = []
    monkeypatch.setattr(main_module, "log_audit", lambda db, user_id, project_id, action, module, changes=None:
                        audits.append((project_id, action, module, changes)))
    state = type("Golden", (), {})()
    state.repo, state.audits = repo, audits

    def use(test_cases):
        projects = _Projects(test_cases)
        monkeypatch.setattr(main_module, "project_service", projects)
        scoring = GoldenScoringService(repo=repo, llm=_Judge(), config=ScoringConfig())
        set_golden_scoring_jobs(GoldenScoringJobs(scoring=scoring, load_test_case={tc.id: tc for tc in test_cases}.get))
        return projects

    state.use = use
    yield state
    set_golden_repository(None)
    set_golden_scoring_jobs(None)


def _add(repo, project_id, ref="G1", title="Login works", steps=("Open the login page", "Submit")):
    case = GoldenTestCase(project_id=project_id, ref_id=ref, title=title, steps=list(steps),
                          expected_result="Dashboard shows", source=GoldenSource.UPLOAD)
    repo.mutate(project_id, lambda cases: (cases + [case], None))
    return case


def _wait_for_run(client, project_id, run_id, headers=None):
    for _ in range(200):
        body = client.get(f"{_base(project_id)}/golden-scoring-runs/{run_id}", headers=headers or {}).json()
        if body["status"] != "running":
            return body
        time.sleep(0.02)
    raise AssertionError("run did not finish")


# ---------------------------------------------------------------- comparison (AC-2, AC-21)


# covers: AC-2, AC-21
def test_without_golden_cases_every_row_is_na(world, client, golden):
    tc = _test_case()
    projects = golden.use([tc])

    response = client.get(f"{_base(world.a_project)}/testcases/golden-dataset-comparison")

    assert response.status_code == 200
    assert response.json()[str(tc.id)]["status"] == "na"
    assert projects.asked_for == [world.a_project]


# covers: AC-1, AC-21
def test_another_projects_golden_cases_never_score_this_one(world, client, golden):
    tc = _test_case()
    golden.use([tc])
    _add(golden.repo, world.b_project)

    body = client.get(f"{_base(world.a_project)}/testcases/golden-dataset-comparison").json()

    assert body[str(tc.id)]["status"] == "na"


# covers: AC-15, AC-18, AC-21, AC-25
def test_happy_path_upload_confirm_score_and_read(world, client, golden):
    tc = _test_case()
    golden.use([tc])
    base = _base(world.a_project)

    preview = client.post(f"{base}/golden-cases/import/preview", files={"file": ("cases.csv", CSV, "text/csv")})
    assert preview.status_code == 200
    body = preview.json()
    assert body["counts"] == {"valid": 1, "invalid": 0}
    assert golden.repo.list_cases(world.a_project) == []

    confirm = client.post(f"{base}/golden-cases/import/confirm", json={
        "mode": "merge", "source": "upload", "source_ref": body["source_ref"], "rows": body["rows"],
    })
    assert confirm.json() == {"added": 1, "updated": 0, "deleted": 0, "skipped": 0}
    assert client.get(f"{base}/testcases/golden-dataset-comparison").json()[str(tc.id)]["status"] == "not_scored"

    run = client.post(f"{base}/golden-scoring-runs", json={})
    assert run.status_code == 202 and run.json()["total"] == 1
    assert _wait_for_run(client, world.a_project, run.json()["run_id"])["status"] == "completed"

    entry = client.get(f"{base}/testcases/golden-dataset-comparison").json()[str(tc.id)]
    assert entry["status"] == "scored" and entry["verdict"] == "match" and entry["similarity_percentage"] == 88
    assert entry["golden_test_case"]["ref_id"] == "TC-1"
    assert [(a[1], a[2]) for a in golden.audits] == [("IMPORT", "GOLDEN_DATASET"), ("SCORE_RUN", "GOLDEN_DATASET")]
    assert golden.audits[0][3]["added"] == 1 and golden.audits[1][3]["total"] == 1

    listed = client.get(f"{base}/golden-cases").json()
    assert listed["total"] == 1 and listed["counts_by_source"]["upload"] == 1
    assert listed["summary"] == {"count": 1, "average_score": 88, "scored_count": 1, "coverage_gaps": 0}


# ---------------------------------------------------------------- import errors (AC-3, AC-5, AC-11)


# covers: AC-5
def test_an_unsupported_file_answers_415(world, client, golden):
    golden.use([])
    response = client.post(f"{_base(world.a_project)}/golden-cases/import/preview",
                           files={"file": ("cases.txt", b"x", "text/plain")})
    assert response.status_code == 415


# covers: AC-5
def test_a_file_over_the_limit_answers_413(world, client, golden, monkeypatch):
    golden.use([])
    from backend.services import golden_dataset_service as module

    monkeypatch.setattr(module.GoldenLimits, "from_settings", classmethod(lambda cls: cls(max_upload_bytes=10)))
    response = client.post(f"{_base(world.a_project)}/golden-cases/import/preview",
                           files={"file": ("cases.csv", CSV, "text/csv")})
    assert response.status_code == 413


# covers: AC-3
def test_a_missing_column_answers_422(world, client, golden):
    golden.use([])
    response = client.post(f"{_base(world.a_project)}/golden-cases/import/preview",
                           files={"file": ("cases.csv", b"title\nx\n", "text/csv")})
    assert response.status_code == 422 and "steps" in response.json()["detail"]


# covers: AC-11
def test_a_confirm_past_the_cap_answers_422_and_writes_no_audit(world, client, golden, monkeypatch):
    golden.use([])
    from backend.services import golden_dataset_service as module

    monkeypatch.setattr(module.GoldenLimits, "from_settings", classmethod(lambda cls: cls(max_cases=1)))
    rows = [{"ref_id": r, "title": "t", "steps": ["s"], "expected_result": "e"} for r in ("A", "B")]
    response = client.post(f"{_base(world.a_project)}/golden-cases/import/confirm",
                           json={"mode": "merge", "source": "upload", "source_ref": "c.csv", "rows": rows})
    assert response.status_code == 422
    assert golden.repo.list_cases(world.a_project) == [] and golden.audits == []


# ---------------------------------------------------------------- runs (AC-2, AC-16)


# covers: AC-2
def test_starting_a_run_without_golden_cases_answers_422(world, client, golden):
    golden.use([_test_case()])
    response = client.post(f"{_base(world.a_project)}/golden-scoring-runs", json={})
    assert response.status_code == 422 and response.json()["detail"] == "project has no golden cases"
    assert golden.audits == []


# covers: AC-16
def test_a_run_polled_under_another_project_is_not_found(world, client, golden):
    golden.use([_test_case()])
    _add(golden.repo, world.a_project)
    run_id = client.post(f"{_base(world.a_project)}/golden-scoring-runs", json={}).json()["run_id"]

    assert client.get(f"{_base(world.b_project)}/golden-scoring-runs/{run_id}").status_code == 404
    assert client.get(f"{_base(world.a_project)}/golden-scoring-runs/{uuid4()}").status_code == 404
    _wait_for_run(client, world.a_project, run_id)


# covers: AC-16
def test_a_second_start_answers_409_with_the_running_id(world, client, golden):
    tc = _test_case()
    golden.use([tc])
    _add(golden.repo, world.a_project)
    jobs = main_module.get_golden_scoring_jobs()
    import threading

    release = threading.Event()
    original = jobs.scoring.score_test_case

    def slow(*args):
        release.wait(5)
        return original(*args)

    jobs.scoring.score_test_case = slow
    first = client.post(f"{_base(world.a_project)}/golden-scoring-runs", json={}).json()["run_id"]

    second = client.post(f"{_base(world.a_project)}/golden-scoring-runs", json={"rescore_all": True})

    assert second.status_code == 409 and second.json()["detail"]["run_id"] == first
    release.set()
    _wait_for_run(client, world.a_project, first)


# ---------------------------------------------------------------- access (AC-1, AC-23)


# covers: AC-23
def test_a_stakeholder_reads_but_cannot_import_or_score(world, client, golden, sign_in):
    golden.use([_test_case()])
    _add(golden.repo, world.a_project)
    stakeholder = sign_in("Stakeholder", projects=[world.a_project])
    base, headers = _base(world.a_project), stakeholder.headers

    assert client.get(f"{base}/golden-cases", headers=headers).status_code == 200
    # The comparison stays on TestCases.view (AC-23), which a Stakeholder does not have.
    assert client.get(f"{base}/testcases/golden-dataset-comparison", headers=headers).status_code == 403
    assert client.post(f"{base}/golden-cases/import/preview", headers=headers,
                       files={"file": ("cases.csv", CSV, "text/csv")}).status_code == 403
    assert client.post(f"{base}/golden-cases/import/confirm", headers=headers, json={
        "mode": "merge", "source": "upload", "source_ref": "c.csv", "rows": []}).status_code == 403
    assert client.post(f"{base}/golden-scoring-runs", headers=headers, json={}).status_code == 403


# covers: AC-23
def test_a_stakeholder_cannot_preview_jira_or_delete_and_nothing_changes(world, client, golden, sign_in):
    golden.use([_test_case()])
    case = _add(golden.repo, world.a_project)
    stakeholder = sign_in("Stakeholder", projects=[world.a_project])
    base, headers = _base(world.a_project), stakeholder.headers

    assert client.post(f"{base}/golden-cases/import/jira/preview", headers=headers,
                       json={"jql": "project = QA"}).status_code == 403
    assert client.delete(f"{base}/golden-cases/{case.id}", headers=headers).status_code == 403
    assert client.delete(f"{base}/golden-cases?confirm=true", headers=headers).status_code == 403

    assert [c.id for c in golden.repo.list_cases(world.a_project)] == [case.id]
    assert golden.audits == []


# covers: AC-23
def test_a_tester_can_import_and_score(world, client, golden, sign_in):
    golden.use([_test_case()])
    tester = sign_in("Tester", projects=[world.a_project])
    base = _base(world.a_project)

    response = client.post(f"{base}/golden-cases/import/confirm", headers=tester.headers, json={
        "mode": "merge", "source": "upload", "source_ref": "c.csv",
        "rows": [{"title": "Login works", "steps": ["Open the login page"], "expected_result": "In"}]})
    assert response.status_code == 200
    run = client.post(f"{base}/golden-scoring-runs", headers=tester.headers, json={})
    assert run.status_code == 202
    _wait_for_run(client, world.a_project, run.json()["run_id"], tester.headers)


# covers: AC-1, AC-23
def test_a_user_of_another_project_is_refused(world, client, golden, sign_in):
    golden.use([_test_case()])
    outsider = sign_in("Tester", projects=[world.b_project])

    for path in ("/testcases/golden-dataset-comparison", "/golden-cases"):
        response = client.get(f"{_base(world.a_project)}{path}", headers=outsider.headers)
        assert response.status_code == 403


def test_a_read_without_login_is_refused(world, client, golden, monkeypatch):
    golden.use([])
    monkeypatch.setattr(auth_module, "is_running_tests", lambda: False)

    assert client.get(f"{_base(world.a_project)}/testcases/golden-dataset-comparison").status_code == 401
    assert client.get(f"{_base(world.a_project)}/golden-cases").status_code == 401


def test_an_unknown_project_is_not_found(world, client, golden):
    golden.use([_test_case()])

    assert client.get(f"{_base(uuid4())}/testcases/golden-dataset-comparison").status_code == 404


# ---------------------------------------------------------------- hand edits and template (AC-12, AC-13, AC-25)


def _approved(title="Login works", ref="US01-TC01"):
    from backend.models.test_case import EvaluationStatus

    tc = _test_case(title=title)
    tc.test_case_ref_id = ref
    tc.evaluation_status = EvaluationStatus.APPROVED
    return tc


# covers: AC-12
def test_the_csv_template_has_the_five_headers_and_one_example(world, client, golden):
    golden.use([])

    response = client.get(f"{_base(world.a_project)}/golden-cases/template.csv")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert "attachment" in response.headers["content-disposition"]
    import csv as _csv
    import io as _io

    rows = list(_csv.reader(_io.StringIO(response.text)))
    assert rows[0] == ["ref_id", "title", "preconditions", "steps", "expected_result"]
    assert len(rows) == 2
    # The template parses back through the import preview as one valid row.
    preview = client.post(f"{_base(world.a_project)}/golden-cases/import/preview",
                          files={"file": ("t.csv", response.content, "text/csv")}).json()
    assert preview["counts"] == {"valid": 1, "invalid": 0}


# covers: AC-13
def test_add_edit_and_delete_one_golden_case(world, client, golden):
    golden.use([])
    base = _base(world.a_project)

    added = client.post(f"{base}/golden-cases", json={
        "title": "Login works", "steps": ["Open", "Submit"], "expected_result": "In"})
    assert added.status_code == 201
    body = added.json()
    assert body["source"] == "manual" and body["ref_id"] == "GD-001" and body["ai_provenance"] == {}

    edited = client.put(f"{base}/golden-cases/{body['id']}", json={
        "ref_id": "LOGIN-1", "title": "Login still works", "steps": ["Open"], "expected_result": "In"})
    assert edited.status_code == 200
    assert edited.json()["ref_id"] == "LOGIN-1" and edited.json()["source"] == "manual"

    assert client.delete(f"{base}/golden-cases/{body['id']}").status_code == 204
    assert golden.repo.list_cases(world.a_project) == []


# covers: AC-13
def test_an_edit_keeps_source_and_source_test_case_id(world, client, golden):
    golden.use([])
    case = _add(golden.repo, world.a_project)
    linked = uuid4()
    golden.repo.mutate(world.a_project, lambda cases: (
        [c.model_copy(update={"source": GoldenSource.PROMOTE, "source_test_case_id": linked}) for c in cases], None))

    response = client.put(f"{_base(world.a_project)}/golden-cases/{case.id}", json={
        "title": "New title", "steps": ["Open"], "expected_result": "In"})

    assert response.status_code == 200
    saved = golden.repo.get_case(world.a_project, case.id)
    assert saved.source == GoldenSource.PROMOTE and saved.source_test_case_id == linked
    assert saved.ref_id == "G1"  # no ref id sent keeps the current one


# covers: AC-13
def test_a_ref_id_clash_answers_409(world, client, golden):
    golden.use([])
    _add(golden.repo, world.a_project, ref="G1")
    other = _add(golden.repo, world.a_project, ref="G2", title="Other")
    base = _base(world.a_project)

    clash_add = client.post(f"{base}/golden-cases", json={
        "ref_id": "g1", "title": "T", "steps": ["S"], "expected_result": "E"})
    clash_edit = client.put(f"{base}/golden-cases/{other.id}", json={
        "ref_id": " G1 ", "title": "T", "steps": ["S"], "expected_result": "E"})

    assert clash_add.status_code == 409
    assert clash_edit.status_code == 409
    assert len(golden.repo.list_cases(world.a_project)) == 2


# covers: AC-13
def test_an_invalid_hand_written_case_answers_422(world, client, golden):
    golden.use([])

    response = client.post(f"{_base(world.a_project)}/golden-cases", json={
        "title": "", "steps": [], "expected_result": ""})

    assert response.status_code == 422
    assert golden.repo.list_cases(world.a_project) == []


# covers: AC-1, AC-13
def test_another_projects_golden_case_is_not_found(world, client, golden):
    golden.use([])
    case = _add(golden.repo, world.b_project)
    base = _base(world.a_project)

    assert client.put(f"{base}/golden-cases/{case.id}", json={
        "title": "T", "steps": ["S"], "expected_result": "E"}).status_code == 404
    assert client.delete(f"{base}/golden-cases/{case.id}").status_code == 404
    assert golden.repo.get_case(world.b_project, case.id) is not None


# covers: AC-11
def test_a_hand_add_past_the_cap_answers_422(world, client, golden, monkeypatch):
    from backend.services.golden_dataset_service import GoldenLimits

    golden.use([])
    _add(golden.repo, world.a_project)
    monkeypatch.setattr(GoldenLimits, "from_settings", classmethod(lambda cls: cls(max_cases=1)))

    response = client.post(f"{_base(world.a_project)}/golden-cases", json={
        "title": "T", "steps": ["S"], "expected_result": "E"})

    assert response.status_code == 422
    assert len(golden.repo.list_cases(world.a_project)) == 1


# covers: AC-13, AC-25
def test_delete_all_needs_confirm_and_writes_an_audit_entry(world, client, golden):
    golden.use([])
    _add(golden.repo, world.a_project, ref="G1")
    _add(golden.repo, world.a_project, ref="G2")
    keep = _add(golden.repo, world.b_project, ref="G1")
    base = _base(world.a_project)

    assert client.delete(f"{base}/golden-cases").status_code == 400
    assert len(golden.repo.list_cases(world.a_project)) == 2
    assert golden.audits == []

    response = client.delete(f"{base}/golden-cases?confirm=true")

    assert response.status_code == 200 and response.json() == {"deleted": 2}
    assert golden.repo.list_cases(world.a_project) == []
    assert golden.repo.get_case(world.b_project, keep.id) is not None
    assert golden.audits == [(world.a_project, "DELETE_ALL", "GOLDEN_DATASET", {"deleted": 2})]


# covers: AC-20
def test_a_hand_edit_makes_existing_scores_stale(world, client, golden):
    tc = _test_case()
    golden.use([tc])
    case = _add(golden.repo, world.a_project)
    base = _base(world.a_project)
    run = client.post(f"{base}/golden-scoring-runs", json={}).json()
    _wait_for_run(client, world.a_project, run["run_id"])
    assert client.get(f"{base}/testcases/golden-dataset-comparison").json()[str(tc.id)]["stale"] is False

    client.put(f"{base}/golden-cases/{case.id}", json={
        "title": "Login works", "steps": ["Open the login page", "Submit"], "expected_result": "Home"})

    assert client.get(f"{base}/testcases/golden-dataset-comparison").json()[str(tc.id)]["stale"] is True


# ---------------------------------------------------------------- promote (AC-14, AC-25)


# covers: AC-14, AC-25
def test_promote_copies_approved_cases_and_skips_the_rest(world, client, golden):
    approved = _approved()
    pending = _test_case(title="Not yet")
    golden.use([approved, pending])

    response = client.post(f"{_base(world.a_project)}/golden-cases/promote",
                           json={"test_case_ids": [str(approved.id), str(pending.id)]})

    assert response.status_code == 200
    body = response.json()
    assert body["promoted"] == 1 and body["refreshed"] == 0
    assert body["skipped"] == [{"test_case_id": str(pending.id), "reason": "not approved"}]
    [copy] = golden.repo.list_cases(world.a_project)
    assert copy.source == GoldenSource.PROMOTE
    assert copy.ref_id == "US01-TC01" and copy.source_ref == "US01-TC01"
    assert copy.source_test_case_id == approved.id
    assert copy.title == approved.title and copy.steps == approved.steps
    assert golden.audits == [(world.a_project, "PROMOTE", "GOLDEN_DATASET",
                              {"promoted": 1, "refreshed": 0, "skipped": 1})]


# covers: AC-14
def test_promote_uses_a_gd_id_when_the_ref_id_is_taken(world, client, golden):
    approved = _approved(ref="G1")
    golden.use([approved])
    _add(golden.repo, world.a_project, ref="G1", title="Something else")

    client.post(f"{_base(world.a_project)}/golden-cases/promote", json={"test_case_ids": [str(approved.id)]})

    refs = sorted(case.ref_id for case in golden.repo.list_cases(world.a_project))
    assert refs == ["G1", "GD-001"]


# covers: AC-14
def test_promoting_again_refreshes_the_copy_and_later_edits_do_not_change_it(world, client, golden):
    approved = _approved()
    golden.use([approved])
    base = _base(world.a_project)
    client.post(f"{base}/golden-cases/promote", json={"test_case_ids": [str(approved.id)]})

    approved.title = "Login works, edited"
    [frozen] = golden.repo.list_cases(world.a_project)
    assert frozen.title == "Login works"

    again = client.post(f"{base}/golden-cases/promote", json={"test_case_ids": [str(approved.id)]}).json()

    assert again["promoted"] == 0 and again["refreshed"] == 1
    [refreshed] = golden.repo.list_cases(world.a_project)
    assert refreshed.id == frozen.id and refreshed.title == "Login works, edited"


# covers: AC-1, AC-14
def test_promoting_a_test_case_of_another_project_answers_404(world, client, golden):
    golden.use([_approved()])

    response = client.post(f"{_base(world.a_project)}/golden-cases/promote",
                           json={"test_case_ids": [str(uuid4())]})

    assert response.status_code == 404
    assert golden.repo.list_cases(world.a_project) == []
    assert golden.audits == []


# covers: AC-11, AC-14
def test_a_promote_past_the_cap_answers_422_and_saves_nothing(world, client, golden, monkeypatch):
    from backend.services.golden_dataset_service import GoldenLimits

    approved = _approved()
    golden.use([approved])
    _add(golden.repo, world.a_project)
    monkeypatch.setattr(GoldenLimits, "from_settings", classmethod(lambda cls: cls(max_cases=1)))

    response = client.post(f"{_base(world.a_project)}/golden-cases/promote",
                           json={"test_case_ids": [str(approved.id)]})

    assert response.status_code == 422
    assert len(golden.repo.list_cases(world.a_project)) == 1


# covers: AC-14, AC-17
def test_a_promoted_case_is_not_judged_against_its_own_copy(world, client, golden):
    approved = _approved()
    golden.use([approved])
    base = _base(world.a_project)
    client.post(f"{base}/golden-cases/promote", json={"test_case_ids": [str(approved.id)]})

    run = client.post(f"{base}/golden-scoring-runs", json={}).json()
    _wait_for_run(client, world.a_project, run["run_id"])

    row = client.get(f"{base}/testcases/golden-dataset-comparison").json()[str(approved.id)]
    assert row["verdict"] == "no_match" and row["golden_test_case"] is None


# covers: AC-23
def test_hand_edit_and_promote_permissions_by_role(world, client, golden, sign_in):
    approved = _approved()
    golden.use([approved])
    case = _add(golden.repo, world.a_project)
    base = _base(world.a_project)
    payload = {"title": "T", "steps": ["S"], "expected_result": "E"}

    stakeholder = sign_in("Stakeholder", projects=[world.a_project]).headers
    assert client.get(f"{base}/golden-cases/template.csv", headers=stakeholder).status_code == 200
    assert client.post(f"{base}/golden-cases", headers=stakeholder, json=payload).status_code == 403
    assert client.put(f"{base}/golden-cases/{case.id}", headers=stakeholder, json=payload).status_code == 403
    assert client.post(f"{base}/golden-cases/promote", headers=stakeholder,
                       json={"test_case_ids": [str(approved.id)]}).status_code == 403

    tester = sign_in("Tester", projects=[world.a_project]).headers
    assert client.post(f"{base}/golden-cases", headers=tester, json=payload).status_code == 201
    assert client.put(f"{base}/golden-cases/{case.id}", headers=tester, json=payload).status_code == 200
    # A Tester has no GoldenDataset.delete.
    assert client.delete(f"{base}/golden-cases/{case.id}", headers=tester).status_code == 403
    assert client.delete(f"{base}/golden-cases?confirm=true", headers=tester).status_code == 403
