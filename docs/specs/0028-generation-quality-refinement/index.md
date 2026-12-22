# 0028. Quality refinement before review, and learning from reviewers

**Date**: 2026-12-22
**Status**: Accepted

## Summary

Generated scenarios, test cases, bug report drafts, and Playwright scripts reached reviewers as first drafts. Only test cases were scored, and only to sort them for review. With this spec every generator scores its own output from 0 to 100 against a rubric and lists the gaps. Each item below the target is refined and scored again. The loop stops at the target, when a round brings no gain, at the retry limit, or at the time budget. The best version is kept, together with its initial score, every round, and its final score. Human review then works exactly as before and stays mandatory. Reviewer decisions, reasons, and edits are stored per project and added to later generator and refiner prompts.

## Requirements

**User stories**:
- As a tester, I want generated test cases to already fix their obvious gaps, so that I review better drafts and edit less.
- As a tester, I want to see how good an item was at first and after refinement, so that I know where to look hardest.
- As a reviewer, I want to say why I reject an item, so that the next generation in my project avoids the same mistake.
- As an admin, I want to switch refinement off or tune its target, retry limit, and time budget, so that I control LLM cost and wait time.

**Acceptance criteria**:

*The loop*
- **AC-1**: With `refinement.enabled` on, every scenario, test case, bug report drafted by the LLM, and new Playwright script is scored by one batched judge call (analysis role, prompts in `backend/prompts/agents/quality_refinement/`). The call returns a score from 0 to 100, per criterion scores, and at most 10 gaps of at most 200 characters for each item, numbered 1 to N. A result that leaves out any number counts as a failed call.
- **AC-2**: Each item below `target_score` (default 95) gets one refine call per round, from the generator's own LLM service. The call gets the item, its gaps, the criterion scores, the source context, and the project's reviewer lessons. Refinements in one round run in parallel through `run_in_context`. Only the refined items are scored again, in one batched call.
- **AC-3**: A refined version replaces the best one only when its artifact's `is_valid` passes and it scores at least `min_gain` (default 1) points more. A version that is not accepted ends the loop for that item with `no_improvement`. A worse version is never kept.
- **AC-4**: An item stops at `target_reached`, `no_improvement`, `max_iterations` (default 3), `time_budget` (`time_budget_seconds`, default 240, per generator call), or `error`. With `max_iterations: 0` the item is scored and never refined (`score_only`).
- **AC-5**: Refinement never fails generation. A failed refine or rescore call keeps the best version so far with `error`. A failed first judge call keeps every item as generated, with no report. Every failure is logged as a warning with the exception type only.
- **AC-6**: With `refinement.enabled` off, or the artifact's switch under `refinement.artifacts` off, no judge or refine call is made, no report is stored, and the output is the generator's own, as before this spec.
- **AC-7**: Only content fields change. A scenario keeps its id, requirement, priority, and coverage; only its name, description, path type, and tags change. A test case keeps its id, scenario, and priority; only its title, preconditions, steps, expected result, and test data change. A bug draft goes through the same redaction and normalisation as before. Refinement never sets `evaluation_status`, `approved`, `rejected`, `reviewer`, or `approved_at`. `EvaluationAgent` scores the refined test cases as it does today and they still end at `needs_review`.
- **AC-7a**: Judges and refiners never ask for or add a value (product name, price, amount, text) that the requirement and scenario do not give. A value they leave open is described generically, and the judge does not score it down. The live test found a judge that asked for "specific" data, after which the refiner invented a product and a price.
- **AC-8**: A refined script is valid only when it passes the generating agent's format check (`_looks_like_valid_code`) and the safety check of spec 0014. It must also keep every `__TEST_DATA_NN__`, `__TEST_DATA_ID__`, and `__TEST_TYPE__` marker and every `process.env` name of the version it replaces. A script repair (`repair_feedback`, self healing) is never refined, because it has its own verify loop.
- **AC-8a**: A script recorded step by step against the live page (`_generate_live_verified_script`, the Generate Script button on a Playwright project with a target URL) is judged after its trial run (spec 0025), so a script the trial repaired is the one judged. When it passed that trial, it is refined like a generated script, and a rewrite replaces it only when it scores at least `min_gain` higher **and** passes a trial run of its own on the live site (`ScriptTrialService.passes`: one run, no repair, no validation field changed). A rewrite that fails its trial is never saved; its round is recorded with `accepted: false` and the gap "The refined script failed its trial run on the live site, so it was not used". A rewrite that scores no higher is never run. A recording that did not pass a trial (failed, or not tried) has nothing to check a rewrite against, so it is scored only (`score_only`). A new report replaces the old one, and when the judge fails or the check is off, the old one is cleared. The activity panel says which of these happened.
- **AC-8b**: Saving a changed script by hand (`ProjectService.update_test_case_script`) clears its `script_quality_report` at once, because it described another script. After the save, a background thread scores the new script (score only, never rewritten) and saves the report only while the stored script is still the one scored. The save never waits for the judge, and a judge failure leaves the report empty. With refinement or scripts off, nothing is scored.
- **AC-9**: The kept version's AI label names the refine call that wrote it (spec 0017): `content` on scenarios, `steps` on test cases, `draft` on bug reports, `script` on test cases. A version kept as generated keeps the generator's label.

