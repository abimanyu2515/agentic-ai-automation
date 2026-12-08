# 0013. Rationale: Visual Regression Agent

## Context

Functional tests check behavior, and the accessibility agent checks WCAG rules. Neither notices when a page still works but looks wrong: a stylesheet that failed to load, overlapping elements, a missing logo, or an unintended theme change. Spec 0021 deferred visual regression as its Phase 3 and left the URL recorder and post-test revisit hooks in `a11y-scan-session.ts` for it to reuse.

Forces:
- **Two execution paths.** The Python runner and the workspace engine must both be covered, as for accessibility.
- **Baselines are project data.** They must survive between runs, while the per-test-case run folder is overwritten by each run.
- **Determinism.** A gate CI relies on must not change between two reads of the same images.
- **Review.** A visual change is often intended, so a person has to decide.

## Options considered

### Option 1: Separate agent, Python pixel diff, AI triage for information only (chosen)
- **Pros:**
  - The diff is deterministic, so the gate is stable.
  - Baselines stay in the backend, and the browser side only captures.
  - It reuses the accessibility recorder, revisit, budget, and standalone login patterns.
  - Pillow and numpy are already installed.
- **Cons:** pixel diffs are noisy on dynamic content. This is handled with masks, the threshold, the tolerance, retakes, and the AI `noise` verdict.

### Option 2: Playwright `toHaveScreenshot` in the generated scripts
- **Pros:** a built-in, well-known feature.
- **Cons:**
  - Baselines would live next to the scripts on disk.
  - It needs script changes and has no review flow.
  - It fails the functional test on a visual change, which breaks the rule that the gate never changes the test result.

### Option 3: Let the vision LLM decide pass or fail
- **Pros:** tolerant of noise.
- **Cons:** it is not deterministic, costs money on every page, and cannot be trusted as a release gate.

### Option 4: An external service (Percy, Applitools)
- **Pros:** mature tooling.
- **Cons:**
  - Screenshots of customer apps leave the platform.
  - It adds a paid dependency.
  - Its review happens outside the platform, so it cannot share the gate or reports.

## Rationale

Option 1 keeps the gate deterministic and reviewable, and it fits the agent contract and the existing accessibility architecture. The AI adds value where people spend time, on explaining what changed, without becoming a source of flaky gates.

Choices inside Option 1:
- **The first capture becomes the baseline automatically.** This avoids a mandatory approval step before a project gets any value. Any baseline can be replaced by approving a later capture.
- **The gate is computed when read, not stored.** CI can poll again after a reviewer approves, without a rerun.
- **Visual capture is off by default.** It adds a second page visit per test.

## References
- Spec 0021 (accessibility agent), its Phase 3 follow-up.
- The `pixelmatch` approach (per-pixel threshold and diff image), reimplemented with numpy.
