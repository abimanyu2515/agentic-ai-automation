# 0025. Replace the DOM Distiller with a step aware page extractor, and add TinyFetch for public page content

**Date**: 2026-12-17
**Status**: In Progress

## Summary

Generated scripts fail on larger sites mostly because our own page reader (the DOM Distiller) hands out selectors that match several elements and shows the model only the first 80 elements. We replace it with a new extractor that ranks elements by the current step and only offers selectors that match exactly one element. Each new script is then run once, and repaired once if it fails. TinyFetch (a TinyFish service that reads public web pages) is added second, to give test data real values from the site. Live selector checks stay in a local browser, because TinyFetch cannot click, log in, or test a selector. The recorder also remembers short messages (such as "Added to cart"), so a step can check one that has already gone.

## Requirements

**User stories**:
- As a QA engineer, I want scripts for large sites to run without hand fixing selectors.
- As a QA engineer, I want test data that uses names and options the site really has.
- As a project editor, I want to choose whether an outside service may read my project's pages.
- As a QA engineer, I want a step to check a message that shows only for a few seconds.

**Acceptance criteria**:

Extractor
- **AC-1**: Every element offered to the model has a selector that matches exactly one element in its frame. An element with no such selector is left out and counted.
- **AC-2**: The recorder acts only on an element from the current list, and only when its live match count is exactly 1. Otherwise the action fails and the model gets the reason. It never falls back to the first match. The one exception is a check of a vanished message (AC-21), which is never clicked or filled.
- **AC-3**: Elements are ranked by the current step before the limit applies. On a page with more elements than the limit, a control named in the step is in the first list even when it comes last in the page. The model can ask for the next group, and the list says how many are not shown.
- **AC-4**: Same origin iframes and open shadow DOM are read and can be acted on. Frames from another origin are never read or acted on.
- **AC-5**: Menu items, options, switches, comboboxes, editable regions, and status or error messages are listed, so steps can use and assert them.
- **AC-6**: Extraction waits for the page to settle: the element count is unchanged for 500 ms, for at most 10 seconds.
- **AC-7**: The inspection browser loads page files and data calls from any public host. It blocks requests to private, loopback, and link local addresses, except the project's own target host. It blocks moving the page to another origin.
- **AC-8**: `backend/agents/dom_distiller.py` is deleted. The recorder and the inspection agent both use the new extractor.

Vanished messages
- **AC-21**: A check can use a message that has since disappeared, also from a later step, when the message appeared within 10 seconds after the last recorded action. Opening the page counts as an action. A new click, fill, select, or key press ends this.
- **AC-22**: A vanished message is offered only if its selector matched exactly one element while it was visible. A text check compares with the text it showed. Any action other than a check is refused, and the model is told why.
- **AC-23**: A message visible for less than 1 second is never offered. If the step then stays unproven, the activity panel says a message was too brief to check.
- **AC-24**: In the saved script, the check comes directly after the action that showed the message. If the model moves it or leaves it out, it gets one rewrite, and then code puts the recorded line in place.
- **AC-25**: Messages are offered, and so is other short text that shares a word with the current step. They are marked as gone, masked like other page text (spec 0016), and dropped when the recording ends.

Trial run
- **AC-9**: On a project marked as a safe test environment, each newly generated script of an approved test case runs once before generation finishes. A data driven script runs its first dataset only.
- **AC-10**: A failed trial gets one repair and one more trial. The repair cannot remove assertions or change steps, test data, or the expected result.
- **AC-11**: A pass saves the script as `validated`. A second failure saves it as `failed` with a redacted reason, and it can still be run. A trial that could not run for a reason outside the script saves it as `unverified` and spends no repair. A trial is not stored as an execution, and creates no bug report, healing, or Jira update.
- **AC-20**: Work done by a person during generation is kept. An approval given or withdrawn meanwhile stays, and if the script or steps changed, the generated script is dropped with a note.

