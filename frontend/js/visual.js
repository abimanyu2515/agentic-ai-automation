// Visual regression (spec 0013, AC-10).
//
// The execution details section shows the run's gate, counts, and one row per
// captured page. A changed or new page opens a review panel with three views:
// - Side by side: the baseline next to the new capture.
// - Diff: changed pixels in red.
// - Slider: the capture over the baseline, revealed by a range input.
// The panel also has Approve and Reject buttons.
//
// The project page has a "Run visual check" dialog, past checks, and the list of
// baselines with revert. Images load as blobs with the user's token, so they never
// sit at a public URL. Native controls only, so it all works by keyboard.
import { API } from './api.js?v=32';
import { escapeHTML, showToast } from './components.js?v=13';

const esc = (value) => escapeHTML(value === null || value === undefined ? '' : String(value));

const GATE_BADGE = { PASS: 'badge-approved', WARN: 'badge-review', BLOCKED: 'badge-rejected', NOT_SCANNED: 'badge-pending' };
const GATE_LABEL = { PASS: 'Pass', WARN: 'Warn', BLOCKED: 'Blocked', NOT_SCANNED: 'Not captured' };
const STATUS_LABEL = { new: 'New baseline', unchanged: 'Unchanged', changed: 'Changed', error: 'Error', skipped: 'Skipped' };
const STATUS_BADGE = { new: 'badge-pending', unchanged: 'badge-approved', changed: 'badge-review', error: 'badge-rejected', skipped: 'badge-pending' };
const VERDICT_LABEL = {
  likely_bug: 'AI: likely a bug',
  intended_change: 'AI: looks intended',
  noise: 'AI: probably noise',
  unknown: 'AI: unsure',
};
const REVIEW_LABEL = { pending: 'Needs review', approved: 'Approved', rejected: 'Rejected' };
const NOT_CAPTURED_REASON = {
  no_report: 'This run has no visual regression report. Visual regression may be off for this project.',
  disabled: 'Visual regression is turned off for this project.',
  capture_error: 'The screenshots could not be captured for this run. The test result is not affected.',
  timeout: 'The visual check did not finish in time and was stopped.',
  login_failed: 'Login failed, so pages behind login were not captured.',
  in_progress: 'The visual check is still running.',
};
const PAGE_ERROR = {
  budget: 'skipped, over the page or time limit',
  requires_login: 'skipped, the page needs login',
  navigation_failed: 'the page could not be opened',
  capture_error: 'the screenshot failed',
  missing_file: 'the screenshot file is missing',
  baseline_missing: 'the baseline image is missing',
};

function canEdit() {
  return typeof window.hasPermission !== 'function' || window.hasPermission('Executions', 'edit');
}

function gateBadge(status) {
  return `<span class="badge ${GATE_BADGE[status] || 'badge-pending'}">${esc(GATE_LABEL[status] || status)}</span>`;
}

function percent(ratio) {
  const value = (Number(ratio) || 0) * 100;
  return value >= 0.01 || value === 0 ? `${value.toFixed(2)}%` : '<0.01%';
}

function countsHtml(counts) {
  const c = counts || {};
  return `<ul class="visual-counts" aria-label="Pages by result">
    <li><strong>${esc(c.changed || 0)}</strong> changed</li>
    <li><strong>${esc(c.new || 0)}</strong> new</li>
    <li><strong>${esc(c.unchanged || 0)}</strong> unchanged</li>
    <li><strong>${esc((c.error || 0) + (c.skipped || 0))}</strong> not compared</li>
  </ul>`;
}

function pageRow(page, editable) {
  const status = page.status;
  const reviewable = status === 'changed' || status === 'new';
  const review = page.review ? `<span class="visual-review visual-review-${esc(page.review)}">${esc(REVIEW_LABEL[page.review] || page.review)}</span>` : '';
  const verdict = page.ai_verdict ? `<span class="visual-verdict visual-verdict-${esc(page.ai_verdict)}">${esc(VERDICT_LABEL[page.ai_verdict] || page.ai_verdict)}</span>` : '';
  const detail = page.error
    ? `<span class="a11y-muted">${esc(PAGE_ERROR[page.error] || page.error)}</span>`
    : (status === 'changed' ? `${esc(percent(page.changed_ratio))} changed${page.size_changed ? ', size changed' : ''}` : '');
  return `<tr>
    <td><code>${esc(page.path_key)}</code></td>
    <td><span class="badge ${STATUS_BADGE[status] || 'badge-pending'}">${esc(STATUS_LABEL[status] || status)}</span> ${review}</td>
    <td>${detail}</td>
    <td>${verdict}${page.ai_summary ? `<div class="visual-summary">${esc(page.ai_summary)}</div>` : ''}</td>
    <td>${reviewable ? `<button type="button" class="btn btn-secondary" data-visual-open="${esc(page.page_id)}">Review<span class="sr-only"> ${esc(page.path_key)}</span></button>` : ''}</td>
  </tr>`;
}

