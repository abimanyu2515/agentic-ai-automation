"""The golden dataset comparison read route.

Regression: the route was missing, so the path fell through to
GET /testcases/{test_case_id} and failed UUID parsing with 422."""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

import backend.dependencies.auth_dependencies as auth_module
import backend.main as main_module
from backend.main import app
from backend.models.test_case import TestCase
from backend.services.golden_dataset_service import GoldenDatasetService
from backend.tests.test_route_permissions import world  # noqa: F401  (fixture)


def _url(project_id):
    return f"/api/v1/projects/{project_id}/testcases/golden-dataset-comparison"


def _test_case(ref_id="US01-TC01", title="Login works", steps=("Open the login page",)):
    return TestCase(
        scenario_id=uuid4(),
        test_case_ref_id=ref_id,
        title=title,
        steps=list(steps),
        expected_result="The dashboard is shown",
    )


class _Golden:
    def compare_test_case(self, test_case):
        return {"match_found": True, "similarity_percentage": 91.0, "ref": test_case["test_case_ref_id"]}


class _Projects:
    def __init__(self, test_cases):
        self.test_cases = test_cases
        self.asked_for = []

    def get_test_cases_for_project(self, project_id):
        self.asked_for.append(project_id)
        return self.test_cases


@pytest.fixture
def client():
    return TestClient(app)


def test_comparison_path_is_not_read_as_a_test_case_id(world, client, monkeypatch):
    tc = _test_case()
    monkeypatch.setattr(main_module, "project_service", _Projects([tc]))
    monkeypatch.setattr(main_module, "get_golden_dataset_service", lambda: _Golden())

    response = client.get(_url(world.a_project))

    assert response.status_code == 200
    assert response.json() == {
        str(tc.id): {"match_found": True, "similarity_percentage": 91.0, "ref": "US01-TC01"}
    }


def test_only_the_requested_projects_test_cases_are_compared(world, client, monkeypatch):
    projects = _Projects([])
    monkeypatch.setattr(main_module, "project_service", projects)
    monkeypatch.setattr(main_module, "get_golden_dataset_service", lambda: _Golden())

    client.get(_url(world.a_project))

    assert projects.asked_for == [world.a_project]


def test_a_project_without_test_cases_gets_an_empty_map(world, client, monkeypatch):
    monkeypatch.setattr(main_module, "project_service", _Projects([]))
    monkeypatch.setattr(main_module, "get_golden_dataset_service", lambda: _Golden())

    response = client.get(_url(world.a_project))

    assert response.status_code == 200
    assert response.json() == {}


def test_the_real_service_scores_each_test_case_by_its_id(world, client, monkeypatch, tmp_path):
    golden = GoldenDatasetService(str(tmp_path / "missing.pdf"))
    golden._extract_test_cases(
        "TC-1 To verify login works. 1. Open the login page. The dashboard should be displayed."
    )
    matching = _test_case(ref_id="TC-1", title="To verify login works", steps=["1. Open the login page."])
    unrelated = _test_case(ref_id=None, title="Zzz")
    monkeypatch.setattr(main_module, "project_service", _Projects([matching, unrelated]))
    monkeypatch.setattr(main_module, "get_golden_dataset_service", lambda: golden)

    body = client.get(_url(world.a_project)).json()

    assert body[str(matching.id)]["match_found"] is True
    assert body[str(matching.id)]["golden_test_case"]["ref_id"] == "TC-1"
    assert body[str(unrelated.id)]["match_found"] is False


def test_an_unknown_project_is_not_found(world, client, monkeypatch):
    monkeypatch.setattr(main_module, "project_service", _Projects([_test_case()]))
    monkeypatch.setattr(main_module, "get_golden_dataset_service", lambda: _Golden())

    assert client.get(_url(uuid4())).status_code == 404


def test_a_read_without_login_is_refused(world, client, monkeypatch):
    monkeypatch.setattr(auth_module, "is_running_tests", lambda: False)

    assert client.get(_url(world.a_project)).status_code == 401


def test_a_user_of_another_project_is_refused(world, client, sign_in, monkeypatch):
    monkeypatch.setattr(main_module, "project_service", _Projects([_test_case()]))
    monkeypatch.setattr(main_module, "get_golden_dataset_service", lambda: _Golden())
    outsider = sign_in("Tester", projects=[world.b_project])

    response = client.get(_url(world.a_project), headers=outsider.headers)

    assert response.status_code == 403
    assert "similarity_percentage" not in response.text


def test_a_member_of_the_project_can_read_it(world, client, sign_in, monkeypatch):
    monkeypatch.setattr(main_module, "project_service", _Projects([_test_case()]))
    monkeypatch.setattr(main_module, "get_golden_dataset_service", lambda: _Golden())
    member = sign_in("Tester", projects=[world.a_project])

    assert client.get(_url(world.a_project), headers=member.headers).status_code == 200
