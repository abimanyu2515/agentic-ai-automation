// "What the agents are doing": the live feed of steps agents report while a
// request runs. The page picks an activity id, sends it as X-Activity-Id with
// the request, and polls that id until the request settles.
import { API } from './api.js?v=35';
import { escapeHTML } from './components.js?v=14';

const POLL_MS = 1000;
const STATE_TEXT = { running: 'Running', done: 'Finished', failed: 'Stopped with an error', lost: 'Connection lost' };

// crypto.randomUUID needs HTTPS or localhost; the app is also opened over plain HTTP.
function newActivityId() {
  if (crypto.randomUUID) return crypto.randomUUID();
  const hex = Array.from(crypto.getRandomValues(new Uint8Array(16)), b => b.toString(16).padStart(2, '0')).join('');
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

function stepHtml(step) {
  const at = new Date(step.at);
  const time = at.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
  const mark = step.ai
    ? ' <span class="agent-activity-ai" aria-hidden="true">✦</span><span class="sr-only">(reasoned by AI)</span>'
    : '';
  return `
    <div class="agent-activity-step-head">
      <strong>${escapeHTML(step.agent)}${mark}</strong>
      <time datetime="${escapeHTML(step.at)}">${escapeHTML(time)}</time>
    </div>
    <p>${escapeHTML(step.message)}</p>`;
}

// One panel per view. It lives outside the list the view re-renders, so a
// refresh never clears it, and it shows only for the scope that started it.
export class AgentActivityPanel {
  constructor(mount) {
    this.mount = mount;
    this.scope = null;
    this.run = null;
  }

  showFor(...scope) {
    this.mount.hidden = this.scope !== scope.join('/');
  }

  // Returns { id, finish(succeeded) }. Starting while a run of the same scope
  // is open joins it, since a page can generate data for several test cases at
  // once: the feed ends when the last one does. Otherwise a new run replaces it.
  start(projectId, ...scope) {
    const key = [projectId, ...scope].join('/');
    if (this.run?.open > 0 && this.scope === key) {
      this.run.open += 1;
      return this.handle(this.run);
    }
    const run = this.open(key);

    run.fetchSteps = async () => {
      try {
        const { steps } = await API.getAgentActivity(projectId, run.id, run.lastSeq);
        if (this.run === run) this.append(run, steps || []);
      } catch (err) {
        // The feed is extra: a failed poll must not disturb the generation.
        console.warn('Agent activity poll failed:', err.message);
      }
    };
    const poll = async () => {
      run.polling = run.fetchSteps();
      await run.polling;
      if (run.open > 0 && this.run === run) run.timer = setTimeout(poll, POLL_MS);
    };
    run.timer = setTimeout(poll, POLL_MS);
    return this.handle(run);
  }

  // For a page that already receives the steps, such as the live run stream.
  // Returns { add(step), end(state) }. The steps stay open: they are the result.
  follow(...scope) {
    const run = this.open(scope.join('/'));
    return {
      add: step => this.append(run, [step]),
      end: state => this.close(state, true),
    };
  }

  open(key) {
    const run = { id: newActivityId(), lastSeq: 0, open: 1, failed: false, timer: null };
    this.run = run;
    this.scope = key;
    this.mount.hidden = false;
    this.mount.innerHTML = `
      <details class="section-card agent-activity" data-state="running" open>
        <summary>
          <span class="agent-activity-title">What the agents are doing</span>
          <span class="agent-activity-state" role="status">${STATE_TEXT.running}</span>
          <span class="agent-activity-count">0 steps</span>
        </summary>
        <p class="agent-activity-legend"><span class="agent-activity-ai" aria-hidden="true">✦</span> marks a step reasoned by AI</p>
        <p class="agent-activity-empty">Waiting for the first agent to report...</p>
        <ol class="agent-activity-list" aria-live="polite" aria-label="Agent steps, newest first" tabindex="0" reversed></ol>
      </details>`;
    return run;
  }

  handle(run) {
    return {
      id: run.id,
      finish: async succeeded => {
        run.open -= 1;
        run.failed ||= !succeeded;
        if (run.open > 0) return;
        clearTimeout(run.timer);
        await run.polling; // so the last fetch starts after its final step
        await run.fetchSteps();
        if (this.run === run) this.close(run.failed ? 'failed' : 'done', run.failed);
      }
    };
  }

  close(state, keepOpen) {
    const panel = this.mount.querySelector('.agent-activity');
    panel.dataset.state = state;
    panel.querySelector('.agent-activity-state').textContent = STATE_TEXT[state];
    const empty = panel.querySelector('.agent-activity-empty');
    if (empty) empty.textContent = 'No agent reported a step.';
    panel.querySelector('.agent-activity-title').textContent = 'What the agents did';
    panel.open = keepOpen; // after a failure the steps stay in view
  }

  append(run, steps) {
    const fresh = steps.filter(step => step.seq > run.lastSeq);
    if (!fresh.length) return;
    const list = this.mount.querySelector('.agent-activity-list');
    this.mount.querySelector('.agent-activity-empty')?.remove();
    for (const step of fresh) {
      const item = document.createElement('li');
      item.className = 'agent-activity-step';
      item.innerHTML = stepHtml(step);
      list.prepend(item);
      run.lastSeq = step.seq;
    }
    this.mount.querySelector('.agent-activity-count').textContent =
      `${run.lastSeq} ${run.lastSeq === 1 ? 'step' : 'steps'}`;
  }
}
