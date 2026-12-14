"""
Token Utilization: LLM usage capture, pricing, storage, aggregation and API.
No live LLM: completion is patched to return canned responses with usage.
"""

import contextvars
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from backend.config.settings import LLMConfig
from backend.models.token_usage import TokenUsageFilters, TokenUsageRecord
from backend.repository.token_usage_store import JSONTokenUsageStore
from backend.schemas.token_usage_dto import ModelPriceOverride, TokenUsageSettings
from backend.services.llm import LLMService, LLMServiceError
from backend.services.llm_context import llm_call_context, llm_operation, run_in_context
from backend.services.token_pricing import price_usage, resolve_price

_CONFIG = LLMConfig(provider="openai", model="gpt-4o-mini", api_key="test-key")


def _response(content: str, prompt: int = 100, completion: int = 50):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content), finish_reason="stop")],
        usage=SimpleNamespace(prompt_tokens=prompt, completion_tokens=completion, total_tokens=prompt + completion),
    )


class _Value(BaseModel):
    value: int


def _all(service) -> list[TokenUsageRecord]:
    return service.records(TokenUsageFilters())


def _record(**overrides) -> TokenUsageRecord:
    data = {
        "agent": "scenario_agent", "role": "analysis", "provider": "openai", "model": "gpt-4o-mini",
        "prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150,
        "cost_usd": 0.01, "input_cost_usd": 0.004, "output_cost_usd": 0.006, "priced": True,
        "price_source": "litellm", "latency_ms": 200,
    }
    data.update(overrides)
    return TokenUsageRecord(**data)


# ── capture in LLMService ──────────────────────────────────────────────────

def test_generate_records_tokens_cost_and_agent(token_usage_service):
    service = LLMService(config=_CONFIG, agent="scenario_agent")
    with patch("backend.services.llm.completion", return_value=_response("hi", 1000, 500)):
        assert service.generate(system="s", user="u") == "hi"

    [record] = _all(token_usage_service)
    assert record.agent == "scenario_agent"
    assert record.provider == "openai" and record.model == "gpt-4o-mini"
    assert (record.prompt_tokens, record.completion_tokens, record.total_tokens) == (1000, 500, 1500)
    assert record.status == "success" and record.priced and record.price_source == "litellm"
    assert record.cost_usd == pytest.approx(record.input_cost_usd + record.output_cost_usd)
    assert record.cost_usd > 0


def test_each_structured_retry_is_recorded_with_its_attempt(token_usage_service):
    service = LLMService(config=_CONFIG, agent="test_case_agent")
    responses = [_response("not json"), _response('{"value": 3}')]
    with patch("backend.services.llm.completion", side_effect=responses), patch("time.sleep"):
        assert service.structured_generate(user="u", response_model=_Value, max_retries=2).value == 3

    records = _all(token_usage_service)
    assert [r.attempt for r in records] == [1, 2]
    assert all(r.status == "success" for r in records)


def test_failed_call_records_an_error_and_still_raises(token_usage_service):
    service = LLMService(config=_CONFIG, agent="report_agent")
    with patch("backend.services.llm.completion", side_effect=TimeoutError("slow")):
        with pytest.raises(LLMServiceError):
            service.generate(system="s", user="u")

    [record] = _all(token_usage_service)
    assert record.status == "error" and record.error_type == "TimeoutError"
    assert record.total_tokens == 0 and record.cost_usd == 0


def _stream_chunk(content: str, usage=None):
    from litellm.types.utils import Delta, ModelResponseStream, StreamingChoices

    chunk = ModelResponseStream(model="gpt-4o-mini", choices=[StreamingChoices(delta=Delta(content=content))])
    if usage is not None:
        chunk.usage = usage
    return chunk


def test_streamed_chat_reply_records_tokens_for_the_chat_assistant(token_usage_service):
    """The chat assistant streams; its tokens must reach the Token Utilization page."""
    service = LLMService(config=_CONFIG, agent="chat_assistant")
    stream = [_stream_chunk("Hello "), _stream_chunk("there, how can I help?")]
    with patch("backend.services.llm.completion", return_value=iter(stream)):
        text = "".join(c.text or "" for c in service.stream_chat([{"role": "user", "content": "Hi"}]))

    assert text == "Hello there, how can I help?"
    [record] = _all(token_usage_service)
    assert record.agent == "chat_assistant" and record.status == "success"
    assert record.prompt_tokens > 0 and record.completion_tokens > 0


