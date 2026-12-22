"""TinyFetch: the send rules, the fallback, the pause, and the project switch (spec 0025, AC-12 to AC-14)."""

from __future__ import annotations

import json
import logging
from types import SimpleNamespace
from uuid import UUID, uuid4

import httpx
import pytest

from backend.config.settings import SiteReaderConfig
from backend.services import agent_activity
from backend.services.browser_request_policy import is_public_host
from backend.services.site_content_service import SiteContentService, SiteField, SitePage, page_from_html
from backend.services.tinyfetch_client import FetchedPage, TinyFetchClient

TARGET = "https://shop.example.test/"
KEY = "tf-secret-key"
HTML = "<h1>Coffee</h1><label for=k>Coffee type</label><select id=k name=coffee><option>Mocha</option></select>"


class _TinyFish:
    """Records every call, and answers with a page per address, or with `answer`."""

    def __init__(self, status=200, answer=None, error=None):
        self.requests: list[httpx.Request] = []
        self.status, self.answer, self.error = status, answer, error

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.error is not None:
            raise self.error
        answer = self.answer
        if answer is None:
            urls = json.loads(request.content)["urls"]
            answer = {"results": [{"url": u, "final_url": u, "title": "Shop", "text": HTML} for u in urls], "errors": []}
        if isinstance(answer, str):
            return httpx.Response(self.status, text=answer)
        return httpx.Response(self.status, json=answer)


class _Clock:
    now = 1000.0

    def __call__(self):
        return self.now


def _client(tinyfish, key=KEY, public=True, clock=None, **settings):
    return TinyFetchClient(
        settings=SiteReaderConfig(tinyfish_api_key=key, **settings),
        transport=httpx.MockTransport(tinyfish), clock=clock or _Clock(), public_host=lambda host: public,
    )


def _project(safe=False, on=True):
    return SimpleNamespace(
        id=uuid4(), target_url=TARGET, is_safe_test_environment=safe, site_reader_enabled=on,
    )


class _Local:
    def __init__(self, page=True, error=None):
        self.calls, self.page, self.error = [], page, error

    async def __call__(self, target_url, urls, focus_text):
        self.calls.append(list(urls))
        if self.error:
            raise self.error
        return {
            url: SitePage(url=url, names=["Local name"], fields=[SiteField(label="Coffee type", options=["Latte"])])
            if self.page else None
            for url in urls
        }


def _service(tinyfish, local=None, clock=None, **client):
    return SiteContentService(
        local_reader=local or _Local(), clock=clock or _Clock(), settings=SiteReaderConfig(),
        tinyfetch=_client(tinyfish, clock=clock, **client),
    )


def _read(service, project, *steps):
    notes = []
    case = SimpleNamespace(title="Order", steps=list(steps), preconditions=[])
    with agent_activity.activity_sink(lambda agent, message, ai: notes.append(message)):
        return service.read(project, [case]), notes


# What is sent (AC-13)


def test_the_request_holds_addresses_and_fixed_options_only():
    tinyfish = _TinyFish()

    result = _client(tinyfish).fetch(TARGET, [TARGET, TARGET + "cart"])

    request = tinyfish.requests[0]
    assert str(request.url) == "https://api.fetch.tinyfish.ai" or str(request.url) == "https://api.fetch.tinyfish.ai/"
    assert request.headers["X-API-Key"] == KEY
    assert json.loads(request.content) == {
        "urls": [TARGET, TARGET + "cart"], "format": "html", "include_selectors": ["body"],
        "iframe_links": False, "ttl": 3600, "per_url_timeout_ms": 45000,
    }
    assert set(result.pages) == {TARGET, TARGET + "cart"} and not result.problems


@pytest.mark.parametrize("url", [
    TARGET + "?token=abc", TARGET + "?", TARGET + "#access_token=abc", "https://ada:pw@shop.example.test/",
    "https://other.example.test/", "http://shop.example.test/", "https://shop.example.test:8443/", "file:///etc/hosts",
])
def test_an_address_that_may_not_be_sent_stays_here(url):
    tinyfish = _TinyFish()

    result = _client(tinyfish).fetch(TARGET, [url])

    assert tinyfish.requests == [] and url in result.problems


