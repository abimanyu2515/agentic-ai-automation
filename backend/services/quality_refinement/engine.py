"""Score, refine, and rescore generated output before human review (spec 0027).

`QualityRefinementService.optimize(items, adapter, ...)` takes the items one
generator call produced and returns the best version of each, with a
`QualityReport` that holds the initial score, every round, and the final score.

    round 0   one batched judge call scores every item (0 to 100) and lists its gaps
    round n   each item below the target gets one refine call with its gaps,
              then the refined versions are scored again in one batched call

A refined version replaces the best one only when it is valid for its artifact,
scores at least `min_gain` more, and passes the adapter's `verify` check (a trial
run for a recorded script). An item stops at the target, at a round with
no accepted gain, at `max_iterations`, at the time budget, or at an error, so the
loop always ends and never keeps a worse version.

The service never raises. A failed call keeps the best version so far, and a
failed first judge call keeps every item as generated with no report. Turned off,
it changes nothing and makes no call, so generation is exactly as before.
"""

from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable

from pydantic import BaseModel, Field, field_validator

from backend.models.ai_provenance import AIProvenance
from backend.models.quality import QualityReport, QualityRound, StopReason, clean_gaps
from backend.services.ai_provenance import collect_provenance
from backend.services.llm_context import run_in_context
from backend.utils.prompts import load_prompt

logger = logging.getLogger(__name__)

JUDGE_TIMEOUT_SECONDS = 120
REFINE_TIMEOUT_SECONDS = 180
MAX_PARALLEL_REFINES = 4
INVALID_GAP = "The refined version broke a rule of its format, so it was not used"


class _JudgeResult(BaseModel):
    item_number: int = Field(ge=1)
    score: float = Field(ge=0.0, le=100.0)
    criteria: dict[str, float] = Field(default_factory=dict)
    gaps: list[str] = Field(default_factory=list)

    @field_validator("criteria", mode="before")
    @classmethod
    def _numbers_only(cls, value):
        if not isinstance(value, dict):
            return {}
        cleaned = {}
        for key, score in value.items():
            try:
                cleaned[str(key)[:60]] = max(0.0, min(100.0, float(score)))
            except (TypeError, ValueError):
                continue
        return cleaned

    @field_validator("gaps", mode="before")
    @classmethod
    def _gaps(cls, value):
        return clean_gaps(value if isinstance(value, list) else [value] if value else [])


class _JudgeBatch(BaseModel):
    results: list[_JudgeResult] = Field(min_length=1)


class RefinementError(Exception):
    """A judge or refine call gave nothing usable."""


@dataclass
class RefinementOutcome:
    """The best version of each item, its report (None when it was never scored),
    and the provenance of the refine call that wrote it (None when it is the
    generator's own version)."""
    items: list[Any]
    reports: list[QualityReport | None]
    provenance: list[AIProvenance | None]

    @property
    def scored(self) -> list[QualityReport]:
        return [report for report in self.reports if report is not None]

    def summary(self, noun: str) -> str | None:
        """One activity line with counts and scores only, or None when nothing was scored."""
        scored = self.scored
        if not scored:
            return None
        refined = sum(1 for report in scored if report.best_iteration > 0)
        rounds = max((len(report.rounds) - 1 for report in scored), default=0)
        below = sum(1 for report in scored if report.final_score < report.target_score)
        initial = sum(report.initial_score for report in scored) / len(scored)
        final = sum(report.final_score for report in scored) / len(scored)
        return (
            f"Quality check of {len(scored)} {noun}(s): avg {initial:.0f} → {final:.0f} · "
            f"{refined} refined · up to {rounds} round(s) · {below} below target {scored[0].target_score:.0f}"
        )


@dataclass
class _Track:
    best: Any
    best_score: float
    best_criteria: dict[str, float]
    best_gaps: list[str]
    rounds: list[QualityRound]
    best_iteration: int = 0
    provenance: AIProvenance | None = None
    stopped: StopReason | None = None


@dataclass
class RefinementContext:
    """What the prompts are filled with, beyond the item itself.

    `variables` go to both the judge and the refine prompt. `lessons` (reviewer
    feedback of the project) go only to the refine prompt, so the judge scores
    against its fixed rubric."""
    variables: dict[str, str] = field(default_factory=dict)
    lessons: str = ""


