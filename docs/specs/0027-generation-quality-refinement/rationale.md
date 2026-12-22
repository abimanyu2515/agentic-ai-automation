# 0027. Rationale: quality refinement before review

## Context

Four agents write content a person later reviews: `ScenarioAgent`, `TestCaseAgent`, the bug report drafter in `BugReportService`, and `PlaywrightAgent`. Only test cases were scored (`EvaluationAgent`: relevance and completeness), and that score only sorted the review queue. Reviewers fixed the same kinds of gaps again and again: vague expected results, steps that bundle several actions, unnamed data, missing assertions. Their decisions taught the generators nothing.

The forces:
- Every LLM call shares a rate limited role pool (spec 0003) and passes the PII guard (spec 0016).
- Bug reports and scripts are produced on paths outside the graph: the API routes, the chat assistant, the grounded batch, and `ExecutionService`.
- Human approval must stay mandatory (spec 0015).
- Every AI written field must name the model and prompt that wrote it (spec 0017).
- Persistence must work on JSON and PostgreSQL.
- Turning the feature off must restore today's behavior exactly.

## Options considered

### Option 1: A refinement node in the LangGraph

Add `quality_refinement_*` nodes after `scenario_agent` and `test_case_agent`, like the retrieval nodes of spec 0006.

**Pros**: visible in the graph; one place to switch off.
**Cons**: misses bug reports and most script paths, which never enter the graph. A node that rewrites another agent's output breaks the rule that each agent writes only its own fields. It adds compliance table rows and routing for every stage.

### Option 2: Refine inside each generator through one shared service (chosen)

Each generator, at the point it has its output and before it returns, hands the items to `QualityRefinementService.optimize` with an adapter for its artifact. The generator still writes its own fields, so ownership is unchanged.

**Pros**:
- Covers every path, because every path goes through these four exit points.
- No graph, route, or approval change.
- The loop and its stop rules live in one place, and the adapters hold the per artifact rules.
- The service is injected like `llm_service`, so tests need no live LLM.

**Cons**: four call sites to keep in step; the loop is not visible in the graph diagram.

### Option 3: Extend `EvaluationAgent` to rewrite low scoring test cases

**Pros**: reuses an existing judge call.
**Cons**: covers test cases only. It also mixes judging with writing, and the evaluation score would then measure its own rewrites.

## Decision

Option 2. A separate judge, with a rubric per artifact and no reviewer lessons, scores every version. The generator's own LLM service refines. This keeps scoring independent of the lessons that steer writing, so a lesson cannot inflate a score.

Batched judging (one call per round, not per item) bounds the cost. The worst case for N items is `1 + max_iterations` judge calls and `N × max_iterations` refine calls. The `min_gain` plateau and the time budget usually end the loop well before that.

Feedback is stored as its own entry per decision, not as a field on the item. The item can be deleted or regenerated, and the lesson should outlive it. The per project cap bounds the store and the prompt size.

## Consequences

- Generation takes longer and uses more tokens while refinement is on. The time budget (240 s per generator call) and the retry limit (3) bound both. `max_iterations: 0` keeps scoring and drops refinement.
- `EvaluationAgent` still runs after refinement, and its confidence is still what sorts the review queue. The quality score is shown beside it, not instead of it.
- In tests, `conftest.py` turns refinement off, the same way it turns script trials off. Tests of refinement pass `QualityRefinementService(enabled=True)`.
- A judge is an LLM and can be wrong. The report shows its gaps so a reviewer can disagree. Human approval is unchanged.
