"""Spec 0018: the compliance documents in docs/compliance/ stay true.

The markdown tables are the single source. Each test derives the truth from
code and the shipped defaults, compares, and names the file to edit. No
network, LLM, database, or browser is used.
"""
from __future__ import annotations

import ast
import importlib
import inspect
import re
from pathlib import Path

import pytest
import yaml

from backend.services.workspace_paths import FRONTEND_ROOT

REPO = Path(__file__).resolve().parents[2]
DOCS = REPO / "docs" / "compliance"
PROVIDERS_MD = "docs/compliance/providers.md"
RETENTION_MD = "docs/compliance/retention.md"
SYSTEM_MD = "docs/compliance/system-description.md"
DATA_FLOW_MD = "docs/compliance/data-flow.md"
RISK_MD = "docs/compliance/risk-classification.md"
README_MD = "docs/compliance/README.md"
DEFAULT_CONFIG = REPO / "backend" / "config" / "default_config.yaml"

PROVIDERS_COLUMNS = ["Service", "Kind", "Data sent", "Code location"]
RETENTION_COLUMNS = ["Data", "Limit", "Source"]
GAPS_COLUMNS = ["Data", "Where it lives", "Suggested limit"]
AGENTS_COLUMNS = ["Node", "What it does", "Uses an LLM"]
SIGN_OFF_COLUMNS = ["Name", "Role", "Date", "Decision"]

KINDS = {"llm", "llm-local", "tracing", "knowledge", "issue-tracker", "email", "hosting", "identity", "page-reader", "driver-download", "package-download", "target-app", "internal"}

# Adding a new client library means adding it here (spec 0018, AC-7).
NETWORK_MODULES = (
    "httpx", "requests", "aiohttp", "smtplib", "urllib.request",
    "litellm", "langsmith", "openai", "anthropic", "jira",
)
PY_EXCLUDED_PREFIXES = ("backend/tests/",)
EXCLUDED_DIRS = {".venv", "node_modules", "__pycache__"}
# Like PY_EXCLUDED_PREFIXES: the app's own unit and browser tests are not shipped code.
TS_EXCLUDED_DIRS = {"node_modules", ".next", "artifacts", "tests", "e2e"}
TS_NETWORK = re.compile(r"\bfetch\(|\baxios\b")
BACKTICKED = re.compile(r"`([^`]+)`")
NUMBER = re.compile(r"\d+(\.\d+)?")
# A source whose name ends in a time unit must be written in that unit.
TIME_UNITS = ("seconds", "minutes", "hours", "days")


# ---------------------------------------------------------------- parsing

def _split_row(line: str) -> list[str]:
    body = line.strip()
    if body.startswith("|"):
        body = body[1:]
    if body.endswith("|") and not body.endswith("\\|"):
        body = body[:-1]
    return [cell.strip().replace("\\|", "|") for cell in re.split(r"(?<!\\)\|", body)]


def read_table(doc: str, heading: str, columns: list[str], text: str | None = None) -> list[dict[str, str]]:
    """Rows of the first markdown table after `## <heading>`, as dicts.
    Fails with a message naming the document when the table or header is wrong."""
    missing = f"{doc} has no '## {heading}' table with columns {columns}"
    if text is None:
        path = REPO / doc
        assert path.is_file(), missing
        text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    try:
        start = next(i for i, line in enumerate(lines) if line.strip() == f"## {heading}")
    except StopIteration:
        pytest.fail(missing)
    i = start + 1
    while i < len(lines) and not lines[i].lstrip().startswith("|"):
        if lines[i].startswith("## "):
            pytest.fail(missing)
        i += 1
    table = []
    while i < len(lines) and lines[i].lstrip().startswith("|"):
        table.append(lines[i])
        i += 1
    if len(table) < 2 or _split_row(table[0]) != columns:
        pytest.fail(missing)
    return [dict(zip(columns, _split_row(line))) for line in table[2:]]


def cited_paths(cell: str) -> list[str]:
    return [token.strip() for token in BACKTICKED.findall(cell)]


def is_covered(file: str, paths: list[str]) -> bool:
    return any(file == p or (p.endswith("/") and file.startswith(p)) for p in paths)


def providers() -> list[dict[str, str]]:
    return read_table(PROVIDERS_MD, "Providers", PROVIDERS_COLUMNS)


def all_cited_paths() -> list[str]:
    return [p for row in providers() for p in cited_paths(row["Code location"])]


def provider_key(service_cell: str) -> str | None:
    match = re.match(r"\s*`([^`]+)`", service_cell)
    return match.group(1) if match else None


# ---------------------------------------------------------------- scans

def _matches_network(name: str) -> bool:
    return any(name == m or name.startswith(m + ".") for m in NETWORK_MODULES)


