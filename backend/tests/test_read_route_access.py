"""Login and project access on read routes (spec 0020).

Builds on the spec 0009 grid: two projects, A and B, each with a requirement,
scenario, test case, failed execution, and release. Users come from the
`sign_in` fixture (real tokens, seeded roles). Tests that need "no login" turn
off the pytest login bypass, as test_route_permissions.py does."""

import logging
from uuid import uuid4

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

import backend.dependencies.auth_dependencies as auth_module
import backend.main as main_module
from backend.main import app
from backend.models.token_usage import TokenUsageRecord
from backend.tests.test_route_permissions import full, world  # noqa: F401  (fixtures)


@pytest.fixture
def client():
    return TestClient(app)


def _refusals(caplog):
    return [r.getMessage() for r in caplog.records if r.getMessage().startswith("Request refused")]


# ---------------------------------------------------------------- AC-1, AC-13, AC-14


# covers: AC-1, AC-14
def test_every_get_route_needs_a_login_or_a_secret(client, monkeypatch):
    monkeypatch.setattr(auth_module, "is_running_tests", lambda: False)
    monkeypatch.setattr(main_module.get_settings().chat, "enabled", True)

    wrong = []
    for route in app.routes:
        if not isinstance(route, APIRoute) or "GET" not in route.methods:
            continue
        url = route.path
        for name in route.param_convertors:
            url = url.replace("{" + name + "}", str(uuid4()))
        # Routes that take project_id from the query get one too.
        status_code = client.get(url, params={"project_id": str(uuid4())}).status_code
        if status_code != 401:
            wrong.append((route.path, status_code))
    assert wrong == []


# ------------------------------------------- a missing or malformed project_id
# workspace_or_project_permission once typed `project_id`, so FastAPI answered
# 422 for a bad ID before the login was checked, and an anonymous caller never
# saw the 401. These pin the order: login first, then the ID.

# The five read routes that use workspace_or_project_permission.
_WORKSPACE_OR_USER_PATH_ROUTES = [
    "/api/v1/projects/{project_id}/testcases",
    "/api/v1/projects/{project_id}/executions",
    "/api/v1/projects/{project_id}/accessibility/gate",
    "/api/v1/projects/{project_id}/visual/gate",
]
_WORKSPACE_URL = "/api/v1/playwright/workspace"


# covers: AC-1
def test_every_get_route_needs_a_login_even_with_a_malformed_project_id_in_the_path(client, monkeypatch):
    monkeypatch.setattr(auth_module, "is_running_tests", lambda: False)
    monkeypatch.setattr(main_module.get_settings().chat, "enabled", True)

    wrong = []
    for route in app.routes:
        if not isinstance(route, APIRoute) or "GET" not in route.methods:
            continue
        url = route.path
        for name in route.param_convertors:
            value = "not-a-uuid" if name == "project_id" else str(uuid4())
            url = url.replace("{" + name + "}", value)
        status_code = client.get(url).status_code
        if status_code != 401:
            wrong.append((route.path, status_code))
    assert wrong == []


# covers: AC-1
@pytest.mark.parametrize("query", [{}, {"project_id": ""}, {"project_id": "not-a-uuid"}],
                         ids=["missing", "empty", "malformed"])
def test_the_workspace_route_needs_a_login_before_it_checks_the_query_project_id(client, monkeypatch, query):
    monkeypatch.setattr(auth_module, "is_running_tests", lambda: False)

    response = client.get(_WORKSPACE_URL, params={**query, "test_case_id": str(uuid4())})

    assert response.status_code == 401


# covers: AC-1, AC-8
@pytest.mark.parametrize("query", [{}, {"project_id": "not-a-uuid"}], ids=["missing", "malformed"])
def test_a_wrong_secret_with_a_bad_project_id_is_401_not_422(client, monkeypatch, query):
    monkeypatch.setattr(auth_module, "is_running_tests", lambda: False)

    response = client.get(_WORKSPACE_URL, params={**query, "test_case_id": str(uuid4())},
                          headers={"X-Webhook-Secret": "wrong"})

    assert response.status_code == 401