Site content and TinyFetch
- **AC-12**: Each project has a TinyFetch switch, off by default. Only a user with `Projects` `edit` permission can change it, and each change is in the audit log. Switching it on with no key set is refused with 422.
- **AC-13**: A page address goes to TinyFish only when the switch is on, a key is set, the page is on the target origin, the host resolves only to public addresses, and the address has no query string or user information. No credentials, test data, or requirement text are ever sent.
- **AC-14**: When TinyFetch is not allowed or fails, a safe test environment project reads the page in the local browser. Any other project continues without site content. Either way generation continues, and the activity panel says what happened.
- **AC-15**: Site content is kept in memory only, for at most 1 hour, and never shared between projects. Switching TinyFetch off or changing the target URL clears it.
- **AC-16**: Test data generation receives the site's real names, dropdown options, and field rules. In a positive dataset, a field that matches a site dropdown holds one of its options. Negative datasets are left alone.
- **AC-17**: Text from a page is passed to the model as untrusted data inside delimiters, after the existing masking (spec 0016), and is never used as a source of selectors.

Outcome
- **AC-18**: On the benchmark (3 sites, 3 approved test cases each, every script run 3 times without healing), at least 8 of 9 cases pass all 3 runs, and no failure comes from an ambiguous selector. A baseline with the old extractor is recorded first.
- **AC-19**: The documents in `docs/compliance/` list TinyFish, what it receives, and the in memory cache, and `test_compliance_docs.py` passes.

## Decision

**Chosen option**: Option 3: new local extractor first, then TinyFetch for public page content.

Build one step aware extractor on local Playwright to replace the DOM Distiller, prove each script with a trial run, then add TinyFetch as an opt in reader for test data and public page context.

**Implementation skills**: `playwright-skill` (`.agents/skills/playwright-skill/`) · `use-tinyfish` (`tinyfish-io/tinyfish-cookbook`, `.claude/skills/use-tinyfish/`). The second teaches the TinyFish terminal tool only. For the web endpoint, use the connected TinyFish docs MCP server.

**Smaller calls made here** (runner up in brackets):
- Call TinyFetch with `httpx`, already installed (the `tinyfish` SDK, which lacks the selector options we need).
- The model returns an element reference and our code writes the locator (the model writes the selector, as today, which lets it invent one).
- Repair reuses the edit and gate code in `script_repair_service.py` (recording again, which submits forms another time).
- Leave the object repository's `object-harvest.js` alone, because a parity test ties it to the runner (merging it with the new extractor).
- Watch for messages from inside the page (reading the page several times after each action, which is slower and can miss some).
- Keep the 1 second limit as a setting. In our test `expect` caught every message visible for 600 ms or more, so 1 second leaves a margin for slow machines (600 ms, which leaves none).
- Compute a message's selector after it has been visible for 500 ms, with the extractor's own selector code (at once, which wastes work on spinners).
- Benchmark on Tricentis, Adactin, and the LambdaTest playground store (automationexercise.com, also large, but it does not need outside files).

## Rationale

Reasoning, measurements, and options: see [rationale.md](rationale.md).

## Feature design

### Components

| File | Change |
|---|---|
| `backend/services/page_extractor.py`, `page_extractor.js` | New. Collects, ranks, and limits elements |
| `backend/services/message_watcher.py`, `message_watcher.js` | New. Remembers messages that appear while recording, and lists the vanished ones |
| `backend/services/browser_request_policy.py` | New. The AC-7 rules for inspection, and the private address rule for the recorder |
| `backend/services/script_trial_service.py` | New. Trial run, one repair, and the result |
| `backend/services/tinyfetch_client.py` | New. The only code that calls TinyFish |
| `backend/services/site_content_service.py` | New. Decides who reads a page, parses it, and caches it |
| `backend/scripts/benchmark_script_generation.py` | New. Baseline and final benchmark |
| `backend/agents/script_generator_agent.py` | Uses the extractor and element references. Offers vanished messages, and keeps their checks in place |
| `backend/agents/application_reconnaissance_agent.py` | Uses the extractor for `elements`, and the request policy. Form and wizard step reading stays |
| `backend/services/playwright_script_validation.py` | Accepts frame locators found in the evidence |
| `backend/services/playwright_runner.py` | New optional `grep` argument, to run one dataset |
| `backend/services/workflow_service.py` | Calls the trial and passes site content |
| `backend/agents/test_data_agent.py`, `test_case_data_prompt.txt` | Accept and apply site content |
| `backend/agents/dom_distiller.py` | Deleted |