def network_imports(path: Path) -> set[str]:
    """Network modules a Python file imports anywhere, including in functions."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found |= {a.name for a in node.names if _matches_network(a.name)}
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            if _matches_network(node.module):
                found.add(node.module)
            for alias in node.names:
                dotted = f"{node.module}.{alias.name}"
                if _matches_network(dotted):
                    found.add(dotted)
    return found


def python_files_with_network_imports() -> dict[str, set[str]]:
    result = {}
    for path in sorted((REPO / "backend").rglob("*.py")):
        rel = path.relative_to(REPO).as_posix()
        if rel.startswith(PY_EXCLUDED_PREFIXES) or EXCLUDED_DIRS & set(path.parts):
            continue
        modules = network_imports(path)
        if modules:
            result[rel] = modules
    return result


def ts_files_with_network_calls() -> list[str]:
    root = FRONTEND_ROOT
    result = []
    for path in sorted(root.rglob("*")):
        if path.suffix not in (".ts", ".tsx") or TS_EXCLUDED_DIRS & set(path.relative_to(root).parts):
            continue
        if TS_NETWORK.search(path.read_text(encoding="utf-8", errors="ignore")):
            result.append(path.relative_to(REPO).as_posix())
    return result


# ---------------------------------------------------------------- tests

def test_compliance_documents_exist():
    for doc in (README_MD, RISK_MD, SYSTEM_MD, DATA_FLOW_MD, PROVIDERS_MD, RETENTION_MD):
        assert (REPO / doc).is_file(), f"{doc} is missing"
    readme = (REPO / README_MD).read_text(encoding="utf-8")
    for name in ("risk-classification.md", "system-description.md", "data-flow.md", "providers.md", "retention.md"):
        assert name in readme, f"{README_MD} does not list {name}"
    read_table(RISK_MD, "Sign off", SIGN_OFF_COLUMNS)
    read_table(SYSTEM_MD, "Agents", AGENTS_COLUMNS)
    read_table(RETENTION_MD, "Retention", RETENTION_COLUMNS)
    read_table(RETENTION_MD, "Gaps", GAPS_COLUMNS)
    rows = providers()
    problems = [
        f"{PROVIDERS_MD} row '{row['Service']}' has kind '{row['Kind']}', expected one of {sorted(KINDS)}"
        for row in rows if row["Kind"] not in KINDS
    ]
    assert not problems, "\n".join(problems)


def test_providers_cover_network_clients():
    cited = all_cited_paths()
    problems = [
        f"{PROVIDERS_MD} cites {p}, which does not exist"
        for p in cited if not (REPO / p.rstrip("/")).exists()
    ]
    for file, modules in python_files_with_network_imports().items():
        if not is_covered(file, cited):
            problems.append(f"{file} imports {', '.join(sorted(modules))} but no row in {PROVIDERS_MD} lists it")
    for file in ts_files_with_network_calls():
        if not is_covered(file, cited):
            problems.append(f"{file} calls fetch/axios but no row in {PROVIDERS_MD} lists it")
    assert not problems, "\n".join(problems)


def test_providers_cover_llm_providers():
    from backend.services.llm import _PROVIDER_PREFIXES

    accepted = set(_PROVIDER_PREFIXES)
    listed = {
        provider_key(row["Service"]): row["Service"]
        for row in providers() if row["Kind"] in ("llm", "llm-local")
    }
    problems = [
        f"LLM provider '{key}' in backend/services/llm.py has no row in {PROVIDERS_MD}"
        for key in sorted(accepted - set(listed))
    ]
    problems += [
        f"{PROVIDERS_MD} names provider '{key}', which backend/services/llm.py does not accept"
        for key in sorted(set(listed) - accepted, key=str)
    ]
    assert not problems, "\n".join(problems)


def service_name(cell: str) -> str:
    """The readable part of a Service cell: `gemini` Google Gemini -> Google Gemini."""
    return BACKTICKED.sub("", cell).strip() or (provider_key(cell) or cell)


def names_service(text: str, name: str) -> bool:
    """Whole words, exact case: a lower case Mermaid node id such as `ragflow`
    does not count as naming RAGFlow."""
    return re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text) is not None


def test_data_flow_names_every_provider():
    text = (REPO / DATA_FLOW_MD).read_text(encoding="utf-8")
    problems = [
        f"{DATA_FLOW_MD} does not mention provider '{service_name(row['Service'])}'"
        for row in providers()
        if row["Kind"] != "internal" and not names_service(text, service_name(row["Service"]))
    ]
    assert not problems, "\n".join(problems)


def resolve_source(source: str, config: dict):
    """Value a Retention Source names, or raise LookupError when it does not exist."""
    if source.startswith("config:"):
        value = config
        for key in source[len("config:"):].split("."):
            if not isinstance(value, dict) or key not in value:
                raise LookupError(source)
            value = value[key]
        return value
    module, _, constant = source.partition(":")
    if not module or not constant:
        raise LookupError(source)
    try:
        return getattr(importlib.import_module(module), constant)
    except (ImportError, AttributeError) as exc:
        raise LookupError(source) from exc


def retention_problems(config: dict, text: str | None = None) -> list[str]:
    retention = read_table(RETENTION_MD, "Retention", RETENTION_COLUMNS, text)
    gaps = read_table(RETENTION_MD, "Gaps", GAPS_COLUMNS, text)
    problems = []
    kept_forever = set()
    for row in retention:
        data, limit = row["Data"], row["Limit"]
        source = row["Source"].strip().strip("`").strip()
        if source == "none":
            kept_forever.add(data)
            continue
        if source == "external":
            continue
        try:
            value = resolve_source(source, config)
        except LookupError:
            problems.append(f"{RETENTION_MD} row '{data}' names source {source}, which does not exist")
            continue
        number = NUMBER.search(limit)
        try:
            matches = number is not None and float(number.group(0)) == float(value)
        except (TypeError, ValueError):
            matches = False
        if not matches:
            problems.append(f"{RETENTION_MD} row '{data}' says {limit} but {source} is {value}")
            continue
        unit = next((u for u in TIME_UNITS if source.lower().endswith(u)), None)
        if unit and not re.search(rf"\b{unit}\b", limit.lower()):
            problems.append(f"{RETENTION_MD} row '{data}' says {limit} but {source} is in {unit}")
    gap_names = {row["Data"] for row in gaps}
    problems += [
        f"{RETENTION_MD}: '{data}' is kept until deleted but missing from Gaps"
        for data in sorted(kept_forever - gap_names)
    ]
    problems += [
        f"{RETENTION_MD}: Gaps row '{data}' has no Retention row with source none"
        for data in sorted(gap_names - kept_forever)
    ]
    return problems


def test_retention_matches_code():
    # Shipped defaults only: never get_settings(), which merges .env and override.yaml.
    config = yaml.safe_load(DEFAULT_CONFIG.read_text(encoding="utf-8"))
    problems = retention_problems(config)
    assert not problems, "\n".join(problems)


def workflow_node_names() -> set[str]:
    from backend.agents.base import BaseAgent
    from backend.agents.knowledge_retrieval_agent import STAGE_NODES
    from backend.graph.workflow import build_graph

    class PassThrough(BaseAgent):
        name = "Pass Through"

        def run(self, state):
            return state

    # Read the agent parameters from build_graph itself, so adding or removing
    # one never breaks this test before it can compare the node names.
    params = inspect.signature(build_graph).parameters
    agents = {name: PassThrough() for name in params if name.endswith("_agent")}
    if "knowledge_retrieval_agents" in params:
        agents["knowledge_retrieval_agents"] = {stage: PassThrough() for stage in STAGE_NODES}
    compiled = build_graph(**agents)
    return set(compiled.get_graph().nodes) - {"__start__", "__end__"}


def test_agents_match_workflow_graph():
    nodes = workflow_node_names()
    rows = {row["Node"].strip().strip("`") for row in read_table(SYSTEM_MD, "Agents", AGENTS_COLUMNS)}
    problems = [f"workflow node '{n}' has no row in {SYSTEM_MD}" for n in sorted(nodes - rows)]
    problems += [
        f"{SYSTEM_MD} has a row for '{n}', which is not a node of the workflow graph"
        for n in sorted(rows - nodes)
    ]
    assert not problems, "\n".join(problems)


# ---------------------------------------------------------------- the checks catch drift

def test_scan_flags_network_imports_inside_functions_but_not_urllib_parse(tmp_path):
    sample = tmp_path / "sample.py"
    sample.write_text(
        "from urllib.parse import urlparse\n"
        "from urllib import request\n"
        "def f():\n"
        "    import httpx\n",
        encoding="utf-8",
    )
    assert network_imports(sample) == {"urllib.request", "httpx"}


def test_retention_check_names_a_changed_limit():
    config = yaml.safe_load(DEFAULT_CONFIG.read_text(encoding="utf-8"))
    config["chat"]["retention_days"] = 30
    problems = retention_problems(config)
    assert any("config:chat.retention_days is 30" in p and RETENTION_MD in p for p in problems), problems


def test_retention_check_names_a_changed_unit():
    config = yaml.safe_load(DEFAULT_CONFIG.read_text(encoding="utf-8"))
    text = (REPO / RETENTION_MD).read_text(encoding="utf-8").replace("| 90 days |", "| 90 hours |")
    problems = retention_problems(config, text)
    assert any("config:chat.retention_days is in days" in p for p in problems), problems


def test_data_flow_check_ignores_a_lower_case_node_id():
    assert names_service('ragflow["RAGFlow"]', "RAGFlow")
    assert not names_service('ragflow["Knowledge base"]', "RAGFlow")
    assert not names_service("RAGFlowX", "RAGFlow")