export function visualHtml(report, { headingId = 'visual-heading', title = 'Visual Regression' } = {}) {
  const status = report.gate_status || 'NOT_SCANNED';
  const editable = canEdit();
  const pending = (report.pages || []).filter((p) => p.status === 'changed' && p.review === 'pending').length;
  const header = `
    <div class="a11y-header">
      <h2 id="${esc(headingId)}">${esc(title)}</h2>
      <div class="a11y-gate" aria-label="Visual release gate">${gateBadge(status)}${report.gate_mode ? ` <span class="a11y-muted">gate mode: ${esc(report.gate_mode)}</span>` : ''}</div>
    </div>`;
  if (!report.id) {
    return `${header}<p class="a11y-muted">${esc(NOT_CAPTURED_REASON[report.gate_reason] || NOT_CAPTURED_REASON.no_report)}</p>`;
  }
  if (report.status === 'failed' || report.status === 'queued' || report.status === 'running') {
    const reason = report.status === 'failed' ? (report.error || 'capture_error') : 'in_progress';
    return `${header}<p class="a11y-muted">${esc(NOT_CAPTURED_REASON[reason] || NOT_CAPTURED_REASON.capture_error)}</p>`;
  }
  const rows = (report.pages || []).map((p) => pageRow(p, editable)).join('');
  const approveAll = pending && editable
    ? `<button type="button" class="btn btn-primary" data-visual-approve-all>Approve all ${esc(pending)} change${pending === 1 ? '' : 's'}</button>` : '';
  return `
    ${header}
    <p class="a11y-muted">Viewport ${esc(report.viewport)}, threshold ${esc(report.threshold_percent)}% of pixels. A new page's first screenshot becomes its baseline.</p>
    <div class="visual-toolbar">${countsHtml(report.counts)}${approveAll}</div>
    ${rows ? `<div class="table-container"><table class="custom-table">
      <caption class="sr-only">Captured pages and how they compare with their baselines</caption>
      <thead><tr><th scope="col">Page</th><th scope="col">Result</th><th scope="col">Change</th><th scope="col">AI triage</th><th scope="col"><span class="sr-only">Actions</span></th></tr></thead>
      <tbody>${rows}</tbody></table></div>` : '<p class="a11y-muted">No pages were captured.</p>'}
    <div class="visual-review-panel" data-visual-panel hidden></div>
    <p class="a11y-disclaimer">AI triage is a hint for reviewers. It never approves a change or changes the gate.</p>`;
}

// ---------------------------------------------------------------- review panel

async function loadImage(img, loader) {
  try {
    const blob = await loader();
    img.src = URL.createObjectURL(blob);
  } catch (err) {
    img.alt = `${img.alt} (not available)`;
    img.classList.add('visual-img-missing');
  }
}