class QualityRefinementService:
    def __init__(
        self,
        judge_llm=None,
        *,
        enabled: bool | None = None,
        target_score: float | None = None,
        max_iterations: int | None = None,
        min_gain: float | None = None,
        time_budget_seconds: float | None = None,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._judge_llm = judge_llm
        self._enabled = enabled
        self._target_score = target_score
        self._max_iterations = max_iterations
        self._min_gain = min_gain
        self._time_budget = time_budget_seconds
        self._clock = clock

    # ------------------------------------------------------------- settings

    @staticmethod
    def _config():
        from backend.config.settings import get_settings

        return get_settings().refinement

    @property
    def enabled(self) -> bool:
        if self._enabled is not None:
            return self._enabled
        return self._config().enabled

    def enabled_for(self, adapter) -> bool:
        if not self.enabled:
            return False
        if self._enabled is not None:
            return True
        return bool(getattr(self._config().artifacts, adapter.settings_key, True))

    def _setting(self, explicit, name: str):
        return explicit if explicit is not None else getattr(self._config(), name)

    @property
    def judge_llm(self):
        if self._judge_llm is None:
            from backend.services.llm import LLMService

            self._judge_llm = LLMService(role="analysis", agent="quality_judge")
        return self._judge_llm

    # ------------------------------------------------------------- the loop

    def optimize(
        self,
        items: list,
        adapter,
        refine_llm,
        context: RefinementContext | None = None,
        *,
        max_iterations: int | None = None,
    ) -> RefinementOutcome:
        """`max_iterations` overrides the setting for this call; 0 scores without refining."""
        items = list(items)
        unchanged = RefinementOutcome(items, [None] * len(items), [None] * len(items))
        if not items or not self.enabled_for(adapter):
            return unchanged
        try:
            return self._optimize(items, adapter, refine_llm, context or RefinementContext(), max_iterations)
        except Exception as exc:  # never fail generation because of refinement
            logger.warning("Quality refinement of %s skipped: %s", adapter.noun, type(exc).__name__)
            return unchanged

    def score(self, items: list, adapter, context: RefinementContext | None = None) -> RefinementOutcome:
        """Judge the items and report their scores, never changing them: one judge
        call, no refine call. For output that must stay exactly as it is, such as a
        script already verified against the live page."""
        return self.optimize(items, adapter, None, context, max_iterations=0)

    def _optimize(
        self, items, adapter, refine_llm, context: RefinementContext, max_iterations_override: int | None = None,
    ) -> RefinementOutcome:
        target = float(self._setting(self._target_score, "target_score"))
        max_iterations = int(
            max_iterations_override
            if max_iterations_override is not None
            else self._setting(self._max_iterations, "max_iterations")
        )
        min_gain = float(self._setting(self._min_gain, "min_gain"))
        budget = float(self._setting(self._time_budget, "time_budget_seconds"))
        started = self._clock()

        try:
            first, judge_provenance = self._judge(items, adapter, context)
        except Exception as exc:
            logger.warning("Quality judge failed for %s, items kept as generated: %s", adapter.noun, exc)
            return RefinementOutcome(items, [None] * len(items), [None] * len(items))

        tracks = []
        for item, result in zip(items, first):
            track = _Track(
                best=item, best_score=result.score, best_criteria=result.criteria, best_gaps=result.gaps,
                rounds=[QualityRound(iteration=0, score=result.score, criteria=result.criteria,
                                     gaps=result.gaps, accepted=True)],
            )
            if result.score >= target:
                track.stopped = StopReason.TARGET_REACHED
            elif max_iterations == 0:
                track.stopped = StopReason.SCORE_ONLY
            tracks.append(track)

        for iteration in range(1, max_iterations + 1):
            active = [track for track in tracks if track.stopped is None]
            if not active:
                break
            if self._clock() - started >= budget:
                for track in active:
                    track.stopped = StopReason.TIME_BUDGET
                break
            refined = self._refine_all(active, adapter, refine_llm, context)
            to_score: list[tuple[_Track, Any, AIProvenance | None]] = []
            for track, (candidate, provenance, failed) in zip(active, refined):
                if failed:
                    track.stopped = StopReason.ERROR
                elif candidate is None:
                    track.rounds.append(QualityRound(iteration=iteration, score=0.0, gaps=[INVALID_GAP]))
                    track.stopped = StopReason.NO_IMPROVEMENT
                else:
                    to_score.append((track, candidate, provenance))
            if not to_score:
                continue
            try:
                results, judge_provenance = self._judge([c for _, c, _ in to_score], adapter, context)
            except Exception as exc:
                logger.warning("Quality rescoring failed for %s: %s", adapter.noun, exc)
                for track, _, _ in to_score:
                    track.stopped = StopReason.ERROR
                continue
            for (track, candidate, provenance), result in zip(to_score, results):
                accepted = result.score >= track.best_score + min_gain
                gaps = result.gaps
                # Checked only for a version that won on score, since the check can be slow.
                if accepted and not self._verified(adapter, candidate):
                    accepted = False
                    gaps = clean_gaps([adapter.verify_gap, *result.gaps])
                track.rounds.append(QualityRound(
                    iteration=iteration, score=result.score, criteria=result.criteria,
                    gaps=gaps, accepted=accepted,
                ))
                if not accepted:
                    track.stopped = StopReason.NO_IMPROVEMENT
                    continue
                track.best, track.best_score = candidate, result.score
                track.best_criteria, track.best_gaps = result.criteria, result.gaps
                track.best_iteration, track.provenance = iteration, provenance
                if result.score >= target:
                    track.stopped = StopReason.TARGET_REACHED

        reports = []
        for track in tracks:
            reports.append(QualityReport(
                initial_score=track.rounds[0].score,
                final_score=track.best_score,
                target_score=target,
                best_iteration=track.best_iteration,
                rounds=track.rounds,
                stopped_reason=track.stopped or StopReason.MAX_ITERATIONS,
                remaining_gaps=[] if track.best_score >= target else track.best_gaps,
                judge_provenance=judge_provenance,
            ))
        return RefinementOutcome(
            [track.best for track in tracks], reports, [track.provenance for track in tracks],
        )

    @staticmethod
    def _verified(adapter, candidate) -> bool:
        """The adapter's own check of a winning version, such as a trial run of a
        script. A check that fails or raises keeps the best version so far."""
        try:
            return bool(adapter.verify(candidate))
        except Exception as exc:
            logger.warning("Quality refinement check of a %s failed: %s", adapter.noun, type(exc).__name__)
            return False

    # ------------------------------------------------------------- calls

    def _judge(self, items, adapter, context: RefinementContext) -> tuple[list[_JudgeResult], AIProvenance | None]:
        block = "\n\n".join(
            f"### Item {number}\n{adapter.describe(item)}" for number, item in enumerate(items, start=1)
        )
        with collect_provenance() as record:
            prompt = load_prompt(
                adapter.judge_prompt,
                items=block.replace("</items", "</ items"),
                count=str(len(items)),
                **adapter.prompt_variables(context.variables),
            )
            batch = self.judge_llm.structured_generate(
                user=prompt, response_model=_JudgeBatch, timeout=JUDGE_TIMEOUT_SECONDS, max_retries=2,
            )
        by_number = {result.item_number: result for result in batch.results}
        expected = set(range(1, len(items) + 1))
        if not expected <= set(by_number):
            raise RefinementError(f"judge returned items {sorted(by_number)}, expected 1 to {len(items)}")
        return [by_number[number] for number in sorted(expected)], record.result()

    def _refine_all(self, tracks: list[_Track], adapter, refine_llm, context: RefinementContext):
        def refine(track: _Track):
            try:
                with collect_provenance() as record:
                    prompt = load_prompt(
                        adapter.refine_prompt,
                        item=adapter.describe(track.best),
                        score=f"{track.best_score:.0f}",
                        gaps="\n".join(f"- {gap}" for gap in track.best_gaps) or "- (none listed)",
                        criteria="\n".join(f"- {k}: {v:.0f}" for k, v in track.best_criteria.items()) or "- (none)",
                        lessons=context.lessons or "(no reviewer feedback yet)",
                        **adapter.prompt_variables(context.variables),
                    )
                    raw = adapter.call_refine(refine_llm, prompt, REFINE_TIMEOUT_SECONDS)
                candidate = adapter.apply(track.best, raw)
                if candidate is None or not adapter.is_valid(track.best, candidate):
                    return None, None, False
                return candidate, record.result(), False
            except Exception as exc:
                logger.warning("Quality refine call failed for %s: %s", adapter.noun, type(exc).__name__)
                return None, None, True

        if len(tracks) == 1:
            return [refine(tracks[0])]
        with ThreadPoolExecutor(max_workers=min(MAX_PARALLEL_REFINES, len(tracks))) as executor:
            return list(executor.map(run_in_context(refine), tracks))


_service: QualityRefinementService | None = None


def get_quality_refinement_service() -> QualityRefinementService:
    """The shared service. Generators take an injected one instead in tests."""
    global _service
    if _service is None:
        _service = QualityRefinementService()
    return _service