@pytest.mark.parametrize("query", [{}, {"project_id": ""}, {"project_id": "not-a-uuid"}],
                         ids=["missing", "empty", "malformed"])
def test_a_signed_in_reader_with_a_bad_query_project_id_gets_422(client, full, sign_in, query):
    tester = sign_in("Tester", projects=[full.a_project])

    response = client.get(_WORKSPACE_URL, params={**query, "test_case_id": str(full.a_case)}, headers=tester.headers)

    assert response.status_code == 422


@pytest.mark.parametrize("path", _WORKSPACE_OR_USER_PATH_ROUTES)
def test_a_signed_in_reader_with_a_malformed_path_project_id_gets_422(client, full, sign_in, path):
    tester = sign_in("Tester", projects=[full.a_project])

    response = client.get(path.format(project_id="not-a-uuid"), headers=tester.headers)

    assert response.status_code == 422


# covers: AC-8. The secret skips the dependency's own parsing, so the route's
# typed project_id must still refuse a bad ID.
@pytest.mark.parametrize("path", _WORKSPACE_OR_USER_PATH_ROUTES)
def test_the_workspace_secret_with_a_malformed_path_project_id_gets_422(client, webhook_headers, path):
    response = client.get(path.format(project_id="not-a-uuid"), headers=webhook_headers())

    assert response.status_code == 422


def test_the_workspace_secret_with_a_malformed_query_project_id_gets_422(client, webhook_headers):
    response = client.get(_WORKSPACE_URL, params={"project_id": "not-a-uuid", "test_case_id": str(uuid4())},
                          headers=webhook_headers())

    assert response.status_code == 422


# covers: AC-2. Access is checked on the project the route serves (the path),
# so a query project_id the caller can read must not unlock another project.
@pytest.mark.parametrize("path", _WORKSPACE_OR_USER_PATH_ROUTES[:2])
def test_a_query_project_id_cannot_override_the_path_project(client, full, sign_in, path):
    tester = sign_in("Tester", projects=[full.a_project])

    response = client.get(path.format(project_id=full.b_project), params={"project_id": str(full.a_project)},
                          headers=tester.headers)

    assert response.status_code == 403


# covers: AC-13
def test_a_read_without_login_logs_no_login(client, full, monkeypatch, caplog):
    monkeypatch.setattr(auth_module, "is_running_tests", lambda: False)

    with caplog.at_level(logging.WARNING, logger="backend.dependencies.auth_dependencies"):
        response = client.get(f"/api/v1/projects/{full.a_project}/requirements?token=abc")

    assert response.status_code == 401
    lines = _refusals(caplog)
    assert len(lines) == 1
    assert "reason=no_login" in lines[0] and "user_id=-" in lines[0]
    assert "method=GET" in lines[0]
    assert f"path=/api/v1/projects/{full.a_project}/requirements " in lines[0]
    assert "abc" not in lines[0]


# covers: AC-13
def test_a_read_outside_the_project_logs_no_project_access(client, full, sign_in, caplog):
    tester = sign_in("Tester", projects=[full.b_project])

    with caplog.at_level(logging.WARNING, logger="backend.dependencies.auth_dependencies"):
        response = client.get(f"/api/v1/projects/{full.a_project}/requirements", headers=tester.headers)

    assert response.status_code == 403
    lines = _refusals(caplog)
    assert len(lines) == 1
    assert "reason=no_project_access" in lines[0]
    assert "module=Requirements action=view" in lines[0]


# ---------------------------------------------------------------- AC-2, AC-3


def _project_reads(project, case, execution):
    base = f"/api/v1/projects/{project}"
    return [
        base,
        f"{base}/dashboard-metrics",
        f"{base}/requirements",
        f"{base}/scenarios",
        f"{base}/testcases",
        f"{base}/testcases/{case}",
        f"{base}/testcases/script-heals",
        f"{base}/releases",
        f"{base}/cycles",
        f"{base}/executions",
        f"{base}/executions/{execution}",
        f"{base}/traces",
        f"{base}/object-repository/permissions",
        f"{base}/object-repository/pages",
        f"{base}/object-repository/heals",
    ]


