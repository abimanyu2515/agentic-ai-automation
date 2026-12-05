# Rationale: AI transparency

## Why now

EU AI Act Article 50 asks that people know when they talk to an AI and which content an AI generated. The chat had no notice, and only some screens said "AI".

## Why provenance per field

One test case holds content from three agents with different roles: steps, test data and the script. One label for the row would be wrong as soon as one part is regenerated or edited.

## Why the model comes from `LLMService`

With role pools, a 429 moves a call to another model. Only `LLMService` knows which model answered. A context collector gets it there, so agents don't have to pass it around.

## Why a prompt hash and not a version number

Nobody has to remember to raise a number. The same text gives the same version, and any edit gives a new one.

## Why old items say "model not recorded"

Scenarios and test cases are only created by agents, so they are AI-written even without provenance. Scripts can be written by hand, so an old script gets no label.

## Why edits keep the AI label

The content still started from an AI. "Edited by <name>" tells a reviewer both facts (decided by the user, 2026-12-05).