def test_streamed_reply_uses_provider_usage_when_sent(token_usage_service):
    from litellm.types.utils import Usage

    usage = Usage(prompt_tokens=321, completion_tokens=12, total_tokens=333)
    service = LLMService(config=_CONFIG, agent="chat_assistant")
    with patch("backend.services.llm.completion", return_value=iter([_stream_chunk("ok", usage)])):
        list(service.stream_chat([{"role": "user", "content": "Hi"}]))

    [record] = _all(token_usage_service)
    assert (record.prompt_tokens, record.completion_tokens) == (321, 12)


def test_abandoned_stream_still_records_its_tokens(token_usage_service):
    service = LLMService(config=_CONFIG, agent="chat_assistant")
    stream = [_stream_chunk("partial "), _stream_chunk("never read")]
    with patch("backend.services.llm.completion", return_value=iter(stream)):
        reply = service.stream_chat([{"role": "user", "content": "Hi"}])
        next(reply)
        reply.close()  # client disconnect

    [record] = _all(token_usage_service)
    assert record.status == "success" and record.completion_tokens > 0


def test_failed_stream_start_records_an_error(token_usage_service):
    service = LLMService(config=_CONFIG, agent="chat_assistant")
    with patch("backend.services.llm.completion", side_effect=TimeoutError("slow")):
        with pytest.raises(LLMServiceError):
            list(service.stream_chat([{"role": "user", "content": "Hi"}]))

    [record] = _all(token_usage_service)
    assert record.status == "error" and record.error_type == "TimeoutError"


def test_recorder_failure_never_breaks_the_llm_call(token_usage_service):
    service = LLMService(config=_CONFIG)
    with patch.object(token_usage_service.store, "add_many", side_effect=RuntimeError("disk full")), \
            patch("backend.services.llm.completion", return_value=_response("ok")):
        assert service.generate(system="s", user="u") == "ok"


def test_response_without_usage_records_zero_tokens(token_usage_service):
    response = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="ok"))])
    with patch("backend.services.llm.completion", return_value=response):
        LLMService(config=_CONFIG).generate(system="s", user="u")
    [record] = _all(token_usage_service)
    assert record.total_tokens == 0 and record.agent == "unattributed"


def test_disabled_recording_writes_nothing(token_usage_service, monkeypatch):
    from backend.config.settings import get_settings

    monkeypatch.setattr(get_settings().token_usage, "enabled", False)
    with patch("backend.services.llm.completion", return_value=_response("ok")):
        LLMService(config=_CONFIG).generate(system="s", user="u")
    assert _all(token_usage_service) == []


# ── attribution context ────────────────────────────────────────────────────

def test_context_supplies_project_run_and_overrides_agent(token_usage_service):
    project_id = uuid4()
    service = LLMService(config=_CONFIG, agent="playwright_agent")
    with llm_call_context(project_id=project_id, operation="generate_script", agent="script_generator_agent"):
        with patch("backend.services.llm.completion", return_value=_response("ok")):
            service.generate(system="s", user="u")
    [record] = _all(token_usage_service)
    assert record.project_id == project_id
    assert record.operation == "generate_script"
    assert record.agent == "script_generator_agent"


def test_llm_operation_decorator_reads_ids_from_arguments(token_usage_service):
    project_id, requirement_id = uuid4(), uuid4()

    class Workflow:
        @llm_operation("generate_scenarios")
        def run(self, project_id, requirement_id):
            with patch("backend.services.llm.completion", return_value=_response("ok")):
                LLMService(config=_CONFIG, agent="scenario_agent").generate(system="s", user="u")

    Workflow().run(project_id, requirement_id=requirement_id)
    [record] = _all(token_usage_service)
    assert record.project_id == project_id and record.requirement_id == requirement_id
    assert record.operation == "generate_scenarios" and record.run_id is not None


