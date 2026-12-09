"""Route audit (spec 0009 AC-12, spec 0020 AC-14): every data changing route
and every read (GET) route must check who is calling, either with a signed in
user (get_current_user) or a webhook secret.

PENDING lists routes still open while a spec is being built. It may only
shrink: when a route gets its check, remove it (the second test fails until
you do). Specs 0009 and 0020 emptied it; keep it empty."""

from fastapi import Depends, FastAPI
from fastapi.routing import APIRoute

from backend.dependencies.auth_dependencies import (
    get_current_user,
    require_jira_secret,
    require_workspace_secret,
    workspace_or_user,
)
from backend.main import app

MUTATING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
AUDITED_METHODS = MUTATING_METHODS | {"GET"}

# Callers that prove who they are: a signed in user or a webhook secret.
IDENTITY_DEPENDENCIES = {get_current_user, require_workspace_secret, require_jira_secret}


def _is_identity(call) -> bool:
    # workspace_or_user builds one dependency per body model; each carries a marker.
    return call in IDENTITY_DEPENDENCIES or getattr(call, "workspace_or_user", False)


# Open by design: you can't sign in if signing in needs a login. The GET
# part of this list starts empty (spec 0020, AC-14).
ALLOWED_OPEN = {
    ("POST", "/api/v1/auth/login"),
    ("POST", "/api/v1/auth/refresh"),
}

# Routes still open while a spec is being built (see the module docstring).
PENDING: set[tuple[str, str]] = set()


def _dependency_calls(dependant):
    for dependency in dependant.dependencies:
        yield dependency.call
        yield from _dependency_calls(dependency)


def unchecked_routes(application: FastAPI) -> set[tuple[str, str]]:
    """Every (method, path) of a data changing or read route with no identity
    dependency anywhere in its dependency tree."""
    found = set()
    for route in application.routes:
        if not isinstance(route, APIRoute):
            continue
        if any(_is_identity(call) for call in _dependency_calls(route.dependant)):
            continue
        for method in route.methods & AUDITED_METHODS:
            found.add((method, route.path))
    return found


# covers: AC-12
def test_every_data_changing_route_checks_its_caller():
    unexpected = unchecked_routes(app) - ALLOWED_OPEN - PENDING
    assert not unexpected, (
        "These routes have no login or secret check. "
        "Add get_current_user (with has_permission) or a secret dependency: "
        f"{sorted(unexpected)}"
    )


# covers: AC-12
def test_pending_list_only_names_routes_that_are_still_open():
    closed = PENDING - unchecked_routes(app)
    assert not closed, f"These routes are checked now. Remove them from PENDING: {sorted(closed)}"


# covers: AC-12
def test_audit_catches_a_new_unauthenticated_post_route():
    probe = FastAPI()

    @probe.post("/api/v1/open-door")
    def open_door():
        return {}

    @probe.post("/api/v1/locked-door")
    def locked_door(user=Depends(get_current_user)):
        return {}

    assert unchecked_routes(probe) == {("POST", "/api/v1/open-door")}


# covers: AC-12
def test_audit_accepts_secret_and_workspace_dependencies():
    from pydantic import BaseModel

    class Body(BaseModel):
        value: int

    probe = FastAPI()

    @probe.post("/api/v1/workspace-door")
    def workspace_door(caller=Depends(require_workspace_secret)):
        return {}

    @probe.post("/api/v1/jira-door")
    def jira_door(caller=Depends(require_jira_secret)):
        return {}

    @probe.put("/api/v1/either-door")
    def either_door(caller=Depends(workspace_or_user(Body))):
        return {}

    assert unchecked_routes(probe) == set()


# covers: spec 0020 AC-14
def test_audit_catches_a_new_unauthenticated_get_route():
    from backend.dependencies.auth_dependencies import (
        workspace_or_permission,
        workspace_or_project_permission,
        workspace_or_signed_in,
    )

    probe = FastAPI()

    @probe.get("/api/v1/open-read")
    def open_read():
        return {}

    @probe.get("/api/v1/projects/{project_id}/secret-read")
    def secret_read(project_id: str, user=Depends(workspace_or_project_permission("TestCases", "view"))):
        return {}

    @probe.get("/api/v1/signed-in-read")
    def signed_in_read(caller=Depends(workspace_or_signed_in())):
        return {}

    @probe.get("/api/v1/settings-read")
    def settings_read(user=Depends(workspace_or_permission("Settings", "view"))):
        return {}

    assert unchecked_routes(probe) == {("GET", "/api/v1/open-read")}


# covers: spec 0020 key invariant (cookie reads are safe only without credentialed CORS)
def test_cors_never_allows_credentials_with_a_wildcard_origin():
    from starlette.middleware.cors import CORSMiddleware

    for middleware in app.user_middleware:
        if middleware.cls is CORSMiddleware:
            options = middleware.kwargs
            if options.get("allow_credentials"):
                assert "*" not in (options.get("allow_origins") or []), (
                    "CORS sends credentials while any origin is allowed: cookie reads would leak"
                )


def test_get_current_user_never_blocks_the_event_loop():
    """Regression: as `async def`, its first query waited for a pooled database
    connection on the event loop. With the pool busy that froze the loop, so no
    finished request could return its connection and the server hung. A sync
    dependency runs on a worker thread instead."""
    import inspect

    assert not inspect.iscoroutinefunction(get_current_user)
