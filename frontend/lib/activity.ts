import { useCallback, useSyncExternalStore } from 'react';
import { api } from '@/lib/api/client';

// What the agents report while a request runs. The page picks an activity ID,
// sends it with the request as X-Activity-Id, and asks for the steps of that ID.
// The state lives here and not in a component, so leaving a page keeps it (AC-16).

const POLL_MS = 1000;

export interface ActivityStep {
  seq: number;
  agent: string;
  message: string;
  /** The result came from a language model. */
  ai: boolean;
  at: string;
}

export interface Activity {
  id: string;
  state: 'running' | 'done' | 'failed';
  /** What is running now, one text per request. */
  tasks: string[];
  steps: ActivityStep[];
}

interface Run {
  projectId: string;
  shown: Activity;
  hasFailed: boolean;
  asking: Promise<void> | null;
}

const runs = new Map<string, Run>();
const watchers = new Map<string, Set<() => void>>();
const keyOf = (projectId: string, area: string) => `${projectId}/${area}`;

function show(key: string, run: Run, change: Partial<Activity>) {
  run.shown = { ...run.shown, ...change };
  if (runs.get(key) === run) watchers.get(key)?.forEach((listener) => listener());
}

function askForSteps(key: string, run: Run): Promise<void> {
  run.asking ??= (async () => {
    try {
      const last = run.shown.steps.at(-1)?.seq ?? 0;
      const { steps } = await api<{ steps: ActivityStep[] }>(
        `/api/v1/projects/${encodeURIComponent(run.projectId)}/agent-activity/${run.shown.id}?after=${last}`,
      );
      const fresh = steps.filter((step) => step.seq > last);
      if (fresh.length) show(key, run, { steps: [...run.shown.steps, ...fresh] });
    } catch {
      // The steps are extra. Without them the request itself still works.
    } finally {
      run.asking = null;
    }
  })();
  return run.asking;
}

/**
 * Do `work` and collect its steps. A second request of the same area that starts
 * while one runs joins it, and the feed ends with the last one.
 */
export async function withActivity<T>(
  { projectId, area, task }: { projectId: string; area: string; task: string },
  work: (activityId: string) => Promise<T>,
): Promise<T> {
  const key = keyOf(projectId, area);
  let run = runs.get(key);
  if (run?.shown.state !== 'running') {
    run = {
      projectId, hasFailed: false, asking: null,
      shown: { id: crypto.randomUUID(), state: 'running', tasks: [], steps: [] },
    };
    runs.set(key, run);
  }
  const joined = run;
  show(key, joined, { tasks: [...joined.shown.tasks, task] });

  try {
    return await work(joined.shown.id);
  } catch (error) {
    joined.hasFailed = true;
    throw error;
  } finally {
    const at = joined.shown.tasks.indexOf(task);
    show(key, joined, { tasks: joined.shown.tasks.filter((_, index) => index !== at) });
    if (!joined.shown.tasks.length) void end(key, joined);
  }
}

async function end(key: string, run: Run) {
  await run.asking; // it may have started before the last step
  await askForSteps(key, run);
  // Another request may have joined in the meantime.
  if (!run.shown.tasks.length) show(key, run, { state: run.hasFailed ? 'failed' : 'done' });
}

/** The latest activity of an area. Asks for new steps only while a page shows it. */
export function useActivity(projectId: string, area: string): Activity | null {
  const key = keyOf(projectId, area);
  const subscribe = useCallback((listener: () => void) => {
    const set = watchers.get(key) ?? new Set();
    watchers.set(key, set.add(listener));
    const timer = setInterval(() => {
      const run = runs.get(key);
      if (run?.shown.state === 'running' && !document.hidden) void askForSteps(key, run);
    }, POLL_MS);
    return () => {
      clearInterval(timer);
      set.delete(listener);
    };
  }, [key]);
  return useSyncExternalStore(subscribe, () => runs.get(key)?.shown ?? null, () => null);
}
