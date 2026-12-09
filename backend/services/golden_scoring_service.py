"""
Golden scoring (spec 0023): judge each test case against its project's own
golden cases, and read the stored scores back.

Scoring a test case: a text shortlist keeps the 3 most similar golden cases
(title 30 percent, steps 70 percent), skipping any golden copy promoted from
that same test case (AC-17). Below the minimum similarity the score is 0 with
no LLM call. Otherwise one judge call (analysis role) sees the test case and
the candidates labelled `C1` to `C3`, never their real ref ids, so PII masking
cannot garble them (AC-18). The server maps the label back and sets the
verdict from the score. A failed call is retried once (AC-19).

Reading: `comparison` and `summary` only read stored scores; they never call
the LLM (AC-21, AC-22). A score is stale when the test case's content hash or
the project's golden set fingerprint has changed since it was scored (AC-20).
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Iterable, Protocol
from uuid import UUID

from pydantic import BaseModel, Field

from backend.models.golden import (
    REASON_MAX,
    GoldenScore,
    GoldenTestCase,
    GoldenVerdict,
    golden_set_fingerprint,
    hash_test_case,
    verdict_for,
)
from backend.models.test_case import TestCase
from backend.repository.golden_repository import GoldenRepository, get_golden_repository
from backend.services.ai_provenance import collect_provenance

logger = logging.getLogger(__name__)

JUDGE_PROMPT = "agents/golden_dataset/judge.md"
NO_CANDIDATE_REASON = "No similar golden case"
LABELS = ("C1", "C2", "C3")


class JudgeAnswer(BaseModel):
    best: str | None = Field(default=None, description="C1, C2, C3, or null when none is equivalent")
    score: float = Field(ge=0, le=100)
    reason: str = ""


class StructuredLLM(Protocol):
    def structured_generate(self, *, user: str, response_model, **kwargs): ...


class JudgeFailed(Exception):
    """The judge call failed twice for one test case (AC-19)."""


@dataclass(frozen=True)
class ScoringConfig:
    shortlist_size: int = 3
    shortlist_min_similarity: float = 0.2
    match_threshold: float = 80
    partial_threshold: float = 60
    judge_timeout_seconds: int = 60

    @classmethod
    def from_settings(cls) -> "ScoringConfig":
        from backend.config.settings import get_settings

        c = get_settings().golden_dataset
        return cls(
            shortlist_size=c.shortlist_size,
            shortlist_min_similarity=c.shortlist_min_similarity,
            match_threshold=c.match_threshold,
            partial_threshold=c.partial_threshold,
            judge_timeout_seconds=c.judge_timeout_seconds,
        )


def _ratio(a: str, b: str) -> float:
    if not a and not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


def similarity(test_case: TestCase, golden: GoldenTestCase) -> float:
    """Title 30 percent, steps 70 percent, over lowercased text."""
    title = _ratio(test_case.title.lower(), golden.title.lower())
    steps = _ratio(" ".join(test_case.steps).lower(), " ".join(golden.steps).lower())
    return title * 0.3 + steps * 0.7


def shortlist(test_case: TestCase, cases: Iterable[GoldenTestCase], size: int = 3) -> list[tuple[float, GoldenTestCase]]:
    """AC-17: the most similar golden cases, never the test case's own promoted copy."""
    ranked = [
        (similarity(test_case, case), case)
        for case in cases
        if case.source_test_case_id != test_case.id
    ]
    ranked.sort(key=lambda pair: (-pair[0], pair[1].ref_id.lower()))
    return ranked[:size]


def _case_text(title: str, preconditions: list[str], steps: list[str], expected_result: str) -> str:
    return json.dumps(
        {
            "title": title,
            "preconditions": preconditions,
            "steps": steps,
            "expected_result": expected_result,
        },
        ensure_ascii=False,
        indent=2,
    )


def _candidates_text(candidates: list[GoldenTestCase]) -> str:
    blocks = []
    for label, case in zip(LABELS, candidates):
        text = _case_text(case.title, case.preconditions, case.steps, case.expected_result)
        blocks.append(f'<candidate label="{label}">\n{text}\n</candidate>')
    return "\n".join(blocks)


def is_stale(score: GoldenScore, test_case: TestCase, fingerprint: str) -> bool:
    current = hash_test_case(test_case.title, test_case.preconditions, test_case.steps, test_case.expected_result)
    return score.test_case_hash != current or score.golden_set_fingerprint != fingerprint