# covers: AC-2 (happy path)
def test_a_tester_reads_their_own_project(client, full, sign_in):
    tester = sign_in("Tester", projects=[full.a_project])

    wrong = []
    for url in _project_reads(full.a_project, full.a_case, full.a_execution):
        status_code = client.get(url, headers=tester.headers).status_code
        if status_code != 200:
            wrong.append((url, status_code))
    assert wrong == []


# covers: AC-2
def test_a_tester_of_project_b_gets_403_on_every_project_a_read(client, full, sign_in):
    tester = sign_in("Tester", projects=[full.b_project])

    wrong = []
    for url in _project_reads(full.a_project, full.a_case, full.a_execution):
        status_code = client.get(url, headers=tester.headers).status_code
        if status_code != 403:
            wrong.append((url, status_code))
    assert wrong == []


# covers: AC-2
def test_a_missing_project_is_404(client, full, sign_in):
    admin = sign_in("Admin")

    assert client.get(f"/api/v1/projects/{uuid4()}", headers=admin.headers).status_code == 404
    assert client.get(f"/api/v1/projects/{uuid4()}/requirements", headers=admin.headers).status_code == 404


# covers: AC-2, AC-12 (the seeded Stakeholder has no Scenarios.view or TestCases.view)
def test_a_stakeholder_gets_403_with_the_permission_message(client, full, sign_in):
    stakeholder = sign_in("Stakeholder", projects=[full.a_project])

    scenarios = client.get(f"/api/v1/projects/{full.a_project}/scenarios", headers=stakeholder.headers)
    executions = client.get(f"/api/v1/projects/{full.a_project}/executions", headers=stakeholder.headers)

    assert scenarios.status_code == 403
    assert scenarios.json()["detail"] == (
        "Access Denied: Role 'Stakeholder' does not have 'view' permission for 'Scenarios'"
    )
    assert executions.status_code == 200


# covers: AC-3
@pytest.mark.parametrize(
    "path",
    [
        "testcases/{b_case}",
        "executions/{b_execution}",
        "executions/{b_execution}/pdf",
        "executions/{b_execution}/html",
        "executions/{b_execution}/junit",
        "executions/{b_execution}/video",
        "executions/{b_execution}/screenshot/shot.png",
    ],
)
def test_a_record_from_another_project_is_404(client, full, sign_in, path):
    tester = sign_in("Tester", projects=[full.a_project])
    url = f"/api/v1/projects/{full.a_project}/" + path.format(b_case=full.b_case, b_execution=full.b_execution)

    response = client.get(url, headers=tester.headers)

    assert response.status_code == 404


# covers: AC-3
def test_a_foreign_test_case_stream_is_404_before_streaming(client, full, sign_in):
    tester = sign_in("Tester", projects=[full.a_project])

    response = client.get(
        f"/api/v1/projects/{full.a_project}/testcases/{full.b_case}/execution-stream", headers=tester.headers
    )

    assert response.status_code == 404
    assert "text/event-stream" not in response.headers.get("content-type", "")


# covers: AC-10
def test_streams_refuse_an_outsider_with_a_plain_403(client, full, sign_in):
    tester = sign_in("Tester", projects=[full.b_project])

    single = client.get(
        f"/api/v1/projects/{full.a_project}/testcases/{full.a_case}/execution-stream", headers=tester.headers
    )
    batch = client.get(f"/api/v1/projects/{full.a_project}/batches/{uuid4()}/stream", headers=tester.headers)

    assert single.status_code == 403
    assert batch.status_code == 403


# ---------------------------------------------------------------- AC-4


