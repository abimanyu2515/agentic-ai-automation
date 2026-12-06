"""LLM guardrails (spec 0016): what is masked, what stays, and what comes back."""

import json

import pytest

from backend.services import llm_guardrails
from backend.services.llm_guardrails import PLACEHOLDER_NOTICE, LLMInputRejected, PromptGuard, mask_for_trace


def guard(**kwargs) -> PromptGuard:
    kwargs.setdefault("masking", True)
    kwargs.setdefault("secrets", [])
    kwargs.setdefault("keep_hosts", set())
    return PromptGuard(**kwargs)


# ---------------------------------------------------------------- detectors


# covers: AC-2
@pytest.mark.parametrize(("text", "kind"), [
    ("Contact priya.sharma@acme-corp.com today", "EMAIL"),
    ("Mail ops+alerts@mail.acme.io", "EMAIL"),
    ("Call +44 20 7946 0958", "PHONE"),
    ("Call (555) 123-4567 now", "PHONE"),
    ("Call 555-123-4567", "PHONE"),
    ("Mobile +919876543210", "PHONE"),
    ("Card 4111 1111 1111 1111 expires", "CARD"),
    ("Card 5500-0000-0000-0004", "CARD"),
    ("IBAN GB82 WEST 1234 5698 7654 32", "IBAN"),
    ("IBAN DE89370400440532013000", "IBAN"),
    ("Server 8.8.8.8 answered", "IP"),
    ("Host 2001:4860:4860::8888 answered", "IP"),
])
def test_personal_data_is_masked(text, kind):
    masked = guard().mask_text(text)
    assert f"<{kind}_1>" in masked


# covers: AC-2
@pytest.mark.parametrize("text", [
    "Sign in as user@example.com or qa@shop.example.org",
    "Write to tester@app.test, a@b.invalid, dev@host.localhost",
    "Released on 2026-12-05 10:30:00, version 1.2.3.4567",
    "Total 1,234,567.89 USD and 99.99 EUR",
    "Run 123e4567-e89b-12d3-a456-426614174000 of order 4111111111111112",
    "Order 1234567890123 has no separators",
    "Dates 05-12-2026 and 2026.12.05",
    "Local servers 127.0.0.1, 10.0.0.5, 192.168.1.20, 172.16.0.1 and ::1",
    "Times 10:30:00 and 23:59",
    "IBAN-like GB00WEST12345698765432 fails its check",
    "Phone 000-000-0000 is a dummy",
    "Selector #login > .btn:nth-child(2) and @media (max-width: 600px)",
])
def test_ordinary_test_text_stays_readable(text):
    g = guard()
    assert g.mask_text(text) == text
    assert not g.masked_any


# covers: AC-2
def test_allowed_domains_and_the_target_host_stay_readable():
    g = guard(allowed_email_domains=["acme.com"], keep_hosts={"203.0.113.9", "8.8.4.4"})
    assert g.mask_text("qa@acme.com and qa@eu.acme.com on 8.8.4.4") == "qa@acme.com and qa@eu.acme.com on 8.8.4.4"


# covers: AC-2
def test_vault_values_are_masked_as_whole_words_and_short_ones_stay():
    g = guard(secrets=["s3cr3t-Pass!", "priya_admin"])
    masked = g.mask_text('Log in as priya_admin with "s3cr3t-Pass!" (not priya_administrator)')
    assert masked == 'Log in as <SECRET_2> with "<SECRET_1>" (not priya_administrator)'


# covers: AC-2
def test_project_values_come_from_the_vault_and_the_project(monkeypatch):
    from types import SimpleNamespace
    from uuid import uuid4

    import backend.repository.project_repository as repo_module
    import backend.services.vault_service as vault_module

    project_id = uuid4()
    monkeypatch.setattr(vault_module.VaultService, "get_credentials", lambda self, pid: ("admin", "Winter2026!"))
    monkeypatch.setattr(repo_module, "get_project_repository", lambda: SimpleNamespace(
        get_project=lambda pid: SimpleNamespace(target_url="http://203.0.113.7:8080/app"),
    ))
    llm_guardrails.clear_project_cache()
    try:
        g = PromptGuard(masking=True, project_id=project_id)
        assert g.mask_text("admin uses Winter2026! on 203.0.113.7") == "admin uses <SECRET_1> on 203.0.113.7"
    finally:
        llm_guardrails.clear_project_cache()


