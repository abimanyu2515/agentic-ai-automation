// Spec 0024: the failure analysis of a failed UI or batch run lands in the
// background. These helpers show its state and poll until it lands.
//
// Polling rules (AC-13, AC-14, AC-15): every 5 seconds, paused while the tab is
// hidden, stopped when nothing is pending, on a 401, 403, or 404, or when the
// view closes; kept going on a 5xx; given up after 10 minutes.

export const ANALYSIS_POLL_INTERVAL_MS = 5000;
export const ANALYSIS_POLL_LIMIT_MS = 10 * 60 * 1000;
export const STILL_RUNNING_TEXT = 'Still running, refresh to check';
const STOP_STATUSES = new Set([401, 403, 404]);

export function isAnalysisPending(execution) {
  return execution?.analysis_status === 'pending';
}

// `pending` → "Analysis running" (details) or "Analysing" (lists);
// `fallback` → "Fallback analysis"; anything else → no tag.
// `id` is a fixed element id chosen by the caller, never user data.
export function analysisTagHtml(execution, { details = false, id = '' } = {}) {
  const idAttr = id && /^[\w-]+$/.test(id) ? ` id="${id}"` : '';
  if (isAnalysisPending(execution)) {
    const text = details ? 'Analysis running' : 'Analysing';
    return `<span${idAttr} class="badge badge-review analysis-tag" role="status" tabindex="0" title="The AI failure analysis is still running">${text}</span>`;
  }
  if (execution?.analysis_status === 'fallback') {
    return `<span${idAttr} class="badge badge-pending analysis-tag" tabindex="0" title="The AI analysis could not run, so this is the fallback result">Fallback analysis</span>`;
  }
  return '';
}

// Poll `load` until `isPending(data)` is false. Returns `{ stop }`.
export function pollAnalysis({
  load,
  isPending,
  onData,
  onTimeout = () => {},
  isActive = () => true,
  intervalMs = ANALYSIS_POLL_INTERVAL_MS,
  limitMs = ANALYSIS_POLL_LIMIT_MS,
}) {
  const startedAt = Date.now();
  let timer = null;
  let stopped = false;

  const stop = () => {
    stopped = true;
    if (timer) clearTimeout(timer);
    timer = null;
  };
  const schedule = () => {
    if (!stopped) timer = setTimeout(tick, intervalMs);
  };

  async function tick() {
    timer = null;
    if (stopped) return;
    if (!isActive()) return stop();
    if (Date.now() - startedAt >= limitMs) {
      stop();
      onTimeout();
      return;
    }
    if (document.hidden) return schedule();
    try {
      const data = await load();
      if (stopped || !isActive()) return stop();
      onData(data);
      if (!isPending(data)) return stop();
    } catch (err) {
      if (STOP_STATUSES.has(err?.status)) return stop();
      // A 5xx or a network blip: try again on the next tick.
    }
    schedule();
  }

  schedule();
  return { stop };
}
