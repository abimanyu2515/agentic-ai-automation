# Review, main, 2026-12-07

**Reviewed by**: Sonnet 5.5 (reviewer; author model not stated)
**Scope**: 2 files, uncommitted
**Verdict**: Approve with nits

## Summary
`workspace_or_project_permission` no longer declares a typed `project_id: UUID`. It reads the ID raw after the identity check and returns 422 itself. That closes the spec 0020 AC-1 hole where FastAPI's 422 beat the 401. The fix is correct and minimal. All five routes that use the dependency (`backend/main.py` 1918, 2728, 3257, 4402, 4689) still declare `project_id: UUID` themselves, so the secret path stays validated. Only test and detail gaps remain. `test_read_route_access.py` and `test_route_audit.py` pass (50 passed).

## Minor
### 🟡 Anonymous malformed query `project_id` is not tested, `backend/tests/test_read_route_access.py:53-71`
**Problem**: The new anonymous test only swaps a bad ID into path placeholders named `project_id`. The only query-scoped route, `/playwright/workspace`, is hit without any query string, so only the missing case is covered. The malformed case (`?project_id=not-a-uuid`) is covered only for a signed-in user.
**Why it matters**: A regression back to a typed query parameter on that route's dependency would go unnoticed for the malformed-query case.
**Suggested fix**: Add `params={"project_id": "not-a-uuid"}` to the bad-ID case, or a small dedicated anonymous test for the workspace route.

### 🟡 Signed-in 422 test covers one route only, `backend/tests/test_read_route_access.py:75-79`
**Problem**: `test_a_signed_in_reader_with_a_bad_project_id_gets_422` only exercises `/playwright/workspace`. The path-based branch (`request.path_params`) of the new code has no signed-in coverage on the other four routes. Nothing covers the workspace secret path with a bad ID, where the route's own `project_id: UUID` is what answers 422.
**Why it matters**: The `or` fallback and the secret-path hand-off to route validation are the new branching logic, and they are only partly tested.
**Suggested fix**: Parametrize over one path route (for example `/projects/not-a-uuid/testcases`). Add a secret-path case with a bad ID that expects 422.

### 🟡 Parametrize id `"uuid"` is misleading and mostly duplicates the existing test, `backend/tests/test_read_route_access.py:53-54`
**Problem**: With `path_id="uuid"` the test sends valid UUIDs and no query. That differs from `test_every_get_route_needs_a_login_or_a_secret` only by omitting the query `project_id`. The name does not say it is the "missing project_id" case.
**Suggested fix**: Rename the ids to `missing_query` and `bad_path`, or split the test.

## Nits
- ⚪ `backend/dependencies/auth_dependencies.py:497-500`, the 422 detail is a plain string, while FastAPI's own validation 422 is a list of error objects. A client that parses `detail[0].msg` would break on this body. Consider matching FastAPI's shape.
- ⚪ `backend/dependencies/auth_dependencies.py:497`, `request.path_params.get(...) or request.query_params.get(...)` is correct (path wins, as it does for the route's own parameter). `UUID(str(None))` raises `ValueError`, not `TypeError`, so the `except` is complete. A comment saying the missing case relies on that would help the next reader. `uuid.UUID` also accepts forms such as braces and `urn:uuid:` that Pydantic may reject. The route's own validation then returns 422, so there is no authorization mismatch.
- ⚪ `backend/dependencies/auth_dependencies.py:497`, the dependency raises 422 only after authentication, so an authenticated caller with a bad ID learns nothing more than a 422. Fine as is.

## Strengths
- The identity check runs first, and the docstring explains why the parameter is untyped and where project validation now lives.
- `require_project_permission` (line 333) keeps its typed `project_id`. It is not affected by the same bug: its `Depends(get_current_user)` is a sub-dependency, and FastAPI solves sub-dependencies (raising 401) before it validates the dependency's own parameters. `workspace_or_project_permission` was different because its identity check ran in the function body, after parameter validation. `has_permission` and `workspace_or_permission` already read the ID raw or not at all. I found no other dependency in the file with this ordering problem.
- The wrong-secret case is now a 401 even with a bad ID. The old code gave 422.
- The tests pin AC-1 against every GET route and are tagged `# covers: AC-1`.

## Test coverage
Configured (pytest). The change is covered at the headline level: an anonymous request with a bad path ID or a missing query ID returns 401 on every GET route. A signed-in user gets 422 on the workspace route. The gaps are the malformed-query anonymous case, signed-in path coverage on the other routes, and the secret path with a bad ID (see the minors). I ran the two touched test files only (50 passed) and did not run the full suite.
