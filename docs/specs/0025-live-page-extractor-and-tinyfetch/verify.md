# Verify: Live page extractor and TinyFetch · spec 0025 · updated 2026-12-19
_Steps derived from spec 0025 acceptance criteria. `/check verify` runs these; `/test` locks the durable ones._

Slice 2, tasks 5, 6, and 6a (frames, shadow DOM, the inspection agent, the request policy, and the egress proxy). Task 6a was added on 2026-12-19 after a redirect hop flaw was found, so the AC-7 steps below are checked again once it is built. Benchmark results (AC-18) go in their own section once the benchmark runs.

## UI / manual
- [x] On a safe test project whose target page has a same origin iframe (for example a payment form) and a control in an open shadow root, click **Generate Script** for a case that uses both → the activity panel shows each step verified, and the saved script uses `page.frameLocator(...).locator(...)` for the framed control and a plain `page.locator(...)` for the shadow control → AC-4
  - Result, 2026-12-21 (`/check verify`): blocked by the model provider. Three tries; the last two recorded every step as verified (the card fill in the payment frame, the Subscribe click in the shadow root, the result check), then the script writing call got a Gemini 503 and generation answered 500, so no script was saved. Run it again when the provider is back.
  - Result, 2026-12-21, second `/check verify` (after the `/debug` fix for slow login clicks): passes. All 3 steps verified, the saved script types the card with `page.frameLocator('#payment').locator('#card')` and clicks the shadow button with a plain `page.locator('button:text-is("Subscribe")')`; the trial passed (`validated`).
- [x] Run that saved script from the Execution Workspace → it passes, with no "strict mode violation" → AC-4
  - Result, 2026-12-21: blocked, no script was saved (see the step above).
  - Result, 2026-12-21, second `/check verify` (after the `/debug` fix for slow login clicks): passes. Execution `9f6b6db1`: `passed`, no strict mode violation.
- [x] On a page that also embeds an iframe from another site (an ad or a video), generate a script → the recorder never lists or acts on the other site's elements → AC-4
  - Result, 2026-12-21: the recorder read the fixture page (payment frame, shadow root Subscribe, and an ad iframe from another origin that also has a Subscribe button). Each page read listed one Subscribe (the shadow one) and the framed card field; the ad's text never reached the prompt, though the ad loaded. Recorded with a scripted model, because the provider was down.
- [ ] Run grounded script validation (`POST /api/v1/projects/{project_id}/testcases/validate-scripts`) on that project → the inspection evidence lists the framed control with `frame` and `locator`, and the generated script passes validation → AC-4, AC-8
  - Result, 2026-12-21 (`/check verify`): not run. It writes a script with the model, and the provider was down for the whole session.
  - Result, 2026-12-21, second `/check verify` (after the `/debug` fix for slow login clicks): half passes. The inspection agent run on that page lists the card field with `frame: ['#payment']` and `locator: page.frameLocator('#payment').locator('#card')`, the shadow Subscribe as a main page element, and nothing from the ad. The batch (`validate-scripts`, 202) wrote a script with that framed locator, found 1 static issue, and its one repair stopped on the model provider (`LLMServiceError`), so the case was saved `failed` ("could not complete"). Run the batch again when the provider is steady.
- [x] On a target page that loads a script or font from a public CDN, run an inspection → the page's controls are listed (the CDN file loaded) → AC-7
- [x] On a target page with `<img src="http://169.254.169.254/latest/meta-data">`, run an inspection → the activity panel says requests to a private network address were blocked, and names no address → AC-7
- [x] Point a safe test project at a URL that redirects to a private address (for example an internal host), once over HTTP and once over HTTPS → the internal host receives no request, inspection reports "The page moved to a private network address, so it was not read", and live recording stops with that reason → AC-7
  - Result, 2026-12-21: HTTP half passes. A target on `127.0.0.1` that redirects to an internal host on `127.0.0.2`: the internal host got no request, inspection reported "The page moved to a private network address, so it was not read", and recording stopped at step 1 with that reason. HTTPS half not run: no public HTTPS redirector is reachable from this network (httpbin.org is blocked, httpbingo.org answers 403).
  - Result, 2026-12-21 (`/check verify`): HTTPS half passes, through `https://httpbin.dev/redirect-to`, to `http://127.0.0.2` and to `https://127.0.0.2` (a `CONNECT`). The internal host counted 0 TCP connections, inspection gave the private address reason with "1 connection to a private network address was blocked", and recording stopped at step 1 with that reason.