def test_run_in_context_carries_attribution_into_thread_pools(token_usage_service):
    project_id = uuid4()

    def call(_):
        LLMService(config=_CONFIG, agent="test_case_agent").generate(system="s", user="u")

    with patch("backend.services.llm.completion", return_value=_response("ok")):
        with llm_call_context(project_id=project_id):
            with ThreadPoolExecutor(max_workers=3) as executor:
                list(executor.map(run_in_context(call), range(3)))
            # Without run_in_context the worker threads lose the context.
            with ThreadPoolExecutor(max_workers=1) as executor:
                list(executor.map(call, range(1)))

    records = _all(token_usage_service)
    assert [r.project_id for r in records].count(project_id) == 3
    assert [r.project_id for r in records].count(None) == 1


def test_middleware_attributes_project_from_url():
    from backend.services.llm_context import LLMContextMiddleware, current_llm_context

    seen = {}

    async def inner(scope, receive, send):
        seen.update(current_llm_context())

    import asyncio

    project_id = uuid4()
    middleware = LLMContextMiddleware(inner)
    scope = {"type": "http", "method": "POST", "path": f"/api/v1/projects/{project_id}/requirements/{uuid4()}/scenarios"}
    asyncio.run(middleware(scope, None, None))
    assert seen["project_id"] == str(project_id)
    assert seen["operation"] == "POST /projects/{id}/requirements/{id}/scenarios"


# ── pricing ────────────────────────────────────────────────────────────────

def test_override_wins_over_litellm():
    price = resolve_price(
        provider="openai", model="gpt-4o-mini", model_string="gpt-4o-mini",
        overrides={"gpt-4o-mini": {"input_per_1m": 1.0, "output_per_1m": 2.0}},
    )
    assert price.source == "override"
    priced = price_usage(price, 1_000_000, 500_000)
    assert priced.cost_usd == pytest.approx(2.0)


def test_unknown_model_is_unpriced():
    price = resolve_price(provider="nvidia", model="acme/not-a-model", model_string="openai/acme/not-a-model")
    assert price.source == "none" and not price.priced
    assert price_usage(price, 1000, 1000).cost_usd == 0


def test_ui_override_is_applied_to_new_records(token_usage_service):
    token_usage_service.update_settings(TokenUsageSettings(
        pricing_overrides={"gpt-4o-mini": ModelPriceOverride(input_per_1m=10, output_per_1m=20)}
    ))
    with patch("backend.services.llm.completion", return_value=_response("ok", 1_000_000, 1_000_000)):
        LLMService(config=_CONFIG).generate(system="s", user="u")
    [record] = _all(token_usage_service)
    assert record.price_source == "override" and record.cost_usd == pytest.approx(30.0)


# ── stores and aggregation ─────────────────────────────────────────────────

def test_json_store_appends_filters_and_skips_corrupt_lines(tmp_path):
    store = JSONTokenUsageStore(tmp_path / "usage.jsonl")
    old = _record(created_at=datetime.now(timezone.utc) - timedelta(days=10))
    new = _record(agent="test_data_agent", model="gemini-2.5-flash")
    store.add_many([old])
    store.add_many([new])
    with open(store.path, "a", encoding="utf-8") as handle:
        handle.write("{broken\n")

    assert [r.id for r in store.query(TokenUsageFilters())] == [old.id, new.id]
    recent = store.query(TokenUsageFilters(start=datetime.now(timezone.utc) - timedelta(days=1)))
    assert [r.id for r in recent] == [new.id]
    assert [r.id for r in store.query(TokenUsageFilters(agent="test_data_agent"))] == [new.id]


def test_breakdown_by_agent_with_shares_and_stage(token_usage_service):
    token_usage_service.store.add_many([
        _record(agent="scenario_agent", cost_usd=0.03),
        _record(agent="scenario_agent", cost_usd=0.03, status="error", attempt=2),
        _record(agent="test_data_agent", cost_usd=0.04, role="generation", model="gemini-2.5-flash"),
    ])
    rows = {r["key"]: r for r in token_usage_service.breakdown(TokenUsageFilters(), "agent")["rows"]}
    assert rows["scenario_agent"]["calls"] == 2
    assert rows["scenario_agent"]["errors"] == 1 and rows["scenario_agent"]["retries"] == 1
    assert rows["scenario_agent"]["cost_share_pct"] == pytest.approx(60.0)
    assert rows["scenario_agent"]["stage"] == "Scenarios"
    assert rows["test_data_agent"]["stage"] == "Test data"
    assert rows["test_data_agent"]["models"] == ["gemini-2.5-flash"]

    with pytest.raises(ValueError):
        token_usage_service.breakdown(TokenUsageFilters(), "nonsense")