function reviewPanelHtml(page, editable) {
  const changed = page.status === 'changed';
  const actions = editable && page.review !== 'approved'
    ? `<button type="button" class="btn btn-primary" data-visual-approve="${esc(page.page_id)}">${changed ? 'Approve as new baseline' : 'Approve baseline'}</button>
       ${changed && page.review !== 'rejected' ? `<button type="button" class="btn btn-secondary" data-visual-reject="${esc(page.page_id)}">Reject change</button>` : ''}`
    : '';
  const views = changed ? `
    <div class="visual-views" role="radiogroup" aria-label="Comparison view">
      <label><input type="radio" name="visual-view-${esc(page.page_id)}" value="side" checked /> Side by side</label>
      <label><input type="radio" name="visual-view-${esc(page.page_id)}" value="diff" /> Diff</label>
      <label><input type="radio" name="visual-view-${esc(page.page_id)}" value="slider" /> Slider</label>
    </div>` : '';
  return `
    <div class="visual-panel-header">
      <h3 tabindex="-1" data-visual-panel-title>${esc(page.path_key)}</h3>
      <button type="button" class="btn btn-secondary" data-visual-close>Close<span class="sr-only"> review</span></button>
    </div>
    ${page.ai_summary ? `<p><span class="visual-verdict visual-verdict-${esc(page.ai_verdict || 'unknown')}">${esc(VERDICT_LABEL[page.ai_verdict] || '')}</span> ${esc(page.ai_summary)}</p>` : ''}
    ${views}
    <div class="visual-view" data-view="side">
      <figure><img data-kind="baseline" alt="Approved baseline of ${esc(page.path_key)}" /><figcaption>Baseline${page.baseline_version ? ` v${esc(page.baseline_version)}` : ''}</figcaption></figure>
      ${changed ? `<figure><img data-kind="current" alt="New capture of ${esc(page.path_key)}" /><figcaption>This run</figcaption></figure>` : ''}
    </div>
    ${changed ? `
    <div class="visual-view" data-view="diff" hidden>
      <figure><img data-kind="diff" alt="Changed pixels of ${esc(page.path_key)} shown in red" /><figcaption>Changed pixels in red</figcaption></figure>
    </div>
    <div class="visual-view" data-view="slider" hidden>
      <div class="visual-slider">
        <img data-kind="baseline" alt="" aria-hidden="true" />
        <div class="visual-slider-top" style="width: 50%;"><img data-kind="current" alt="" aria-hidden="true" /></div>
      </div>
      <label class="visual-slider-label">Reveal the new capture <input type="range" min="0" max="100" value="50" data-visual-slider /></label>
    </div>` : ''}
    <div class="visual-actions">${actions}</div>`;
}

function openReview(container, projectId, report, page, onChange) {
  const panel = container.querySelector('[data-visual-panel]');
  if (!panel) return;
  panel.hidden = false;
  panel.innerHTML = reviewPanelHtml(page, canEdit());
  panel.querySelectorAll('img[data-kind]').forEach((img) => {
    loadImage(img, () => API.getVisualImage(projectId, report.id, img.dataset.kind, page.page_id));
  });
  panel.querySelectorAll('input[type="radio"]').forEach((radio) => {
    radio.addEventListener('change', () => {
      panel.querySelectorAll('.visual-view').forEach((view) => { view.hidden = view.dataset.view !== radio.value; });
    });
  });
  const slider = panel.querySelector('[data-visual-slider]');
  if (slider) {
    const frame = panel.querySelector('.visual-slider');
    const topImage = panel.querySelector('.visual-slider-top img');
    // The clipped image keeps the frame's full width, so both images line up.
    const fit = () => { if (frame.clientWidth) topImage.style.width = `${frame.clientWidth}px`; };
    slider.addEventListener('input', () => {
      fit();
      panel.querySelector('.visual-slider-top').style.width = `${slider.value}%`;
    });
    panel.querySelectorAll('input[type="radio"]').forEach((radio) => radio.addEventListener('change', fit));
    topImage.addEventListener('load', fit);
  }
  panel.querySelector('[data-visual-close]')?.addEventListener('click', () => {
    panel.hidden = true;
    panel.innerHTML = '';
    container.querySelector(`[data-visual-open="${CSS.escape(page.page_id)}"]`)?.focus();
  });
  const act = async (button, call, message) => {
    button.disabled = true;
    try {
      const updated = await call();
      showToast(message, 'success');
      onChange(updated);
    } catch (err) {
      button.disabled = false;
      showToast(`Could not save the review: ${err.message}`, 'error');
    }
  };
  panel.querySelector('[data-visual-approve]')?.addEventListener('click', (event) => act(
    event.currentTarget, () => API.approveVisualPage(projectId, report.id, page.page_id), 'Approved. This capture is now the baseline.',
  ));
  panel.querySelector('[data-visual-reject]')?.addEventListener('click', (event) => act(
    event.currentTarget, () => API.rejectVisualPage(projectId, report.id, page.page_id), 'Change rejected. The baseline is unchanged.',
  ));
  panel.querySelector('[data-visual-panel-title]')?.focus();
}

function bindReport(container, projectId, report, rerender) {
  container.querySelectorAll('[data-visual-open]').forEach((button) => {
    button.addEventListener('click', () => {
      const page = (report.pages || []).find((p) => p.page_id === button.dataset.visualOpen);
      if (page) openReview(container, projectId, report, page, rerender);
    });
  });
  container.querySelector('[data-visual-approve-all]')?.addEventListener('click', async (event) => {
    const button = event.currentTarget;
    button.disabled = true;
    try {
      const updated = await API.approveAllVisualPages(projectId, report.id);
      showToast('All pending changes approved.', 'success');
      rerender(updated);
    } catch (err) {
      button.disabled = false;
      showToast(`Could not approve the changes: ${err.message}`, 'error');
    }
  });
}

