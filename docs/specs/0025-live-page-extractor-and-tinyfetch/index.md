# 0025. Replace the DOM Distiller with a step aware page extractor, and add TinyFetch for public page content

**Date**: 2026-12-17
**Status**: In Progress

## Summary

Generated scripts fail on larger sites mostly because our own page reader (the DOM Distiller) hands out selectors that match several elements and shows the model only the first 80 elements. We replace it with a new extractor that ranks elements by the current step and only offers selectors that match exactly one element. Each new script is then run once, and repaired once if it fails. TinyFetch (a TinyFish service that reads public web pages) is added second, to give test data real values from the site. Live selector checks stay in a local browser, because TinyFetch cannot click, log in, or test a selector. The recorder also remembers short messages (such as "Added to cart"), so a step can check one that has already gone. Every connection the inspection and recorder browsers make passes through a small local proxy that refuses private network addresses, so a redirect cannot reach an internal host either. Two more fixes came from the benchmark: the recorder types into text fields one key at a time, as a person does, so checks a site runs on each key press still fire; and the extractor shows the value of fields the app wrote (read only fields, and editable fields still holding the value their page arrived with, such as a hotel name in a results list), so a step can check it. A value the recorder typed is never shown.

## Requirements

**User stories**:
- As a QA engineer, I want scripts for large sites to run without hand fixing selectors.
- As a QA engineer, I want test data that uses names and options the site really has.
- As a project editor, I want to choose whether an outside service may read my project's pages.
- As a QA engineer, I want a step to check a message that shows only for a few seconds.
- As a QA engineer, I want a recorded step to trigger the same field checks a person triggers by typing, and to check results the app shows inside read only fields.

**Acceptance criteria**:

Extractor
- **AC-1**: Every element offered to the model has a selector that matches exactly one element in its frame. An element with no such selector is left out and counted.
- **AC-2**: The recorder acts only on an element from the current list, and only when its live match count is exactly 1. Otherwise the action fails and the model gets the reason. It never falls back to the first match. The one exception is a check of a vanished message (AC-21), which is never clicked or filled.
- **AC-3**: Elements are ranked by the current step before the limit applies. On a page with more elements than the limit, a control named in the step is in the first list even when it comes last in the page. The model can ask for the next group, and the list says how many are not shown.
- **AC-4**: Same origin iframes and open shadow DOM are read and can be acted on. Frames from another origin are never read or acted on.
- **AC-5**: Menu items, options, switches, comboboxes, editable regions, and status or error messages are listed, so steps can use and assert them.
- **AC-6**: Extraction waits for the page to settle: the element count is unchanged for 500 ms, for at most 10 seconds.
- **AC-7**: The inspection and recorder browsers load page files and data calls from any public host. No connection reaches a private, loopback, or link local address, except the project's own target host. This holds for every hop of a redirect and every request the page makes itself, and the connection goes to the same address that was checked. The inspection browser also blocks moving the page to another origin.
- **AC-26**: If the egress proxy (a small local relay that every browser connection passes through, see *Request policy*) cannot start, inspection reads no page and recording does not start. The activity panel says why. Nothing runs without the private address rule.
- **AC-8**: `backend/agents/dom_distiller.py` is deleted. The recorder and the inspection agent both use the new extractor.

Vanished messages
- **AC-21**: A check can use a message that has since disappeared, also from a later step, when the message appeared within 10 seconds after the last recorded action. Opening the page counts as an action. A new click, fill, select, or key press ends this.
- **AC-22**: A vanished message is offered only if its selector matched exactly one element while it was visible. A text check compares with the text it showed. Any action other than a check is refused, and the model is told why.
- **AC-23**: A message visible for less than 1 second is never offered. If the step then stays unproven, the activity panel says a message was too brief to check.
- **AC-24**: In the saved script, the check comes directly after the action that showed the message. If the model moves it or leaves it out, it gets one rewrite, and then code puts the recorded line in place.
- **AC-25**: Messages are offered, and so is other short text that shares a word with the current step. They are marked as gone, masked like other page text (spec 0016), and dropped when the recording ends.