# covers: AC-4
def test_routes_without_a_path_project_refuse_an_outsider(client, full, sign_in):
    tester = sign_in("Tester", projects=[full.b_project])

    for url in (
        f"/api/v1/scenarios/{full.a_scenario}/notes",
        f"/api/v1/testcases/{full.a_case}/notes",
        f"/api/v1/releases/{full.a_release}/cycles",
        f"/api/v1/executions/{full.a_execution}",
        f"/api/artifacts/{full.a_execution}/screenshots/shot.png",
    ):
        assert client.get(url, headers=tester.headers).status_code == 403, url


# covers: AC-4
def test_routes_without_a_path_project_serve_a_member(client, full, sign_in):
    tester = sign_in("Tester", projects=[full.a_project])

    for url in (
        f"/api/v1/scenarios/{full.a_scenario}/notes",
        f"/api/v1/testcases/{full.a_case}/notes",
        f"/api/v1/releases/{full.a_release}/cycles",
        f"/api/v1/executions/{full.a_execution}",
    ):
        assert client.get(url, headers=tester.headers).status_code == 200, url


# covers: AC-4
def test_routes_without_a_path_project_return_404_for_a_missing_record(client, full, sign_in):
    admin = sign_in("Admin")

    for url in (
        f"/api/v1/scenarios/{uuid4()}/notes",
        f"/api/v1/testcases/{uuid4()}/notes",
        f"/api/v1/releases/{uuid4()}/cycles",
        f"/api/v1/executions/{uuid4()}",
        f"/api/artifacts/{uuid4()}/screenshots/shot.png",
    ):
        assert client.get(url, headers=admin.headers).status_code == 404, url


# ---------------------------------------------------------------- AC-5, AC-6


# covers: AC-5
def test_project_list_and_totals_hold_only_accessible_projects(client, full, sign_in):
    tester = sign_in("Tester", projects=[full.a_project])
    admin = sign_in("Admin")

    mine = client.get("/api/v1/projects", headers=tester.headers).json()
    everything = client.get("/api/v1/projects", headers=admin.headers).json()
    my_totals = client.get("/api/v1/dashboard/all-metrics", headers=tester.headers).json()
    all_totals = client.get("/api/v1/dashboard/all-metrics", headers=admin.headers).json()

    assert [p["id"] for p in mine] == [str(full.a_project)]
    assert {str(full.a_project), str(full.b_project)} <= {p["id"] for p in everything}
    assert my_totals["totalReqs"] == 1
    assert all_totals["totalReqs"] >= 2


# covers: AC-5
def test_an_owned_project_is_listed_without_an_assignment(client, full, sign_in):
    owner = sign_in("Tester")
    owned = full.repo.create_project(
        name="Owned", description="d", target_url="https://owned.example.com", owner_id=owner.id
    )

    listed = client.get("/api/v1/projects", headers=owner.headers).json()

    assert [p["id"] for p in listed] == [str(owned.id)]


# covers: AC-6
def test_token_usage_is_limited_to_accessible_projects(client, full, sign_in, token_usage_service):
    def record(project_id):
        return TokenUsageRecord(
            agent="scenario_agent", role="analysis", provider="openai", model="m", project_id=project_id,
            prompt_tokens=1, completion_tokens=1, total_tokens=2, cost_usd=0.01,
        )

    token_usage_service.store.add_many([record(full.a_project), record(full.b_project), record(None)])
    manager = sign_in("Project Manager", projects=[full.a_project])
    admin = sign_in("Admin")

    mine = client.get("/api/v1/token-usage/calls", headers=manager.headers).json()
    everything = client.get("/api/v1/token-usage/calls", headers=admin.headers).json()
    summary = client.get("/api/v1/token-usage/summary", headers=manager.headers).json()
    foreign = client.get(
        "/api/v1/token-usage/summary", params={"project_id": str(full.b_project)}, headers=manager.headers
    )

    assert mine["total"] == 1 and mine["items"][0]["project_id"] == str(full.a_project)
    assert everything["total"] == 3
    assert summary["calls"] == 1
    assert foreign.status_code == 403