function mountReport(container, projectId, report, options = {}) {
  const rerender = (updated) => mountReport(container, projectId, updated, options);
  container.innerHTML = visualHtml(report, options);
  if (report.id) bindReport(container, projectId, report, rerender);
}

export async function renderVisualSection(container, projectId, executionId) {
  if (!container) return;
  container.setAttribute('aria-busy', 'true');
  try {
    const report = await API.getExecutionVisual(projectId, executionId);
    mountReport(container, projectId, report || {});
  } catch (err) {
    container.innerHTML = `<h2 id="visual-heading">Visual Regression</h2><p class="a11y-muted">Could not load the visual regression report: ${esc(err.message)}</p>`;
  } finally {
    container.removeAttribute('aria-busy');
  }
}

// ---------------------------------------------------------------- project page

const ACTIVE = new Set(['queued', 'running']);
const POLL_MS = 3000;

function formatDate(value) {
  if (!value) return '';
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? '' : date.toLocaleString();
}

export class VisualScansPanel {
  constructor() {
    this.project = null;
    this.pollTimer = null;
    this.pages = [];
    this.maxPages = 10;
    this.returnFocus = null;
    this.bound = false;
  }

  el(id) {
    return document.getElementById(id);
  }

  async render(project) {
    this.project = project || null;
    this.bind();
    const section = this.el('visual-scans-section');
    if (!section) return;
    section.style.display = this.project ? '' : 'none';
    if (!this.project) return;
    const button = this.el('btn-visual-scan');
    if (button) {
      button.disabled = !canEdit();
      button.title = button.disabled ? 'You need permission to edit executions to start a visual check.' : '';
    }
    this.el('visual-scan-report').innerHTML = '';
    await Promise.all([this.refreshList(), this.refreshBaselines()]);
  }

  bind() {
    if (this.bound) return;
    this.bound = true;
    this.el('btn-visual-scan')?.addEventListener('click', () => this.openDialog());
    this.el('visual-scan-cancel')?.addEventListener('click', () => this.closeDialog());
    this.el('visual-scan-close')?.addEventListener('click', () => this.closeDialog());
    this.el('visual-scan-form')?.addEventListener('submit', (event) => {
      event.preventDefault();
      this.submit();
    });
    this.el('visual-scan-add-path')?.addEventListener('click', () => this.addCustomPath());
    this.el('visual-scan-custom-path')?.addEventListener('keydown', (event) => {
      if (event.key === 'Enter') {
        event.preventDefault();
        this.addCustomPath();
      }
    });
    this.el('visual-scan-modal')?.addEventListener('keydown', (event) => {
      if (event.key === 'Escape') this.closeDialog();
    });
    this.el('visual-scan-list')?.addEventListener('click', (event) => {
      const button = event.target.closest('[data-visual-report]');
      if (button) this.showReport(button.dataset.visualReport);
    });
    this.el('visual-baselines')?.addEventListener('click', (event) => {
      const view = event.target.closest('[data-baseline-view]');
      if (view) this.toggleBaselineImage(view);
      const revert = event.target.closest('[data-baseline-revert]');
      if (revert) this.revert(revert);
    });
  }