class GoldenScoringService:
    def __init__(
        self,
        repo: GoldenRepository | None = None,
        llm: StructuredLLM | None = None,
        config: ScoringConfig | None = None,
    ):
        self._repo = repo
        self._llm = llm
        self._config = config

    @property
    def repo(self) -> GoldenRepository:
        return self._repo or get_golden_repository()

    @property
    def config(self) -> ScoringConfig:
        return self._config or ScoringConfig.from_settings()

    def _judge_llm(self) -> StructuredLLM:
        if self._llm is None:
            from backend.services.llm import LLMService

            self._llm = LLMService(role="analysis", agent="golden_dataset_agent")
        return self._llm

    # --- Scoring ---------------------------------------------------------

    def score_test_case(
        self, project_id: UUID, test_case: TestCase, cases: list[GoldenTestCase], fingerprint: str
    ) -> GoldenScore:
        """Judge one test case against the golden snapshot of its run. Raises
        `JudgeFailed` after two failed judge calls; nothing is saved then."""
        config = self.config
        content_hash = hash_test_case(
            test_case.title, test_case.preconditions, test_case.steps, test_case.expected_result
        )
        ranked = shortlist(test_case, cases, config.shortlist_size)
        if not ranked or ranked[0][0] < config.shortlist_min_similarity:
            return GoldenScore(
                test_case_id=test_case.id,
                project_id=project_id,
                score=0,
                verdict=GoldenVerdict.NO_MATCH,
                reason=NO_CANDIDATE_REASON,
                test_case_hash=content_hash,
                golden_set_fingerprint=fingerprint,
            )
        candidates = [case for _, case in ranked]
        answer, provenance = self._judge(test_case, candidates)
        chosen = candidates[LABELS.index(answer.best)] if answer.best else None
        score = round(float(answer.score), 1)
        return GoldenScore(
            test_case_id=test_case.id,
            project_id=project_id,
            score=score,
            verdict=verdict_for(score, config.match_threshold, config.partial_threshold),
            reason=(answer.reason or "").strip()[:REASON_MAX],
            golden_test_case_id=chosen.id if chosen else None,
            golden_ref_id=chosen.ref_id if chosen else None,
            golden_title=chosen.title if chosen else None,
            test_case_hash=content_hash,
            golden_set_fingerprint=fingerprint,
            ai_provenance={"score": provenance} if provenance is not None else {},
        )

    def _judge(self, test_case: TestCase, candidates: list[GoldenTestCase]):
        from backend.utils.prompts import load_prompt

        labels = LABELS[: len(candidates)]
        last_error: Exception | None = None
        for attempt in (1, 2):
            try:
                with collect_provenance() as record:
                    prompt = load_prompt(
                        JUDGE_PROMPT,
                        test_case=_case_text(
                            test_case.title, test_case.preconditions, test_case.steps, test_case.expected_result
                        ),
                        candidates=_candidates_text(candidates),
                    )
                    answer = self._judge_llm().structured_generate(
                        user=prompt,
                        response_model=JudgeAnswer,
                        max_retries=1,
                        timeout=self.config.judge_timeout_seconds,
                    )
                best = (answer.best or "").strip().upper() or None
                if best is not None and best not in labels:
                    raise ValueError(f"judge returned unknown candidate {answer.best!r}")
                answer.best = best
                return answer, record.result()
            except Exception as exc:
                last_error = exc
                logger.info(
                    "Golden judge call failed: test_case_id=%s attempt=%s error=%s", test_case.id, attempt, exc
                )
        raise JudgeFailed(str(last_error) or type(last_error).__name__)

    # --- Reading ---------------------------------------------------------

    def comparison(self, project_id: UUID, test_cases: list[TestCase]) -> dict[str, dict]:
        """AC-21: stored scores only, per test case."""
        cases = self.repo.list_cases(project_id)
        if not cases:
            return {str(tc.id): _comparison_entry("na") for tc in test_cases}
        fingerprint = golden_set_fingerprint(cases)
        scores = {s.test_case_id: s for s in self.repo.list_scores(project_id)}
        result = {}
        for tc in test_cases:
            score = scores.get(tc.id)
            if score is None:
                result[str(tc.id)] = _comparison_entry("not_scored")
                continue
            entry = _comparison_entry("scored")
            entry.update({
                "match_found": score.golden_test_case_id is not None and score.verdict != GoldenVerdict.NO_MATCH,
                "similarity_percentage": score.score,
                "verdict": score.verdict.value,
                "reason": score.reason,
                "golden_test_case": (
                    {"id": str(score.golden_test_case_id), "ref_id": score.golden_ref_id, "title": score.golden_title}
                    if score.golden_ref_id else None
                ),
                "stale": is_stale(score, tc, fingerprint),
                "scored_at": score.scored_at.isoformat(),
                "ai_provenance": {k: v.model_dump(mode="json") for k, v in score.ai_provenance.items()},
            })
            result[str(tc.id)] = entry
        return result

    def summary(
        self, cases: list[GoldenTestCase], test_cases: list[TestCase], scores: list[GoldenScore]
    ) -> tuple[dict, set[UUID]]:
        """AC-22: count, average of fresh scores, and golden cases no fresh
        match or partial points at (coverage gaps). Returns the gap ids too."""
        fingerprint = golden_set_fingerprint(cases)
        by_id = {tc.id: tc for tc in test_cases}
        fresh = [s for s in scores if s.test_case_id in by_id and not is_stale(s, by_id[s.test_case_id], fingerprint)]
        covered = {
            s.golden_test_case_id for s in fresh
            if s.golden_test_case_id is not None and s.verdict in (GoldenVerdict.MATCH, GoldenVerdict.PARTIAL)
        }
        gaps = {case.id for case in cases if case.id not in covered}
        average = round(sum(s.score for s in fresh) / len(fresh), 1) if fresh else None
        return (
            {
                "count": len(cases),
                "average_score": average,
                "scored_count": len(fresh),
                "coverage_gaps": len(gaps) if fresh else None,
            },
            gaps,
        )

    def needs_scoring(
        self, project_id: UUID, test_cases: list[TestCase], fingerprint: str, rescore_all: bool
    ) -> list[UUID]:
        """AC-15: every listed test case, or only those missing or stale."""
        if rescore_all:
            return [tc.id for tc in test_cases]
        scores = {s.test_case_id: s for s in self.repo.list_scores(project_id)}
        return [
            tc.id for tc in test_cases
            if tc.id not in scores or is_stale(scores[tc.id], tc, fingerprint)
        ]


def _comparison_entry(status: str) -> dict:
    return {
        "status": status,
        "match_found": False,
        "similarity_percentage": None,
        "verdict": None,
        "reason": None,
        "golden_test_case": None,
        "stale": False,
        "scored_at": None,
        "ai_provenance": None,
    }