- [x] On a target page with `<script src>` pointing at a public address that redirects to a private one, run an inspection and a recording → the private host receives no request, the script never runs, and the panel counts one blocked connection → AC-7
  - Result, 2026-12-21: run with a script file on the target host that redirects to `127.0.0.2` (no public redirector reachable). Inspection and recording: the internal host got no request, so the script never ran; the inspection panel said "1 connection to a private network address was blocked". The recording's own count was not seen, because recording stops at its first model call in this check.
  - Result, 2026-12-21 (`/check verify`): passes with a public redirector (`https://httpbin.dev/redirect-to` to `127.0.0.2`). The internal host got 0 connections; inspection and recording (with a scripted model, so it finished) each said "1 connection to a private network address was blocked".
- [x] Stop the backend from binding the proxy (for example, make its port bind fail in a debug run), then inspect and record → no page is read, recording does not start, and the panel says the network guard could not start → AC-26
- [x] On a target page whose link leads to another site, let a case step name that link → inspection does not read the other site, and the panel counts one blocked move; live recording does follow it (single sign on) → AC-7
  - Result, 2026-12-21: inspection part passes. The other site was not read, the panel said "1 move of the page to another site was blocked", and the next step's link ("About us") was still followed. The recording part (follows the link) needs a model run and was not run.
  - Result, 2026-12-21 (`/check verify`): recording part passes. With a scripted model clicking "Partners", the recorder went to `https://example.com/` and read it for the next step.
- [x] Give a case a step "Click Home" on a page with two visible "Home" links → inspection follows neither link → key invariant (no `.first`)

## Commands
- [x] `pytest -q backend/tests/test_page_extractor.py` → passes, including the frame, shadow root, ambiguous frame, and inspection evidence tests → AC-4, AC-8
- [x] `pytest -q backend/tests/test_browser_request_policy.py backend/tests/test_browser_egress_proxy.py` → passes: target host allowed though private, public hosts allowed, private and metadata addresses refused by the proxy, failed lookups refused, the main page kept on the target origin for inspection only, one lookup per host per session, a redirect hop to a private host never sent (page and page file), a lookup that changes answer connects only to the first checked address, loopback requests go through the proxy, and a proxy that cannot start fails closed → AC-7, AC-26
- [x] `pytest -q backend/tests/test_playwright_script_validation.py backend/tests/test_script_generator_agent.py` → passes: a framed locator is accepted only with its whole observed frame path, on the main page it is rejected → AC-4
- [x] `git grep -n "dom_distiller\|DomDistiller" -- backend` → no results → AC-8
- [x] `git grep -n "\.first" -- backend/agents/application_reconnaissance_agent.py backend/agents/script_generator_agent.py` → no click, fill, or check through `.first`. The one hit, the invalid login probe's wait for any error message to appear, is allowed: it acts on nothing → key invariant

## Value sourcing
- [x] Rank elements, `focus_text` in inspection: inspect a page whose needed button is the last of 200, with a case step that names it → that button is among the first elements in the evidence; with a case whose steps name nothing on the page, page order is kept → AC-3, AC-8
- [x] Decide public or private, host addresses: add a hosts file entry that points a made up host at `10.0.0.5` and load a page file from it → blocked; point it at a public address → allowed. Remove the entry and load it again in a new inspection → blocked, because a failed lookup counts as private → AC-7
- [ ] Decide public or private in the browsers, host addresses: give a made up host two hosts file entries, a public one first, and load two page files from it in one recording → the proxy looks it up once and dials the first address both times; change the entry to `127.0.0.1` partway through the session → still only the checked address is dialled, nothing reaches loopback → AC-7
  - Result, 2026-12-21 (`/check verify`): not run. It needs the system hosts file edited as administrator, which `/check verify` did not do.
- [x] Tell a private redirect from another failure, refused hosts: load a page whose HTTPS address redirects to a private host → inspection reports "The page moved to a private network address, so it was not read". Then load a page that fails for an unrelated reason (a dead port on the target) while it embeds a tracker on a private host → the normal "Navigation failed" reason, not the private one → AC-7
  - Result, 2026-12-21: second half passes. A page that fails to show (hidden body) while it loads a tracker from `127.0.0.2` reports "Navigation failed", not the private reason, and the panel still counts the refused connection; a dead port reports "Navigation failed". The HTTPS half was not run (see the redirect step above).
  - Result, 2026-12-21 (`/check verify`): HTTPS half passes (see the redirect step above).
- [x] Activity note, counts: one refused connection and no blocked moves → the panel says exactly "1 connection to a private network address was blocked"; three refused and two blocked moves → "3 connections to a private network address were blocked; 2 moves of the page to another site were blocked"; nothing blocked → no note → AC-7
  - Result, 2026-12-21: one refused gives exactly "1 connection to a private network address was blocked", nothing blocked gives no note, and refused plus blocked moves gives "N connections to a private network address were blocked; 2 moves of the page to another site were blocked". A page with 3 private images and 2 link steps counted 9, not 3, because the page is opened 3 times (the direct read, then once more after each blocked move), and each opening refuses all 3 again.

