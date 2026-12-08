// Self healing runs (spec 0011): the section on the Execution Workspace page that
// lists running and finished runs, and the healing card shared by the live and the
// finished run view.
import { API } from './api.js?v=39';
import { escapeHTML } from './components.js?v=16';
import { healConfidencePercent, healMethodLabel } from './heal-format.js?v=1';

const esc = (value) => escapeHTML(value === null || value === undefined ? '' : String(value));

const POLL_MS = 5000;
const ROWS_SHOWN = 5;

const OUTCOME_LABELS = {
  waiting: 'Waiting', analyzing: 'Waiting for analysis', running: 'Running',
  healed: 'Healed', suggested: 'Suggestion waiting', reverted: 'Not kept',
  skipped: 'Skipped', not_needed: 'Not needed', off: 'Off', interrupted: 'Interrupted',
};

const STAGE_LABELS = {
  queued: 'Queued',
  running_test: 'Running the test',
  analyzing: 'Analyzing the failure',
  heal_locators: 'Healing locators',
  verify_locators: 'Checking healed locators',
  repair_script: 'Repairing the script',
  verify_script: 'Checking the repaired script',
  rerun: 'Rerunning with the fix',
  reporting: 'Saving the report',
  completed: 'Finished',
};

// The text above the progress bar of a live run.
export function healingProgressText(data) {
  const label = STAGE_LABELS[data.stage];
  return `Progress: ${data.progress}%${label ? ` (${label})` : ''}`;
}

const TEST_STATUS_BADGES = {
  passed: 'badge-approved', failed: 'badge-rejected', skipped: 'badge-pending', error: 'badge-review',
};

// ── Healing card ─────────────────────────────────────────────────────

function describeChange(status, verified) {
  if (status === 'applied' && verified === 'passed') return 'kept, the rerun passed';
  if (status === 'applied' && verified === 'failed') return 'put back as a suggestion, the rerun failed';
  if (status === 'applied' && verified === 'pending_script_repair') return 'resolved, script repair follows';
  if (status === 'applied') return 'applied, checking with a rerun';
  if (status === 'suggested') return 'saved as a suggestion for review';
  return status || '';
}

// One locator heal: key, old → new, confidence, method, and the rerun result (spec 0011, AC-11).
function locatorRowHtml(h) {
  const oldLoc = h.old_main_locator ? `<code>${esc(h.old_main_locator)}</code> → ` : '';
  const newLoc = h.new_main_locator ? `<code>${esc(h.new_main_locator)}</code>` : '';
  const percent = healConfidencePercent(h.confidence);
  const facts = [
    percent === null ? '' : `${percent}%`,
    healMethodLabel(h.method),
    describeChange(h.status, h.verified),
  ].filter(Boolean).map(esc).join(' · ');
  const locators = oldLoc || newLoc ? ` <span class="heal-indicator-locators">${oldLoc}${newLoc}</span>` : '';
  return `<li class="heal-indicator-change" data-heal-key="${esc(h.key)}"><strong>Locator</strong> <code>${esc(h.key)}</code>${locators}${facts ? ` <span class="heal-indicator-muted">· ${facts}</span>` : ''}</li>`;
}

// The live card and the saved card both draw their rows here, so they can't differ.
function changesHtml(healing) {
  return [
    ...(healing.locator_heals || []).map(locatorRowHtml),
    ...(healing.script_heals || []).map(h => `<li><strong>Script</strong> repaired from the failure analysis <span class="badge badge-ai" title="The repaired script was written by AI">AI</span> <span class="heal-indicator-muted">${esc(describeChange(h.status, h.verified))}</span></li>`),
  ].join('');
}

const PASSED_AFTER_HEAL = 'Passed after heal';

function cardHtml({ state, text, healing = {}, note = '', headline = false }) {
  const changes = changesHtml(healing);
  const locators = (healing.locator_heals || []).length > 0;
  const scripts = (healing.script_heals || []).length > 0;
  return `
    <section class="section-card heal-indicator" id="obs-heal-indicator" data-state="${esc(state)}" aria-labelledby="obs-heal-title">
      <div class="heal-indicator-head">
        <span class="heal-indicator-dot" aria-hidden="true"></span>
        <h2 id="obs-heal-title" class="heal-indicator-title">Self healing</h2>
        <span class="heal-indicator-state" id="obs-heal-state" role="status" aria-live="polite">${esc(OUTCOME_LABELS[state] || state)}</span>
      </div>
      <p class="heal-indicator-headline" id="heal-card-headline" ${headline ? '' : 'hidden'}>${PASSED_AFTER_HEAL}</p>
      <p class="heal-indicator-text" id="obs-heal-text">${esc(text)}</p>
      <ul class="heal-indicator-changes" id="obs-heal-changes" ${changes ? '' : 'hidden'}>${changes}</ul>
      <div class="heal-indicator-links" id="obs-heal-links" ${locators || scripts ? '' : 'hidden'}>
        <a href="#/object-repository" class="btn btn-secondary heal-indicator-link" id="obs-heal-link-objrepo" ${locators ? '' : 'hidden'}>Open Object Repository</a>
        <a href="#/testcases" class="btn btn-secondary heal-indicator-link" id="obs-heal-link-testcases" ${scripts ? '' : 'hidden'}>Open Test Cases</a>
      </div>
      ${note ? `<p class="heal-indicator-text heal-indicator-muted">${esc(note)}</p>` : ''}
    </section>`;
}

