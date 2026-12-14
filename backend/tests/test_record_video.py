"""Video is recorded only for test cases that turn it on."""

from types import SimpleNamespace
from uuid import uuid4

import pytest

from backend.models.batch_context import BatchContext, QueueItem
from backend.models.test_case import EvaluationStatus, TestCase
from backend.services import playwright_runner
from backend.services.approval_service import keep_current_approval
from backend.services.batch_queue_manager import BatchQueueManager
from backend.services.playwright_runner import PlaywrightRunner, PlaywrightRunResult
from backend.tests.test_approval_enforcement import SCRIPT, _case_url, _run_check, client, world  # noqa: F401


def test_video_is_off_until_a_tester_turns_it_on_and_the_approval_stays(client, world, sign_in, webhook_headers):  # noqa: F811
    case, other = world.case(EvaluationStatus.APPROVED), world.case(EvaluationStatus.APPROVED)
    tester = sign_in("Tester", projects=[world.project.id])
    url = _case_url(world, case)
    assert client.get(url, headers=tester.headers).json()["record_video"] is False

    saved = client.put(url, json={"record_video": True}, headers=tester.headers).json()

    assert (saved["record_video"], saved["evaluation_status"], saved["reviewer"]) == (True, "approved", "Earlier Approver")
    assert _run_check(client, world, case, SCRIPT, webhook_headers()).json()["record_video"] is True
    assert _run_check(client, world, other, SCRIPT, webhook_headers()).json()["record_video"] is False
    # An edit that says nothing about video leaves it on.
    assert client.put(url, json={"title": "New title"}, headers=tester.headers).json()["record_video"] is True
    assert client.put(url, json={"record_video": False}, headers=tester.headers).json()["record_video"] is False


def test_a_save_after_long_work_keeps_the_current_setting():
    stale = TestCase(scenario_id=uuid4(), title="t", steps=["s"], expected_result="e")
    current = stale.model_copy(update={"record_video": True})
    keep_current_approval(SimpleNamespace(get_test_case=lambda _id: current), stale)
    assert stale.record_video is True


def test_each_batch_item_carries_its_own_setting(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    recorded = []

    class Runner:
        def run(self, script, run_id, record_video=False, **kwargs):
            recorded.append(record_video)
            return PlaywrightRunResult(status="passed")

    items = [
        QueueItem(task_id=f"T{i}", testcase_id=uuid4(), required_state="LOGIN", playwright_script="x", record_video=on)
        for i, on in enumerate([False, True, False])
    ]
    BatchQueueManager(repo=SimpleNamespace(), runner=Runner()).run_batch(
        BatchContext(batch_id="B", project_id=uuid4(), queue=items)
    )
    assert recorded == [False, True, False]


@pytest.mark.parametrize("options, expected", [({}, "video: 'off'"), ({"record_video": True}, "video: 'on'")])
def test_the_runner_writes_the_setting_to_the_playwright_config(tmp_path, monkeypatch, options, expected):
    monkeypatch.setattr(playwright_runner, "ARTIFACTS_ROOT", tmp_path)
    monkeypatch.setattr(playwright_runner.shutil, "which", lambda _name: "npx")

    def no_process(*args, **kwargs):
        raise RuntimeError("not started")

    monkeypatch.setattr(playwright_runner.subprocess, "Popen", no_process)
    with pytest.raises(RuntimeError, match="not started"):
        PlaywrightRunner(trusted_script=True).run("test('x', async () => {});", "run", headless=True, **options)
    assert expected in (tmp_path / "run" / "playwright.config.ts").read_text(encoding="utf-8")