def test_summary_compares_with_previous_period(token_usage_service):
    now = datetime.now(timezone.utc)
    token_usage_service.store.add_many([
        _record(created_at=now - timedelta(days=10), cost_usd=0.01),
        _record(created_at=now - timedelta(days=2), cost_usd=0.02),
        _record(created_at=now - timedelta(days=1), cost_usd=0.02, priced=False, model="mystery"),
    ])
    summary = token_usage_service.summary(TokenUsageFilters(start=now - timedelta(days=7), end=now))
    assert summary["calls"] == 2
    assert summary["previous"]["calls"] == 1
    assert summary["deltas"]["cost_usd"] == pytest.approx(300.0)
    assert summary["unpriced_models"] == ["mystery"]


def test_budget_warns_when_projection_exceeds_budget(token_usage_service):
    token_usage_service.update_settings(TokenUsageSettings(monthly_budget_usd=1.0, alert_threshold_pct=80))
    token_usage_service.store.add_many([_record(cost_usd=0.9)])
    budget = token_usage_service.budget_status()
    assert budget["month_to_date_usd"] == pytest.approx(0.9)
    assert budget["used_pct"] == pytest.approx(90.0)
    assert budget["state"] == "warning"

    token_usage_service.store.add_many([_record(cost_usd=0.2)])
    assert token_usage_service.budget_status()["state"] == "exceeded"


def test_timeseries_buckets_and_split(token_usage_service):
    now = datetime.now(timezone.utc)
    token_usage_service.store.add_many([
        _record(created_at=now - timedelta(days=2), agent="scenario_agent", total_tokens=10),
        _record(created_at=now, agent="test_data_agent", total_tokens=20),
    ])
    result = token_usage_service.timeseries(
        TokenUsageFilters(start=now - timedelta(days=3), end=now + timedelta(seconds=1)),
        bucket="day", split_by="agent",
    )
    assert len(result["labels"]) in (4, 5)
    series = {s["key"]: s for s in result["series"]}
    assert sum(series["scenario_agent"]["tokens"]) == 10
    assert sum(series["test_data_agent"]["tokens"]) == 20
    assert series["test_data_agent"]["tokens"][-1] == 20


def _at(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc)


def test_monthly_timeseries_follows_the_calendar(token_usage_service):
    token_usage_service.store.add_many([
        _record(created_at=_at("2026-10-31T23:59:00"), cost_usd=1),
        _record(created_at=_at("2026-11-01T00:00:00"), cost_usd=2),
        _record(created_at=_at("2026-11-30T12:00:00"), cost_usd=3),
        _record(created_at=_at("2027-01-05T12:00:00"), cost_usd=4),
    ])
    result = token_usage_service.timeseries(TokenUsageFilters(end=_at("2027-01-06T00:00:00")), bucket="month")
    assert result["labels"] == [_at(f"{month}-01T00:00:00") for month in ("2026-10", "2026-11", "2026-12", "2027-01")]
    assert result["series"][0]["cost_usd"] == [1, 5, 0, 4]
    assert result["truncated"] is False


def test_days_start_at_midnight_in_the_callers_time_zone(token_usage_service):
    # 19:00 UTC on 13 December is 00:30 on 14 December in India.
    token_usage_service.store.add_many([_record(created_at=_at("2026-12-13T19:00:00"))])
    span = TokenUsageFilters(start=_at("2026-12-12T18:30:00"), end=_at("2026-12-14T18:30:00"))

    local = token_usage_service.timeseries(span, bucket="day", tz="Asia/Kolkata")
    assert local["labels"] == [_at("2026-12-12T18:30:00"), _at("2026-12-13T18:30:00")]
    assert local["series"][0]["calls"] == [0, 1]
    with pytest.raises(ValueError):
        token_usage_service.timeseries(span, tz="Not/AZone")