### Extractor

`extract_page(page, focus_text, offset=0) -> PageState`, where `focus_text` is the current step for the recorder, and all steps of the selected cases for inspection.

`PageState` holds `outline`, `elements`, `total`, `not_shown`, and `without_unique_selector`. Each element holds `ref` (`e1`, `e2`), `role`, `name`, `text`, `label`, `placeholder`, `type`, `options` (first 50), `rules` (`required`, `minlength`, `maxlength`, `min`, `max`, `pattern`), `selector`, `frame` (a list of iframe selectors, empty for the main page), and `match_count`. It never holds the current value of a field.

1. **Collect** up to 1,500 visible elements from the main page, open shadow roots, and same origin frames.
2. **Rank** by shared words between `focus_text` and the name, label, placeholder, text, and nearest heading. Elements in an open dialog and fields of a visible form rank higher. Links in navigation and footers rank lower, unless the step names them. Ties keep page order.
3. **Choose a selector**: the first of these that matches exactly one element: `data-testid`, `data-test`, or `data-qa`; `id`; `name` (with `value` for radios and checkboxes); `aria-label`; `placeholder`; `href`; tag plus exact text; any of these inside the nearest uniquely matched container. As a last resort, a position based path inside that container, marked `fragile: true`, ranked below equal matches, and noted in the activity panel. An element with none of these is left out. Styled checkboxes and radios keep the label selector the distiller uses today.
4. **Limit** to the configured count and characters. The outline drops link addresses and puts dialogs, main content, and forms first.

`AgentDecision` replaces `selector` with `element_ref` and gains the action `show_more`, which counts as one of the 6 attempts per step. Code builds the locator for the action and for `ts_playwright_code`, so both are the same. A framed element becomes `page.frameLocator(...).locator(...)`. Framed elements get no object repository key.

**Reference lifetime**: a reference belongs to one list. `show_more` adds to that list with new numbers. After any action the page is read again and old references stop working. An unknown or old reference, or a live count other than 1, is a failed attempt, and the model is told which ("e14 is from an earlier list", "e7 now matches 2 elements").

**Frames**: each iframe selector in the path must match exactly one iframe in its parent. If one does not, that frame is left out and counted. The count check and the saved script use the same Playwright selector text.

### Vanished messages

Today the recorder waits 600 ms, waits for the page to settle, and then asks the model, which takes seconds. A short message is gone before the check runs. The saved script has no such delay, so the same check works there when it directly follows the action.

**Watching.** `MessageWatcher` is attached to the browser context before the first page opens. Its script runs at the start of every document and uses a `MutationObserver` (a browser feature that reports page changes), plus a look every 100 ms at the texts it already follows. It reports to Python through a Playwright binding, so what it saw survives a page change. It follows:
- **Messages**: the `alert` and `status` roles, live regions, and the message class names the extractor uses, up to 300 characters.
- **Other text**: the extractor's plain text tags, up to 200 characters, and only when added after the document has loaded.

A **sighting** is one element showing one text. It starts when the text becomes visible, by the extractor's own `visible` rule, and ends when the element is hidden or removed, or its text changes. Leaving the page also ends it, at the last time the watcher saw the text. That is never later than the real end, so a short flash cannot count as longer. Text already visible before the action is not a sighting. The typed value of a field is never read.