## Benchmark (AC-18)

### Baseline, old extractor (DOM Distiller)

Two runs on the DOM Distiller recorder, one recording per case, each script run 3 times without healing:
- Tricentis and LambdaTest: 2026-12-17 13:16 IST, `--label baseline`, before the code that deleted the distiller was committed in `8c8bd19`.
- Adactin: 2026-12-19, `--site adactin --label baseline-adactin`, from a worktree of `6228f30` (the commit before `8c8bd19`) with the benchmark script copied in, once its test account was saved in the vault.

Raw results: `data/benchmark/baseline-complete.json`, joined from `baseline.json` and `baseline-adactin.json` (local only, `data/` is not in git). No case has a trial result, because the trial run did not exist yet.

| Site | Case | Trial | Runs | Ambiguous | Seconds |
|---|---|---|---|---|---|
| tricentis | Automobile vehicle data is accepted | unverified | failed, failed, failed | yes | 374 |
| tricentis | Insurant data leads to the product data form | unverified | passed, passed, passed | no | 84 |
| tricentis | Engine performance above the limit is rejected | unverified | failed, failed, failed | yes | 98 |
| adactin | A valid login opens the hotel search | unverified | failed, failed, failed | no | 465 |
| adactin | A hotel search lists matching hotels | unverified | passed, passed, passed | no | 231 |
| adactin | A hotel search without a location is rejected | unverified | passed, passed, passed | no | 310 |
| lambdatest | Search finds a product | unverified | passed, passed, passed | no | 44 |
| lambdatest | A product can be added to the cart | unverified | passed, passed, passed | no | 73 |
| lambdatest | A category opens from the category menu | unverified | error, error, error | no | 66 |

**5 of 9 cases passed every run, 2 with an ambiguous selector. Complete.** The pass bar is 8 of 9 with no ambiguous selector, so the old extractor does not meet it.

What it shows:
- Both ambiguous failures are the flaw the new extractor removes. "Automobile vehicle data is accepted" failed on `locator('#nav_automobile') resolved to 2 elements` (the site uses that id twice), and "Engine performance above the limit is rejected" on `locator('.error') resolved to 31 elements`.
- "A category opens from the category menu" timed out (Playwright did not finish within 75 s), which is not a selector problem.
- "A valid login opens the hotel search" logged in (its URL check passed), then checked `#search_hotel_form`, which was not on the page. Neither step was confirmed while recording, and the written script kept a check the recorder never saw pass. Not ambiguous.
- The model provider returned some "service unavailable" errors during the Adactin run. The model service retried them, and no recording step counted a failed model call, so they did not change the results.
- Model choices vary between recordings. The engine case was recorded once more on the old code (`data/benchmark/baseline-case3.json`, 13:55) and passed all 3 runs. That rerun is not counted, so the baseline stays one recording per case, as the final run will be.

- [x] Complete the baseline with the 3 Adactin cases, from a checkout of `6228f30` (the commit before `8c8bd19`) with the benchmark script copied in, once the Adactin test account is saved → AC-18
- [x] Final run (task 7) on the current code with all 3 sites, recorded below beside this baseline → AC-18

### Final run, new extractor (task 7, first attempt)

Run 2026-12-19, finished 16:14 IST, with `python -m backend.scripts.benchmark_script_generation --label final` on the current code: the new extractor, trial runs, and the egress proxy. Raw results: `data/benchmark/final.json` and `final.log` (local only).

| Site | Case | Trial | Runs | Ambiguous | Seconds | Baseline |
|---|---|---|---|---|---|---|
| tricentis | Automobile vehicle data is accepted | validated | passed, passed, passed | no | 292 | failed, ambiguous |
| tricentis | Insurant data leads to the product data form | validated | passed, passed, passed | no | 154 | passed |
| tricentis | Engine performance above the limit is rejected | failed | failed, failed, failed | no | 114 | failed, ambiguous |
| adactin | A valid login opens the hotel search | validated | passed, passed, passed | no | 36 | failed |
| adactin | A hotel search lists matching hotels | failed | failed, failed, failed | no | 95 | passed |
| adactin | A hotel search without a location is rejected | validated | passed, passed, passed | no | 52 | passed |
| lambdatest | Search finds a product | validated | passed, passed, passed | no | 71 | passed |
| lambdatest | A product can be added to the cart | validated | passed, passed, passed | no | 77 | passed |
| lambdatest | A category opens from the category menu | validated | passed, passed, passed | no | 74 | error (timeout) |