# ---------------------------------------------------------------- round trip


# covers: AC-3
def test_the_same_value_gets_the_same_placeholder_and_comes_back():
    g = guard()
    messages = [
        {"role": "system", "content": "You write test cases."},
        {"role": "user", "content": "Email a@acme.io, then b@acme.io, then a@acme.io again."},
    ]
    protected = g.protect(messages)

    assert protected[1]["content"] == "Email <EMAIL_1>, then <EMAIL_2>, then <EMAIL_1> again."
    assert protected[0]["content"].endswith(PLACEHOLDER_NOTICE)
    assert messages[1]["content"].startswith("Email a@acme.io"), "the caller's messages are not changed"
    assert g.restore("Send to <EMAIL_2> and <EMAIL_9>") == "Send to b@acme.io and <EMAIL_9>"
    assert g.summary() == {"masked": {"EMAIL": 3}, "stripped": 0}


# covers: AC-3
def test_a_placeholder_already_in_the_prompt_is_never_changed():
    g = guard()
    protected = g.protect([{"role": "user", "content": "Template <EMAIL_1> for a@acme.io"}])
    assert protected[-1]["content"] == "Template <EMAIL_1> for <EMAIL_2>"
    assert g.restore("<EMAIL_1> <EMAIL_2>") == "<EMAIL_1> a@acme.io"


# covers: AC-3
def test_vault_values_come_back_and_json_stays_valid():
    # The value has a quote and a backslash, so it must be put back JSON escaped.
    g = guard(secrets=['pa"ss\\word99'])
    protected = g.protect([{"role": "user", "content": 'Password pa"ss\\word99, mail a@acme.io'}])
    assert protected[-1]["content"] == "Password <SECRET_1>, mail <EMAIL_1>"
    answer = '{"steps": ["Type <SECRET_1>", "Mail <EMAIL_1>"]}'
    assert json.loads(g.restore_json(answer)) == {"steps": ['Type pa"ss\\word99', "Mail a@acme.io"]}


# covers: AC-3
def test_tool_calls_and_list_content_are_masked_and_images_left_alone():
    g = guard()
    image = {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}}
    protected = g.protect([
        {"role": "user", "content": [{"type": "text", "text": "See a@acme.io"}, image]},
        {"role": "assistant", "content": None, "tool_calls": [
            {"id": "c1", "type": "function", "function": {"name": "find", "arguments": '{"email": "a@acme.io"}'}},
        ]},
        {"role": "tool", "tool_call_id": "c1", "content": "Found +44 20 7946 0958"},
    ])
    assert protected[1]["content"] == [{"type": "text", "text": "See <EMAIL_1>"}, image]
    assert protected[2]["tool_calls"][0]["function"]["arguments"] == '{"email": "<EMAIL_1>"}'
    assert protected[3]["content"] == "Found <PHONE_1>"
    assert protected[0] == {"role": "system", "content": PLACEHOLDER_NOTICE}


# covers: AC-3
@pytest.mark.parametrize("cut", range(1, 30))
def test_a_placeholder_split_across_stream_chunks_comes_back(cut):
    g = guard()
    g.protect([{"role": "user", "content": "a@acme.io"}])
    restorer = g.stream_restorer()
    text = "Write to <EMAIL_1> now <b>"
    out = restorer.feed(text[:cut]) + restorer.feed(text[cut:]) + restorer.flush()
    assert out == "Write to a@acme.io now <b>"


# ---------------------------------------------------------------- input checks


# covers: AC-5
def test_invisible_characters_are_removed_even_with_masking_off():
    g = guard(masking=False)
    hidden = "Click Save​‮\U000E0049\U000E0067\U000E006E﻿ and ⁠a@acme.io"
    protected = g.protect([{"role": "user", "content": hidden}])
    assert protected == [{"role": "user", "content": "Click Save and a@acme.io"}]
    assert g.summary() == {"masked": {}, "stripped": 7}


