# EU AI Act risk classification

**Status**: accepted by the accountable person on 2026-12-06 (see **Sign off** at the end). It was proposed from the code and the specs.

## Proposed class: limited risk

The system is proposed as **limited risk**: it is not prohibited (Article 5), it is not high risk (Article 6 and Annex III), and it carries the **transparency duties of Article 50** only, because people talk to it through a chat assistant and it writes content that people read.

## Roles

- **Provider and deployer.** The organisation builds this system and uses it for its own testing, so it is both the provider of the AI system and its deployer.
- **Upstream general purpose AI model providers.** The language models come from outside vendors: OpenAI, Anthropic, Groq, Google (Gemini), NVIDIA (NIM), or a self hosted Ollama model (see [providers.md](providers.md)). Those vendors carry the duties of general purpose AI model providers (Article 53). The organisation chooses which model each role uses and records it with each AI written item.

## Why no high risk area applies

Article 6(2) and Annex III make a system high risk when it is used in one of the listed areas. This system writes and runs tests against the organisation's own software applications ([system-description.md](system-description.md)). It does not:

- identify or categorise people by biometrics, or recognise emotions;
- operate or act as a safety component of critical infrastructure (it tests software; it does not control a system in production);
- decide access to, or assess people in, education or vocational training;
- recruit, select, promote, dismiss, allocate tasks to, or monitor workers; its results describe software, not the people who wrote it;
- decide access to essential private or public services and benefits, credit, insurance, or emergency services;
- serve law enforcement, migration, asylum, border control, the administration of justice, or democratic processes.

It is also not a safety component of a product covered by the Union harmonisation legislation in Annex I (Article 6(1)).

**Watch for**: using test results or AI analysis to judge individual developers' performance would move the system toward the employment area of Annex III (point 4). That use is out of scope, and a change toward it needs this classification revisited.

## Article 50 transparency

Spec 0017 ([AI transparency](../specs/0017-ai-transparency/index.md)) meets the Article 50 duties that apply:

- The chat panel is titled "AI Assistant" and shows that AI can make mistakes, so people know they are talking to an AI.
- Scenarios, test cases, test data, scripts, failure analyses, bug drafts, and script repairs are labelled as AI written, and each records the model and prompt version that produced it, and who edited it.
- Jira issues and reports say which parts an AI wrote.

Machine readable marking of exported files was deferred from spec 0017.

## Supporting controls

Not required for a limited risk system, but in place: approval by a person before every run (spec 0015), script containment (spec 0014), and masking of personal data before LLM calls (spec 0016). Data handling: [data-flow.md](data-flow.md) and [retention.md](retention.md).

## Sign off

The accountable person fills in this table by hand. A decision is `accepted`, `accepted with changes` (say which), or `rejected`.

| Name | Role | Date | Decision |
|---|---|---|---|
| Sridhar | Engineering lead | 2026-12-06 | accepted |
