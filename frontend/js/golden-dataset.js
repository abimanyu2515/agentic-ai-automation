// Golden dataset panel of the Test Cases page (spec 0023).
//
// Shows the project's golden cases with a summary, imports a CSV, XLSX, JSON,
// PDF, or DOCX file, or the issues a Jira query finds, through an editable
// preview (Merge or Replace all), adds, edits,
// and deletes cases by hand, promotes approved test cases, and starts a
// scoring run whose progress it polls. Every number comes from the backend;
// the page never scores anything itself.

import { API } from './api.js?v=42';
import { aiLabel, escapeHTML, showToast } from './components.js?v=17';

const PAGE_SIZE = 50;
const POLL_MS = 2000;
const TITLE_MAX = 200;
const SOURCE_TEXT = { upload: 'File', promote: 'Promoted', manual: 'By hand', jira: 'Jira' };

function el(id) {
  return document.getElementById(id);
}

function lines(text) {
  return String(text || '')
    .split('\n')
    .map(line => line.replace(/^\s*(?:\d+\s*[.)]|-)\s*/, '').trim())
    .filter(Boolean);
}

// The same row checks as the backend (AC-4), so a fixed row stops showing its
// error before confirm. The backend checks every row again anyway.
export function checkGoldenRows(rows) {
  const seen = new Set();
  return rows.map(row => {
    const errors = [];
    const title = (row.title || '').trim();
    if (!title) errors.push('Title is required');
    else if (title.length > TITLE_MAX) errors.push(`Title is longer than ${TITLE_MAX} characters`);
    if (!row.steps.length) errors.push('At least one step is required');
    if (!(row.expected_result || '').trim()) errors.push('Expected result is required');
    const ref = (row.ref_id || '').trim();
    if (ref) {
      const key = ref.toLowerCase();
      if (seen.has(key)) errors.push(`Ref id ${ref} is used by an earlier row`);
      seen.add(key);
    }
    return { ...row, errors };
  });
}

export class GoldenDatasetPanel {
  constructor({ onScoresChanged } = {}) {
    this.project = null;
    this.onScoresChanged = onScoresChanged || (() => {});
    this.offset = 0;
    this.gapsOnly = false;
    this.data = null;
    this.preview = null;
    this.pollTimer = null;
    this.pollingRunId = null;
    this.bound = false;
  }

  async render(project) {
    const changed = (project?.id || null) !== (this.project?.id || null);
    this.project = project || null;
    this.bind();
    if (changed) {
      this.offset = 0;
      this.gapsOnly = false;
      this.stopPolling();
    }
    const section = el('golden-panel');
    if (!section) return;
    if (!this.project) {
      section.style.display = 'none';
      return;
    }
    // The table re-renders often (every poll while scoring); reload only on a new project.
    if (!changed && this.data) return;
    await this.refresh();
  }