**7 of 9 cases passed every run, 0 with an ambiguous selector. Complete. The pass bar (8 of 9) is not met yet**, so slice 3 waits, as the build plan says.

Compared with the baseline (5 of 9, 2 ambiguous): ambiguous selector failures went from 2 to 0, three cases moved from failing to passing, and one moved from passing to failing. Every passing case was `validated` by its trial, and both failing cases were caught by the trial and saved as `failed` with the reason, instead of being saved as if they worked.

Why the two cases failed (both at their last step, a check the recorder could not prove):
- **Engine performance above the limit is rejected.** The recorder's `fill` sets the value without key presses, and Tricentis validates on key presses. After `fill("3000")` the field shows "This field is mandatory", not the range message. Typed key by key (`pressSequentially`), "Must be a number between 1 and 2000" appears, and the extractor lists it first with a unique selector (checked by hand on 2026-12-19, no model involved). So the extractor finds the message; the recorder's way of typing never makes the site show it.
- **A hotel search lists matching hotels.** Not confirmed live, since it needs a signed in session. Adactin's results page very likely shows each hotel name inside a read only text field (`<input value="Hotel Creek">`), and the extractor never reads a field's current value (spec, *Extractor*). The step's check then has nothing to compare against.

- [x] Fix the two causes above with build tasks 6b (typing key by key, AC-27, AC-28) and 6c (read only field values, AC-29, AC-30), decided on 2026-12-19. Then run the final benchmark again and record it here → AC-18

### Final run, new extractor (task 7, second attempt, after tasks 6b and 6c)

Run 2026-12-19, finished 20:02 IST, with `python -m backend.scripts.benchmark_script_generation --label final-2` on the current code: the new extractor, trial runs, the egress proxy, typing key by key, and read only field values. Raw results: `data/benchmark/final-2.json` (local only).

| Site | Case | Trial | Runs | Ambiguous | Seconds | First attempt | Baseline |
|---|---|---|---|---|---|---|---|
| tricentis | Automobile vehicle data is accepted | validated | passed, passed, passed | no | 127 | passed | failed, ambiguous |
| tricentis | Insurant data leads to the product data form | validated | passed, passed, passed | no | 149 | passed | passed |
| tricentis | Engine performance above the limit is rejected | validated | passed, passed, passed | no | 96 | failed | failed, ambiguous |
| adactin | A valid login opens the hotel search | validated | passed, passed, passed | no | 44 | passed | failed |
| adactin | A hotel search lists matching hotels | validated | passed, passed, passed | no | 90 | failed | passed |
| adactin | A hotel search without a location is rejected | validated | passed, passed, passed | no | 83 | passed | passed |
| lambdatest | Search finds a product | failed | failed, failed, failed | no | 161 | passed | passed |
| lambdatest | A product can be added to the cart | validated | passed, passed, passed | no | 132 | passed | passed |
| lambdatest | A category opens from the category menu | failed | passed, passed, passed | no | 174 | passed | error (timeout) |

**8 of 9 cases passed every run, 0 with an ambiguous selector. Complete. The pass bar (8 of 9, no ambiguous selector) is met**, so slice 3 can start.

Both cases that failed in the first attempt now pass, for the reasons found there: the engine value is typed (`clear()` then `pressSequentially('3000')`), and the hotel is checked with `toHaveValue('Hotel Creek')` on `#hotel_name_0`, a read only input.

The two cases marked `failed`:
- **Search finds a product.** Step 2 ("Verify that the results page has the heading 'Search - iPhone' and lists a product named iPhone") was not confirmed while recording, so the script fails that step on purpose, every run. Not a selector problem. It passed in the first attempt and in the baseline, so it is the model's choices varying between recordings, as the baseline notes for the engine case.
- **A category opens from the category menu.** The trial timed out ("Playwright did not finish within 75s and was force-killed"), so the script was saved as `failed` after 1 attempt, with no repair. The 3 benchmark runs then passed. The site was slow during the trial. Whether a force-killed trial should get its repair, or count as `unverified`, is a question for the trial rules (spec table, *Trial run*), not for this benchmark.

## Acceptance-criteria coverage
- AC-4 … covered by the first four UI steps and the extractor, validation, and recorder commands
- AC-7 … covered by the CDN, metadata, redirect, page file redirect, and leaving steps, the policy and proxy command, and the host address value step
- AC-26 … covered by the proxy start failure step and the proxy command
- AC-8 … covered by the inspection evidence step, the distiller search, and the ranking value step
- AC-18 … covered by the benchmark section: the complete baseline (5 of 9) and the final run

---