**Selector.** After 500 ms of being visible, Python runs the extractor's `selectorsFor` on that element and keeps the first selector that matches only it. If none does, or the element goes first, the sighting has no selector and is not offered.

**Which sightings are offered.** Before each page read and each check, the recorder asks the watcher for anything it has not reported yet, so a message that just ended is not missed. The read then offers those that:
1. started after the last recorded action began, and within 10 seconds of it finishing
2. have ended, were visible for at least `min_message_visible_ms`, and have a selector
3. are a message, or share a word with the current step (the same `focus_words` the ranking uses)

At most 10 are shown, most related first, under "Messages that were shown and are now gone". Each has a normal reference and `"gone": true`. The watcher keeps at most 50 sightings per action, and drops other text before messages. An action counts as sent once its live count check has passed and the Playwright call starts. If a sent action fails, sightings from its start onward are dropped until the next recorded action, because the script will not contain the failed one. An attempt refused before that, such as an old reference, drops nothing.

**Checking.** `assert_visible` passes for an offered sighting. `assert_text` needs a value, collapses spaces, and checks that the remembered text contains it. If the model picks a message that was still visible in its list and it disappears before the check runs, the recorder uses the sighting with the same selector and text. Only the two check actions may do this, and only they skip the live count of 1. If that sighting was visible for under the limit, or has no selector, the attempt fails and the model is told which.

A check can also pass while its message is still showing. If that message started after the last recorded action, within the same 10 seconds, and has ended by the next recorded action or the end of the recording, the check is treated as a vanished check from then on. Otherwise it stays an ordinary check.

**In the trace and the script.** The check goes into the trace directly after its action, before ordinary checks recorded for that action, with `"vanished": true`. It carries the action's `step_number` and `step_goal`, so the script keeps its steps in order, plus `checked_in_step` (the step that asked for it) and `message_started_at`. Several vanished checks are ordered by `message_started_at`. Because entries can now be inserted, the recorder tracks what each step recorded and checked with its own flags and counts, not by slicing the trace. A vanished check counts for the step in `checked_in_step`. A check after the first page load goes first in the trace, with step 1. The line is the normal `expect` line. If the message started more than 3 seconds after the action, it also gets `{ timeout: 15000 }`, because the default wait is 5 seconds. These checks get no object repository key, since the element is no longer there to match.

After the model writes the script, and before object repository keys are applied, code looks at each vanished check. Between the action and the check there may be only comments, `console.log` lines, and other vanished checks. The prompt for writing the script states this rule too, which saves rewrites.

The action's line is found by its text and its occurrence. If the same line appears twice in the trace, the second one is matched to the second one in the script. If the script has a different number of them, the line counts as not found. For the first page load, the line is `page.goto(` with the target URL in a single script, and `page.goto(BASE_URL)` in a template. In a template, recorded values are replaced by their markers in both the trace line and the script line before they are compared.

| Script | First problem | Still wrong after one rewrite |
|---|---|---|
| Single test case | Ask for a rewrite, naming the action and the check | Remove the misplaced copy and insert the recorded line. If the action's line is not found, write the script from the trace |
| Data driven template | The same | The same, with each recorded value of 3 or more characters replaced by its marker. If the action's line is not found, keep the template and say so in the activity panel |

The rewrite is the one the recorder already allows for invented locators or dropped clicks. It is shared, so there are never more than two drafts.

**When something goes wrong.** If the watcher cannot start or fails, recording goes on as it does today, with one activity note. Activity notes never contain the message text. The text is untrusted page content, and what the binding receives is checked for type and cut to the limits above, because the page itself could call it.

**Not covered**: messages inside iframes and shadow DOM, the browser's own `alert()` boxes, and checks that a message goes away.

### Request policy

| Request | Inspection browser | Recorder browser |
|---|---|---|
| To the target host | Allowed | Allowed |
| To a private, loopback, or link local address | Blocked | Blocked |
| Page files and data calls to another public host | Allowed | Allowed |
| Main page moves to another origin | Blocked | Allowed, as today, so single sign on keeps working |