// The card of a run that is still going; bindLiveHealingCard keeps it current.
export function liveHealingCardHtml(enabled) {
  return cardHtml(enabled
    ? { state: 'waiting', text: 'Watching the run. Self healing starts after the failure analysis if a locator or the script needs fixing.' }
    : { state: 'off', text: 'Self healing is off for this project. Turn it on in Project Settings.' });
}

// The card of a saved, finished run.
export function savedHealingCardHtml(run) {
  const changed = (run.locator_heals || []).length + (run.script_heals || []).length > 0;
  const ended = run.finished_at ? ` Ended ${new Date(run.finished_at).toLocaleString()}.` : '';
  return cardHtml({
    state: run.outcome || 'skipped',
    text: run.message,
    healing: run,
    // An ended run shows the headline only when the kept change's test passed.
    headline: run.outcome === 'healed' && run.test_status === 'passed',
    note: `${run.test_case_title || 'Test case'}.${ended}${changed ? ' This is the result at the end of the run. Suggestions may have been reviewed since.' : ''}`,
  });
}

// Reads the `Self Healing` events and the `healing` payload from the execution stream.
export function bindLiveHealingCard() {
  const card = document.getElementById('obs-heal-indicator');
  if (!card) return null;
  const stateEl = document.getElementById('obs-heal-state');
  const headlineEl = document.getElementById('heal-card-headline');
  const textEl = document.getElementById('obs-heal-text');
  const changesEl = document.getElementById('obs-heal-changes');
  const linksEl = document.getElementById('obs-heal-links');
  const objrepoLink = document.getElementById('obs-heal-link-objrepo');
  const testcasesLink = document.getElementById('obs-heal-link-testcases');
  let finalOutcome = null;

  const set = (state, text) => {
    card.dataset.state = state;
    // The live stream has no test status, so a healed outcome is enough here.
    if (headlineEl) headlineEl.hidden = state !== 'healed';
    stateEl.textContent = OUTCOME_LABELS[state] || state;
    if (text) textEl.textContent = text;
  };

  const showChanges = (healing) => {
    changesEl.innerHTML = changesHtml(healing);
    changesEl.hidden = !changesEl.innerHTML;
    objrepoLink.hidden = !(healing.locator_heals || []).length;
    testcasesLink.hidden = !(healing.script_heals || []).length;
    linksEl.hidden = objrepoLink.hidden && testcasesLink.hidden;
  };

  return {
    onEvent: (data) => {
      if (finalOutcome || card.dataset.state === 'off') return;
      const healing = data.healing;
      if (healing && healing.outcome && healing.outcome !== 'running') {
        finalOutcome = healing.outcome;
        set(healing.outcome, healing.message);
        showChanges(healing);
        return;
      }
      if (data.status === 'Self Healing' || (healing && healing.outcome === 'running')) {
        set('running', data.timeline ? `${data.timeline}. ${data.log || ''}`.trim() : data.log);
        if (healing) showChanges(healing);
        return;
      }
      if (data.status === 'Execution Analysis') {
        set('analyzing', 'The run failed. Waiting for the failure analysis to decide whether self healing can help.');
        return;
      }
      if (data.status === 'Completed') {
        set('skipped', 'The run ended before self healing reported a result.');
      }
    },
  };
}

// ── Section on the Execution Workspace page ──────────────────────────

function changeSummary(run) {
  const count = (list, word) => {
    const n = (list || []).length;
    return n ? `${n} ${word}${n === 1 ? '' : 's'}` : '';
  };
  return [count(run.locator_heals, 'locator'), count(run.script_heals, 'script')].filter(Boolean).join(', ') || '-';
}