  bind() {
    if (this.bound) return;
    this.bound = true;
    el('btn-golden-import')?.addEventListener('click', () => el('golden-import-file')?.click());
    el('golden-import-file')?.addEventListener('change', (event) => {
      const file = event.target.files?.[0];
      event.target.value = '';
      if (file) this.openPreview(file);
    });
    el('btn-golden-jira')?.addEventListener('click', () => this.openJiraModal());
    el('golden-jira-form')?.addEventListener('submit', (event) => {
      event.preventDefault();
      this.previewJira();
    });
    el('golden-jira-cancel')?.addEventListener('click', () => this.closeJiraModal());
    el('golden-jira-close')?.addEventListener('click', () => this.closeJiraModal());
    el('golden-jira-modal')?.addEventListener('keydown', (event) => {
      if (event.key === 'Escape') this.closeJiraModal();
    });
    el('golden-gaps-only')?.addEventListener('change', (event) => {
      this.gapsOnly = event.target.checked;
      this.offset = 0;
      this.refresh();
    });
    el('golden-prev')?.addEventListener('click', () => this.page(-1));
    el('golden-next')?.addEventListener('click', () => this.page(1));
    el('btn-golden-score')?.addEventListener('click', () => this.startScoring());
    el('golden-import-cancel')?.addEventListener('click', () => this.closePreview());
    el('golden-import-close')?.addEventListener('click', () => this.closePreview());
    el('golden-import-confirm')?.addEventListener('click', () => this.confirmImport());
    el('golden-import-modal')?.addEventListener('keydown', (event) => {
      if (event.key === 'Escape') this.closePreview();
    });
    el('golden-preview-rows')?.addEventListener('input', (event) => this.editRow(event.target));
    el('btn-golden-add')?.addEventListener('click', () => this.openCaseModal(null));
    el('btn-golden-template')?.addEventListener('click', () => this.downloadTemplate());
    el('btn-golden-delete-all')?.addEventListener('click', () => this.deleteAll());
    el('golden-list')?.addEventListener('click', (event) => {
      const button = event.target.closest('[data-golden-action]');
      if (!button) return;
      const item = this.data?.items?.find(entry => entry.id === button.dataset.id);
      if (!item) return;
      if (button.dataset.goldenAction === 'edit') this.openCaseModal(item);
      else if (button.dataset.goldenAction === 'delete') this.deleteCase(item);
    });
    el('golden-case-form')?.addEventListener('submit', (event) => {
      event.preventDefault();
      this.saveCase();
    });
    el('golden-case-cancel')?.addEventListener('click', () => this.closeCaseModal());
    el('golden-case-close')?.addEventListener('click', () => this.closeCaseModal());
    el('golden-case-modal')?.addEventListener('keydown', (event) => {
      if (event.key === 'Escape') this.closeCaseModal();
    });
  }

  async refresh() {
    const section = el('golden-panel');
    if (!this.project || !section) return;
    try {
      this.data = await API.listGoldenCases(
        this.project.id,
        { gapsOnly: this.gapsOnly, limit: PAGE_SIZE, offset: this.offset },
        { quietForbidden: true },
      );
    } catch (error) {
      if (error.status === 403) {
        // The role cannot read golden cases here; the column still shows scores.
        section.style.display = 'none';
        this.updateScoreButton(null);
        return;
      }
      el('golden-list').innerHTML = `<p class="text-muted">Golden cases could not be loaded: ${escapeHTML(error.message)}</p>`;
      return;
    }
    section.style.display = '';
    this.renderSummary();
    this.renderList();
    this.updateScoreButton(this.data.summary.count);
  }

  renderSummary() {
    const { summary } = this.data;
    const scored = summary.average_score !== null && summary.average_score !== undefined;
    el('golden-summary').innerHTML = `
      <span><strong>${summary.count}</strong> golden case${summary.count === 1 ? '' : 's'}</span>
      <span>Average score: <strong>${scored ? `${summary.average_score}%` : 'Not scored yet'}</strong></span>
      <span>Coverage gaps: <strong>${scored ? summary.coverage_gaps : 'Not scored yet'}</strong></span>`;
    const gaps = el('golden-gaps-only');
    if (gaps) gaps.disabled = !scored;
    const deleteAll = el('btn-golden-delete-all');
    if (deleteAll) deleteAll.disabled = !summary.count;
  }

  renderList() {
    const { items, total } = this.data;
    const list = el('golden-list');
    if (!total) {
      list.innerHTML = this.gapsOnly
        ? '<p class="text-muted">Every golden case is covered by a fresh match or partial score.</p>'
        : '<p class="text-muted">No golden cases yet. Import a file (CSV, XLSX, JSON, PDF, or DOCX) or Jira issues, add a case by hand, or promote approved test cases.</p>';
    } else {
      list.innerHTML = `
        <table class="data-table">
          <caption class="sr-only">Golden cases</caption>
          <thead><tr><th scope="col">Ref id</th><th scope="col">Title</th><th scope="col">Source</th><th scope="col">Actions</th></tr></thead>
          <tbody>
            ${items.map(item => `
              <tr>
                <td>${escapeHTML(item.ref_id)}</td>
                <td>${escapeHTML(item.title)} ${aiLabel(item.ai_provenance?.content)}</td>
                <td>${escapeHTML(SOURCE_TEXT[item.source] || item.source)}</td>
                <td class="golden-row-actions">
                  <button data-requires="GoldenDataset.edit" class="btn btn-secondary golden-row-btn" type="button" data-golden-action="edit" data-id="${escapeHTML(item.id)}" aria-label="Edit golden case ${escapeHTML(item.ref_id)}">Edit</button>
                  <button data-requires="GoldenDataset.delete" class="btn btn-secondary btn-icon-danger golden-row-btn" type="button" data-golden-action="delete" data-id="${escapeHTML(item.id)}" aria-label="Delete golden case ${escapeHTML(item.ref_id)}">Delete</button>
                </td>
              </tr>`).join('')}
          </tbody>
        </table>`;
    }
    const pager = el('golden-pager');
    const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
    const current = Math.floor(this.offset / PAGE_SIZE) + 1;
    pager.style.display = total > PAGE_SIZE ? '' : 'none';
    el('golden-page-text').textContent = `Page ${current} of ${pages}`;
    el('golden-prev').disabled = current <= 1;
    el('golden-next').disabled = current >= pages;
  }