Typing and read only fields (added 2026-12-19)
- **AC-27**: When the recorder fills a text field, it clears the field and then presses each character, while recording and in the saved script. Date, time, `datetime-local`, month, week, color, and range inputs, and values longer than `type_max_chars` (200), are filled as before. On Tricentis, entering 3000 as the engine performance shows "Must be a number between 1 and 2000".
- **AC-28**: A typed value is one action: one trace entry, and the two statements `clear()` and `pressSequentially(...)` on one line. The order check (AC-24) finds it by its `pressSequentially` statement, and a data driven template puts the marker in that statement.
- **AC-29**: A visible `input` or `textarea` that is read only or disabled (`readonly`, `aria-readonly="true"`, or `:disabled`) is listed with `read_only: true` and its current value (at most 200 characters), also when that value is empty. A visible editable text field whose value is not empty and still equals the value its page arrived with (`value === defaultValue`) is listed with `prefilled: true` and that value. Both values count for ranking. The value of an editable field that was changed after the page loaded, by typing or by a script, is never read, and neither is the value of any field the recorder filled or typed into during the recording, whatever its `defaultValue` says. Neither is the value of a password or hidden input, read only or not. (Amended 2026-12-21: Adactin's hotel names are editable inputs that block typing with a script, not read only inputs.)
- **AC-30**: `assert_text` on a field listed with a value (`read_only` or `prefilled`) passes only when the whole value equals the expected text within the 5 second wait, while recording and in the saved script (`toHaveValue`). On a mismatch the model is told the field's current value, unless a prefilled field's value has changed since the page loaded, when it is told only that. `assert_text` on any other editable field is refused with the reason, and no value is given.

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
- Enforce the private address rule in a local egress proxy, checked at connection time (a Playwright route alone, which misses every redirect hop after the first). Updated 2026-12-19, see rationale.
- Write that proxy with Python's `asyncio`, about 300 lines with its limits and timeouts (the `proxy.py` package, a new dependency with far more features than two rules need).
- Type text values key by key by default, with no choice for the model (keep `fill` and add a `type` action the model can retry with, which depends on the model noticing the wrong message). Updated 2026-12-19, see rationale.
- Switch back to `fill` above 200 characters, kept as a setting (always type, which makes a long comment box take seconds per run).
- Only the live recorder types key by key (the prompts of `playwright_agent` and the grounded script service too, where no trial proves the change).
- Read the value of read only and disabled fields, and of editable fields whose value still equals the one the page arrived with (`value === defaultValue`), so a typed value is never read (amended 2026-12-21; read only fields alone missed Adactin, and tracking typed fields across pages costs more for the same result).
- Check a read only field with `assert_text`, as an exact match saved as `toHaveValue('...')` (a "contains" match, saved as a regular expression that is harder to read; or a new `assert_value` action).
- Refuse `assert_text` on an editable field (compare without showing the value, which allows checks of typed values but hides why they fail).
- Leave saved scripts with `fill` lines alone until they are generated again (let self healing swap them, which adds a repair rule to spec 0011).

## Rationale

Reasoning, measurements, and options: see [rationale.md](rationale.md).

## Feature design

### Components

| File | Change |
|---|---|
| `backend/services/page_extractor.py`, `page_extractor.js` | New. Collects, ranks, and limits elements. Lists the value of read only fields and of prefilled editable fields |
| `backend/services/message_watcher.py`, `message_watcher.js` | New. Remembers messages that appear while recording, and lists the vanished ones |
| `backend/services/browser_request_policy.py` | New. The AC-7 rules: the inspection origin rule as a Playwright route, and the checks before a page is read |
| `backend/services/browser_egress_proxy.py` | New. The local proxy that enforces the private address rule on every connection, for inspection and the recorder |
| `backend/services/script_trial_service.py` | New. Trial run, one repair, and the result |
| `backend/services/tinyfetch_client.py` | New. The only code that calls TinyFish |
| `backend/services/site_content_service.py` | New. Decides who reads a page, parses it, and caches it |
| `backend/scripts/benchmark_script_generation.py` | New. Baseline and final benchmark |
| `backend/agents/script_generator_agent.py` | Uses the extractor and element references. Offers vanished messages, and keeps their checks in place. Types text values key by key, and checks read only fields by value |
| `backend/services/vanished_checks.py` | Finds a typed action by its `pressSequentially` statement |
| `backend/agents/application_reconnaissance_agent.py` | Uses the extractor for `elements`, and the request policy. Form and wizard step reading stays |
| `backend/services/playwright_script_validation.py` | Accepts frame locators found in the evidence |
| `backend/services/playwright_runner.py` | New optional `grep` argument, to run one dataset |
| `backend/services/workflow_service.py` | Calls the trial and passes site content |
| `backend/agents/test_data_agent.py`, `test_case_data_prompt.txt` | Accept and apply site content |
| `backend/agents/dom_distiller.py` | Deleted |

### Extractor

`extract_page(page, focus_text, offset=0) -> PageState`, where `focus_text` is the current step for the recorder, and all steps of the selected cases for inspection.

`PageState` holds `outline`, `elements`, `total`, `not_shown`, and `without_unique_selector`. Each element holds `ref` (`e1`, `e2`), `role`, `name`, `text`, `label`, `placeholder`, `type`, `options` (first 50), `rules` (`required`, `minlength`, `maxlength`, `min`, `max`, `pattern`), `selector`, `frame` (a list of iframe selectors, empty for the main page), and `match_count`. A read only field also holds `read_only: true` and `value`, and a prefilled editable field `prefilled: true` and `value` (see *Typing and read only fields*). It never holds the value of an editable field that changed after its page loaded.

1. **Collect** up to 1,500 visible elements from the main page, open shadow roots, and same origin frames.
2. **Rank** by shared words between `focus_text` and the name, label, placeholder, text, and nearest heading. Elements in an open dialog and fields of a visible form rank higher. Links in navigation and footers rank lower, unless the step names them. Ties keep page order.
3. **Choose a selector**: the first of these that matches exactly one element: `data-testid`, `data-test`, or `data-qa`; `id`; `name` (with `value` for radios and checkboxes); `aria-label`; `placeholder`; `href`; tag plus exact text; any of these inside the nearest uniquely matched container. As a last resort, a position based path inside that container, marked `fragile: true`, ranked below equal matches, and noted in the activity panel. An element with none of these is left out. Styled checkboxes and radios keep the label selector the distiller uses today.
4. **Limit** to the configured count and characters. The outline drops link addresses and puts dialogs, main content, and forms first.

`AgentDecision` replaces `selector` with `element_ref` and gains the action `show_more`, which counts as one of the 6 attempts per step. Code builds the locator for the action and for `ts_playwright_code`, so both are the same. A framed element becomes `page.frameLocator(...).locator(...)`. Framed elements get no object repository key.

**Reference lifetime**: a reference belongs to one list. `show_more` adds to that list with new numbers. After any action the page is read again and old references stop working. An unknown or old reference, or a live count other than 1, is a failed attempt, and the model is told which ("e14 is from an earlier list", "e7 now matches 2 elements").

**Frames**: each iframe selector in the path must match exactly one iframe in its parent. If one does not, that frame is left out and counted. The count check and the saved script use the same Playwright selector text.

### Typing and read only fields

Added 2026-12-19, from the two benchmark cases that still failed (see `verify.md`).

**Typing.** Playwright's `fill` sets a field's value with one input event and no key presses. Sites that check a field on `keydown`, `keypress`, or `keyup`, as Tricentis does for its ranges, never run that check, and show a different message. So the recorder's `fill` action now types:

1. The model still chooses `fill`. Its prompt does not change.
2. Code picks the method from the element and the value, after credential placeholders are resolved. The element's `type` is one of `date`, `time`, `datetime-local`, `month`, `week`, `color`, or `range`, or the value is longer than `page_extraction.type_max_chars` (200): use `locator.fill(value)`, as today. Anything else, including `contenteditable` regions and password fields: `locator.clear()`, then `locator.press_sequentially(value)`, with no delay between keys.
3. The choice is made once, in `execute_live_playwright_action`, and returned to the recorder, which stores it on the trace entry as `typed: true` (absent means filled). `playwright_line` takes `typed` and `read_only` as parameters, and every caller reads them from the entry, never computes them again. It writes `await X.clear(); await X.pressSequentially('3000');` on one line, or the `fill` line as today. So the live call and the saved line always agree, also when the value holds a credential placeholder that the saved line writes as `process.env.TARGET_PASSWORD`. The trace `action` stays `fill`. The prompts keep that word.
4. It is still one action with one trace entry. The live count check, `on_sent`, the start and finish times for vanished messages, and the 6 attempts per step all treat it as one action. If `clear()` succeeds and typing then fails, it is one failed attempt. The page is not reset, and the next page read shows the field as it is.
5. After typing a value that is not empty, the recorder reads `input_value()` (or the text, for a `contenteditable` region). If that is empty, the attempt fails with `e7 took none of the typed text`, as when letters are typed into a `number` input. A field that keeps only part of the text, for example at its `maxlength` or through an input mask, is accepted as it is. A person typing gets the same result.
6. `fill` on an element listed with `read_only: true` is refused before anything runs: `e5 is read only; it can be checked, not filled`.
7. `VanishedChecks` treats an action whose code holds several statements as its last statement everywhere it matches one: in `_groups`, `_action_index`, `_ordinary`, and `_copies`. A typed action is then found by its `pressSequentially(...)` statement, whether the model keeps the two statements on one line or splits them. A `clear()` statement is never counted as a copy or a misplaced line. A vanished check goes directly after the `pressSequentially` statement.
8. In the data driven template prompt, rules 4 and 5 say to use the marker in the call the trace used. The PIN example becomes `await page.locator(boxes[i]).clear(); await page.locator(boxes[i]).pressSequentially(ch);`. A template keeps the method chosen for the recorded value, even when a later dataset's value is longer.

Only the live recorder changes. `playwright_agent` and the grounded script service keep their prompts. Saved scripts keep their `fill` lines until they are generated again.

**Read only values.** The extractor reads a field's value only for an `input` or a `textarea` that is not `type="password"` and not `type="hidden"`, in one of two cases:
- **Read only.** It matches `[readonly]`, `[aria-readonly="true"]`, or `:disabled` (a field inside a disabled `fieldset` counts). The value may be empty: an empty read only field is listed with `value: ""`, so a check can wait for the app to write it.
- **Prefilled** (added 2026-12-21). It is editable, its value is not empty, and `el.value === el.defaultValue` (for an `input`, the `value` attribute the page arrived with; for a `textarea`, its original text). Only text entry types count: an `input` with no `type`, or `text`, `search`, `email`, `tel`, `url`, or `number`, and `textarea`. Typing or `fill` changes `value` and not `defaultValue`, so on a plain page a typed field is never prefilled. A value a page script sets through the `value` property is not prefilled either; one it sets through the `value` attribute is. Three more conditions, all required:
  - **Not typed by the recorder.** Some frameworks (React controlled inputs, for one) copy the typed text into the `value` attribute, so `defaultValue` follows the typing and the comparison alone would show a typed value. So the recorder marks every field it fills or types into, in two ways, and a marked field is never prefilled: in the page, the element joins a `WeakSet` the extractor reads (`window.__agenticTyped`, added by the recorder right before the action is sent); and in Python, the recorder keeps a per recording set of `(frame, selector)` for those fields, passed to `extract_page`, which covers a field the framework builds again as a new element. Both last for the whole recording, across page changes.
  - **Not sensitive looking.** Its `autocomplete` is not `one-time-code`, `current-password`, or `new-password`, and its `name` and `id` do not contain `password`, `pin`, `otp`, `token`, or `secret` (case ignored).
  - **Within the cap.** At most 20 prefilled fields per page read, taken in ranking order; the rest are listed without a value.

  `select`, checkboxes, radios, `contenteditable` regions, and `date`, `time`, `datetime-local`, `month`, `week`, `range`, and `color` inputs are never prefilled, and `assert_text` on them stays refused as editable. A `number` input whose attribute differs from its cleaned value (such as `" 5"`) fails the comparison and is not listed, on purpose. A `textarea` whose original text holds `\r\n` is not listed either. Fields in same origin iframes and open shadow roots follow the same rules, and keep their `frame`.

Then the element gets `read_only: true` or `prefilled: true`, and `value`: the field's `value` as is, not trimmed or collapsed, so the model can copy it exactly. A value longer than 200 characters is cut and marked `value_cut: true`. The ranking adds the value's words to the name, label, and other words it compares with `focus_text`, so a step that names "Hotel Creek" ranks that field first. A value is never used to build a selector. The cut happens in `page_extractor.js`, so `value` and `value_cut` always agree. `PageElement` gains `read_only`, `prefilled`, `value`, and `value_cut`, and all four join `_SHOWN_FIELDS`. A value's words rank with the same weight for read only and prefilled fields. An empty value adds nothing to ranking. `prompt_line` shows them when they are set, JSON encoded like the other fields, so newlines in a `textarea` value stay inside the string. Values are page text: they reach the model only through the existing masking (spec 0016), and they are treated as untrusted data like any other page text. The model may see a masked placeholder such as `<EMAIL_1>`. Its answer is restored before the recorder uses it, so the live check and the saved `toHaveValue` both hold the real text.

The recorder prompt gains one rule: an element with `"read_only": true` or `"prefilled": true` shows text the app wrote; check it with `assert_text` and its whole `value`. A `prefilled` field can still be filled; once filled, it is listed without a value.

**Checking a read only field.** For `assert_text` on an element listed with `read_only: true` or `prefilled: true`, while recording:
1. The live count check runs as for any check, then the element must be visible. For a `prefilled` field, the recorder then resolves the field again through its locator and compares `input_value()` with its `defaultValue`, and checks it is not marked as typed. If either fails, the attempt fails at once with `e5 changed since the page loaded`, and no value is given.
2. The recorder reads `locator.input_value()` every 200 ms until it equals the expected text exactly, or the 5 second action timeout passes.
3. On a timeout, the field is resolved again through its locator. The attempt fails with `e5 holds "<current value, at most 200 characters>"` for a read only field, or for a prefilled field whose value still equals its `defaultValue` and is not marked as typed (a near miss the model can correct). Otherwise it fails with `e5 changed since the page loaded`, and no value is given, because the new value may be typed text.
4. The saved line is `await expect(X).toHaveValue('<expected>');`. Like any value check, it depends on the site's data when the script runs. Playwright's `toHaveValue` with a string is an exact match too, so the two checks agree. The entry gets `read_only: true`, which `playwright_line` reads. On a trace entry, `read_only` means "checked by the field's whole value", for a prefilled field too, so `playwright_line` and the templates need no new case.
5. The expected text is used as the model gave it, with no trimming or collapsing of spaces. An empty expected text is refused, as for any `assert_text`.

This branch runs before the vanished message path. A read only field is never `gone`, because the watcher follows messages and text, not fields. Self healing repair (spec 0011) rewrites locators only, so it never changes a `toHaveValue` expected value, and it never turns a typed line back into `fill`. The `toHaveValue` line is an `expect(`, so the assertion counts in `data_driven_script.py` and the repair gates include it.

`assert_text` on an editable field listed without a value (neither `read_only` nor `prefilled`) is refused before anything is read: `e7 is an editable field; check a message or a read only field instead`. `assert_visible` works on any field, as today. Vanished checks stay text checks (`toContainText`), because the watcher follows messages and text, never fields.

In a data driven template, a checked value that equals a recorded test data value of 3 or more characters is written as its marker, the same rule that already applies to checked text.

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
| Any redirect hop, from the page or from a page file | Checked like a new request | Checked like a new request |

**Why a proxy, not only a route.** Playwright routes only the first request of a redirect chain, and the browser follows the rest by itself. A route can therefore not stop a hop to a private address. That hop is sent, and for a page file (a script, a frame, a fetch) the page uses the answer. Measured on 2026-12-19: a public script that redirected to `127.0.0.1` was fetched without reaching the route, and ran in the page. So the private address rule lives where every connection must pass, in a local proxy.

**Egress proxy.** `EgressProxy` runs inside the backend for one browser session. It listens on `127.0.0.1` on a free port, and the browser is launched with Playwright's `proxy` option pointing at it. Measured: Chromium then sends every hop through the proxy, loopback addresses included.

- **What it accepts.** `CONNECT host:port` (HTTPS and WebSocket tunnels; the proxy never sees inside them) and plain HTTP or `ws://` requests with a full address. One function parses the host and port from either form and strips IPv6 brackets. A `CONNECT` without a readable port is refused. A plain HTTP address without a port uses 80. Any port is allowed on a public host.
- **Lookup.** `RequestPolicy` keeps, per host and per browser session, `(is_private, addresses)`. The addresses come from one `getaddrinfo` call made off the event loop, kept in the order it returns them, with no preference for IPv4 or IPv6. The host is private if any address is private, or the lookup fails or returns nothing. Odd forms such as `2130706433` are judged by the addresses the lookup returns, never by the text. A literal address is its own one item list.
- **Target host.** The target host is looked up the same way and connected to the same way, but skips the private check. The exception is by host name, on every port: a page on `localhost:3000` may reach `localhost:5432`. This is accepted, as it was before, because apps often run their API on a port beside the page, and only project editors choose the target.
- **Connecting.** If allowed, it tries the cached addresses in order, each with a 5 second connect timeout, and never looks the host up again. A host that changes its address after the check cannot get past it, because the second answer is never used. If every address fails, it answers `502`, closes, and does not count a refusal.
- **Refusing.** It answers `403` with the fixed body "Blocked: private network address", writes nothing to the private host, counts it, and remembers the refused host for this session. The answer never names the address. For a `CONNECT`, Chromium shows only `ERR_TUNNEL_CONNECTION_FAILED`, never that body, so tests check the counter and the refused hosts, not the page.
- **Plain HTTP.** One request per client connection. The proxy rewrites the request line to the path form, drops `Proxy-*` headers, sends `Connection: close`, passes the body through as it arrives (chunked included), and then closes. Request headers are limited to 64 KB, or it answers `431`.
- **Tunnels.** Bytes are copied both ways until either side closes. When one side ends, the other side's write end is closed too. A tunnel or request idle for 30 seconds is closed.
- **Limits and access.** At most 256 open client connections. Past that, new ones wait in the listen queue. It accepts connections only from `127.0.0.1`, and only lets out what the policy allows, so another local program gains nothing by using it.
- **Browser flags.** Chromium is launched with `--force-webrtc-ip-handling-policy=disable_non_proxied_udp` (so WebRTC, browser to browser connections over UDP that a proxy cannot carry, cannot reach a private address around it), `--disable-quic`, and `--disable-features=DnsOverHttps,NetworkPrediction`. The last two keep all traffic on proxied TCP and stop guessed early connections from adding to the refused count.
- **Schemes.** Only `http` and `https` target URLs are opened. `file:`, `ftp:` and other schemes are never passed to `page.goto`. Tests cover `127.0.0.1`, `localhost`, and `[::1]` reaching the proxy.

**Lifecycle.** In both agents: build `RequestPolicy`, then `async with EgressProxy(policy) as proxy`, then launch Chromium with `proxy={"server": proxy.address}` and the flags above. Both the proxy and the policy serve every page of that one browser. `finally` closes the browser first, then the proxy. Closing the proxy cancels open tunnels, so the browser close never waits on them. If the proxy cannot start, `EgressProxy` raises `NetworkGuardUnavailable` before the launch. This is not retried.

**What the route keeps.** The route checks only the inspection origin rule. The private check, `_watch_redirect`, and `private_redirects` leave the route and the policy's request path. `readable_problem` stays.

**Origin rule.** The inspection rule "the main page may not move to another origin" stays a Playwright route on the first request, plus `readable_problem` on the final address before any read. A hop to another public origin may still be sent during inspection. That is allowed: it reaches a public host, and nothing from it is read. Service workers stay blocked.

**Reporting.** `readable_problem` runs before every read, as today. When a `page.goto`, or an action in the recorder that starts a navigation, fails, the reason is the private address one only if a host the proxy refused during it is the host of the requested address or of a hop in its redirect chain (from Playwright's `request.redirected_from`). Otherwise it is the normal failure. A blocked tracker on an unrelated host never changes the reason. The text is "The page moved to a private network address, so it was not read" in inspection, and recording stops with it.

The activity note is the same in both agents. It joins the parts that are not zero with "; ": "1 connection to a private network address was blocked" or "N connections to a private network address were blocked", and "1 move of the page to another site was blocked" or "N moves …". Nothing is written when both are zero.

**Failure.** On `NetworkGuardUnavailable`, inspection returns one error page per requested address, in the usual error page shape, with the error "The browser's network guard could not start, so no page was read". Recording raises before any page opens, with the same reason. Each writes one activity note with that sentence (AC-26). If the proxy stops during a session, the browser can no longer connect, so it fails closed by itself.

**Not covered**: the trial run and normal executions, which run scripts through the Node runner, not these browsers. Their network rules are unchanged by this spec.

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
| Decide public or private, in the browsers | Host addresses | One `getaddrinfo` per host per browser session, made by the egress proxy when it is first asked, kept in returned order. The proxy connects to those addresses in that order |
| Tell a private redirect from another failure | Refused hosts | Hosts the proxy refused during the load, matched against the requested host and the hosts in `request.redirected_from` |
| Activity note | Counts | The proxy's refused counter and the route's `blocked_navigation` |
| Ground test data | Names | Headings, link text, and list items from the page content |
| Ground test data | Options and field rules | Local extractor on safe projects; otherwise whatever TinyFetch's HTML keeps |
| List vanished messages | Text, start, and end | The watcher's report, timed with `Date.now()`. The recorder uses the same clock, because the browser runs on the same machine |
| List vanished messages | The last action | Start and finish times the recorder notes around each successful click, fill, select, key press, or first page load |
| Place a vanished check | The action's line | `ts_playwright_code` of that action's trace entry and its occurrence in the trace, or the `goto` line named above for the first page load |
| Place a vanished check | Its step and order | `step_number` of the action's entry, and the sighting's start time |
| Fill or type | The method | The element's `type` from the extractor, and the length of the value after credential placeholders are resolved, compared with `page_extraction.type_max_chars`. Decided once in `execute_live_playwright_action` |
| Write the saved line | `typed`, `read_only` | The trace entry's own fields, set when the action ran |
| Find a typed action in the script | The statement | The last statement of the action's `ts_playwright_code`, which is the `pressSequentially(...)` call |
| List a read only field | `read_only`, `value`, `value_cut` | The field's `readonly`, `aria-readonly`, and `:disabled` state, and its `value` property, read by the extractor at extract time |
| List a prefilled field | `prefilled`, `value`, `value_cut` | The field's `value` and `defaultValue` properties, compared by the extractor at extract time; its `type`, `autocomplete`, `name`, and `id`; and the recorder's typed marks |
| Typed marks | Which fields were typed into | The recorder: each `fill` adds the element to `window.__agenticTyped` in the page, and its `(frame, selector)` to a Python set kept for the whole recording and passed to `extract_page` |
| Say why a prefilled check failed | Changed or not | The field resolved again through its locator, its `input_value()` compared with its `defaultValue`, and the typed marks, read when the check starts and again when the 5 second wait ends |
| Check a read only field while recording | The current value | `locator.input_value()`, read again every 200 ms until it matches or 5 seconds pass |
| Check a read only field in the script | Expected text | The model's `value` in its `assert_text` decision, or the field's marker in a template |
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
- Every connection from the inspection and recorder browsers passes through the egress proxy. None goes out unchecked, and none runs if the proxy is not up.
- Only `tinyfetch_client.py` knows the TinyFish address and key.
- The switch is read from the stored project on each read, before the cache.
- Credentials are used only in the local browser.
- The trial never runs on a project that is not marked safe.
- A vanished message can only be checked, never acted on. While recording, its check never passes on a message from before the last action.
- The model never sees the value of an editable, password, or hidden field.
- The live action and the saved line use the same method: typed in both, or filled in both.

### Security model

Only users with `Projects` `edit` change the switch. Anyone who may generate scripts or test data benefits from it. GDPR applies: TinyFish becomes a recipient of page addresses, and it reads the public content of those pages. Audit entries for the switch are required. Logs hold the page origin, result code, and duration, never page text or the key.

### Benchmark rules

The 9 cases are written in `backend/scripts/benchmark_cases.json`, with no credentials. Adactin needs a test account, stored in its project's vault entry. An ambiguous selector is a run whose error contains "strict mode violation". When a site cannot be opened, rerun that case once later. If it still cannot be opened, the benchmark is incomplete, not passed. Results go in this spec's `verify.md`.

### Configuration required

- `TINYFISH_API_KEY` in `.env`: TinyFish account key. Empty means TinyFetch is unavailable.
- `page_extraction` in `default_config.yaml`: `max_elements: 120`, `max_element_chars: 16000`, `max_outline_chars: 6000`, `settle_timeout_ms: 10000`, `min_message_visible_ms: 1000`, `type_max_chars: 200` (a longer text value is filled, not typed).
- `script_trial`: `enabled: true`.
- `site_reader`: `cache_ttl_seconds: 3600`, `max_pages: 5`, `timeout_seconds: 60`, `pause_seconds: 900`.

### Interface

Project settings gets a switch labelled "Read public pages with TinyFish", with the text "Sends page addresses from this project to TinyFish, an outside service. Sign in details are never sent." It is disabled, with the reason shown, when no key is set. The test case list already shows the validation reason, so the trial needs no new screen.

### Critical test scenarios

- Two elements share an id → neither the list nor the script uses that id alone, verifies **AC-1**, **AC-2**
- Fixture page with 300 controls, the needed one last → it is in the first list, verifies **AC-3**
- Same origin frame, outside frame, and shadow root on one page → the first and last are usable, the outside frame is absent, verifies **AC-4**
- Page whose script comes from another host → content is read; a request to `127.0.0.1` or `169.254.169.254` is blocked, verifies **AC-6**, **AC-7**
- A public script that redirects to `127.0.0.1` → the private server receives nothing and the script does not run, in inspection and in recording, verifies **AC-7**
- The main page redirects to a private address, over HTTP and over HTTPS → inspection reports the private address reason, and recording stops with it, verifies **AC-7**
- A host whose lookup answers a public address and then a private one → the proxy connects to the public address only, verifies **AC-7**
- A page request to `http://127.0.0.1:<port>`, `http://localhost:<port>`, or `http://[::1]:<port>` that is not the target → refused by the proxy, verifies **AC-7**
- A host written as `2130706433` → judged as `127.0.0.1` and refused, verifies **AC-7**
- A host with two addresses, the first unreachable → the second is used and nothing is counted as refused, verifies **AC-7**
- A page load fails for an unrelated reason while a tracker on another host is refused → the normal failure reason, not the private address one, verifies **AC-7**
- The target host on a private address → allowed, verifies **AC-7**
- The proxy cannot bind → no page is read, recording does not start, and the panel says why, verifies **AC-26**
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
- Fixture field that shows a range message only on `keyup` → after `fill` with "3000" the message is listed, and the saved line is `clear(); pressSequentially('3000')`, verifies **AC-27**
- A field that already holds text is typed into → it ends with the new value only, verifies **AC-27**
- A `date` input, and a 250 character value in a `textarea` → both filled with `fill`, verifies **AC-27**
- A message that shows after a typed action, and the model splits the two statements onto two lines → the check goes directly after `pressSequentially`, verifies **AC-28**
- A data driven template with a typed field → the marker is inside `pressSequentially`, verifies **AC-28**
- Read only input, disabled input, `aria-readonly` input, and an input inside a disabled `fieldset` → each listed with its value. An editable input with text, a read only password, and a hidden input → no value, verifies **AC-29**
- 300 controls and a read only "Hotel Creek" field last, with a step that names "Hotel Creek" → the field is in the first list, verifies **AC-29**
- A read only value of 250 characters → cut to 200 and marked `value_cut`, verifies **AC-29**
- `assert_text` "Hotel Creek" on a field holding "Hotel Creek" → passes, and the saved script passes with `toHaveValue`. With "Hotel" → fails, and the model is told `holds "Hotel Creek"`, verifies **AC-30**
- `assert_text` on an editable field → refused, and the reason holds no value, verifies **AC-30**
- Adactin results page: `#hotel_name_0`, an editable `<input value="Hotel Creek" onkeypress="return Nothingonly(event)">` → listed `prefilled` with "Hotel Creek", and `assert_text` "Hotel Creek" saves `toHaveValue('Hotel Creek')`, verifies **AC-29**, **AC-30**
- A text field the recorder typed "Paris" into, then the page read again → no value, no `prefilled`; `assert_text` on it is refused, verifies **AC-29**, **AC-30**
- A field whose value a page script set through the `value` property, and a password input with a `value` attribute → no value, verifies **AC-29**
- An empty read only field the app fills 2 seconds after a click → listed with `value: ""`, and `assert_text` with the full value passes within the 5 second wait, verifies **AC-29**, **AC-30**
- A prefilled field the app changes before the check ends → the attempt fails with `changed since the page loaded`, and no value is given, verifies **AC-30**
- A React style input that copies typed text into its `value` attribute: the recorder types "Paris", the page is read again → no value, no `prefilled`, although `value === defaultValue`, verifies **AC-29**
- The same field built again as a new element after typing → still no value (the `(frame, selector)` mark), verifies **AC-29**
- Prefilled fields named `pin`, `otp_code`, and one with `autocomplete="one-time-code"` → no value, verifies **AC-29**
- 30 prefilled fields on one page → 20 listed with values, verifies **AC-29**
- A prefilled field equal to its default but not to the expected text → fails with `holds "<value>"`, verifies **AC-30**
- A `contenteditable` region is typed into → it holds the new text only, verifies **AC-27**
- Letters typed into a `number` input → the attempt fails with `took none of the typed text`, verifies **AC-27**
- `fill` on a read only field → refused with the reason, verifies **AC-29**
- A step types a password → the saved line types `process.env.TARGET_PASSWORD`, and neither the trace nor the activity panel holds the password, verifies **AC-27**
- A recorded typed line is rewritten to object repository keys → both `clear()` and `pressSequentially` use the key, verifies **AC-28**
- The model gives a masked value for a read only field → the check and the saved line use the real text, verifies **AC-30**

## Build plan

Ordered as a Tracer Bullet: one working path through the recorder and trial first, then wider coverage, then TinyFetch.

**Slice 1: measure, then fix selectors**
1. [x] Create the three benchmark projects with 3 approved test cases each, write the benchmark script, and record the baseline with the old extractor, satisfies **AC-18**
2. [x] Build the extractor for the main page: collect, rank, unique selectors, limits, and settling, satisfies **AC-1**, **AC-3**, **AC-5**, **AC-6**
3. [x] Move the recorder to element references and remove `.first`, satisfies **AC-2**
4. [x] Add the trial run, one repair, and the runner's `grep` argument, satisfies **AC-9**, **AC-10**, **AC-11**, **AC-20**
4a. [x] Remember and check vanished messages in the single test case recorder, from the watcher to the saved script: `message_watcher`, the offered list, the check, the trace position, and the order check, satisfies **AC-21**, **AC-22**, **AC-23**, **AC-24**, **AC-25**
4b. [x] Apply the order check to data driven templates with markers, and describe vanished messages in `docs/agents.md` and the nested `AGENTS.md` files, satisfies **AC-24**

**Slice 2: cover larger sites**

5. [x] Add shadow DOM and same origin frames to the extractor, the recorder, and script validation, satisfies **AC-4**
6. [x] Move the inspection agent to the extractor and the request policy, then delete the DOM Distiller, satisfies **AC-7**, **AC-8**
6a. [x] Add the egress proxy and launch the inspection and recorder browsers through it. Move the private address rule out of the route into the proxy, keep the inspection origin route and `readable_problem`, replace the request and redirect counts with the refused count, and fail closed when the proxy cannot start. Fixes the redirect hop flaw found on 2026-12-19, satisfies **AC-7**, **AC-26**
6b. [x] Type text values key by key in the recorder: the method choice, `playwright_line`, `type_max_chars`, the last statement match in `VanishedChecks`, and the template prompt rules. Then record the Tricentis case "Engine performance above the limit is rejected" again, satisfies **AC-27**, **AC-28**
6c. [x] List read only field values in the extractor (ranking and `prompt_line` included), check them with `assert_text` and `toHaveValue`, refuse `assert_text` on editable fields, and add the prompt rule. First confirm on a signed in Adactin page that the hotel names are read only inputs. Then record "A hotel search lists matching hotels" again, satisfies **AC-29**, **AC-30**
6d. [x] Describe typing and read only fields in `docs/agents.md` and the nested `backend/agents/AGENTS.md` and `backend/services/AGENTS.md`, satisfies **AC-27**, **AC-29**
6e. [x] List prefilled editable fields and empty read only fields in `page_extractor.js` and `PageElement` (with `prompt_line`, ranking, the sensitive field rule, and the cap of 20). Add the recorder's typed marks (the page `WeakSet` and the `(frame, selector)` set passed to `extract_page`). Allow `assert_text` on `prefilled` fields, with the check at start and at timeout and the `changed since the page loaded` reason, and update the prompt rule. Add the critical scenarios above (Chromium tests). Then record "A hotel search lists matching hotels" again and run it, satisfies **AC-29**, **AC-30**
6f. [x] Update `docs/agents.md`, `backend/services/AGENTS.md` (the `page_extractor` row), and `backend/agents/AGENTS.md` for prefilled fields, satisfies **AC-29**
7. [x] Run the benchmark and record it beside the baseline. Reach the pass bar before starting slice 3, satisfies **AC-18**

**Slice 3: site content for test data, read locally**

8. [x] Build the site content service with the local reader and cache, and pass its content to test data and recording, satisfies **AC-14**, **AC-15**, **AC-16**, **AC-17**

**Slice 4: TinyFetch**

9. [x] With a real key, fetch the three benchmark sites once and record whether `id`, `name`, options, and field rules survive. If they do not, TinyFetch supplies names only, satisfies **AC-16**
10. [x] Add the column, migration, project fields, audit entry, and settings switch, satisfies **AC-12**
11. [x] Add the TinyFetch client with the send rules, fallback, and pause, satisfies **AC-13**, **AC-14**
12. [x] Update `providers.md`, `data-flow.md`, `retention.md`, `system-description.md`, the API and workflow documents, and the nested `AGENTS.md` files, satisfies **AC-19**

## Migration plan

**Strategy**: replace directly, guarded by the benchmark.
**Phases**: slices 1 and 2 ship together or one after the other, then slice 3, then slice 4. Each works without the next.
**Rollback**: revert the slice. `script_trial.enabled: false` turns trials off without a release. Reverting tasks 4a and 4b removes vanished messages without touching the rest. Task 6a has no switch on purpose: turning it off would reopen the redirect hole. If it breaks a site, revert it and treat that as an open security issue. Tasks 6b, 6c, and 6e revert on their own (reverting 6e alone brings back read only fields only, and Adactin's hotel check fails again). Setting `type_max_chars: 0` makes every value filled again, without a release. An empty `TINYFISH_API_KEY` turns TinyFetch off everywhere. The new column can stay unused.
**Risks**: existing scripts are not changed, so they keep old selectors, and `fill` lines, until generated again. Typing can open a site's suggestion list as each key lands, which `fill` did not. The next step's page read sees that list, like a person would, but a script that worked with `fill` may need a step that closes it.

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
- Every request of the inspection and recorder browsers now passes through Python. That adds a little delay per connection, and a bug in the proxy can break recording on every site. It is security code the team owns.
- Sites whose own pages call private addresses on purpose (for example an internal analytics host) lose those calls during inspection and recording, as they already did for first requests.
- A second identical message can fool a check: if "Added to cart" from the first click is still showing, the check after the second click passes on it. Playwright has the same limit.
- On projects not marked safe there is no trial run, so a vanished check is proven while recording but not in the saved script.
- TinyFish is one more outside service to pay for, watch, and document. It is free up to 1,000 pages a day, according to its documentation.
- Pages behind a login give no content to test data, because neither reader signs in. Adactin's booking pages are an example.
- TinyFetch does not improve script selectors. That gain comes from the extractor.
- Typed lines are longer than `fill` lines, and typing takes a little longer per field.
- A typed value can trigger suggestion lists and checks on each key that `fill` used to skip. That is closer to a person, but it can change how a site behaves for a recording that used to work.
- Scripts written by other paths still use `fill`, so they can miss key press checks the recorder now catches.
- Read only and prefilled values add a little page text to each prompt. A page with many prefilled fields (a long settings form) adds more.
- A prefilled value can hold personal data from the test account (a saved email address). It reaches the model only through the existing masking (spec 0016), as read only values do.
- The recorder now keeps state about the fields it typed into, for the whole recording, because `defaultValue` alone is not safe on sites that copy typed text into the attribute. A field it typed into can never be value checked later in the same recording, even after the page shows a new value there.
- A value a page script writes through the `value` property is not listed, so such a field still cannot be checked unless it is read only.
- A read only value longer than 200 characters cannot be checked as a whole while recording.
- A step cannot check what was typed into an editable field.
- A template keeps the typing method of its recorded value, so a much longer value in a later dataset is typed key by key, and that run is slower.
- A field that keeps only part of the typed text (at `maxlength`, or through an input mask) is accepted, so a typo in test data can go unnoticed until a later check.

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
- [ ] Decide whether trial runs and normal executions (the Node runner) need the same private address rule. Today a saved script can reach any address the server can.
- [ ] If scripts from `playwright_agent` or the grounded script service fail on key press checks, decide whether they should type too.
- [ ] Consider a check for read only values longer than 200 characters (for example, a "starts with" check).
- [ ] Consider checks of read only `select` elements, which show the chosen option's label, not its value.