function rowHtml(run) {
  const running = run.status === 'running';
  const state = running ? 'running' : (run.outcome || 'skipped');
  const label = running ? (STAGE_LABELS[run.stage] || 'Running') : (OUTCOME_LABELS[state] || state);
  const title = run.test_case_title || 'Test case';
  const result = run.test_status
    ? `<span class="badge ${TEST_STATUS_BADGES[run.test_status] || 'badge-pending'}">${esc(run.test_status.toUpperCase())}</span>`
    : '-';
  const action = running ? 'View live status' : 'View result';
  return `
    <tr>
      <td><strong>${esc(title)}</strong></td>
      <td><span class="heal-run-state" data-state="${esc(state)}" title="${esc(run.message)}">${esc(label)}</span></td>
      <td>${result}</td>
      <td>${esc(changeSummary(run))}</td>
      <td class="heal-indicator-muted">${esc(new Date(run.started_at).toLocaleString())}</td>
      <td style="text-align: right;">
        <a href="#/execution/${esc(run.id)}" class="btn btn-secondary heal-indicator-link" aria-label="${esc(`${action}: ${title}`)}">${action}</a>
      </td>
    </tr>`;
}

export class HealingRunsPanel {
  // onRunFinished: called when a run that was running on the last load has ended.
  constructor({ onRunFinished } = {}) {
    this.onRunFinished = onRunFinished || (() => {});
    this.project = null;
    this.runs = [];
    this.showAll = false;
    this.pollTimer = null;
    this.lastHtml = null;
    this.loadId = 0;
  }

  isOpen() {
    return window.location.hash === '#/executions';
  }

  async render(project) {
    const list = document.getElementById('healing-runs-list');
    if (!list) return;
    if (!this.project || !project || this.project.id !== project.id) {
      this.runs = [];
      this.showAll = false;
      this.show(list, '<p class="heal-indicator-muted">Loading self healing runs...</p>');
    }
    this.project = project || null;
    if (!list.dataset.bound) {
      list.dataset.bound = 'true';
      list.addEventListener('click', (event) => {
        if (event.target.closest('[data-heal-runs-retry]')) this.load();
        if (event.target.closest('[data-heal-runs-toggle]')) {
          this.showAll = !this.showAll;
          this.draw();
          list.querySelector('[data-heal-runs-toggle]')?.focus();
        }
      });
    }
    if (this.project) await this.load();
  }

  async load() {
    this.stopPolling();
    const projectId = this.project.id;
    const loadId = ++this.loadId;
    const stale = () => loadId !== this.loadId || !this.project || this.project.id !== projectId;
    let runs;
    try {
      runs = await API.getHealingRuns(projectId);
    } catch (err) {
      if (stale()) return;
      const list = document.getElementById('healing-runs-list');
      this.show(list, `<p role="alert">Could not load self healing runs: ${esc(err.message)}</p>
        <button type="button" class="btn btn-secondary heal-indicator-link" data-heal-runs-retry>Retry</button>`);
      return;
    }
    if (stale()) return;
    const wasRunning = new Set(this.runs.filter(run => run.status === 'running').map(run => run.id));
    this.runs = runs || [];
    this.draw();
    if (this.runs.some(run => run.status !== 'running' && wasRunning.has(run.id))) this.onRunFinished();
    // Poll only while a run is going and this page is open.
    if (this.isOpen() && this.runs.some(run => run.status === 'running')) {
      this.pollTimer = setTimeout(() => {
        this.pollTimer = null;
        if (this.isOpen() && this.project) this.load();
      }, POLL_MS);
    }
  }

  stopPolling() {
    clearTimeout(this.pollTimer);
    this.pollTimer = null;
  }

  draw() {
    const list = document.getElementById('healing-runs-list');
    if (!this.runs.length) {
      this.show(list, '<p class="heal-indicator-muted">No self healing runs yet. Start one with <strong>Run with self healing</strong> on the <a href="#/testcases">Test Cases</a> page.</p>');
      return;
    }
    // The API sends running runs first; never hide one of those.
    const running = this.runs.filter(run => run.status === 'running').length;
    const collapsed = Math.max(ROWS_SHOWN, running);
    const rows = this.showAll ? this.runs : this.runs.slice(0, collapsed);
    const toggle = this.runs.length > collapsed
      ? `<button type="button" class="btn btn-secondary heal-indicator-link" data-heal-runs-toggle aria-expanded="${this.showAll}">${this.showAll ? 'Show fewer' : `Show all (${this.runs.length})`}</button>`
      : '';
    this.show(list, `
      <div class="table-container">
        <table class="custom-table">
          <thead>
            <tr><th>TEST CASE</th><th>SELF HEALING</th><th>TEST RESULT</th><th>CHANGED</th><th>STARTED</th><th style="text-align: right;">ACTION</th></tr>
          </thead>
          <tbody>${rows.map(rowHtml).join('')}</tbody>
        </table>
      </div>
      ${toggle}`);
  }

  // Leaves the DOM alone when nothing changed, so a poll never drops keyboard focus.
  show(list, html) {
    if (!list || html === this.lastHtml) return;
    this.lastHtml = html;
    list.innerHTML = html;
  }
}