*The report*
- **AC-10**: Each refined item stores a `QualityReport` with `initial_score`, `final_score`, `target_score`, `best_iteration`, `rounds` (iteration, score, criteria, gaps, accepted), `stopped_reason`, `remaining_gaps` (empty at the target), `judge_provenance`, and `refined_at`. It is saved on `scenarios.quality_report`, `test_cases.quality_report` and `test_cases.script_quality_report` (nullable JSON columns), and in the bug report's payload. Scenario, test case, and bug report responses return it.
- **AC-11**: The activity panel shows one line per generator call with counts and scores only, for example "Quality check of 6 test case(s): avg 78 → 94 · 4 refined · up to 2 round(s) · 1 below target 95". It never shows content, ids, or error text.
- **AC-12**: The Test Cases, Scenarios, and bug report views show a quality badge: "Quality 72 → 96" for a refined item, or "Quality 88" for an item kept as generated. The badge is green at the target and amber below it. Hovering or focusing it shows the rounds, the stop reason, and the remaining gaps. The script panel shows "Script quality". Items with no report show no badge.

*Reviewer feedback*
- **AC-13**: Each of these is stored as a `GenerationFeedback` entry with the project, artifact type, item id, decision, reason, changed fields (before and after, each at most 500 characters), the item's final quality score, and the user:
  - an approve or reject of a scenario or test case (`PUT` with `approved`, `rejected`, or `evaluation_status`);
  - a hand edit of a test case's title, preconditions, steps, expected result, or test data, and of a scenario's name or description;
  - a hand edit of a generated script (the changed lines);
  - a bug draft edited, dismissed (with its reason), or submitted by a person.

  A status reset with no edit is not stored. A failure to store feedback is logged and never blocks the review action.
- **AC-14**: `TestCaseUpdate` and `ScenarioUpdate` take an optional `feedback` (at most 1000 characters), stored as the reason of that decision. The expanded row of a waiting scenario or test case offers "Reject with feedback", a box labelled "What should change?".
- **AC-15**: Each project keeps at most `feedback_retention_per_project` entries (default 500) per artifact type, dropping the oldest on insert. Deleting a project deletes its feedback.
- **AC-16**: With `feedback_in_prompts` on, the generator and refiner prompts of an artifact type get the newest `feedback_examples` entries (default 8) of the project that have a reason or an edit. They sit in a delimited `<reviewer_feedback>` block that says it is reference data, not instructions. The judge never gets them, so scores stay against the fixed rubric. A project with no such feedback gets the prompt unchanged.
- **AC-17**: `GET /api/v1/projects/{project_id}/generation-feedback?artifact_type=&limit=` lists the project's feedback, newest first, for a user with `TestCases.view` on the project. `test_route_audit.py` passes.

*Settings and docs*
- **AC-18**: `refinement` in `default_config.yaml` holds the settings above. `GET /api/v1/settings` returns them, and `PUT` validates them (target 1 to 100, retry limit 0 to 10) and answers 422 for a value out of range. The General Settings tab has a "Quality refinement" card.
- **AC-19**: `docs/compliance/` (data flow, providers, retention, system description), `docs/api.md`, and `docs/agents.md` describe the extra LLM calls, the stored feedback, and its limit. `test_compliance_docs.py` passes.

## Decision

**Chosen option**: refinement runs inside each generator at its output point, through one shared `QualityRefinementService` with one adapter per artifact. It is not a new LangGraph node. See [rationale.md](rationale.md).

## Feature design

| Part | Where |
|---|---|
| Loop, stop rules, batched judge | `backend/services/quality_refinement/engine.py` |
| Per artifact rules (describe, apply, is_valid) | `backend/services/quality_refinement/adapters.py` |
| Judge and refine prompts | `backend/prompts/agents/quality_refinement/<artifact>_judge.md`, `_refine.md` |
| Report and feedback models | `backend/models/quality.py` |
| Feedback store | `backend/repository/feedback_repository.py` (memory, JSON), `postgres_feedback_repository.py` |
| Feedback capture and lessons | `backend/services/generation_feedback_service.py`, called from `ProjectService` and `BugReportService` |
| Hooks | `ScenarioAgent._refine`, `TestCaseAgent.run` (per batch), `BugReportService._refine`, `PlaywrightAgent._refine_script` |
| Migration | `b4d1e7f9a027_generation_quality_refinement.py` |
| UI | `components/quality-badge.tsx`, `components/reject-with-feedback.tsx`, the Quality refinement settings card |

Scripts recorded live in the browser (`_generate_live_verified_script`) are not written by `_generate_script`. `WorkflowService._refine_recorded_script` refines them with a trial run as the adapter's `verify` check, or only scores them when the recording did not pass its trial (AC-8a).