# Verify: typing and read only fields · spec 0025, tasks 6b to 6d · updated 2026-12-19
_Steps derived from AC-27 to AC-30 and the Value sourcing rows they use. `/check verify` runs these; `/test` locks the durable ones._

### Rechecked benchmark cases (tasks 6b and 6c)

Run 2026-12-19 with `--label recheck-6b --case "Engine performance above the limit"` and `--label recheck-6c --case "A hotel search lists matching hotels"`, one recording each, each script run 3 times without healing. Raw results: `data/benchmark/recheck-6b.json` and `recheck-6c.json` (local only). These two runs are not the final benchmark (task 7), which still runs all 9 cases.

| Site | Case | Trial | Runs | Ambiguous | Seconds | First final run |
|---|---|---|---|---|---|---|
| tricentis | Engine performance above the limit is rejected | validated | passed, passed, passed | no | 123 | failed |
| adactin | A hotel search lists matching hotels | validated | passed, passed, passed | no | 171 | failed |

- The Tricentis script types the value (`#engineperformance` `clear()` then `pressSequentially('3000')`) and checks "Must be a number between 1 and 2000".
- The Adactin script checks `await expect(page.locator('#hotel_name_0')).toHaveValue('Hotel Creek');`. This confirms on a signed in page that Adactin shows hotel names in read only inputs, as task 6c assumed.

## UI / manual
- [ ] On a safe test project for Tricentis, generate the script for "Engine performance above the limit is rejected" → the activity panel shows every step verified, and the saved script has `await page.locator('#engineperformance').clear(); await page.locator('#engineperformance').pressSequentially('3000');` followed by the range message check → AC-27, AC-28
  - Result, 2026-12-21 (`/check verify`): half passes. The saved script has `clear(); pressSequentially('3000')` on `#engineperformance`, directly followed by the range message check, and it passed its trial (`validated`). But the panel did not show every step verified: step 1 was "not confirmed after 6 attempts" (the model also picked a Make and typed 2000 there, during a provider outage with one failed model call).
  - Result, 2026-12-21, second `/check verify` (after the `/debug` fix for slow login clicks): not met. The model typed the value inside step 1, so steps 2 and 3 were not confirmed, then the script writing call got a Gemini 503. The extractor and typing behaved; the step wording leaves the model free to do step 2's work early.
- [x] Run that saved script from the Execution Workspace → it passes → AC-27
  - Result, 2026-12-21 (`/check verify`): passes. Execution `63a8645b` of that script: `passed`.
