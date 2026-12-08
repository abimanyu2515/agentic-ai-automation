# 0023. Rationale: golden dataset per project

## Context

> ⚠️ Premise note: this feature takes in five file formats, Jira, promote, and hand edits, plus an LLM judge. That is several independent pieces of work. They share one data model and one scoring path, so one spec holds them, but the build plan slices them so the first slice (CSV and XLSX upload to a judged score) ships and proves the store and the judge before the other sources are added. If time runs short, slices 4 and 5 (LLM extraction from documents and Jira) are the ones to drop, because they carry the most risk of storing wrong golden cases.

The Test Cases table has a "Golden Dataset %" column. Behind it, `GoldenDatasetService` reads one PDF, `Sample-TestCases_HotelApplication.pdf`, from the working directory when the singleton is first created, pulls `TC-###` blocks out of its text with regular expressions, and on every page load compares each test case of the open project with those blocks. It matches by ref id first (generated ids look like `US01-TC01`, the PDF uses `TC-001`, so this almost never hits), then by a fuzzy text match above 0.4. The regex guesses titles and expected results, and often gets them wrong.

So every project, whatever app it tests, is scored against a hotel booking app, and the number in the column says nothing useful. Worse, a project's test cases are compared with another app's reference data, which breaks the rule in `AGENTS.md` that project target URLs and test data are project data with no demo fallback. Scope row 21 records the goal: each project provides its own golden dataset, the column compares against it, a project without one shows `N/A`, and no project is scored against another's data.

The forces: teams keep reference test cases in different places (sheets, Word or PDF test plans, Jira test issues, or nowhere yet); text similarity misses reworded cases that mean the same thing; LLM calls cost tokens and share a rate limited pool with every other analysis agent (spec 0003) and must pass the PII guardrail (spec 0016); persistence must work on both the JSON store and PostgreSQL; and every route needs a permission check (spec 0009, 0020).

## Options considered

### Option 1: Fix in place, one golden file per project

Keep the current service and comparison, but read a PDF uploaded per project (stored with the project's documents) instead of the shared one, and keep recomputing on every page load with text similarity.

**Pros**:
- Smallest change: one upload route and a path lookup.
- No new tables beyond a file reference; no LLM cost.

**Cons**:
- Keeps the regex PDF parser, which mangles cases, so scores stay unreliable.
- Text similarity misses reworded cases, the main way generated cases differ from human ones.
- Recomputes on every load; no place to store a reason, a verdict, or provenance.
- No path for Jira, promote, or hand edits.

### Option 2: Per project golden store with stored, on demand LLM judging

Golden cases become rows in a project scoped repository, filled from any of the sources through a preview and confirm step. A background scoring run shortlists candidates by text and asks the LLM to pick and score, storing one score per test case with a reason and a stale marker. The read route only reads.

**Pros**:
- Exact parsing for structured formats, a preview guard for LLM extracted ones.
- Semantic judging where it matters, bounded to one call per test case with a candidate.
- Predictable cost (runs are started on purpose), a fast page, and stored reasons and provenance.
- One store serves every source, so sources can be added slice by slice.

**Cons**:
- Two new tables, a new permission resource, an in memory job registry, and two prompts.
- LLM token cost per run and some run to run variance in scores.
- Scores go stale and need a rescore after edits.

### Option 3: Golden cases inside the knowledge base (spec 0006)

Upload golden files as knowledge documents and retrieve the nearest golden chunk per test case through RAG, then judge.

**Pros**:
- Reuses the upload, storage, and retrieval paths that exist.
- Embedding retrieval would replace the text shortlist.

**Cons**:
- Golden cases need to be individually addressable records (ref ids, edits, promote, coverage gaps); knowledge chunks are not.
- Couples scoring to the RAG service's availability and indexing delay.
- Golden data would also leak into chat and generation retrieval, which could make generated cases copy the yardstick and inflate scores.

## Rationale

Option 2 is the only one that makes the number in the column mean something. Option 1 keeps the two reasons today's scores are wrong (a guessing parser and a text only comparison) and only fixes the isolation. Option 3 fits retrieval, not a set of records that testers edit, promote, and count, and it risks generated cases being grounded on the very cases they are judged against.

The engineer chose an LLM judge over keeping text similarity (the recommendation). That choice is sound for this problem, since generated cases usually reword the same intent, and the spec contains its cost: text similarity still does the cheap work (shortlisting the top 3, skipping clearly uncovered cases below 0.2 without any call), the LLM is called once per test case, only when a person starts a run, and by default only for stale or unscored cases. The verdict is derived from the score by the server so the colour bands already in the column and the verdict can never disagree. Routing through `LLMService(role="analysis")` means the guardrail and rate limit pool apply without new code.

The engineer also chose to let the tester pick Merge or Replace on each import (the recommendation was always Merge). Replace can wipe hand edits and promoted cases, so the spec adds a counts dialog that names how many of each will be deleted, and runs the delete and insert in one transaction so a failed import never leaves the project half empty. Scoring jobs stay in memory, like script generation jobs, because the engineer chose not to persist runs; the cost is that a restart loses a running job and the one run guard covers one process, which is how this app runs today. The old service is replaced directly rather than run side by side: it stores no data, and its output is wrong for every project but one, so there is nothing to protect during a cutover.

Decisions settled while writing (the engineer did not weigh in):
- **Default run scope**: stale and unscored cases only, with a "Rescore all" checkbox. Saves tokens on repeat runs. Runner up: always all, simpler but pays for unchanged cases every time.
- **Role grants**: mirror the Knowledge resource (Project Manager all four, Tester view, create, edit, Stakeholder view). Testers own test design day to day; only managers delete the yardstick. Runner up: Tester view only, which would block the people who maintain golden cases.
- **Shortlist method**: reuse today's `SequenceMatcher` weighting (title 30, steps 70). Free and already tested. Runner up: embeddings, better on rewording but a new outbound call the judge already covers.
- **Fingerprint over a version counter**: a hash of golden case ids and `updated_at` needs no extra table or write on every edit. Runner up: a per project version row, cheaper to compare but one more thing to keep in step across two providers.
- **Re-promote refreshes the copy**: promoting is an explicit act, so doing it again means "take the current version". Runner up: skip as already golden, which forces delete then promote.
- **Provenance echo on confirm**: the preview's `ai_provenance` is accepted back only for document and Jira sources, so a CSV import can never claim to be AI written, and the stateless round trip needs no draft table.
- **Jira paging**: a new `search_issues_all` with a 2,000 issue cap, since the existing `search_issues` stops at 10 results.
