"""Reset demo data keeps what must survive it (spec 0014, AC-3)."""

import json

import pytest

from backend.services import artifact_manager, playwright_runner


@pytest.fixture
def roots(tmp_path, monkeypatch, offline_public_artifacts):
    runs = tmp_path / "artifacts"
    monkeypatch.setattr(playwright_runner, "ARTIFACTS_ROOT", runs)
    for name in ("visual", "sessions", ".validation", "kept-case", "old-case"):
        (runs / name).mkdir(parents=True)
    for name in ("default", "kept-run", "workspace-run", "old-run"):
        (offline_public_artifacts / name).mkdir(parents=True)
    return runs, offline_public_artifacts


def _names(root):
    return {path.name for path in root.iterdir() if path.is_dir()}


def test_orphans_go_and_baselines_sessions_and_tracked_runs_stay(roots):
    runs, public = roots
    (public / "active_executions.json").write_text(json.dumps({"workspace-run": {}}), encoding="utf-8")

    artifact_manager.remove_orphaned_run_folders({"kept-run"}, {"kept-case"})

    assert _names(runs) == {"visual", "sessions", ".validation", "kept-case"}
    assert _names(public) == {"default", "kept-run", "workspace-run"}


def test_no_evidence_is_removed_when_the_workspace_list_is_unreadable(roots):
    _, public = roots
    (public / "active_executions.json").write_text("{half writ", encoding="utf-8")

    artifact_manager.remove_orphaned_run_folders(set(), set())

    assert _names(public) == {"default", "kept-run", "workspace-run", "old-run"}