  page(step) {
    this.offset = Math.max(0, this.offset + step * PAGE_SIZE);
    this.refresh();
  }

  // AC-2: no golden cases, no scoring.
  updateScoreButton(count) {
    const button = el('btn-golden-score');
    if (!button) return;
    const running = !!this.pollingRunId;
    button.disabled = running || !count;
    button.title = !count ? 'Add golden cases first' : '';
    const hint = el('golden-score-hint');
    if (hint) hint.textContent = !count && count !== null ? 'Add golden cases first' : '';
  }

  // --- Import ---------------------------------------------------------

  async openPreview(file) {
    // PDF and DOCX are read by the LLM, which can take a minute or more.
    const button = el('btn-golden-import');
    const slow = /\.(pdf|docx)$/i.test(file.name);
    const label = button?.textContent;
    if (button) {
      button.disabled = true;
      button.textContent = slow ? 'Reading the document…' : 'Reading the file…';
    }
    let preview;
    try {
      preview = await API.previewGoldenImport(this.project.id, file);
    } catch (error) {
      if (!error.shown) showToast(`Import failed: ${error.message}`, 'error');
      return;
    } finally {
      if (button) {
        button.disabled = false;
        button.textContent = label;
      }
    }
    this.showPreview(preview, 'upload');
  }

  // --- Jira import (AC-8) ----------------------------------------------

  openJiraModal() {
    const key = (this.project?.jira_project_key || '').trim();
    const jql = el('golden-jira-jql');
    jql.value = key ? `project = ${key} AND issuetype = Test` : '';
    el('golden-jira-errors').textContent = '';
    el('golden-jira-submit').disabled = false;
    const modal = el('golden-jira-modal');
    this.jiraReturnFocus = document.activeElement;
    modal.classList.add('active');
    modal.style.display = 'flex';
    jql.focus();
  }

  closeJiraModal({ restoreFocus = true } = {}) {
    const modal = el('golden-jira-modal');
    if (!modal) return;
    modal.classList.remove('active');
    modal.style.display = 'none';
    if (restoreFocus) this.jiraReturnFocus?.focus?.();
  }

  async previewJira() {
    const jql = el('golden-jira-jql').value.trim();
    const errors = el('golden-jira-errors');
    if (!jql) {
      errors.textContent = 'Enter a JQL query.';
      return;
    }
    const button = el('golden-jira-submit');
    button.disabled = true;
    button.textContent = 'Reading the issues…';
    errors.textContent = '';
    let preview;
    try {
      preview = await API.previewGoldenJiraImport(this.project.id, jql);
    } catch (error) {
      errors.textContent = error.message;
      return;
    } finally {
      button.disabled = false;
      button.textContent = 'Preview';
    }
    this.returnFocus = this.jiraReturnFocus;
    this.closeJiraModal({ restoreFocus: false });
    this.showPreview(preview, 'jira', { keepFocus: true });
  }