def test_days_survive_a_clock_change(token_usage_service):
    # New York turns its clocks back on 1 November 2026, so that day has 25 hours.
    token_usage_service.store.add_many([_record(created_at=_at("2026-11-02T04:30:00"))])
    result = token_usage_service.timeseries(
        TokenUsageFilters(start=_at("2026-10-31T04:00:00"), end=_at("2026-11-03T05:00:00")), tz="America/New_York",
    )
    assert result["labels"] == [
        _at("2026-10-31T04:00:00"), _at("2026-11-01T04:00:00"), _at("2026-11-02T05:00:00"),
    ]
    assert result["series"][0]["calls"] == [0, 1, 0]


def test_a_long_hourly_range_keeps_the_newest_hour_and_says_it_was_cut(token_usage_service):
    end = _at("2026-12-14T10:30:00")
    token_usage_service.store.add_many([_record(created_at=end - timedelta(minutes=5))])
    result = token_usage_service.timeseries(TokenUsageFilters(start=end - timedelta(days=30), end=end), bucket="hour")
    assert result["truncated"] is True
    assert result["labels"][-1] == _at("2026-12-14T10:00:00")
    assert result["series"][0]["calls"][-1] == 1


def test_periods_total_days_weeks_and_months(token_usage_service, monkeypatch):
    import backend.services.token_usage_service as module

    monkeypatch.setattr(module, "_utcnow", lambda: _at("2026-12-16T12:00:00"))  # a Wednesday
    for day, cost in (("2026-12-16", 1), ("2026-12-15", 2), ("2026-12-10", 4), ("2026-11-20", 8), ("2026-10-31", 16)):
        token_usage_service.store.add_many([_record(created_at=_at(f"{day}T08:00:00"), cost_usd=cost)])
    token_usage_service.store.add_many([_record(created_at=_at("2026-12-16T08:00:00"), agent="report_service", cost_usd=100)])

    # The date range is ignored, the other filters are not.
    result = token_usage_service.periods(TokenUsageFilters(start=_at("2026-12-16T00:00:00"), agent="scenario_agent"))
    assert {p["key"]: p["cost_usd"] for p in result["periods"]} == {
        "today": 1, "yesterday": 2, "this_week": 3, "last_week": 4, "this_month": 7, "last_month": 8,
    }


def test_api_periods_and_time_zone(client, token_usage_service):
    token_usage_service.store.add_many([_record()])
    body = client.get("/api/v1/token-usage/periods", params={"tz": "Asia/Kolkata"}).json()
    assert body["tz"] == "Asia/Kolkata" and body["periods"][0]["calls"] == 1
    assert client.get("/api/v1/token-usage/timeseries", params={"bucket": "month"}).status_code == 200
    for route in ("summary", "periods", "timeseries"):
        assert client.get(f"/api/v1/token-usage/{route}", params={"tz": "../etc"}).status_code == 400, route


def test_calls_paginate_and_sort(token_usage_service):
    token_usage_service.store.add_many([_record(cost_usd=c) for c in (0.1, 0.3, 0.2)])
    page = token_usage_service.calls(TokenUsageFilters(), page=1, page_size=2, sort="-cost_usd")
    assert page["total"] == 3
    assert [i["cost_usd"] for i in page["items"]] == [0.3, 0.2]
    with pytest.raises(ValueError):
        token_usage_service.calls(TokenUsageFilters(), sort="password")


# ── API ────────────────────────────────────────────────────────────────────

@pytest.fixture
def client():
    from backend.dependencies.auth_dependencies import get_current_user, get_db
    from backend.main import app

    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(role="Superadmin", id=uuid4())
    app.dependency_overrides[get_db] = lambda: None
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def known_project(tmp_path, monkeypatch):
    """A project that exists: a project filter needs one (spec 0020, AC-6)."""
    import backend.repository.project_repository as repo_module

    repo = repo_module.JSONProjectRepository(tmp_path / "store.json")
    monkeypatch.setattr(repo_module, "_active_project_repo", repo)
    return repo.create_project(name="Usage", description="d", target_url="https://usage.example.com").id


