# Compliance documents

What a reviewer needs to check this system against the EU AI Act and GDPR, without reading code (spec [0018](../specs/0018-compliance-documents/index.md)).

| Document | What it is for |
|---|---|
| [risk-classification.md](risk-classification.md) | The proposed EU AI Act risk class (limited risk), the organisation's role, why no high risk area applies, and a sign off by the accountable person |
| [system-description.md](system-description.md) | What the system does, who uses it, where people stay in control, which guardrails apply, and every agent in the workflow |
| [data-flow.md](data-flow.md) | A diagram from users and project data through the backend to every outside service, and the data categories on each hop |
| [providers.md](providers.md) | Every outside service that receives data, what it receives, and the code that sends it |
| [retention.md](retention.md) | How long each kind of data is kept, and the stores that have no deletion yet (gaps) |

## Kept true by a test

`backend/tests/test_compliance_docs.py` runs in `pytest -q` and fails, naming the document to edit, when:

- a Python file under `backend/` imports a network client, or a workspace file calls `fetch` or `axios`, and no row of `providers.md` lists it;
- an LLM provider the code accepts has no row in `providers.md`, or a row names one it does not accept;
- an outside service in `providers.md` is not named in `data-flow.md`;
- a limit in `retention.md` differs from the setting or constant it names, or a gap is missing;
- the workflow graph gains or loses a node that `system-description.md` does not match.

So a change that adds an outbound service, an LLM provider, a retention limit, or a workflow node updates these documents in the same change.

The test cannot see: a client library missing from its list, dynamic imports, browser traffic to target applications (cited by hand), whether every store is listed, values overridden in a deployment's `.env`, and whether the sign off is filled in. A person reviews those.