  async refreshList() {
    const list = this.el('visual-scan-list');
    if (!list || !this.project) return;
    const projectId = this.project.id;
    let data;
    try {
      data = await API.listVisualReports(projectId, { source: 'scan', limit: 20 });
    } catch (err) {
      list.innerHTML = `<p class="a11y-muted">Could not load past visual checks: ${esc(err.message)}</p>`;
      return;
    }
    if (!this.project || this.project.id !== projectId) return;
    const items = (data && data.items) || [];
    if (!items.length) {
      list.innerHTML = '<p class="a11y-muted">No visual checks yet. Run one to capture baselines for chosen pages without writing a test.</p>';
    } else {
      const rows = items.map((r) => {
        const active = ACTIVE.has(r.status);
        const c = r.counts || {};
        return `<tr>
          <td>${esc(formatDate(r.created_at))}</td>
          <td>${active ? `<span class="badge badge-pending">${r.status === 'queued' ? 'Queued' : 'Running'}</span>` : gateBadge(r.gate_status)}</td>
          <td>${active ? '' : (r.status === 'failed' ? esc(NOT_CAPTURED_REASON[r.error] || 'Failed') : `${esc(c.changed || 0)} changed, ${esc(c.new || 0)} new, ${esc(c.unchanged || 0)} unchanged`)}</td>
          <td>${active ? '' : `<button type="button" class="btn btn-secondary" data-visual-report="${esc(r.id)}">View<span class="sr-only"> visual check from ${esc(formatDate(r.created_at))}</span></button>`}</td>
        </tr>`;
      }).join('');
      list.innerHTML = `<div class="table-container"><table class="custom-table">
        <caption class="sr-only">Past visual checks, newest first</caption>
        <thead><tr><th scope="col">Started</th><th scope="col">Gate</th><th scope="col">Pages</th><th scope="col"><span class="sr-only">Actions</span></th></tr></thead>
        <tbody>${rows}</tbody></table></div>`;
    }
    clearTimeout(this.pollTimer);
    if (items.some((r) => ACTIVE.has(r.status))) {
      this.pollTimer = setTimeout(() => {
        if (this.el('visual-scans-section')?.offsetParent !== null) {
          this.refreshList();
          this.refreshBaselines();
        }
      }, POLL_MS);
    }
  }

  async showReport(reportId) {
    const target = this.el('visual-scan-report');
    if (!target || !this.project) return;
    target.setAttribute('aria-busy', 'true');
    try {
      const report = await API.getVisualReport(this.project.id, reportId);
      mountReport(target, this.project.id, report, {
        headingId: 'visual-scan-report-heading',
        title: `Visual check from ${formatDate(report.created_at)}`,
      });
      const heading = this.el('visual-scan-report-heading');
      if (heading) {
        heading.tabIndex = -1;
        heading.focus();
      }
    } catch (err) {
      target.innerHTML = `<p class="a11y-muted">Could not load the visual check: ${esc(err.message)}</p>`;
    } finally {
      target.removeAttribute('aria-busy');
    }
  }

  async refreshBaselines() {
    const box = this.el('visual-baselines');
    if (!box || !this.project) return;
    let data;
    try {
      data = await API.listVisualBaselines(this.project.id);
    } catch (err) {
      box.innerHTML = `<p class="a11y-muted">Could not load baselines: ${esc(err.message)}</p>`;
      return;
    }
    const items = (data && data.items) || [];
    if (!items.length) {
      box.innerHTML = '<p class="a11y-muted">No baselines yet.</p>';
      return;
    }
    const editable = canEdit();
    box.innerHTML = `<details class="a11y-finding"><summary>Baselines (${esc(items.length)})</summary><div class="a11y-finding-body">
      <div class="table-container"><table class="custom-table">
      <caption class="sr-only">Approved baseline of each page</caption>
      <thead><tr><th scope="col">Page</th><th scope="col">Version</th><th scope="col">Approved</th><th scope="col"><span class="sr-only">Actions</span></th></tr></thead>
      <tbody>${items.map((b) => `<tr>
        <td><code>${esc(b.path_key)}</code> <span class="a11y-muted">${esc(b.viewport)}</span></td>
        <td>v${esc(b.version)}</td>
        <td>${esc(formatDate(b.approved_at))}${b.approved_by ? '' : ' <span class="a11y-muted">(first capture)</span>'}</td>
        <td><button type="button" class="btn btn-secondary" data-baseline-view="${esc(b.id)}" aria-expanded="false">Show</button>
          ${editable && b.version > 1 ? `<button type="button" class="btn btn-secondary" data-baseline-revert="${esc(b.id)}">Revert to v${esc(b.version - 1)}</button>` : ''}</td>
      </tr><tr hidden data-baseline-row="${esc(b.id)}"><td colspan="4"><img class="visual-baseline-img" alt="Baseline v${esc(b.version)} of ${esc(b.path_key)}" /></td></tr>`).join('')}
      </tbody></table></div></div></details>`;
  }

  toggleBaselineImage(button) {
    const row = this.el('visual-baselines').querySelector(`[data-baseline-row="${CSS.escape(button.dataset.baselineView)}"]`);
    if (!row) return;
    row.hidden = !row.hidden;
    button.setAttribute('aria-expanded', String(!row.hidden));
    button.textContent = row.hidden ? 'Show' : 'Hide';
    const img = row.querySelector('img');
    if (!row.hidden && !img.src) loadImage(img, () => API.getVisualBaselineImage(this.project.id, button.dataset.baselineView));
  }