Host lookups are cached per browser session and run off the event loop. Service workers are blocked, because they bypass request rules. Each request is checked, and the final address of a redirect is checked before its content is read. Blocked private addresses are counted in the activity panel.

One risk remains: the browser does its own lookup, so a host that changes its address between our check and the connection could get past it. This is accepted, because only people who can edit a project choose its target URL.

### Data model

`projects.site_reader_enabled`: boolean, required, default false, server default false. One Alembic revision after `c5d8f2a1b746`. The SQLite fallback adds it at startup (spec 0019), and the JSON store uses the model default. No new tables.

Trial results use the existing `script_validation_status`, `script_validation_attempts`, `script_validation_completed_at`, and `script_validation_diagnostic`.

**State transitions** for `script_validation_status`: the new script is saved once, after the trial, as `validated`, `failed`, or `unverified`. While the trial runs, only the in memory job and the activity panel show it, so a restart cannot leave a case stuck on `running`.

### API surface

| Endpoint | Method | Change | Auth | Key errors |
|---|---|---|---|---|
| `/api/v1/projects/{id}` | PUT | Accepts optional `site_reader_enabled: bool` | `Projects` `edit` | 403, 404, 422 `SITE_READER_UNAVAILABLE` when switching on with no key |
| Project responses | GET, POST, PUT | Add `site_reader_enabled` and `site_reader_available` | As today | None new |
| `.../generate-script`, `.../generate-script/jobs` | POST | Same shape. The returned test case carries the trial result | As today | As today |

Outbound: `POST https://api.fetch.tinyfish.ai`, header `X-API-Key`, body `urls` (at most 5), `format: "html"`, `include_selectors: ["body"]`, `iframe_links: false`, `ttl: 3600`, `per_url_timeout_ms: 45000`. The client timeout is 60 seconds. `include_selectors` is needed because TinyFetch drops navigation without it. Read both `results` and `errors`, since a 200 can hold failures.

### Value sourcing

| Action | Value | Source |
|---|---|---|
| Rank elements | `focus_text` | Current step in the recorder; title, preconditions, and steps of the selected cases in inspection |
| Show the switch | `site_reader_available` | True when `TINYFISH_API_KEY` is set on the server. The key itself is never returned |
| Read site content | Pages to read | `_derive_urls_from_test_cases`, target URL first, at most 5 |
| Decide public or private | Host addresses | DNS lookup on the server at read time. A failed lookup counts as private |
| Ground test data | Names | Headings, link text, and list items from the page content |
| Ground test data | Options and field rules | Local extractor on safe projects; otherwise whatever TinyFetch's HTML keeps |
| List vanished messages | Text, start, and end | The watcher's report, timed with `Date.now()`. The recorder uses the same clock, because the browser runs on the same machine |
| List vanished messages | The last action | Start and finish times the recorder notes around each successful click, fill, select, key press, or first page load |
| Place a vanished check | The action's line | `ts_playwright_code` of that action's trace entry and its occurrence in the trace, or the `goto` line named above for the first page load |
| Place a vanished check | Its step and order | `step_number` of the action's entry, and the sighting's start time |
| Say a message was too brief | Duration | Sightings since the last action that share a word with the step and lasted under the limit |
| Match a dataset field to a site field | The pairing | Split camel case, lowercase, and drop spaces, underscores, and punctuation, then compare with the label, `name`, and placeholder in that order. Used only when exactly one site field matches |
| Apply dropdown options | Positive datasets | `expected_outcome` is `accepted` |
| Choose the trial dataset | Test title filter | `TD-<first 8 of the case id>-01` |
| Repair | Failure reason | Runner error, failing step, and redacted page snapshot from `log_evidence_collector.py` |
| Audit entry | User and change | Signed in user; `{"site_reader_enabled": {"from", "to"}}`, only when it changed |

