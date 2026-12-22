"""A click whose page change loads slower than the action timeout is still recorded.

Found on Adactin (spec 0025, /check verify on 2026-12-21): the Login click timed out
while the browser went on to the search page, so the trace and the saved script lost
the login. Launches Chromium against a small local site, so it skips when no browser
is installed.
"""

import asyncio
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from backend.agents import script_generator_agent as agent
from backend.services import agent_activity

_LOGIN = """<form method="post" action="/login">
  <label for="user">Username</label><input id="user" name="user">
  <input type="submit" id="login" value="Login">
</form>
<button id="stuck" onclick="event.preventDefault()" style="pointer-events:none">Stuck</button>"""
_SEARCH = "<h1>Search Hotel</h1>"

_ANSWER_DELAY_S = 2.5  # longer than the patched action timeout below


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = (_SEARCH if self.path.startswith("/search") else _LOGIN).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        time.sleep(_ANSWER_DELAY_S)
        self.send_response(302)
        self.send_header("Location", "/search")
        self.end_headers()

    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def site():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/"
    server.shutdown()


@pytest.fixture
def short_action_timeout(monkeypatch):
    monkeypatch.setattr(agent, "ACTION_TIMEOUT_MS", 1000)


class _LLM:
    """Scripted decisions by element name; records each prompt."""

    def __init__(self, decisions):
        self.decisions, self.prompts = list(decisions), []

    def structured_generate(self, *, user, response_model, **kwargs):
        self.prompts.append(user)
        action, name, value = (*self.decisions.pop(0), None, None)[:3]
        listed = [json.loads(line) for line in user.splitlines() if line.startswith('{"ref"')]
        found = [item for item in listed if item.get("name") == name and item.get("role") != "text"]
        return response_model(action=action, element_ref=found[0]["ref"] if found else None, value=value)


def _record(url, decisions):
    llm, notes = _LLM(decisions), []
    token = agent_activity._sink.set(lambda name, message, ai: notes.append(message))
    try:
        trace = asyncio.run(agent._record_verified_trace(url, ["Log in"], "Hotel", llm, None, None))
    except Exception as exc:
        if "Executable doesn't exist" in str(exc):  # pragma: no cover - depends on the machine
            pytest.skip("Chromium is not available")
        raise
    finally:
        agent_activity._sink.reset(token)
    return trace, llm, notes


def test_a_click_whose_page_loads_slowly_is_recorded(site, short_action_timeout):
    trace, llm, notes = _record(site, [("fill", "Username", "ada"), ("click", "Login"), ("done",)])

    assert [entry["action"] for entry in trace] == ["fill", "click"]
    assert trace[1]["selector"] == "#login"
    assert trace[1]["url"].endswith("/search")
    assert "LAST ACTION FAILED" not in llm.prompts[-1]
    assert "Current URL: " + site + "search" in llm.prompts[-1]
    assert not any("failed action" in note for note in notes)


def test_a_click_that_times_out_without_a_page_change_still_fails(site, short_action_timeout):
    # The button takes no pointer events, so Playwright waits for it and times out.
    trace, llm, notes = _record(site, [("click", "Stuck"), ("done",)])

    assert trace == []
    assert "Timeout" in llm.prompts[-1] and "LAST ACTION FAILED" in llm.prompts[-1]
    assert any("1 failed action(s)" in note for note in notes)