# covers: AC-6 (permission before project access, spec 0009 AC-5)
@pytest.mark.parametrize("which", ["real", "unknown"])
def test_token_usage_checks_the_permission_before_the_project(client, full, sign_in, which):
    tester = sign_in("Tester")  # the seeded Tester has no TokenUsage.view
    project_id = full.b_project if which == "real" else uuid4()

    response = client.get("/api/v1/token-usage/summary", params={"project_id": str(project_id)}, headers=tester.headers)

    # Same answer whether the project exists or not, so IDs cannot be probed.
    assert response.status_code == 403
    assert "permission for 'TokenUsage'" in response.json()["detail"]


# Read routes under /token-usage that return no usage rows, so they need no project scope.
TOKEN_USAGE_GLOBAL_READS = {"/api/v1/token-usage/pricing", "/api/v1/token-usage/settings"}


def _depends_on(dependant, target) -> bool:
    return any(dep.call is target or _depends_on(dep, target) for dep in dependant.dependencies)


# covers: AC-6
def test_every_token_usage_read_is_scoped_by_token_usage_filters():
    """Scoping lives only in token_usage_filters. A new usage route that builds
    TokenUsageFilters by hand would show a non admin every project's usage."""
    unscoped = sorted(
        route.path
        for route in app.routes
        if isinstance(route, APIRoute)
        and "GET" in route.methods
        and route.path.startswith("/api/v1/token-usage/")
        and route.path not in TOKEN_USAGE_GLOBAL_READS
        and not _depends_on(route.dependant, main_module.token_usage_filters)
    )

    assert unscoped == [], (
        f"These token usage reads skip token_usage_filters, so they are not limited to the caller's projects: "
        f"{unscoped}. Depend on token_usage_filters, or add the path to TOKEN_USAGE_GLOBAL_READS if it returns no usage rows."
    )


# ---------------------------------------------------------------- AC-7, AC-8


# covers: AC-7
@pytest.mark.parametrize("url", ["/api/v1/settings", "/api/v1/external-tools", "/api/v1/object-repository/harvest-settings"])
def test_global_settings_need_settings_view(client, sign_in, url):
    tester = sign_in("Tester")
    manager = sign_in("Project Manager")

    refused = client.get(url, headers=tester.headers)

    assert refused.status_code == 403
    assert "'view' permission for 'Settings'" in refused.json()["detail"]
    assert client.get(url, headers=manager.headers).status_code != 403


# covers: AC-8
@pytest.mark.parametrize("url", ["/api/v1/settings", "/api/v1/object-repository/harvest-settings", "/api/v1/projects"])
def test_the_workspace_secret_reads_global_routes(client, url, webhook_headers):
    assert client.get(url, headers=webhook_headers()).status_code == 200


# covers: AC-8, AC-13
def test_a_wrong_secret_is_401_and_logs_bad_secret(client, full, monkeypatch, caplog):
    monkeypatch.setattr(auth_module, "is_running_tests", lambda: False)

    with caplog.at_level(logging.WARNING, logger="backend.dependencies.auth_dependencies"):
        response = client.get(f"/api/v1/projects/{full.a_project}/testcases", headers={"X-Webhook-Secret": "wrong"})

    assert response.status_code == 401
    lines = _refusals(caplog)
    assert len(lines) == 1 and "reason=bad_secret" in lines[0]
    assert "wrong" not in lines[0]


# covers: AC-8
def test_the_workspace_secret_reads_project_routes(client, full, webhook_headers):
    headers = webhook_headers()

    cases = client.get(f"/api/v1/projects/{full.a_project}/testcases", headers=headers)
    runs = client.get(f"/api/v1/projects/{full.a_project}/executions", headers=headers)
    run = client.get(f"/api/v1/executions/{full.a_execution}", headers=headers)

    assert cases.status_code == 200 and [c["id"] for c in cases.json()] == [str(full.a_case)]
    assert runs.status_code == 200
    assert run.status_code == 200 and run.json()["project_id"] == str(full.a_project)
    assert run.json()["id"] == str(full.a_execution)