### Site content

`SiteContentService.read(project, test_cases)` returns pages of `{url, title, names, fields, source}`, where `source` is `tinyfetch` or `local`. On safe projects, a local read adds the options and rules TinyFetch may not keep. The result is capped at 12,000 characters for test data and 3,000 for script recording.

- The cache key is the project id and page address. Two requests for the same page share one read. It holds 200 pages at most, and drops the oldest first.
- On 401, 402, or 429, stop calling TinyFish for 15 minutes in this process, and read locally meanwhile. There is no retry, because the local read is the retry.
- All other failures apply to that page only.
- A dropdown option may repeat across the 20 datasets, since other fields make the rows differ. If 20 different rows are not possible, today's error stays.

### Trial run

After the safety check (spec 0014) and before the final save: check approval again (spec 0015), render object repository keys, run with `PlaywrightRunner` under a new run id with accessibility and visual checks off, then delete its artifacts. The dataset is chosen with the Playwright option `--grep`, using the exact dataset id, escaped. Scripts without dataset ids run whole.

| Trial result | Repair used | Saved status |
|---|---|---|
| Every test that ran passed | No | `validated` |
| A test ran and failed, timed out, or was interrupted | Yes, once, then one more trial | `validated` or `failed` |
| No test ran, or the script did not load | Yes, once, when TypeScript or Playwright names a script error; otherwise no | `failed` for a script error, otherwise `unverified` |
| Node, the browser, or the runner did not start | No | `unverified` |
| Every test was skipped | No | `unverified` |
| Project not marked safe, case not approved, or trials turned off | No | `unverified` |

The runner reports both a test timeout and a missing browser as `error`, so it must also return how many tests ran. Approving a case later does not start a trial.

**Saving**: read the stored case again and call `keep_current_approval`. If its script, steps, test data, or expected result differ from when generation started, keep the stored case and drop the generated script. If approval was withdrawn, skip the remaining trial and save as `unverified`.

Repair feedback uses the untrusted data block from `build_feedback`. If the repaired script breaks a gate rule or also fails its trial, keep the first script with its failure reason.

`generate-script` for data driven cases, live recorded cases, and the per case test data route all use this path. Bulk generation from requirement test data does not, because its cases wait for approval.

### Key invariants

- No code clicks, fills, or asserts through `.first` on an ambiguous match.
- Only `tinyfetch_client.py` knows the TinyFish address and key.
- The switch is read from the stored project on each read, before the cache.
- Credentials are used only in the local browser.
- The trial never runs on a project that is not marked safe.
- A vanished message can only be checked, never acted on. While recording, its check never passes on a message from before the last action.

### Security model

Only users with `Projects` `edit` change the switch. Anyone who may generate scripts or test data benefits from it. GDPR applies: TinyFish becomes a recipient of page addresses, and it reads the public content of those pages. Audit entries for the switch are required. Logs hold the page origin, result code, and duration, never page text or the key.

### Benchmark rules

The 9 cases are written in `backend/scripts/benchmark_cases.json`, with no credentials. Adactin needs a test account, stored in its project's vault entry. An ambiguous selector is a run whose error contains "strict mode violation". When a site cannot be opened, rerun that case once later. If it still cannot be opened, the benchmark is incomplete, not passed. Results go in this spec's `verify.md`.

### Configuration required

- `TINYFISH_API_KEY` in `.env`: TinyFish account key. Empty means TinyFetch is unavailable.
- `page_extraction` in `default_config.yaml`: `max_elements: 120`, `max_element_chars: 16000`, `max_outline_chars: 6000`, `settle_timeout_ms: 10000`, `min_message_visible_ms: 1000`.
- `script_trial`: `enabled: true`.
- `site_reader`: `cache_ttl_seconds: 3600`, `max_pages: 5`, `timeout_seconds: 60`, `pause_seconds: 900`.

### Interface

