# Rationale: LLM guardrails

## Why in `LLMService`

It is the only module that imports litellm, so every agent already calls it. A guard there covers new agents too, without each one having to remember it.

## Why reversible

Generated test cases, test data and scripts must keep the real values from the requirement. With one-way masking they would hold placeholders a person has to replace.

## Why vault values are put back too

The dry run found a project whose vault value is also in its stored test data and a script. Without putting it back, a regenerated script would hold `<SECRET_1>` and fail. The provider and LangSmith still never see the value, and bug reports keep their own credential filter (decided by the user, 2026-12-05).

## Why patterns and not name detection

Names need a language model library of a few hundred MB, and it flags product and page names in test text. Patterns cover the data with a clear format, with no new dependency.

## Why reserved domains and private addresses stay readable

Test text uses `user@example.com` and local servers on purpose. Masking them would only make prompts harder for the model, with nothing personal protected.

## Why the input checks stay on when masking is off

Invisible characters and very large prompts are a problem with or without personal data.
