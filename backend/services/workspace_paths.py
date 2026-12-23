"""
Where the Next.js app and its run files live (spec 0014).

The only module that names these folders. They resolve from this file, never
from the current folder, so they work however the server is started.
"""

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
FRONTEND_ROOT = REPO_ROOT / "frontend"
# The TypeScript engine, the scan helpers, and the shared element extractor.
ENGINE_ROOT = FRONTEND_ROOT / "lib" / "playwright"
# One folder per test case, overwritten by its next run.
ARTIFACTS_ROOT = FRONTEND_ROOT / "artifacts"
# One folder per execution.
PUBLIC_ARTIFACTS_ROOT = FRONTEND_ROOT / "public" / "artifacts"
# Captured run files, by project (spec 0026). Read and written through `RunFileService` only.
RUN_FILES_ROOT = REPO_ROOT / "data" / "run_files"
# Saved browser sessions of the tested apps. Never under `public/`.
SESSIONS_ROOT = ARTIFACTS_ROOT / "sessions"
# Temporary spec files of the script type check.
VALIDATION_ROOT = ARTIFACTS_ROOT / ".validation"
# Selenium JavaScript safety rules and harness helpers (spec 0029).
SELENIUM_JS_ROOT = FRONTEND_ROOT / "lib" / "selenium"
# Built once and reused (spec 0029): the Java and C# safety checkers, the Java
# jars and harness classes, keyed by a hash of their sources.
SELENIUM_CACHE_ROOT = ARTIFACTS_ROOT / ".selenium"