  showPreview(preview, source, { keepFocus = false } = {}) {
    this.preview = preview;
    this.preview.source = source;
    this.preview.rows = this.preview.rows.map(row => ({ ...row }));
    el('golden-import-source').textContent = source === 'jira'
      ? `the Jira query ${this.preview.source_ref}`
      : this.preview.source_ref;
    const warnings = this.preview.warnings || [];
    const list = el('golden-import-warnings');
    list.innerHTML = warnings.map(text => `<li>${escapeHTML(text)}</li>`).join('');
    list.style.display = warnings.length ? '' : 'none';
    const fromAi = this.preview.rows.some(row => row.ai_provenance?.content);
    el('golden-import-ai-note').style.display = fromAi ? '' : 'none';
    const merge = document.querySelector('input[name="golden-import-mode"][value="merge"]');
    if (merge) merge.checked = true;
    this.renderPreviewRows();
    const modal = el('golden-import-modal');
    if (!keepFocus) this.returnFocus = document.activeElement;
    modal.classList.add('active');
    modal.style.display = 'flex';
    el('golden-import-confirm')?.focus();
  }

  closePreview() {
    const modal = el('golden-import-modal');
    if (!modal) return;
    modal.classList.remove('active');
    modal.style.display = 'none';
    this.preview = null;
    this.returnFocus?.focus?.();
  }

  renderPreviewRows() {
    const rows = this.preview.rows;
    const invalid = rows.filter(row => row.errors.length).length;
    el('golden-import-counts').textContent = rows.length
      ? `${rows.length - invalid} valid, ${invalid} with errors (rows with errors are skipped)`
      : 'Nothing was found to import.';
    el('golden-import-confirm').disabled = rows.length === invalid;
    el('golden-preview-rows').innerHTML = rows.map((row, index) => `
      <tr class="${row.errors.length ? 'golden-row-invalid' : ''}">
        <td><input class="form-control" data-row="${index}" data-field="ref_id" aria-label="Ref id, row ${index + 1}" value="${escapeHTML(row.ref_id || '')}" /></td>
        <td><input class="form-control" data-row="${index}" data-field="title" aria-label="Title, row ${index + 1}" value="${escapeHTML(row.title)}" />${aiLabel(row.ai_provenance?.content)}</td>
        <td><textarea class="form-control" rows="3" data-row="${index}" data-field="preconditions" aria-label="Preconditions, row ${index + 1}, one per line">${escapeHTML(row.preconditions.join('\n'))}</textarea></td>
        <td><textarea class="form-control" rows="3" data-row="${index}" data-field="steps" aria-label="Steps, row ${index + 1}, one per line">${escapeHTML(row.steps.join('\n'))}</textarea></td>
        <td><textarea class="form-control" rows="3" data-row="${index}" data-field="expected_result" aria-label="Expected result, row ${index + 1}">${escapeHTML(row.expected_result)}</textarea></td>
        <td id="golden-row-errors-${index}" class="golden-row-errors" role="status">${row.errors.map(escapeHTML).join('<br>')}</td>
      </tr>`).join('');
  }

  editRow(target) {
    if (!this.preview || !target.dataset.field) return;
    const index = Number(target.dataset.row);
    const field = target.dataset.field;
    const row = this.preview.rows[index];
    row[field] = field === 'steps' || field === 'preconditions' ? lines(target.value) : target.value;
    this.preview.rows = checkGoldenRows(this.preview.rows);
    // Update only the error cells and counts, so the field being typed in keeps focus.
    this.preview.rows.forEach((item, i) => {
      const cell = el(`golden-row-errors-${i}`);
      if (cell) {
        cell.innerHTML = item.errors.map(escapeHTML).join('<br>');
        cell.parentElement.classList.toggle('golden-row-invalid', item.errors.length > 0);
      }
    });
    const invalid = this.preview.rows.filter(item => item.errors.length).length;
    el('golden-import-counts').textContent =
      `${this.preview.rows.length - invalid} valid, ${invalid} with errors (rows with errors are skipped)`;
    el('golden-import-confirm').disabled = this.preview.rows.length === invalid;
  }