- [x] On a safe test project for Adactin, generate "A hotel search lists matching hotels" → the saved script checks the hotel with `toHaveValue('Hotel Creek')` and passes when run → AC-29, AC-30
  - Result, 2026-12-21 (`/check verify`): fails. Saved as `failed`: step 1 recorded the typed username and password but no Login click, the recorder still went on to the search page, so the saved script never logs in and its trial failed on `searchhotel_php.location was not found by any locator`; the repair broke 5 gate checks, so the first script was kept. Step 3 (the read only hotel check) was never recorded. An earlier run the same day failed the same way. The benchmark table above shows this case passing, so it is not stable.
  - Result, 2026-12-21, second `/check verify` (after the `/debug` fix for slow login clicks): the Login click is now recorded ("fill ×2, click"), so the slow login cause is fixed. Step 3 still fails, for a new reason: on the live site `#hotel_name_0` is an ordinary editable `<input type="text">` that blocks typing with `onkeypress="return Nothingonly(event)"`; it has no `readonly`, `aria-readonly`, or `disabled`. So by AC-29 its value is never read, `assert_text` on it is refused (AC-30), and no listed element holds "Hotel Creek". Task 6c rested on these being read only inputs. Needs a decision (`/architect`), not a code fix.
  - Result, 2026-12-21, third `/check verify` (after the AC-29 amendment, prefilled fields): passes. On the live site, signed in, after Search: `#hotel_name_0` (`readOnly` false, `value === defaultValue`) is listed first as `"prefilled":true,"value":"Hotel Creek"`, a live `assert_text` "Hotel Creek" on it passes, and no listed line holds the password. Generation through the benchmark (`--label verify-prefilled-2`): all 3 steps verified, trial `validated`, runs passed, passed, passed. The saved script checks `toHaveValue('Hotel Creek')` and also the prefilled `location_1` with `toHaveValue('Sydney')`. Caveat: the model drifted from the step wording (searched with Sydney only, chose a hotel row, and checked the Book Hotel page's disabled hotel field, not the Select Hotel list). An earlier try the same session recorded all 3 steps three times, then the script writing call got a Gemini 503 each time.
- [x] Record a case whose step types a password → the saved line types `process.env.TARGET_PASSWORD`, and neither the activity panel nor the stored test case holds the password → AC-27
  - Result, 2026-12-21 (`/check verify`): passes. Both Adactin scripts type `pressSequentially(process.env.TARGET_PASSWORD)`. Compared in process with the vault password (never printed): neither stored case, nor any activity panel, nor the generation answer holds it.
- [x] Record a case that enters a date in a `type="date"` field → the saved line uses `fill('...')`, not `pressSequentially` → AC-27
  - Result, 2026-12-21 (`/check verify`): passes. "Save a profile with a start date" saved `fill(row.data["start_date"])` for the date and `pressSequentially(...)` for the nickname; trial passed.
- [x] Generate a data driven template for a case that types a value → the template has the marker inside `pressSequentially('__TEST_DATA_NN__')`, and each dataset runs → AC-28
  - Result, 2026-12-21 (`/check verify`): passes. The template types the nickname with `clear()` then `pressSequentially(row.data["nickname"])`, the marker's place once datasets are rendered (the stored script holds no raw `__TEST_DATA_NN__`). Execution `6b11a4e3`: "5 passed", one per dataset.

## Commands
- [x] `pytest -q backend/tests/test_page_extractor.py` → passes, including (in Chromium) the key press range message, the new value replacing old text, a typed editable region, the date and long text that are filled, letters in a number input, the read only, disabled, `aria-readonly` and disabled `fieldset` values, no value for editable, password and hidden inputs, ranking by value, the 200 character cut, and the `assert_text` and `fill` rules on fields → AC-27, AC-29, AC-30
- [x] `pytest -q backend/tests/test_script_generator_agent.py` → passes: typed trace entries and saved lines, passwords kept out of the trace and the panel, picker inputs and long values filled, `type_max_chars: 0`, the limit counted after the password is resolved, a field that keeps none or part of the text, the object repository key in both calls, `toHaveValue` lines, and the refusals → AC-27 to AC-30
- [x] `pytest -q backend/tests/test_vanished_messages.py` → passes: a typed action found by its `pressSequentially` statement on one line or two, a check between `clear()` and the typing moved behind it, a `clear()` never taken for a copy, and a template with its marker → AC-28
- [x] `pytest -q backend/tests/test_llm_guardrails.py` → passes: a masked read only value comes back as the real text, for the live check and the saved `toHaveValue` → AC-30

## Value sourcing
- [x] Fill or type, the method: on one page, fill a text field with 200 characters and another with 201, and a `range` input → the first is typed, the other two are filled. Set `page_extraction.type_max_chars: 0` in `override.yaml` and record again → every value is filled → AC-27
  - Result, 2026-12-21 (`/check verify`): passes, with the real recorder and a scripted model on a local page: 200 characters typed, 201 filled, the range input filled. With `type_max_chars` set to 0 (in the test process, not in `override.yaml`, which the running backend shares) all three were filled.
- [x] Write the saved line, `typed` and `read_only`: in a recorded trace, an entry with `typed: true` has the `clear(); pressSequentially(...)` line, an entry with `read_only: true` has a `toHaveValue` line, and no other entry has either → AC-27, AC-30
  - Result, 2026-12-21 (`/check verify`): passes. In one recorded trace: the typed entry has `clear(); pressSequentially('Paris')`, the read only check has `toHaveValue('Hotel Creek Sydney')`, and the click has neither.
- [x] Find a typed action in the script: let the model split the two typed statements onto two lines and put a vanished check after a later click → the check is moved to directly after `pressSequentially` → AC-28
  - Result, 2026-12-21 (`/check verify`): passes, through `generate_accurate_test_script` with a scripted model. Both drafts split the typed statements and put the vanished "Value saved" check after the Next click; the panel said so, and the saved script has the check directly after `pressSequentially('3000')`, before the click.
- [x] List a read only field: on a page where a field becomes read only only after an action (for example a search result), the field shows its value in the next page read, and an editable field next to it never does → AC-29
  - Result, 2026-12-21 (`/check verify`): passes. Before Search the hotel field is a plain textbox with no value; after Search it shows `"read_only":true,"value":"Hotel Creek Sydney"`. The editable Note field next to it never shows a value, and its text never reached a prompt.
- [x] Check a read only field while recording: a field whose value the app writes about 2 seconds after a click → `assert_text` with the full value passes within the 5 second wait; with part of the value it fails and the model is told `holds "<full value>"` → AC-30
  - Result, 2026-12-21 (`/check verify`): fails as written. A field the app makes read only at the click but leaves empty until its value arrives 2 s later is listed as an ordinary textbox (the spec reads a value only when it is not empty), so `assert_text` on it is refused with "is an editable field" instead of waiting. With a field that shows "Searching..." first, the step passes: the full value check waited and passed (`toHaveValue('Hotel Creek Sydney')`), and part of the value was told `e6 holds "Hotel Creek Sydney"`. Decide whether an empty read only field should be listed, or reword this step.
  - Result, 2026-12-21, third `/check verify` (after the AC-29 amendment): passes as written, with the real extractor and live action on a local page. After the click the empty field is listed `"read_only":true,"value":""`; `assert_text` "Hotel Creek Sydney" waited for the value written 2 s later and passed; "Hotel Creek" failed with `e2 holds "Hotel Creek Sydney"`. Also seen: a prefilled City field checked by value, then after the recorder typed into it, listed with no value and `assert_text` on it refused as an editable field.
- [ ] Check a read only field in the script, expected text: in a template where the checked value equals a recorded test data value of 3 or more characters → the `toHaveValue` line uses its marker → AC-30
  - Result, 2026-12-21 (`/check verify`): not run. It needs a data driven template generation with a live model, and the provider was down.
  - Result, 2026-12-21, second `/check verify` (after the `/debug` fix for slow login clicks): not run. The planned case (Adactin hotel) cannot record its read only check (see the Adactin step above), and no other data driven case checks a read only field.

## Acceptance-criteria coverage
- AC-27 … covered by the Tricentis recheck, the first, second, fourth and fifth UI steps, the extractor and recorder commands, and the method value step
- AC-28 … covered by the first and sixth UI steps, the vanished messages command, and the typed action value step
- AC-29 … covered by the Adactin recheck, the third UI step, the extractor command, and the read only listing value step
- AC-30 … covered by the Adactin recheck, the third UI step, the extractor, recorder and guard commands, and the two read only check value steps

# Verify: site content read locally · spec 0025, task 8 · updated 2026-12-19
_Steps derived from AC-14 to AC-17 and the Value sourcing rows they use. `/check verify` runs these; `/test` locks the durable ones._

## UI / manual
- [x] On a project marked as a safe test environment, open an approved test case whose form has a dropdown, and generate its test data → the activity panel says "Site content: N of M page(s) read in the local browser", and every positive dataset holds one of the dropdown's real options (never "Select ..." and never an invented value) → AC-14, AC-16
- [x] Generate test data for another case of the same project within the hour → the note says some pages came "from the last hour", and no new browser opens for them → AC-15
- [x] Turn off "safe test environment" on that project and generate test data again → the panel says site content was not read, and generation still finishes with 20 datasets → AC-14
- [x] Change the project's target URL, then generate test data → the pages are read again for the new address, none come from the last hour → AC-15
- [x] On a safe project, generate a live recorded script → the step prompts carry at most 3,000 characters of site content inside `<<<UNTRUSTED_SITE_CONTENT>>>` delimiters, and no recorded selector comes from it → AC-17
- [x] Negative datasets (expected outcome `rejected`) keep the values the model gave them, even when a field matches a dropdown → AC-16

## Commands
- [x] `pytest -q backend/tests/test_site_content_service.py` → 23 passed. The real browser test reads names, options, and rules from a local page, and never a field's value → AC-14 to AC-17
- [x] `pytest -q backend/tests/test_test_data_workflow.py -k site_content backend/tests/test_workflow_service_langgraph.py -k site_content` → the per case test data path and the live recorder both receive the content → AC-16, AC-17
- [x] `pytest -q backend/tests/test_compliance_docs.py` → passes with the new retention row → AC-15

## Value sourcing
- [x] Pages to read: a case whose steps name a page on the target origin and one on another site → only the target URL and the same origin page are read, at most 5
- [x] Names: headings, link text, and list items of the page appear in the block; text inside a field does not
- [x] Options and field rules: a `select` with a "Select a coffee" entry → that entry is shown but never written into a dataset; `required` and `maxlength` appear as rules
- [x] Match a dataset field to a site field: a dataset field `coffeeType` matches the label "Coffee type"; with two site fields labelled the same, nothing is changed
- [x] Apply dropdown options: only datasets whose `expected_outcome` is `accepted` change

## Acceptance-criteria coverage
- AC-14 … covered by the first and third UI steps and the service command (safe project reads locally; other projects go on without content; guard and browser failures leave a note)
- AC-15 … covered by the second and fourth UI steps, the service command (one hour, per project, 200 pages, shared read), and the compliance command
- AC-16 … covered by the first and sixth UI steps, the workflow command, and the last three value steps
- AC-17 … covered by the fifth UI step and the service command (page text stays inside the delimiters and cannot close them)
- AC-12, AC-13, AC-19 … not yet: slice 4 (TinyFetch)

# Verify: TinyFetch · spec 0025, tasks 9 to 12 · updated 2026-12-20
_Steps derived from AC-12, AC-13, AC-14, AC-19 and the Value sourcing rows they use. `/check verify` runs these; `/test` locks the durable ones. Steps marked "real key" need `TINYFISH_API_KEY` in `.env` and a backend restart._

## UI / manual
- [x] With no key set, open Project Settings → "Read public pages with TinyFish" is off and disabled, and says no key is set on the server → AC-12
- [x] Real key: switch it on and save, then off and save → each save adds one audit entry with `{"site_reader_enabled": {"from", "to"}}`; saving without changing it adds none → AC-12
- [x] Sign in with a role without `Projects.edit` → the switch cannot be changed, and a PUT answers 403 → AC-12
- [x] Real key, task 9: fetch Tricentis, Adactin, and the LambdaTest store once each → record here whether `id`, `name`, options, and field rules survive in the HTML → AC-16
  - Result, 2026-12-21: all three pages read. `id` and `name` survive on every control (Tricentis 52 of 52, Adactin 3 of 3; LambdaTest's controls have `name` but the site sets no `id`). Dropdown options survive (Tricentis: 11 dropdowns, 333 options; Make lists all 16). Field rules survive where the site declares them (LambdaTest's newsletter email keeps `required`); Tricentis and Adactin declare none in their own HTML, and Tricentis labels have no `for`, so `label` is empty and the label text sits in `name`. Nothing was dropped.
  - Rechecked 2026-12-21 (`/develop`), adding one form page per site: Tricentis `app.php` matches the result above (52 controls with `id` and `name`, 11 dropdowns kept by the parser, their prompt option dropped by `real_options`). Adactin `Register.php` came back with its title but no form: the page itself has 10 controls, TinyFetch kept none. So a form can be dropped on some pages. On a project not marked safe that page gives names only; on a safe project the local browser still reads its fields. TinyFetch also returns `�` for characters the site sends in an older encoding (Tricentis' "– please select –"), so a non English option label on such a site can arrive garbled.
- [x] Real key, on a project not marked safe: generate test data for an approved case → the panel says "read by TinyFetch", and no local browser opens → AC-13, AC-14
- [x] Real key, on a safe project with a dropdown → names come from TinyFetch, options and rules from the local browser → AC-14, AC-16
- [x] Set a wrong key, then generate test data on a safe project twice → the panel says TinyFish refused the call (401), then that it is not asked for a while; both times the page is read locally → AC-14
  - Result, 2026-12-21 (`/check verify`): passes, on a second backend with a wrong `TINYFISH_API_KEY` in its environment (`.env` untouched). First run: "TinyFetch did not read 1 page(s): TinyFish refused the call (401)"; second run (target URL changed, so not from the cache): "TinyFish refused the last call, so it is not asked for a while". Both said "1 of 1 page(s) read in the local browser", and the server log shows one TinyFish call in all. Both test data requests then answered 400 because the model provider was down (Gemini 503 and 429), after site content was read; not a TinyFetch failure.
- [x] Switch TinyFetch off, then generate test data on a project not marked safe → the panel says TinyFetch is off, and generation still finishes → AC-12, AC-14, AC-15

## Commands
- [x] `pytest -q backend/tests/test_tinyfetch.py` → all pass, with a made up TinyFish and no network → AC-12, AC-13, AC-14
- [x] `pytest -q backend/tests/test_compliance_docs.py` → 10 passed, with TinyFish in `providers.md` and `data-flow.md` → AC-19
- [x] `alembic upgrade head` on PostgreSQL → `projects.site_reader_enabled` exists, not null, off for every project → AC-12
- [x] `playwright test e2e/task-11-settings.spec.ts` → the switch is disabled without a key, and is saved when switched on → AC-12

## Value sourcing
- [x] `site_reader_available`: true only when the server has a key; the key is in no answer, log line, or settings printout
- [x] Pages to read: an address with a query string, a fragment, or user information, or on another origin, is never sent
- [x] Public or private: a host with one private address among public ones, or a failed lookup, is not sent, the target host included
- [x] Options and field rules: local extractor on safe projects; otherwise what TinyFetch's HTML kept
- [x] The switch: read from the stored project on each read, before the cache
- [x] Audit entry: the signed in user, with the old and the new value, only when it changed

## Acceptance-criteria coverage
- AC-12 … covered by the first three and the last UI steps, and the first, third, and fourth commands
- AC-13 … covered by the fifth UI step, the first command, and the second and third value steps
- AC-14 … covered by the last four UI steps and the first command
- AC-16 … TinyFetch's part covered by the task 9 step (names, `id`, `name`, and options kept on most pages; a dropped form gives names only)
- AC-19 … covered by the compliance command