def test_a_host_that_is_not_public_is_never_sent_even_as_the_target():
    tinyfish = _TinyFish()

    result = _client(tinyfish, public=False).fetch(TARGET, [TARGET])

    assert tinyfish.requests == []
    assert result.problems == {TARGET: "the host is not public"}


def test_public_means_every_address_is_public():
    def failing(host):
        raise OSError("no such host")

    assert is_public_host("a.test", lambda host: ["93.184.216.34"])
    assert not is_public_host("a.test", lambda host: ["93.184.216.34", "10.0.0.5"])
    assert not is_public_host("a.test", lambda host: [])
    assert not is_public_host("a.test", failing)
    assert not is_public_host("localhost")


def test_at_most_five_addresses_per_call():
    tinyfish = _TinyFish()

    _client(tinyfish).fetch(TARGET, [f"{TARGET}p{index}" for index in range(7)])

    assert [len(json.loads(request.content)["urls"]) for request in tinyfish.requests] == [5, 2]


# Answers (AC-14)


def test_a_200_can_hold_failures_and_moved_pages():
    moved, failed, missing = TARGET + "moved", TARGET + "failed", TARGET + "missing"
    tinyfish = _TinyFish(answer={
        "results": [
            {"url": TARGET, "final_url": TARGET + "home", "title": "Shop", "text": HTML},
            {"url": moved, "final_url": "https://login.other.test/", "title": "Login", "text": HTML},
        ],
        "errors": [{"url": failed, "error": "bot_blocked"}],
    })

    result = _client(tinyfish).fetch(TARGET, [TARGET, moved, failed, missing])

    assert set(result.pages) == {TARGET}
    assert result.problems[moved] == "the page moved to another site"
    assert result.problems[failed] == "TinyFish reported bot_blocked"
    assert missing in result.problems


@pytest.mark.parametrize("tinyfish", [
    _TinyFish(error=httpx.ReadTimeout("slow")), _TinyFish(status=500, answer={}), _TinyFish(answer="<html>"),
    _TinyFish(answer=[]), _TinyFish(answer={"results": [None, "x"], "errors": ["y"]}),
])
def test_a_failed_call_never_raises_and_does_not_pause(tinyfish):
    client = _client(tinyfish)

    assert TARGET in client.fetch(TARGET, [TARGET]).problems
    client.fetch(TARGET, [TARGET])

    assert len(tinyfish.requests) == 2


@pytest.mark.parametrize("status", [401, 402, 429])
def test_a_refused_call_pauses_for_fifteen_minutes(status):
    tinyfish, clock = _TinyFish(status=status, answer={}), _Clock()
    client = _client(tinyfish, clock=clock)

    client.fetch(TARGET, [TARGET])
    clock.now += 899
    client.fetch(TARGET, [TARGET])
    assert len(tinyfish.requests) == 1
    clock.now += 2
    client.fetch(TARGET, [TARGET])
    assert len(tinyfish.requests) == 2


def test_the_log_holds_the_origin_but_no_key_path_or_page_text(caplog):
    with caplog.at_level(logging.INFO, logger="backend"):
        _client(_TinyFish()).fetch(TARGET, [TARGET + "private-path"])

    assert "origin=https://shop.example.test code=200" in caplog.text
    assert KEY not in caplog.text and "private-path" not in caplog.text and "Mocha" not in caplog.text
    assert KEY not in repr(SiteReaderConfig(tinyfish_api_key=KEY))


# Who reads a page


def test_with_the_switch_off_nothing_is_sent():
    tinyfish, local = _TinyFish(), _Local()

    content, notes = _read(_service(tinyfish, local), _project(on=False))

    assert content is None and tinyfish.requests == [] and local.calls == []
    assert any("TinyFetch is off" in note for note in notes)


