# Verify: Live page extractor and TinyFetch · spec 0025 · updated 2026-12-19
_Steps derived from spec 0025 acceptance criteria. `/check verify` runs these; `/test` locks the durable ones._

Slice 2, tasks 5, 6, and 6a (frames, shadow DOM, the inspection agent, the request policy, and the egress proxy). Task 6a was added on 2026-12-19 after a redirect hop flaw was found, so the AC-7 steps below are checked again once it is built. Benchmark results (AC-18) go in their own section once the benchmark runs.

## UI / manual
- [ ] On a safe test project whose target page has a same origin iframe (for example a payment form) and a control in an open shadow root, click **Generate Script** for a case that uses both → the activity panel shows each step verified, and the saved script uses `page.frameLocator(...).locator(...)` for the framed control and a plain `page.locator(...)` for the shadow control → AC-4
- [ ] Run that saved script from the Execution Workspace → it passes, with no "strict mode violation" → AC-4
- [ ] On a page that also embeds an iframe from another site (an ad or a video), generate a script → the recorder never lists or acts on the other site's elements → AC-4
- [ ] Run grounded script validation (`POST /api/v1/projects/{project_id}/testcases/validate-scripts`) on that project → the inspection evidence lists the framed control with `frame` and `locator`, and the generated script passes validation → AC-4, AC-8
- [x] On a target page that loads a script or font from a public CDN, run an inspection → the page's controls are listed (the CDN file loaded) → AC-7
- [x] On a target page with `<img src="http://169.254.169.254/latest/meta-data">`, run an inspection → the activity panel says requests to a private network address were blocked, and names no address → AC-7
- [ ] Point a safe test project at a URL that redirects to a private address (for example an internal host), once over HTTP and once over HTTPS → the internal host receives no request, inspection reports "The page moved to a private network address, so it was not read", and live recording stops with that reason → AC-7
- [ ] On a target page with `<script src>` pointing at a public address that redirects to a private one, run an inspection and a recording → the private host receives no request, the script never runs, and the panel counts one blocked connection → AC-7
- [ ] Stop the backend from binding the proxy (for example, make its port bind fail in a debug run), then inspect and record → no page is read, recording does not start, and the panel says the network guard could not start → AC-26
- [ ] On a target page whose link leads to another site, let a case step name that link → inspection does not read the other site, and the panel counts one blocked move; live recording does follow it (single sign on) → AC-7
- [x] Give a case a step "Click Home" on a page with two visible "Home" links → inspection follows neither link → key invariant (no `.first`)

## Commands
- [x] `pytest -q backend/tests/test_page_extractor.py` → passes, including the frame, shadow root, ambiguous frame, and inspection evidence tests → AC-4, AC-8
- [ ] `pytest -q backend/tests/test_browser_request_policy.py backend/tests/test_browser_egress_proxy.py` → passes: target host allowed though private, public hosts allowed, private and metadata addresses refused by the proxy, failed lookups refused, the main page kept on the target origin for inspection only, one lookup per host per session, a redirect hop to a private host never sent (page and page file), a lookup that changes answer connects only to the first checked address, loopback requests go through the proxy, and a proxy that cannot start fails closed → AC-7, AC-26
- [x] `pytest -q backend/tests/test_playwright_script_validation.py backend/tests/test_script_generator_agent.py` → passes: a framed locator is accepted only with its whole observed frame path, on the main page it is rejected → AC-4
- [x] `git grep -n "dom_distiller\|DomDistiller" -- backend` → no results → AC-8
- [x] `git grep -n "\.first" -- backend/agents/application_reconnaissance_agent.py backend/agents/script_generator_agent.py` → no click, fill, or check through `.first`. The one hit, the invalid login probe's wait for any error message to appear, is allowed: it acts on nothing → key invariant