# covers: AC-5
def test_emoji_joiners_stay():
    assert guard().mask_text("Family \U0001F468‍\U0001F469‍\U0001F467") == "Family \U0001F468‍\U0001F469‍\U0001F467"


# covers: AC-5
def test_a_prompt_over_the_limit_is_refused():
    with pytest.raises(LLMInputRejected, match="more than the limit of 10"):
        guard(max_prompt_chars=10).protect([{"role": "user", "content": "x" * 11}])
    guard(max_prompt_chars=0).protect([{"role": "user", "content": "x" * 11}])


# covers: AC-7
def test_masking_off_sends_values_as_they_are():
    g = guard(masking=False)
    assert g.protect([{"role": "user", "content": "a@acme.io"}]) == [{"role": "user", "content": "a@acme.io"}]


# covers: AC-7
def test_settings_turn_masking_off(monkeypatch):
    from backend.config.settings import get_settings

    monkeypatch.setattr(get_settings().guardrails, "pii_masking", False)
    assert PromptGuard().mask_text("a@acme.io") == "a@acme.io"


# ---------------------------------------------------------------- traces


# covers: AC-4
def test_trace_data_is_masked_for_good():
    from uuid import uuid4

    from backend.models.requirement import Requirement
    from backend.models.state import WorkflowState

    state = WorkflowState(project_id=uuid4(), requirement=Requirement(
        title="Login", description="Priya (priya@acme.io, +44 20 7946 0958) signs in",
    ))
    masked = mask_for_trace({"state": state, "count": 2, "flags": (True, None)})

    text = json.dumps(masked)
    assert "priya@acme.io" not in text and "7946" not in text
    assert "<EMAIL_1>" in text and "<PHONE_1>" in text
    assert masked["count"] == 2 and masked["flags"] == [True, None]


# covers: AC-4
def test_trace_data_that_cannot_be_masked_is_not_sent(monkeypatch):
    monkeypatch.setattr(llm_guardrails, "_walk", lambda value, g: 1 / 0)
    assert mask_for_trace({"secret": "a@acme.io"}) == {"unavailable": "trace data could not be masked"}


# ---------------------------------------------------------------- through LLMService


from types import SimpleNamespace
from unittest.mock import Mock, patch

from pydantic import BaseModel

from backend.config.settings import LLMConfig, LLMRoleConfig, Settings, get_settings
from backend.services import llm as llm_module
from backend.services.llm import LLMService, LLMServiceError, reset_role_pools

PRIVATE = "Contact priya@acme.io or +44 20 7946 0958"


class _Reply:
    def __init__(self, content: str):
        self.choices = [Mock(message=Mock(content=content), finish_reason="stop")]


class _Steps(BaseModel):
    steps: list[str]


@pytest.fixture
def masking_on(monkeypatch):
    monkeypatch.setattr(get_settings().guardrails, "pii_masking", True)
    monkeypatch.setattr(get_settings().guardrails, "allowed_email_domains", [])


def _config_service() -> LLMService:
    return LLMService(config=LLMConfig(provider="openai", model="gpt-4o", api_key="k"))


def _sent_text(fake) -> str:
    return json.dumps(fake.call_args.kwargs["messages"])


def _delta(content=None, tool_calls=None):
    return SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=content, tool_calls=tool_calls))])


# covers: AC-1, AC-3
def test_generate_sends_placeholders_and_returns_real_values(masking_on):
    with patch.object(llm_module, "completion", return_value=_Reply("Mail <EMAIL_1>, call <PHONE_1>")) as fake:
        answer = _config_service().generate(system="You help.", user=PRIVATE)
    sent = _sent_text(fake)
    assert "priya@acme.io" not in sent and "7946" not in sent
    assert "<EMAIL_1>" in sent and PLACEHOLDER_NOTICE in sent
    assert answer == "Mail priya@acme.io, call +44 20 7946 0958"


# covers: AC-1, AC-3
def test_structured_generate_retries_with_the_same_placeholders(masking_on):
    replies = [_Reply("not json"), _Reply('{"steps": ["Type <EMAIL_1>"]}')]
    with patch.object(llm_module, "completion", side_effect=replies) as fake:
        result = _config_service().structured_generate(system="s", user=PRIVATE, response_model=_Steps)
    first, second = (json.dumps(call.kwargs["messages"]) for call in fake.call_args_list)
    assert first == second and "priya@acme.io" not in first
    assert result.steps == ["Type priya@acme.io"]