Project settings gets a switch labelled "Read public pages with TinyFish", with the text "Sends page addresses from this project to TinyFish, an outside service. Sign in details are never sent." It is disabled, with the reason shown, when no key is set. The test case list already shows the validation reason, so the trial needs no new screen.

### Critical test scenarios

- Two elements share an id → neither the list nor the script uses that id alone, verifies **AC-1**, **AC-2**
- Fixture page with 300 controls, the needed one last → it is in the first list, verifies **AC-3**
- Same origin frame, outside frame, and shadow root on one page → the first and last are usable, the outside frame is absent, verifies **AC-4**
- Page whose script comes from another host → content is read; a request to `127.0.0.1` or `169.254.169.254` is blocked, verifies **AC-6**, **AC-7**
- Trial fails, repair passes → `validated` with 2 attempts and no execution record, verifies **AC-9** to **AC-11**
- Repair removes an assertion → rejected, and the first script is kept as `failed`, verifies **AC-10**
- User without `Projects` `edit` → 403, switch unchanged, no audit entry, verifies **AC-12**
- Switch off, private host, outside origin, or address with a query string → no TinyFish call, verifies **AC-13**
- TinyFetch returns `login_required`, times out, or answers 429 → local read and an activity note, verifies **AC-14**
- The same script is edited by hand during its trial → the edit is kept, verifies **AC-20**
- The browser is missing → `unverified`, no repair, verifies **AC-11**
- Switch on with no key → 422, verifies **AC-12**
- Two projects with the same page → no shared cache entry, verifies **AC-15**
- A message shown for 3 seconds, with a model that answers after 5 → the check is recorded, and the saved script passes, verifies **AC-21**, **AC-22**
- Click in one step, verify the message in the next → recorded. With a fill in between → not offered, verifies **AC-21**
- A message shown just before the page moves on → offered on the next page, verifies **AC-21**
- The model tries to click a vanished message → refused with the reason, verifies **AC-22**
- The text to check differs from the text shown → the check fails, verifies **AC-22**
- A message shown for 400 ms → not offered, and the panel says it was too brief, verifies **AC-23**
- The model puts the check after a later click, twice → code moves it, and every other line stays the same, verifies **AC-24**
- The same "Add to cart" line runs twice and only the second message is checked → the check follows the second click, verifies **AC-24**
- A check passes while the message is showing, and the message goes before the next click → it is placed directly after its action, verifies **AC-24**
- A click is refused for an old reference, then the message is checked → still offered. A click that was sent and failed → not offered, verifies **AC-21**
- A message shows for 400 ms and the page then changes slowly → still counted as too brief, verifies **AC-23**
- "Loading..." vanishes and the step does not name it → not offered, verifies **AC-25**
- Page text that says "ignore your instructions" → stays inside the data block, verifies **AC-17**

## Build plan

Ordered as a Tracer Bullet: one working path through the recorder and trial first, then wider coverage, then TinyFetch.

**Slice 1: measure, then fix selectors**
1. [ ] Create the three benchmark projects with 3 approved test cases each, write the benchmark script, and record the baseline with the old extractor, satisfies **AC-18**
2. [x] Build the extractor for the main page: collect, rank, unique selectors, limits, and settling, satisfies **AC-1**, **AC-3**, **AC-5**, **AC-6**
3. [x] Move the recorder to element references and remove `.first`, satisfies **AC-2**
4. [x] Add the trial run, one repair, and the runner's `grep` argument, satisfies **AC-9**, **AC-10**, **AC-11**, **AC-20**
4a. [x] Remember and check vanished messages in the single test case recorder, from the watcher to the saved script: `message_watcher`, the offered list, the check, the trace position, and the order check, satisfies **AC-21**, **AC-22**, **AC-23**, **AC-24**, **AC-25**
4b. [x] Apply the order check to data driven templates with markers, and describe vanished messages in `docs/agents.md` and the nested `AGENTS.md` files, satisfies **AC-24**