  async confirmImport() {
    if (!this.preview) return;
    const mode = document.querySelector('input[name="golden-import-mode"]:checked')?.value || 'merge';
    const valid = this.preview.rows.filter(row => !row.errors.length).length;
    if (mode === 'replace') {
      // AC-10: say exactly what Replace removes before sending it.
      const total = this.data?.summary?.count || 0;
      const bySource = this.data?.counts_by_source || {};
      const kept = [];
      if (bySource.manual) kept.push(`${bySource.manual} added by hand`);
      if (bySource.promote) kept.push(`${bySource.promote} promoted`);
      const detail = kept.length ? ` (${kept.join(', ')})` : '';
      if (!window.confirm(`This deletes ${total} golden case${total === 1 ? '' : 's'}${detail} and adds ${valid}. Continue?`)) {
        return;
      }
    }
    const button = el('golden-import-confirm');
    button.disabled = true;
    try {
      const result = await API.confirmGoldenImport(this.project.id, {
        mode,
        source: this.preview.source || 'upload',
        source_ref: this.preview.source_ref,
        rows: this.preview.rows.map(({ errors, ...row }) => ({ ...row, ref_id: (row.ref_id || '').trim() || null })),
      });
      showToast(
        `Golden cases: ${result.added} added, ${result.updated} updated, ${result.deleted} deleted, ${result.skipped} skipped`,
        'success',
      );
      this.closePreview();
      this.offset = 0;
      await this.refresh();
      await this.onScoresChanged();
    } catch (error) {
      if (!error.shown) showToast(`Import failed: ${error.message}`, 'error');
      button.disabled = false;
    }
  }

  // --- Hand edits (AC-13) and the template (AC-12) -----------------------

  openCaseModal(item) {
    this.editing = item;
    el('golden-case-title').textContent = item ? `Edit golden case ${item.ref_id}` : 'Add golden case';
    el('golden-case-ref').value = item?.ref_id || '';
    el('golden-case-title-input').value = item?.title || '';
    el('golden-case-preconditions').value = (item?.preconditions || []).join('\n');
    el('golden-case-steps').value = (item?.steps || []).join('\n');
    el('golden-case-expected').value = item?.expected_result || '';
    el('golden-case-errors').textContent = '';
    el('golden-case-save').disabled = false;
    const modal = el('golden-case-modal');
    this.caseReturnFocus = document.activeElement;
    modal.classList.add('active');
    modal.style.display = 'flex';
    el('golden-case-title-input').focus();
  }

  closeCaseModal() {
    const modal = el('golden-case-modal');
    if (!modal) return;
    modal.classList.remove('active');
    modal.style.display = 'none';
    this.editing = null;
    this.caseReturnFocus?.focus?.();
  }

  async saveCase() {
    const payload = {
      ref_id: el('golden-case-ref').value.trim() || null,
      title: el('golden-case-title-input').value,
      preconditions: lines(el('golden-case-preconditions').value),
      steps: lines(el('golden-case-steps').value),
      expected_result: el('golden-case-expected').value,
    };
    const [checked] = checkGoldenRows([payload]);
    const errors = el('golden-case-errors');
    if (checked.errors.length) {
      errors.textContent = checked.errors.join('. ');
      return;
    }
    const button = el('golden-case-save');
    button.disabled = true;
    try {
      if (this.editing) {
        await API.updateGoldenCase(this.project.id, this.editing.id, payload);
        showToast('Golden case saved. Existing scores are now stale.', 'success');
      } else {
        await API.addGoldenCase(this.project.id, payload);
        showToast('Golden case added. Existing scores are now stale.', 'success');
      }
    } catch (error) {
      errors.textContent = error.message;
      button.disabled = false;
      return;
    }
    this.closeCaseModal();
    await this.afterGoldenChange();
  }

  async deleteCase(item) {
    if (!window.confirm(`Delete golden case ${item.ref_id} "${item.title}"? Existing scores become stale.`)) return;
    try {
      await API.deleteGoldenCase(this.project.id, item.id);
    } catch (error) {
      if (!error.shown) showToast(`Delete failed: ${error.message}`, 'error');
      return;
    }
    showToast(`Golden case ${item.ref_id} deleted.`, 'success');
    await this.afterGoldenChange();
  }

  async deleteAll() {
    const total = this.data?.summary?.count || 0;
    if (!total) return;
    if (!window.confirm(`This deletes all ${total} golden case${total === 1 ? '' : 's'} of this project. Continue?`)) return;
    try {
      const result = await API.deleteAllGoldenCases(this.project.id);
      showToast(`${result.deleted} golden case${result.deleted === 1 ? '' : 's'} deleted.`, 'success');
    } catch (error) {
      if (!error.shown) showToast(`Delete failed: ${error.message}`, 'error');
      return;
    }
    this.offset = 0;
    await this.afterGoldenChange();
  }

