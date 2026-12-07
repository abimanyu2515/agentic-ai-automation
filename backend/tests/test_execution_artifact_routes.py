"""Execution artifact routes serve only the run's own saved files."""
from types import SimpleNamespace
from urllib.parse import quote
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from backend import main
from backend.services import playwright_runner

client = TestClient(main.app)

KINDS = ["screenshot", "video", "trace"]
NAME_ROUTES = [
    "/api/v1/projects/{project}/executions/{execution}/screenshot/{name}",
    "/api/v1/projects/{project}/executions/{execution}/screenshots/{name}",
    "/api/artifacts/{execution}/screenshot/{name}",
    "/api/artifacts/{execution}/screenshots/{name}",
]


@pytest.fixture
def world(tmp_path, monkeypatch, offline_public_artifacts):
    """One saved execution, the two artifact folders, and a secret outside them."""
    runner_root = tmp_path / "artifacts"
    runner_root.mkdir()
    offline_public_artifacts.mkdir()
    monkeypatch.setattr(playwright_runner, "ARTIFACTS_ROOT", runner_root)
    secret = tmp_path / "secret.env"
    secret.write_text("API_KEY=secret")

    # Spec 0020: reads check the project and that the execution is its own,
    # so both exist in an isolated store. The saved paths still come from `result`.
    import backend.repository.project_repository as repo_module
    from backend.models.execution_result import ExecutionResult, ExecutionStatus

    repo = repo_module.JSONProjectRepository(tmp_path / "store.json")
    monkeypatch.setattr(repo_module, "_active_project_repo", repo)
    project_id = repo.create_project(name="Artifacts", description="d", target_url="https://artifacts.example.com").id
    execution = ExecutionResult(test_case_id=uuid4(), status=ExecutionStatus.FAILED)
    repo.save_execution_result(project_id, execution)
    execution_id = execution.id
    result = SimpleNamespace(screenshot_path=None, video_path=None, trace_path=None)
    monkeypatch.setattr(
        main.project_service, "get_execution_result",
        lambda project, execution: result if (project, execution) == (project_id, execution_id) else None,
    )
    return SimpleNamespace(
        project=project_id, execution=execution_id, result=result, secret=secret,
        runner_root=runner_root, public_root=offline_public_artifacts,
        url=lambda kind: f"/api/v1/projects/{project_id}/executions/{execution_id}/{kind}",
    )


def _write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


@pytest.mark.parametrize("root", ["runner_root", "public_root"])
@pytest.mark.parametrize("kind", KINDS)
def test_serves_the_saved_file_from_either_artifact_folder(world, kind, root):
    saved = _write(getattr(world, root) / "run" / f"{kind}.bin", b"saved")
    setattr(world.result, f"{kind}_path", str(saved))

    response = client.get(world.url(kind))

    assert response.status_code == 200
    assert response.content == b"saved"


@pytest.mark.parametrize("kind", KINDS)
def test_path_parameter_is_ignored(world, kind):
    # Nothing saved: the parameter must not supply a file.
    assert client.get(world.url(kind), params={"path": str(world.secret)}).status_code == 404

    # Something saved: the parameter must not replace it.
    saved = _write(world.runner_root / "run" / f"{kind}.bin", b"saved")
    setattr(world.result, f"{kind}_path", str(saved))
    response = client.get(world.url(kind), params={"path": str(world.secret)})
    assert response.status_code == 200
    assert response.content == b"saved"


@pytest.mark.parametrize("kind", KINDS)
def test_unknown_execution_is_404_even_with_a_path(world, kind):
    url = f"/api/v1/projects/{world.project}/executions/{uuid4()}/{kind}"
    assert client.get(url, params={"path": str(world.secret)}).status_code == 404


@pytest.mark.parametrize("kind", KINDS)
def test_saved_path_outside_the_artifact_folders_is_404(world, kind):
    for outside in (world.secret, world.runner_root / ".." / "secret.env"):
        assert outside.exists()
        setattr(world.result, f"{kind}_path", str(outside))
        assert client.get(world.url(kind)).status_code == 404


@pytest.mark.parametrize("kind", KINDS)
def test_missing_file_and_folder_are_404(world, kind):
    for path in (world.runner_root / "gone.bin", world.runner_root):
        setattr(world.result, f"{kind}_path", str(path))
        assert client.get(world.url(kind)).status_code == 404


@pytest.mark.parametrize("route", NAME_ROUTES)
def test_screenshot_by_name(world, route):
    _write(world.public_root / str(world.execution) / "screenshots" / "step 1.png", b"png")
    url = route.format(project=world.project, execution=world.execution, name=quote("step 1.png"))

    response = client.get(url)

    assert response.status_code == 200
    assert response.content == b"png"


@pytest.mark.parametrize("route", NAME_ROUTES)
def test_screenshot_name_cannot_leave_the_folder(world, route):
    folder = world.public_root / str(world.execution) / "screenshots"
    _write(folder / "step.png", b"png")
    # `..\` is one URL segment, so it reaches the route; on Windows it walks up.
    names = ["..\\..\\..\\secret.env", str(world.secret), "bad\x00name.png"]
    for name in names:
        url = route.format(project=world.project, execution=world.execution, name=quote(name, safe=""))
        response = client.get(url)
        assert response.status_code == 404, name
        assert b"API_KEY" not in response.content