def test_api_summary_breakdown_calls_and_csv(client, token_usage_service, known_project):
    project_id = known_project
    token_usage_service.store.add_many([
        _record(project_id=project_id, agent="scenario_agent"),
        _record(agent="test_data_agent"),
    ])

    summary = client.get("/api/v1/token-usage/summary", params={"project_id": str(project_id)}).json()
    assert summary["calls"] == 1 and summary["total_tokens"] == 150

    breakdown = client.get("/api/v1/token-usage/breakdown", params={"group_by": "agent"}).json()
    assert {r["key"] for r in breakdown["rows"]} == {"scenario_agent", "test_data_agent"}
    assert client.get("/api/v1/token-usage/breakdown", params={"group_by": "bad"}).status_code == 400

    calls = client.get("/api/v1/token-usage/calls", params={"agent": "test_data_agent"}).json()
    assert calls["total"] == 1

    facets = client.get("/api/v1/token-usage/facets").json()
    assert facets["agent"] == ["scenario_agent", "test_data_agent"]

    ts = client.get("/api/v1/token-usage/timeseries", params={"bucket": "hour", "split_by": "model"})
    assert ts.status_code == 200

    csv = client.get("/api/v1/token-usage/export.csv")
    assert csv.headers["content-type"].startswith("text/csv")
    assert "attachment" in csv.headers["content-disposition"]
    lines = csv.text.strip().splitlines()
    assert lines[0].startswith("id,created_at,agent") and len(lines) == 3


def test_api_date_filter_accepts_naive_iso(client, token_usage_service):
    token_usage_service.store.add_many([_record(created_at=datetime.now(timezone.utc) - timedelta(days=30))])
    since = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%S")
    assert client.get("/api/v1/token-usage/summary", params={"from": since}).json()["calls"] == 0


def test_api_settings_round_trip_and_validation(client):
    payload = {
        "monthly_budget_usd": 25,
        "alert_threshold_pct": 75,
        "pricing_overrides": {"meta/llama-3.1-70b-instruct": {"input_per_1m": 0.5, "output_per_1m": 0.8}},
    }
    assert client.put("/api/v1/token-usage/settings", json=payload).status_code == 200
    saved = client.get("/api/v1/token-usage/settings").json()
    assert saved["monthly_budget_usd"] == 25
    assert saved["pricing_overrides"]["meta/llama-3.1-70b-instruct"]["input_per_1m"] == 0.5
    assert client.put("/api/v1/token-usage/settings", json={"alert_threshold_pct": 150}).status_code == 422

    pricing = client.get("/api/v1/token-usage/pricing").json()
    assert all({"model", "source", "input_per_1m"} <= set(row) for row in pricing)


def test_traces_route_reports_real_usage(client, token_usage_service, known_project):
    project_id = known_project
    token_usage_service.store.add_many([_record(project_id=project_id, prompt_tokens=7, completion_tokens=3, total_tokens=10)])
    body = client.get(f"/api/v1/projects/{project_id}/traces").json()
    assert body["input_tokens"] == 7 and body["output_tokens"] == 3 and body["total_calls"] == 1
    assert body["traces"][0]["agent"] == "scenario_agent"


# ── stages ─────────────────────────────────────────────────────────────────

def test_every_agent_that_calls_the_llm_has_a_stage():
    """A name missing from AGENT_STAGES shows up as "Other" on the page."""
    import re
    from pathlib import Path

    from backend.services.token_usage_service import AGENT_STAGES

    backend = Path(__file__).resolve().parent.parent
    names = set()
    for folder in ("agents", "services"):
        for path in (backend / folder).rglob("*.py"):
            source = path.read_text(encoding="utf-8")
            names.update(re.findall(r'(?:LLMService|llm_call_context)\([^)]*?\bagent="(\w+)"', source))
            if re.search(r"LLMService\([^)]*?\bagent=\w*AGENT_NAME", source):
                names.update(re.findall(r'^\w*AGENT_NAME = "(\w+)"', source, re.MULTILINE))
    assert {"self_healing_agent", "knowledge_retrieval_agent", "accessibility_agent"} <= names
    assert names - set(AGENT_STAGES) == set()


# ── PostgreSQL store ───────────────────────────────────────────────────────