def test_a_project_that_is_not_safe_is_read_by_tinyfetch_only():
    tinyfish, local = _TinyFish(), _Local()

    content, notes = _read(_service(tinyfish, local), _project())

    assert local.calls == []
    assert content.pages[0].source == "tinyfetch" and content.pages[0].names == ["Coffee"]
    assert content.pages[0].fields[0].options == ["Mocha"]
    assert notes == ["Site content: 1 of 1 page(s) read by TinyFetch"]


def test_a_safe_project_takes_its_fields_from_the_local_browser():
    content, _ = _read(_service(_TinyFish()), _project(safe=True))

    assert content.pages[0].source == "tinyfetch" and content.pages[0].names == ["Coffee"]
    assert content.pages[0].fields[0].options == ["Latte"]


def test_when_tinyfetch_fails_a_safe_project_is_read_locally():
    content, notes = _read(_service(_TinyFish(status=402, answer={})), _project(safe=True))

    assert content.pages[0].source == "local"
    assert "Site content: TinyFetch did not read 1 page(s): TinyFish refused the call (402)" in notes
    assert notes[-1] == "Site content: 1 of 1 page(s) read in the local browser"


def test_when_tinyfetch_fails_any_other_project_goes_on_without_content():
    local = _Local()

    content, notes = _read(_service(_TinyFish(status=500, answer={}), local), _project())

    assert content is None and local.calls == []
    assert notes[-1] == "Site content: 0 of 1 page(s) read by TinyFetch. Generation goes on without it"


def test_when_the_local_browser_fails_the_tinyfetch_page_is_kept():
    content, _ = _read(_service(_TinyFish(), _Local(error=RuntimeError("boom"))), _project(safe=True))

    assert content.pages[0].fields[0].options == ["Mocha"]


def test_a_named_page_with_a_query_string_is_read_locally_and_not_sent():
    tinyfish = _TinyFish()

    content, _ = _read(_service(tinyfish), _project(safe=True), f"Open {TARGET}cart?session=abc")

    assert json.loads(tinyfish.requests[0].content)["urls"] == [TARGET]
    assert [page.source for page in content.pages] == ["tinyfetch", "local"]


def test_the_switch_counts_before_the_cache():
    tinyfish = _TinyFish()
    service, project = _service(tinyfish), _project()
    _read(service, project)
    project.site_reader_enabled = False

    content, _ = _read(service, project)

    assert content is None


def test_a_read_under_way_when_the_project_is_forgotten_is_not_kept():
    tinyfish = _TinyFish()
    service, project = _service(tinyfish), _project()
    answer = tinyfish.__call__

    def forget_then_answer(request):
        service.forget_project(project.id)
        return answer(request)

    service._tinyfetch._transport = httpx.MockTransport(forget_then_answer)
    _read(service, project)

    assert len(service._cache) == 0 and service._cache._reading == {}


# Reading the HTML (AC-16)


def test_the_html_gives_names_labels_options_and_rules_but_no_values():
    page = page_from_html(FetchedPage(url=TARGET, title="Shop", html="""
      <nav><a href="/menu">Menu</a></nav><h1>Order <b>coffee</b></h1><ul><li>House Blend</li><li>House Blend</li></ul>
      <div style="display: none"><a href="/x">Secret link</a></div>
      <label>Kind <!-- a note --><select name="kind"><option>Select one</option><option label="Flat white">fw</option></select></label>
      <label for="email">Email</label><input id="email" type="email" required maxlength="60" value="typed@x.test">
      <input name="city" placeholder="Your city"><textarea aria-label="Notes">my typed notes</textarea>
      <input type="hidden" name="csrf" value="tok"><input name="ro" value="R-1" readonly><input>
      <button>Order</button>"""))

    assert page.names == ["Menu", "Order coffee", "House Blend"]
    assert [(field.label, field.name, field.type) for field in page.fields] == [
        ("Kind", "kind", "select"), ("Email", "", "email"), ("", "city", "text"), ("Notes", "", "textarea"),
    ]
    assert page.fields[0].options == ["Select one", "Flat white"]
    assert page.fields[1].rules == {"required": True, "maxlength": "60"}
    dumped = page.model_dump_json()
    assert not any(text in dumped for text in ("typed@x.test", "my typed notes", "tok", "R-1", "Secret link", "a note"))