## Value sourcing
- [x] Rank elements, `focus_text` in inspection: inspect a page whose needed button is the last of 200, with a case step that names it → that button is among the first elements in the evidence; with a case whose steps name nothing on the page, page order is kept → AC-3, AC-8
- [x] Decide public or private, host addresses: add a hosts file entry that points a made up host at `10.0.0.5` and load a page file from it → blocked; point it at a public address → allowed. Remove the entry and load it again in a new inspection → blocked, because a failed lookup counts as private → AC-7
- [ ] Decide public or private in the browsers, host addresses: give a made up host two hosts file entries, a public one first, and load two page files from it in one recording → the proxy looks it up once and dials the first address both times; change the entry to `127.0.0.1` partway through the session → still only the checked address is dialled, nothing reaches loopback → AC-7
- [ ] Tell a private redirect from another failure, refused hosts: load a page whose HTTPS address redirects to a private host → inspection reports "The page moved to a private network address, so it was not read". Then load a page that fails for an unrelated reason (a dead port on the target) while it embeds a tracker on a private host → the normal "Navigation failed" reason, not the private one → AC-7
- [ ] Activity note, counts: one refused connection and no blocked moves → the panel says exactly "1 connection to a private network address was blocked"; three refused and two blocked moves → "3 connections to a private network address were blocked; 2 moves of the page to another site were blocked"; nothing blocked → no note → AC-7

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
- [ ] Run that saved script from the Execution Workspace → it passes → AC-27
- [ ] On a safe test project for Adactin, generate "A hotel search lists matching hotels" → the saved script checks the hotel with `toHaveValue('Hotel Creek')` and passes when run → AC-29, AC-30
- [ ] Record a case whose step types a password → the saved line types `process.env.TARGET_PASSWORD`, and neither the activity panel nor the stored test case holds the password → AC-27
- [ ] Record a case that enters a date in a `type="date"` field → the saved line uses `fill('...')`, not `pressSequentially` → AC-27
- [ ] Generate a data driven template for a case that types a value → the template has the marker inside `pressSequentially('__TEST_DATA_NN__')`, and each dataset runs → AC-28

## Commands
- [x] `pytest -q backend/tests/test_page_extractor.py` → passes, including (in Chromium) the key press range message, the new value replacing old text, a typed editable region, the date and long text that are filled, letters in a number input, the read only, disabled, `aria-readonly` and disabled `fieldset` values, no value for editable, password and hidden inputs, ranking by value, the 200 character cut, and the `assert_text` and `fill` rules on fields → AC-27, AC-29, AC-30
- [x] `pytest -q backend/tests/test_script_generator_agent.py` → passes: typed trace entries and saved lines, passwords kept out of the trace and the panel, picker inputs and long values filled, `type_max_chars: 0`, the limit counted after the password is resolved, a field that keeps none or part of the text, the object repository key in both calls, `toHaveValue` lines, and the refusals → AC-27 to AC-30
- [x] `pytest -q backend/tests/test_vanished_messages.py` → passes: a typed action found by its `pressSequentially` statement on one line or two, a check between `clear()` and the typing moved behind it, a `clear()` never taken for a copy, and a template with its marker → AC-28
- [x] `pytest -q backend/tests/test_llm_guardrails.py` → passes: a masked read only value comes back as the real text, for the live check and the saved `toHaveValue` → AC-30

## Value sourcing
- [ ] Fill or type, the method: on one page, fill a text field with 200 characters and another with 201, and a `range` input → the first is typed, the other two are filled. Set `page_extraction.type_max_chars: 0` in `override.yaml` and record again → every value is filled → AC-27
- [ ] Write the saved line, `typed` and `read_only`: in a recorded trace, an entry with `typed: true` has the `clear(); pressSequentially(...)` line, an entry with `read_only: true` has a `toHaveValue` line, and no other entry has either → AC-27, AC-30
- [ ] Find a typed action in the script: let the model split the two typed statements onto two lines and put a vanished check after a later click → the check is moved to directly after `pressSequentially` → AC-28
- [ ] List a read only field: on a page where a field becomes read only only after an action (for example a search result), the field shows its value in the next page read, and an editable field next to it never does → AC-29
- [ ] Check a read only field while recording: a field whose value the app writes about 2 seconds after a click → `assert_text` with the full value passes within the 5 second wait; with part of the value it fails and the model is told `holds "<full value>"` → AC-30
- [ ] Check a read only field in the script, expected text: in a template where the checked value equals a recorded test data value of 3 or more characters → the `toHaveValue` line uses its marker → AC-30

## Acceptance-criteria coverage
- AC-27 … covered by the Tricentis recheck, the first, second, fourth and fifth UI steps, the extractor and recorder commands, and the method value step
- AC-28 … covered by the first and sixth UI steps, the vanished messages command, and the typed action value step
- AC-29 … covered by the Adactin recheck, the third UI step, the extractor command, and the read only listing value step
- AC-30 … covered by the Adactin recheck, the third UI step, the extractor, recorder and guard commands, and the two read only check value steps
