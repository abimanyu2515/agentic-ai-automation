# 0015. Approval enforcement: nothing runs until a person approves it

**Date**: 2026-12-04
**Status**: Implemented

## Summary

Test cases had an approval status, but a single run approved the case by itself, batch and workspace runs never looked at it, and nobody recorded who approved. This spec makes approval a condition for every run of a test case and records the approver.

## Requirements

**Acceptance criteria**:
- **AC-1 (one rule).** A test case may run only when `evaluation_status` is `approved`. A frozen script is not an approval. The rule lives in `backend/services/approval_service.py`.
- **AC-2 (backend runs).** Single runs, batch runs and chat runs refuse an unapproved test case before anything is queued or saved. One unapproved case refuses the whole batch. The routes answer 409 with `code: APPROVAL_REQUIRED` and the cases.
- **AC-3 (withdrawn approval).** A single run checks again when it starts, so an approval withdrawn after queueing stops it. A batch checks each case again before running it.
- **AC-4 (workspace runs).** The workspace asks `POST /api/v1/playwright/run-check` before it runs a script for a test case. The check fails for another project's case, an unapproved case, or a script that differs from the stored one. When the check cannot be made, the script does not run. A script with no test case attached may run as a draft.
- **AC-5 (script generation).** Every path that writes a script by opening the target site needs an approved test case.
- **AC-6 (who may approve).** Approving and rejecting needs `Scenarios.approve` or `TestCases.approve`, as well as the edit permission the route already needs. Superadmin, Admin and Project Manager hold it by default, Tester does not. Chat follows the same rule.
- **AC-7 (who approved).** An approval stores the approver's name in `reviewer` and the time in `approved_at`. The audit log gets `APPROVE`, `REJECT` and `APPROVAL_RESET` entries with the user ID and the old and new status. With the JSON store, which has no SQL project row, the entry keeps the project ID in `field_changes`.
- **AC-8 (hand edits).** A hand edit that changes an approved test case's preconditions, steps, expected result, test data or script sets it to `needs_review`. Title and priority do not. Script generation, dataset generation for one case, self healing, Jira sync and run results do not.
- **AC-9 (edited cases are kept).** Generating test cases again never replaces a `needs_review` case that has a script.
- **AC-10 (test data run).** The 20 generated cases are saved as `needs_review`. An approved case whose row is unchanged stays approved. Scripts are written only for approved cases.
- **AC-11 (copies).** A duplicated scenario is not approved.

## Data

No migration. `reviewer` and `approved_at` already exist on scenarios and test cases. Cases approved before this spec stay approved and show no approver.

## Out of scope

- A rule that the approver must be a different person from the author.
- A separate approval for each generated or healed script. The safety check of spec 0014 still applies to them.
