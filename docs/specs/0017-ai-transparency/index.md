# 0017. AI transparency: labels, chat notice, and model and prompt on each item

**Date**: 2026-12-05
**Status**: Accepted

## Summary

Users could not always tell which content an AI wrote, and the chat never said it was an AI. This spec labels AI-written content in the app and in what leaves it (Jira, reports), adds an always visible notice to the chat, and stores on each AI-written item which model and prompt version produced it.

## Requirements

**Acceptance criteria**:
- **AC-1 (chat notice).** The chat panel is titled "AI Assistant" and always shows "AI can make mistakes. Check important results."
- **AC-2 (provenance).** A scenario, a test case's steps, test data and script, an execution's failure analysis and a bug draft store `ai_provenance`. A script repair stores the labels of its new and old script, so applying, accepting or reverting it puts the right label on the test case's script: the model that answered, its role, the prompt versions used, and the time. Prompt versions are the first 8 hex characters of the sha256 of the prompt text.
- **AC-3 (no LLM, no label).** Content written without a successful LLM call, such as the bug draft rule fallback, gets no provenance and is not labelled AI.
- **AC-4 (hand edits).** A person's edit of an AI-written field records `edited_by` and `edited_at` on that field's provenance. A field with no AI provenance stays unlabelled.
- **AC-5 (UI labels).** Scenarios, test cases, scripts, bug drafts, failure analysis and self healing show an "AI" label, "AI · edited by <name>" after a hand edit, with the model, prompt and time on hover. Scenarios and test cases from before this change show "AI · model not recorded".
- **AC-6 (outputs).** Jira bug descriptions say whether AI drafted the bug and whether a person reviewed it. Jira story descriptions say AI generated the scenarios and test cases. The HTML and PDF report say when the LLM rewrote the step text, with the model. (The professional report's summary is rule based, and the report agent's summary is not shown, so neither is labelled.)

## Data

One Alembic migration (`f2b7d4a9c613`) adds the JSON column `ai_provenance` (default `{}`) to `scenarios`, `test_cases`, `executions` and `test_case_script_heals`. Bug reports keep it in their JSON payload.

## Out of scope

- A stored model for accessibility and visual results. They already say "AI".
- A stored model per chat message. The notice covers the chat.
- An AI label in the Next.js workspace script editor.
- Machine readable content marking of exported files (step 5, compliance).
