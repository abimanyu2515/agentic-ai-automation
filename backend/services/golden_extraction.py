"""
LLM extraction of golden cases from documents and Jira issues (spec 0023,
AC-7, AC-8, AC-24).

A PDF or DOCX file becomes text segments (PDF pages; DOCX paragraphs and table
rows, in document order). Segments are packed into chunks of at most
`extract_chunk_chars` characters on segment boundaries; a segment longer than
that is split on its paragraphs, and a paragraph still too long is split hard
at the last whitespace before the limit. Jira issues are packed whole, one
labelled block per issue.

Each chunk is one LLM call (analysis role, extraction prompt) inside
`collect_provenance()`, so every row carries the model and prompt that wrote
it. The answer is validated against a schema. A chunk whose call fails twice
fails the whole preview: partial results are never returned. More chunks than
`max_extract_chunks` fails before any call, so a preview stays bounded.

Document and issue text sit in the prompt inside a block marked as data. Jira
issues are labelled `I1`, `I2`, ... (never their real keys) and the server maps
the label back to the key, so PII masking cannot garble a key.
"""

from __future__ import annotations

import io
import logging
from dataclasses import dataclass
from typing import Callable, Protocol

from pydantic import BaseModel, Field

from backend.models.golden import GoldenRow

logger = logging.getLogger(__name__)

EXTRACT_PROMPT = "agents/golden_dataset/extract.md"
EXTRACT_JIRA_PROMPT = "agents/golden_dataset/extract_jira.md"
_SEGMENT_JOIN = "\n\n"


class ExtractionError(Exception):
    """An extraction the route answers with 422 and `detail`."""

    def __init__(self, detail: str):
        super().__init__(detail)
        self.detail = detail


class StructuredLLM(Protocol):
    def structured_generate(self, *, user: str, response_model, **kwargs): ...


# --- Answer schemas -----------------------------------------------------------


class ExtractedCase(BaseModel):
    ref_id: str | None = None
    title: str = ""
    preconditions: list[str] = Field(default_factory=list)
    steps: list[str] = Field(default_factory=list)
    expected_result: str = ""


class ExtractAnswer(BaseModel):
    cases: list[ExtractedCase] = Field(default_factory=list)


class ExtractedJiraCase(ExtractedCase):
    issue: str = Field(description="The label of the issue this case came from, I1, I2, ...")


class ExtractJiraAnswer(BaseModel):
    cases: list[ExtractedJiraCase] = Field(default_factory=list)


# --- Document text --------------------------------------------------------------


def pdf_segments(data: bytes) -> list[str]:
    """One segment per page."""
    import PyPDF2

    try:
        reader = PyPDF2.PdfReader(io.BytesIO(data))
        return [(page.extract_text() or "").strip() for page in reader.pages]
    except Exception:
        raise ExtractionError("The PDF file could not be read")


def docx_segments(data: bytes) -> list[str]:
    """One segment per paragraph and per table row, in document order. A table
    row is its cell texts joined with ` | ` (a merged cell is read once)."""
    from docx import Document
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    try:
        document = Document(io.BytesIO(data))
    except Exception:
        raise ExtractionError("The DOCX file could not be read")
    segments: list[str] = []
    for child in document.element.body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            segments.append(Paragraph(child, document).text.strip())
        elif tag == "tbl":
            for row in Table(child, document).rows:
                cells: list[str] = []
                for cell in row.cells:
                    text = cell.text.strip()
                    if text and (not cells or cells[-1] != text):
                        cells.append(text)
                segments.append(" | ".join(cells))
    return segments


def _hard_split(text: str, limit: int) -> list[str]:
    """Pieces of at most `limit` characters, cut at the last whitespace before
    the limit (or at the limit when there is none)."""
    pieces = []
    while len(text) > limit:
        cut = max(text.rfind(" ", 0, limit + 1), text.rfind("\n", 0, limit + 1), text.rfind("\t", 0, limit + 1))
        if cut <= 0:
            cut = limit
        pieces.append(text[:cut].strip())
        text = text[cut:].strip()
    if text:
        pieces.append(text)
    return [piece for piece in pieces if piece]


def _fit(segment: str, limit: int) -> list[str]:
    """A segment that fits stays whole; a longer one is split on its
    paragraphs, and a paragraph still too long is split hard."""
    if len(segment) <= limit:
        return [segment]
    pieces: list[str] = []
    for paragraph in segment.split("\n\n") if "\n\n" in segment else segment.split("\n"):
        paragraph = paragraph.strip()
        if paragraph:
            pieces.extend(_hard_split(paragraph, limit))
    return pieces