# covers: AC-3, AC-8
def test_the_workspace_skips_foreign_ids_in_a_list_and_refuses_a_single_one(client, full, webhook_headers):
    headers = webhook_headers()
    url = "/api/v1/playwright/workspace"

    bulk = client.get(url, params={
        "project_id": str(full.a_project), "test_case_ids": f"{full.a_case},{full.b_case},{uuid4()}",
    }, headers=headers)
    single = client.get(url, params={"project_id": str(full.a_project), "test_case_id": str(full.b_case)}, headers=headers)
    own = client.get(url, params={"project_id": str(full.a_project), "test_case_id": str(full.a_case)}, headers=headers)

    assert bulk.status_code == 200
    assert [c["id"] for c in bulk.json()["test_cases"]] == [str(full.a_case)]
    assert single.status_code == 404
    assert own.status_code == 200


# covers: AC-2 (the workspace route reads project_id from the query)
def test_the_workspace_route_checks_the_query_project_for_a_user(client, full, sign_in):
    tester = sign_in("Tester", projects=[full.b_project])

    response = client.get(
        "/api/v1/playwright/workspace",
        params={"project_id": str(full.a_project), "test_case_id": str(full.a_case)},
        headers=tester.headers,
    )

    assert response.status_code == 403


# ---------------------------------------------------------------- AC-9, artifacts


@pytest.fixture
def screenshot(full, offline_public_artifacts):
    folder = offline_public_artifacts / str(full.a_execution) / "screenshots"
    folder.mkdir(parents=True)
    (folder / "shot.png").write_bytes(b"png")
    return f"/api/v1/projects/{full.a_project}/executions/{full.a_execution}/screenshots/shot.png"


# covers: AC-9
def test_the_login_cookie_reads_an_artifact_without_a_bearer_header(client, full, sign_in, screenshot, monkeypatch):
    monkeypatch.setattr(auth_module, "is_running_tests", lambda: False)
    tester = sign_in("Tester", projects=[full.a_project])
    token = tester.headers["Authorization"].split()[1]

    client.cookies.set(auth_module.ACCESS_COOKIE, token)
    response = client.get(screenshot)

    assert response.status_code == 200
    assert response.content == b"png"
    assert response.headers["X-Frame-Options"] == "DENY"


# covers: AC-9
def test_a_bad_bearer_token_never_falls_back_to_the_cookie(client, full, sign_in, screenshot):
    tester = sign_in("Tester", projects=[full.a_project])
    token = tester.headers["Authorization"].split()[1]

    client.cookies.set(auth_module.ACCESS_COOKIE, token)
    response = client.get(screenshot, headers={"Authorization": "Bearer not-a-token"})

    assert response.status_code == 401


# covers: AC-4, AC-9
def test_the_artifact_alias_serves_a_member(client, full, sign_in, screenshot):
    tester = sign_in("Tester", projects=[full.a_project])

    response = client.get(f"/api/artifacts/{full.a_execution}/screenshots/shot.png", headers=tester.headers)

    assert response.status_code == 200
    assert response.headers["X-Frame-Options"] == "DENY"


# covers: AC-12 (a role without Settings.view still learns whether chat is on)
@pytest.mark.parametrize("enabled", [True, False])
def test_auth_me_reports_chat_enabled_to_any_role(client, sign_in, monkeypatch, enabled):
    monkeypatch.setattr(main_module.get_settings().chat, "enabled", enabled)
    tester = sign_in("Tester")

    me = client.get("/api/v1/auth/me", headers=tester.headers)

    assert me.status_code == 200
    assert me.json()["chat_enabled"] is enabled


# covers: AC-12 (a role without Settings.view still opens the configured workspace)
def test_auth_me_reports_the_workspace_url_to_any_role(client, sign_in, monkeypatch):
    monkeypatch.setattr(main_module.get_settings().playwright, "workspace_url", "http://127.0.0.1:3100")
    tester = sign_in("Tester")

    me = client.get("/api/v1/auth/me", headers=tester.headers)

    assert me.status_code == 200
    assert me.json()["workspace_url"] == "http://127.0.0.1:3100"