@pytest.fixture
def sql_store(tmp_path, monkeypatch):
    """The real PostgresTokenUsageStore on a throwaway SQLite file."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    import backend.repository.postgres_token_usage_store as module
    from backend.database.db_models import TokenUsageDB

    engine = create_engine(f"sqlite:///{tmp_path / 'usage.db'}")
    TokenUsageDB.__table__.create(engine)
    # Spec 0022: stores take their session from data_session(); point it at this engine.
    from backend.database import request_session

    monkeypatch.setattr(request_session, "_session_factory", sessionmaker(bind=engine))
    yield module.PostgresTokenUsageStore()
    engine.dispose()


def _without_timezone(record):
    # SQLite drops the timezone that PostgreSQL keeps.
    return {**record.model_dump(), "created_at": record.created_at.replace(tzinfo=None)}


def test_sql_store_round_trips_every_field(sql_store):
    record = _record(
        operation="execute_batch", project_id=uuid4(), requirement_id=uuid4(), test_case_id=uuid4(), run_id=uuid4(),
        status="rate_limited", error_type="RateLimitError", attempt=3,
    )
    sql_store.add_many([])
    sql_store.add_many([record])
    [loaded] = sql_store.query(TokenUsageFilters())
    assert _without_timezone(loaded) == _without_timezone(record)


def test_sql_store_filters_and_returns_oldest_first(sql_store):
    now = datetime.now(timezone.utc)
    project_id = uuid4()
    new = _record(created_at=now, project_id=project_id, model="a", status="error")
    old = _record(created_at=now - timedelta(days=3), agent="test_data_agent", provider="gemini", role="generation")
    sql_store.add_many([new, old])

    def ids(**filters):
        return [r.id for r in sql_store.query(TokenUsageFilters(**filters))]

    assert ids() == [old.id, new.id]
    assert ids(project_id=project_id) == ids(model="a") == ids(status="error") == [new.id]
    assert ids(agent="test_data_agent") == ids(provider="gemini") == ids(role="generation") == [old.id]
    # The start is included and the end is not.
    assert ids(start=now) == [new.id]
    assert ids(end=now) == [old.id]


def test_sql_store_recovers_after_a_failed_write(sql_store):
    from sqlalchemy.exc import SQLAlchemyError

    record = _record()
    sql_store.add_many([record])
    with pytest.raises(SQLAlchemyError):
        sql_store.add_many([_record(), record])  # duplicate id: the whole batch is rolled back
    sql_store.add_many([_record()])
    assert len(sql_store.query(TokenUsageFilters())) == 2


def test_migration_copies_json_usage_history_once(sql_store, tmp_path):
    from backend.database.migrate_to_postgres import migrate_token_usage
    from backend.database.request_session import data_session

    path = tmp_path / "usage.jsonl"
    old = _record(created_at=datetime.now(timezone.utc) - timedelta(days=40), project_id=uuid4())
    JSONTokenUsageStore(path).add_many([old, _record()])
    for added in (2, 0):
        with data_session() as session:
            assert migrate_token_usage(session, path) == added
            session.commit()
    assert [r.id for r in sql_store.query(TokenUsageFilters())][0] == old.id
    assert len(sql_store.query(TokenUsageFilters())) == 2


# ── permissions ────────────────────────────────────────────────────────────

_READ_ROUTES = ("summary", "periods", "timeseries", "breakdown", "calls", "facets", "export.csv", "pricing", "settings")
_SETTINGS = {"monthly_budget_usd": 5, "alert_threshold_pct": 80, "pricing_overrides": {}}


@pytest.mark.parametrize("role, can_view, can_edit", [
    ("Admin", True, True), ("Project Manager", True, False), ("Tester", False, False), ("Stakeholder", False, False),
])
def test_token_usage_routes_follow_the_role(sign_in, token_usage_service, role, can_view, can_edit):
    from backend.main import app

    client, user = TestClient(app), sign_in(role)
    for route in _READ_ROUTES:
        response = client.get(f"/api/v1/token-usage/{route}", headers=user.headers)
        assert response.status_code == (200 if can_view else 403), route
    response = client.put("/api/v1/token-usage/settings", json=_SETTINGS, headers=user.headers)
    assert response.status_code == (200 if can_edit else 403)
    assert token_usage_service.get_settings().monthly_budget_usd == (5 if can_edit else 0)


def test_token_usage_routes_need_a_login(monkeypatch):
    import backend.dependencies.auth_dependencies as auth_module
    from backend.main import app

    monkeypatch.setattr(auth_module, "is_running_tests", lambda: False)
    client = TestClient(app)
    for route in _READ_ROUTES:
        assert client.get(f"/api/v1/token-usage/{route}").status_code == 401, route
    assert client.put("/api/v1/token-usage/settings", json=_SETTINGS).status_code == 401