def chunk_segments(segments: list[str], limit: int) -> list[str]:
    """Packs segments, in order, into chunks of at most `limit` characters."""
    chunks: list[str] = []
    current = ""
    for segment in segments:
        segment = (segment or "").strip()
        if not segment:
            continue
        for piece in _fit(segment, limit):
            candidate = f"{current}{_SEGMENT_JOIN}{piece}" if current else piece
            if len(candidate) <= limit:
                current = candidate
            else:
                chunks.append(current)
                current = piece
    if current:
        chunks.append(current)
    return chunks


# --- Jira text --------------------------------------------------------------------

_ADF_BLOCKS = {
    "paragraph", "heading", "bulletList", "orderedList", "listItem", "blockquote",
    "codeBlock", "table", "tableRow", "panel", "rule", "mediaSingle", "taskList", "taskItem",
}


def adf_to_text(node) -> str:
    """Flattens Atlassian Document Format JSON to plain text. A plain string
    (Jira server, or an old API version) is returned as is."""
    if node is None:
        return ""
    if isinstance(node, str):
        return node
    if isinstance(node, list):
        return "".join(adf_to_text(child) for child in node)
    if not isinstance(node, dict):
        return ""
    kind = node.get("type")
    if kind == "text":
        return node.get("text", "")
    if kind == "hardBreak":
        return "\n"
    if kind in ("mention", "emoji"):
        attrs = node.get("attrs") or {}
        return attrs.get("text") or attrs.get("shortName") or ""
    if kind == "inlineCard":
        return (node.get("attrs") or {}).get("url", "")
    if kind == "tableCell" or kind == "tableHeader":
        return adf_to_text(node.get("content")).strip() + " | "
    inner = adf_to_text(node.get("content"))
    if kind == "listItem" or kind == "taskItem":
        return "- " + inner.strip() + "\n"
    if kind in _ADF_BLOCKS:
        return inner.rstrip() + "\n"
    return inner


def jira_issue_text(issue: dict) -> str:
    fields = issue.get("fields") or {}
    summary = (fields.get("summary") or "").strip()
    description = adf_to_text(fields.get("description"))
    lines = [line.rstrip() for line in description.splitlines()]
    body = "\n".join(lines).strip()
    while "\n\n\n" in body:
        body = body.replace("\n\n\n", "\n\n")
    return f"Summary: {summary}\n{body}".strip()


def _issue_block(label: str, text: str) -> str:
    return f'<issue label="{label}">\n{text}\n</issue>'


@dataclass
class JiraChunk:
    text: str
    keys: dict[str, str]  # label -> Jira key


def chunk_issues(issues: list[dict], limit: int) -> list[JiraChunk]:
    """Packs issues whole into chunks of at most `limit` characters. An issue
    longer than the limit sits alone in a chunk, cut to the limit, so each
    issue still gives at most one golden case."""
    chunks: list[JiraChunk] = []
    current: JiraChunk | None = None
    for issue in issues:
        key = str(issue.get("key") or "").strip()
        if not key:
            continue
        label_number = len(current.keys) + 1 if current else 1
        text = jira_issue_text(issue)
        block = _issue_block(f"I{label_number}", text)
        if current is not None and len(current.text) + len(_SEGMENT_JOIN) + len(block) <= limit:
            current.text += _SEGMENT_JOIN + block
            current.keys[f"I{label_number}"] = key
            continue
        if current is not None:
            chunks.append(current)
        block = _issue_block("I1", text)
        if len(block) > limit:
            room = max(limit - len(_issue_block("I1", "")), 1)
            block = _issue_block("I1", _hard_split(text, room)[0])
        current = JiraChunk(text=block, keys={"I1": key})
    if current is not None:
        chunks.append(current)
    return chunks


# --- Extraction ---------------------------------------------------------------------


@dataclass(frozen=True)
class ExtractionConfig:
    chunk_chars: int = 20000
    max_chunks: int = 10
    max_cases: int = 2000
    timeout_seconds: int = 180

    @classmethod
    def from_settings(cls) -> "ExtractionConfig":
        from backend.config.settings import get_settings

        c = get_settings().golden_dataset
        return cls(
            chunk_chars=c.extract_chunk_chars,
            max_chunks=c.max_extract_chunks,
            max_cases=c.max_cases,
            timeout_seconds=c.extract_timeout_seconds,
        )