  async revert(button) {
    button.disabled = true;
    try {
      await API.revertVisualBaseline(this.project.id, button.dataset.baselineRevert);
      showToast('Baseline reverted to the previous version.', 'success');
      await this.refreshBaselines();
    } catch (err) {
      button.disabled = false;
      showToast(`Could not revert the baseline: ${err.message}`, 'error');
    }
  }

  // ------------------------------------------------------------ dialog

  setError(message) {
    const box = this.el('visual-scan-error');
    if (box) {
      box.textContent = message;
      box.hidden = !message;
    }
  }

  async openDialog() {
    if (!this.project) return;
    this.returnFocus = document.activeElement;
    const modal = this.el('visual-scan-modal');
    const list = this.el('visual-scan-pages');
    const login = this.el('visual-scan-include-login');
    const safe = !!this.project.is_safe_test_environment;
    this.setError('');
    this.el('visual-scan-custom-path').value = '';
    login.checked = false;
    login.disabled = !safe;
    this.el('visual-scan-login-help').textContent = safe
      ? "Signs in with the project's stored username and password, then captures the pages that redirected to a login page."
      : 'Available only for projects marked as a safe test environment, because it submits real credentials.';
    list.innerHTML = '<li class="a11y-muted">Loading pages...</li>';
    modal.classList.add('active');
    try {
      const data = await API.getVisualScanPages(this.project.id);
      this.pages = data.pages || [];
      this.maxPages = data.max_pages || 10;
    } catch (err) {
      this.pages = [];
      this.setError(`Could not load the pages: ${err.message}`);
    }
    this.nextIndex = this.pages.length;
    list.innerHTML = this.pages.map((page, i) => this.pageItem(page, i)).join('')
      || '<li class="a11y-muted">No pages found. Add a path below.</li>';
    modal.querySelector('input:not([disabled]), button:not([disabled])')?.focus();
  }

  pageItem(page, index) {
    const id = `visual-scan-page-${index}`;
    if (page.skipped_reason) {
      return `<li class="a11y-scan-page"><input type="checkbox" id="${id}" disabled />
        <label for="${id}"><code>${esc(page.url)}</code> <span class="a11y-muted">skipped, a wildcard pattern cannot be opened</span></label></li>`;
    }
    return `<li class="a11y-scan-page"><input type="checkbox" id="${id}" data-url="${esc(page.url)}" checked />
      <label for="${id}"><code>${esc(page.url)}</code> <span class="a11y-muted">${esc(page.source.replace('_', ' '))}</span></label></li>`;
  }

  addCustomPath() {
    const input = this.el('visual-scan-custom-path');
    let value = (input.value || '').trim();
    if (!value) return;
    if (!/^https?:\/\//i.test(value) && !value.startsWith('/')) value = `/${value}`;
    let url;
    try {
      const base = new URL(this.project.target_url);
      url = new URL(value, base.origin);
      if (url.origin !== base.origin) {
        this.setError(`Only pages on ${base.origin} can be checked.`);
        return;
      }
    } catch (err) {
      this.setError('That is not a valid path.');
      return;
    }
    url.hash = '';
    this.setError('');
    const list = this.el('visual-scan-pages');
    list.querySelector('.a11y-muted')?.remove();
    list.insertAdjacentHTML('beforeend', this.pageItem({ url: url.toString(), source: 'custom' }, this.nextIndex++));
    input.value = '';
    input.focus();
  }

  async submit() {
    const urls = Array.from(this.el('visual-scan-pages').querySelectorAll('input[data-url]:checked')).map((i) => i.dataset.url);
    if (!urls.length) {
      this.setError('Choose at least one page.');
      return;
    }
    if (urls.length > this.maxPages) {
      this.setError(`A visual check can cover at most ${this.maxPages} pages.`);
      return;
    }
    const submit = this.el('visual-scan-submit');
    submit.disabled = true;
    try {
      await API.startVisualScan(this.project.id, urls, this.el('visual-scan-include-login').checked);
      showToast('Visual check started.', 'success');
      this.closeDialog();
      await this.refreshList();
    } catch (err) {
      this.setError(err.message);
    } finally {
      submit.disabled = false;
    }
  }

  closeDialog() {
    this.el('visual-scan-modal')?.classList.remove('active');
    if (this.returnFocus && typeof this.returnFocus.focus === 'function') this.returnFocus.focus();
  }
}