# covers: AC-1, AC-3
def test_stream_chat_restores_split_text_and_tool_arguments(masking_on):
    tool_piece = SimpleNamespace(index=0, id="c1", function=SimpleNamespace(name="find", arguments='{"q": "<EMAIL_1>"}'))
    stream = [_delta("Write to <EM"), _delta("AIL_1> now"), _delta(tool_calls=[tool_piece])]
    with patch.object(llm_module, "completion", return_value=iter(stream)) as fake:
        chunks = list(_config_service().stream_chat([{"role": "user", "content": PRIVATE}]))
    assert "priya@acme.io" not in _sent_text(fake)
    assert "".join(c.text or "" for c in chunks) == "Write to priya@acme.io now"
    call = next(c.tool_call for c in chunks if c.tool_call is not None)
    assert call.arguments == {"q": "priya@acme.io"}


# covers: AC-5
def test_an_oversized_prompt_is_an_llm_service_error(masking_on, monkeypatch):
    monkeypatch.setattr(get_settings().guardrails, "max_prompt_chars", 20)
    with patch.object(llm_module, "completion") as fake, pytest.raises(LLMServiceError, match="refused"):
        _config_service().generate(system="s", user="x" * 50)
    fake.assert_not_called()


# covers: AC-4, AC-6
def test_role_calls_trace_placeholders_and_counts_only(masking_on, caplog):
    settings = Settings(
        llm=LLMConfig(provider="nvidia", model="legacy", api_key="k"),
        llm_roles={
            "generation": LLMRoleConfig(provider="gemini", models=["A"], api_key="g"),
            "analysis": LLMRoleConfig(provider="nvidia", models=["N"], api_key="n"),
        },
    )
    traced = []
    real_start = llm_module._LLMTrace.start

    def capture(**kwargs):
        traced.append(kwargs)
        return real_start(**kwargs)

    with patch.object(llm_module, "get_settings", lambda: settings), \
            patch.object(llm_module._LLMTrace, "start", side_effect=capture), \
            patch.object(llm_module, "completion", return_value=_Reply("ok")), \
            caplog.at_level("INFO"):
        reset_role_pools()
        try:
            LLMService(role="generation", agent="scenario_agent").generate(system="s", user=PRIVATE)
        finally:
            reset_role_pools()

    assert "priya@acme.io" not in json.dumps(traced[0]["messages"])
    assert traced[0]["metadata"]["llm_guard"] == {"masked": {"EMAIL": 1, "PHONE": 1}, "stripped": 0}
    line = next(r.getMessage() for r in caplog.records if r.getMessage().startswith("LLM guard"))
    assert "agent=scenario_agent" in line and "priya" not in line


# covers: AC-4
def test_agent_spans_mask_inputs_and_outputs():
    from uuid import uuid4

    from backend.graph import workflow
    from backend.models.requirement import Requirement
    from backend.models.state import WorkflowState

    state = WorkflowState(project_id=uuid4(), requirement=Requirement(title="Mail priya@acme.io", description="d"))
    out = workflow._trace_outputs(state)
    assert "priya@acme.io" not in json.dumps(out) and "<EMAIL_1>" in json.dumps(out)
    assert workflow._trace_outputs("a@acme.io") == {"output": "<EMAIL_1>"}

    span = workflow._masked_traceable(name="X")(lambda state: state)
    assert getattr(span, "__traceable_config__", {}).get("process_outputs") is workflow._trace_outputs


# covers: AC-4
def test_tracer_metadata_masks_the_requirement_title():
    from uuid import uuid4

    from backend.models.requirement import Requirement
    from backend.models.state import WorkflowState
    from backend.services.langsmith_tracer import get_tracer

    state = WorkflowState(project_id=uuid4(), requirement=Requirement(title="Mail priya@acme.io", description="d"))
    assert get_tracer().extract_metadata(state)["requirement_title"] == "Mail <EMAIL_1>"