  async downloadTemplate() {
    let blob;
    try {
      blob = await API.downloadGoldenTemplate(this.project.id);
    } catch (error) {
      if (!error.shown) showToast(`Template download failed: ${error.message}`, 'error');
      return;
    }
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = 'golden-cases-template.csv';
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  // --- Promote (AC-14) -------------------------------------------------

  async promote(testCaseIds) {
    if (!this.project) return;
    if (!testCaseIds.length) {
      showToast('Tick the approved test cases to promote first.', 'info');
      return;
    }
    let result;
    try {
      result = await API.promoteToGolden(this.project.id, testCaseIds);
    } catch (error) {
      if (!error.shown) showToast(`Promote failed: ${error.message}`, 'error');
      return;
    }
    const notApproved = result.skipped.filter(skip => skip.reason === 'not approved').length;
    const other = result.skipped.length - notApproved;
    const parts = [`${result.promoted} promoted`, `${result.refreshed} refreshed`];
    if (notApproved) parts.push(`${notApproved} skipped (not approved)`);
    if (other) parts.push(`${other} skipped (${result.skipped.find(skip => skip.reason !== 'not approved').reason})`);
    showToast(`Golden cases: ${parts.join(', ')}`, result.promoted || result.refreshed ? 'success' : 'info');
    if (result.promoted || result.refreshed) await this.afterGoldenChange();
  }

  // Any golden change makes every score stale (AC-20): reload the list and the column.
  async afterGoldenChange() {
    await this.refresh();
    await this.onScoresChanged();
  }

  // --- Scoring --------------------------------------------------------

  async startScoring() {
    const rescoreAll = !!el('golden-rescore-all')?.checked;
    let run;
    try {
      run = await API.startGoldenScoringRun(this.project.id, rescoreAll);
    } catch (error) {
      if (error.status === 409 && error.detail?.run_id) {
        // AC-16: a run is already going for this project; follow it.
        showToast('A scoring run is already going; showing its progress.', 'info');
        this.follow(error.detail.run_id);
        return;
      }
      if (!error.shown) showToast(`Scoring could not start: ${error.message}`, 'error');
      return;
    }
    if (!run.total) {
      showToast('Every test case already has a fresh score. Tick "Rescore all" to score them again.', 'info');
      return;
    }
    this.follow(run.run_id);
  }

  follow(runId) {
    this.stopPolling();
    this.pollingRunId = runId;
    this.updateScoreButton(this.data?.summary?.count);
    this.setProgress('Scoring started');
    const projectId = this.project.id;
    const tick = async () => {
      if (this.pollingRunId !== runId || this.project?.id !== projectId) return;
      let run;
      try {
        run = await API.getGoldenScoringRun(projectId, runId);
      } catch (error) {
        this.finishPolling(error.status === 404
          ? 'The scoring run is no longer available (the backend restarted). Saved scores are kept.'
          : `Scoring progress could not be read: ${error.message}`);
        return;
      }
      this.setProgress(`Scoring ${run.done} of ${run.total}${run.failed_count ? `, ${run.failed_count} failed` : ''}`);
      // Fill the column in as scores land.
      await this.onScoresChanged();
      if (run.status === 'running') {
        this.pollTimer = setTimeout(tick, POLL_MS);
        return;
      }
      const failed = run.failed_count
        ? ` ${run.failed_count} test case${run.failed_count === 1 ? '' : 's'} kept the previous score.`
        : '';
      this.finishPolling(run.status === 'completed'
        ? `Scoring finished: ${run.done} of ${run.total}.${failed}`
        : 'Scoring stopped with an error. Saved scores are kept.');
      await this.refresh();
    };
    this.pollTimer = setTimeout(tick, POLL_MS);
  }

  setProgress(text) {
    const progress = el('golden-score-progress');
    if (progress) progress.textContent = text;
  }

  finishPolling(message) {
    this.stopPolling();
    this.setProgress(message);
    this.updateScoreButton(this.data?.summary?.count);
  }

  stopPolling() {
    if (this.pollTimer) clearTimeout(this.pollTimer);
    this.pollTimer = null;
    this.pollingRunId = null;
  }
}