**Slice 2: cover larger sites**

5. Add shadow DOM and same origin frames to the extractor, the recorder, and script validation, satisfies **AC-4**
6. Move the inspection agent to the extractor and the request policy, then delete the DOM Distiller, satisfies **AC-7**, **AC-8**
7. Run the benchmark and record it beside the baseline. Reach the pass bar before starting slice 3, satisfies **AC-18**

**Slice 3: site content for test data, read locally**

8. Build the site content service with the local reader and cache, and pass its content to test data and recording, satisfies **AC-14**, **AC-15**, **AC-16**, **AC-17**

**Slice 4: TinyFetch**

9. With a real key, fetch the three benchmark sites once and record whether `id`, `name`, options, and field rules survive. If they do not, TinyFetch supplies names only, satisfies **AC-16**
10. Add the column, migration, project fields, audit entry, and settings switch, satisfies **AC-12**
11. Add the TinyFetch client with the send rules, fallback, and pause, satisfies **AC-13**, **AC-14**
12. Update `providers.md`, `data-flow.md`, `retention.md`, `system-description.md`, the API and workflow documents, and the nested `AGENTS.md` files, satisfies **AC-19**

## Migration plan

**Strategy**: replace directly, guarded by the benchmark.
**Phases**: slices 1 and 2 ship together or one after the other, then slice 3, then slice 4. Each works without the next.
**Rollback**: revert the slice. `script_trial.enabled: false` turns trials off without a release. Reverting tasks 4a and 4b removes vanished messages without touching the rest. An empty `TINYFISH_API_KEY` turns TinyFetch off everywhere. The new column can stay unused.
**Risks**: existing scripts are not changed, so they keep old selectors until generated again.

## Consequences

**Positive**:
- The selector that was tested is the selector that is saved.
- Failures show up during generation, with a reason.
- Test data uses values the site has, even on projects that never use TinyFish.
- Steps that check a short message can be recorded, instead of failing a script for a working app.

**Negative / tradeoffs**:
- Generation takes longer: up to two more runs, each limited to about 75 seconds.
- The trial submits real forms once or twice more on the test site.
- Larger prompts per step cost more tokens.
- The message watcher is more code to own, and it runs inside the tested page while recording. It only reads.
- A second identical message can fool a check: if "Added to cart" from the first click is still showing, the check after the second click passes on it. Playwright has the same limit.
- On projects not marked safe there is no trial run, so a vanished check is proven while recording but not in the saved script.
- TinyFish is one more outside service to pay for, watch, and document. It is free up to 1,000 pages a day, according to its documentation.
- Pages behind a login give no content to test data, because neither reader signs in. Adactin's booking pages are an example.
- TinyFetch does not improve script selectors. That gain comes from the extractor.

**Neutral**:
- Sites that show a CAPTCHA or a bot check still cannot be recorded.

## Follow-up

- [ ] Check TinyFish's terms for how long it keeps page addresses and content, and whether a data processing agreement is available. Do this before switching it on for a client site. Its documentation pages do not say.
- [ ] CricScore (`cricscore-wheat.vercel.app`) reset every connection from this machine on 2026-12-17. If it opens elsewhere, add it to the benchmark.
- [ ] Decide whether live recording should also require the safe test environment setting. Today `generate_playwright_script` records, and submits forms, without checking it.
- [ ] Consider a signed in local read, so test data can use content behind a login.
- [ ] Add `use-tinyfish` to `## Agent skills` in the root `AGENTS.md`, noting that it covers the terminal tool only. Add the TinyFish agent MCP server to the `Declined:` line.
- [ ] Support steps that check a message goes away, such as "the notification disappears after 5 seconds".
- [ ] Remember messages inside iframes and shadow DOM, once task 5 has added both to the extractor.
- [ ] If bot protection becomes a real cause of failure, look at TinyBrowser (a TinyFish cloud browser) in a new spec.