# The project switch (AC-12)


@pytest.fixture
def switch(sign_in, monkeypatch):
    """A stored project, its owner, the audit entries, and the projects whose pages were dropped."""
    from fastapi.testclient import TestClient

    from backend import main

    audits, forgotten = [], []
    monkeypatch.setattr(main, "log_audit", lambda db, user_id, project_id, *entry: audits.append((user_id, project_id, *entry)))
    monkeypatch.setattr(main, "get_site_content_service", lambda: SimpleNamespace(forget_project=forgotten.append))
    monkeypatch.setattr(main, "tinyfetch_available", lambda: True)
    project = main.project_service.create_project(
        name=f"Reader {uuid4().hex}", description="d", framework="playwright", target_url=f"https://{uuid4().hex}.example.com",
    )
    client = TestClient(main.app)
    owner = sign_in("Superadmin")

    def put(body, headers=owner.headers):
        return client.put(f"/api/v1/projects/{project.id}", json=body, headers=headers)

    return SimpleNamespace(
        put=put, project=project, owner=owner, audits=audits, forgotten=forgotten, client=client, main=main,
    )


def test_the_switch_is_off_by_default_and_each_change_is_audited(switch):
    url = f"/api/v1/projects/{switch.project.id}"
    before = switch.client.get(url, headers=switch.owner.headers).json()
    assert before["site_reader_enabled"] is False and before["site_reader_available"] is True

    assert switch.put({"site_reader_enabled": True}).json()["site_reader_enabled"] is True
    assert switch.client.get(url, headers=switch.owner.headers).json()["site_reader_enabled"] is True
    switch.put({"site_reader_enabled": True, "name": "Still on"})
    assert switch.forgotten == []
    assert switch.put({"site_reader_enabled": False}).json()["site_reader_enabled"] is False

    change = lambda old, new: (  # noqa: E731
        switch.owner.id, switch.project.id, "UPDATE", "PROJECT", {"site_reader_enabled": {"from": old, "to": new}},
    )
    assert switch.audits == [change(False, True), change(True, False)]
    assert switch.forgotten == [UUID(str(switch.project.id))]


def test_switching_on_without_a_key_is_refused_and_changes_nothing(switch, monkeypatch):
    monkeypatch.setattr(switch.main, "tinyfetch_available", lambda: False)

    response = switch.put({"site_reader_enabled": True, "name": "Changed"})

    assert response.status_code == 422 and response.json()["code"] == "SITE_READER_UNAVAILABLE"
    stored = switch.main.project_service.get_project(switch.project.id)
    assert stored.site_reader_enabled is False and stored.name != "Changed"
    assert switch.audits == []


def test_a_project_already_on_can_be_saved_after_the_key_is_gone(switch, monkeypatch):
    switch.put({"site_reader_enabled": True})
    monkeypatch.setattr(switch.main, "tinyfetch_available", lambda: False)

    assert switch.put({"site_reader_enabled": True, "name": "Renamed"}).status_code == 200
    assert switch.put({"site_reader_enabled": False}).json()["site_reader_enabled"] is False


def test_only_project_editors_change_the_switch(switch, sign_in):
    viewer = sign_in("Stakeholder", projects=[switch.project.id])

    assert switch.put({"site_reader_enabled": True}, viewer.headers).status_code == 403
    assert switch.audits == []


def test_the_workflow_reads_the_switch_from_the_stored_project(switch):
    from backend.services.workflow_service import WorkflowService

    switch.put({"site_reader_enabled": True})
    seen = []
    reader = SimpleNamespace(read=lambda project, cases: seen.append(project.site_reader_enabled))
    stale = switch.project.model_copy(update={"site_reader_enabled": False})

    WorkflowService(site_content=reader)._site_content(stale, [], 1000)

    assert seen == [True]
