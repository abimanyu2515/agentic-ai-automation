"""
Vision LLM triage of one changed page (spec 0013, AC-5).

One structured call per page, with role `analysis` and agent
`visual_regression_agent`. The images are the baseline, the current capture,
and the diff, already cropped and downscaled by the caller. Any failure,
including a model without vision, gives `unknown`. The verdict is for
information only and never changes a page's status or the gate.
"""

from __future__ import annotations

import json
import logging

from backend.models.visual import VisualPageResult, VisualTriage, VisualVerdict
from backend.utils.prompts import load_prompt

logger = logging.getLogger(__name__)

LLM_AGENT_NAME = "visual_regression_agent"
PROMPT_PATH = "agents/visual_regression/roles_and_responsibilities.md"


class VisualTriageService:
    def __init__(self, llm_service=None, settings=None):
        self._llm_service = llm_service
        self._settings = settings

    @property
    def llm_service(self):
        if self._llm_service is None:
            from backend.services.llm import LLMService

            self._llm_service = LLMService(role="analysis", agent=LLM_AGENT_NAME)
        return self._llm_service

    @property
    def config(self):
        if self._settings is None:
            from backend.config.settings import get_settings

            self._settings = get_settings()
        return self._settings.visual

    def triage(self, page: VisualPageResult, images: list[bytes]) -> VisualTriage:
        if not images:
            return VisualTriage()
        facts = {
            "page": page.path_key,
            "changed_percent": round(page.changed_ratio * 100, 3),
            "size_changed": page.size_changed,
            "regions": [r.model_dump() for r in page.regions[:10]],
            "images": ["baseline", "current", "diff"][: len(images)],
        }
        user = f"<input>\n{json.dumps(facts, indent=2)}\n</input>"
        try:
            result = self.llm_service.structured_generate(
                system=load_prompt(PROMPT_PATH),
                user=user,
                response_model=VisualTriage,
                max_retries=1,
                timeout=int(self.config.llm_timeout_seconds),
                images=images,
            )
        except Exception as exc:
            logger.warning("Visual triage call failed (%s): page=%s", type(exc).__name__, page.path_key)
            return VisualTriage()
        if not isinstance(result, VisualTriage):
            return VisualTriage()
        try:
            verdict = VisualVerdict(result.verdict)
        except ValueError:
            verdict = VisualVerdict.UNKNOWN
        return VisualTriage(verdict=verdict, summary=(result.summary or "").strip()[:1000])
