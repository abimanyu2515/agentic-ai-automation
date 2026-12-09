"""Cutover (spec nextjs-frontend, task 14, AC-22): FastAPI serves no UI.

Port 8000 redirects `/` to the app, keeping the query, and answers 404 for every
other path outside `/api` and the API docs."""

import pytest
from fastapi.testclient import TestClient

from backend.config.settings import get_settings
from backend.main import app


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(get_settings().playwright, "workspace_url", "http://localhost:3000/")
    return TestClient(app)


def test_the_root_redirects_to_the_app(client):
    response = client.get("/", follow_redirects=False)
    assert response.status_code == 307
    assert response.headers["location"] == "http://localhost:3000/"


def test_the_redirect_keeps_the_query_for_old_workspace_links(client):
    response = client.get("/?project_id=p1&test_case_ids=a,b", follow_redirects=False)
    assert response.headers["location"] == "http://localhost:3000/?project_id=p1&test_case_ids=a,b"


def test_the_redirect_follows_the_configured_app_address(client, monkeypatch):
    monkeypatch.setattr(get_settings().playwright, "workspace_url", "http://app.example.test:4000")
    assert client.get("/", follow_redirects=False).headers["location"] == "http://app.example.test:4000/"


@pytest.mark.parametrize("path", [
    "/index.html", "/js/app.js", "/js/api.js", "/css/styles.css", "/.env.local", "/package.json", "/artifacts/",
    "/executions",
])
def test_old_ui_files_are_gone(client, path):
    assert client.get(path, follow_redirects=False).status_code == 404


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_the_api_docs_still_answer(client, path):
    assert client.get(path).status_code == 200


def test_the_redirect_is_not_in_the_api_schema(client):
    assert "/" not in client.get("/openapi.json").json()["paths"]