@dataclass
class ExtractionResult:
    rows: list[GoldenRow]
    warnings: list[str]


def _row(case: ExtractedCase, provenance, ref_id: str | None = None, source_ref: str | None = None) -> GoldenRow:
    return GoldenRow(
        ref_id=ref_id if ref_id is not None else ((case.ref_id or "").strip() or None),
        title=(case.title or "").strip(),
        preconditions=[p.strip() for p in case.preconditions if p and p.strip()],
        steps=[s.strip() for s in case.steps if s and s.strip()],
        expected_result=(case.expected_result or "").strip(),
        ai_provenance={"content": provenance} if provenance is not None else {},
        source_ref=source_ref,
    )


class GoldenExtractor:
    def __init__(self, llm: StructuredLLM | None = None, config: ExtractionConfig | None = None):
        self._llm = llm
        self._config = config

    @property
    def config(self) -> ExtractionConfig:
        return self._config or ExtractionConfig.from_settings()

    def _extract_llm(self) -> StructuredLLM:
        if self._llm is None:
            from backend.services.llm import LLMService

            self._llm = LLMService(role="analysis", agent="golden_dataset_agent")
        return self._llm

    def _call(self, prompt_name: str, text: str, response_model, check: Callable | None = None):
        """One chunk: two attempts, then `ExtractionError("extraction failed")`."""
        from backend.services.ai_provenance import collect_provenance
        from backend.utils.prompts import load_prompt

        last_error: Exception | None = None
        for attempt in (1, 2):
            try:
                with collect_provenance() as record:
                    prompt = load_prompt(prompt_name, document=text)
                    answer = self._extract_llm().structured_generate(
                        user=prompt,
                        response_model=response_model,
                        max_retries=1,
                        timeout=self.config.timeout_seconds,
                    )
                if check is not None:
                    check(answer)
                return answer, record.result()
            except Exception as exc:
                last_error = exc
                logger.info("Golden extraction call failed: attempt=%s error=%s", attempt, exc)
        logger.warning("Golden extraction failed after two attempts: %s", last_error)
        raise ExtractionError("extraction failed")

    def _cap(self, rows: list[GoldenRow]) -> ExtractionResult:
        max_cases = self.config.max_cases
        warnings = []
        if len(rows) > max_cases:
            warnings.append(
                f"The extraction found {len(rows)} cases; only the first {max_cases} are shown, the rest were dropped"
            )
            logger.warning("Golden extraction dropped %s rows past max_cases=%s", len(rows) - max_cases, max_cases)
            rows = rows[:max_cases]
        return ExtractionResult(rows=rows, warnings=warnings)

    def extract_document(self, segments: list[str]) -> ExtractionResult:
        """AC-7: chunks a document's segments and extracts golden cases."""
        config = self.config
        if not any((segment or "").strip() for segment in segments):
            raise ExtractionError("no text found (scanned PDF?)")
        chunks = chunk_segments(segments, config.chunk_chars)
        if len(chunks) > config.max_chunks:
            raise ExtractionError("document too large, split it or use CSV")
        rows: list[GoldenRow] = []
        for chunk in chunks:
            answer, provenance = self._call(EXTRACT_PROMPT, chunk, ExtractAnswer)
            rows.extend(_row(case, provenance) for case in answer.cases)
        return self._cap(rows)

    def extract_jira(self, issues: list[dict]) -> ExtractionResult:
        """AC-8: one golden case per issue, its ref id and source ref the key."""
        config = self.config
        chunks = chunk_issues(issues, config.chunk_chars)
        if len(chunks) > config.max_chunks:
            raise ExtractionError("too many issues to extract at once, narrow the JQL or use CSV")
        rows: list[GoldenRow] = []
        for chunk in chunks:
            def check(answer: ExtractJiraAnswer, labels=chunk.keys):
                for case in answer.cases:
                    if (case.issue or "").strip().upper() not in labels:
                        raise ValueError(f"extractor returned unknown issue {case.issue!r}")

            answer, provenance = self._call(EXTRACT_JIRA_PROMPT, chunk.text, ExtractJiraAnswer, check)
            seen: set[str] = set()
            for case in answer.cases:
                label = case.issue.strip().upper()
                if label in seen:
                    continue  # one golden case per issue
                seen.add(label)
                key = chunk.keys[label]
                rows.append(_row(case, provenance, ref_id=key, source_ref=key))
        return self._cap(rows)
