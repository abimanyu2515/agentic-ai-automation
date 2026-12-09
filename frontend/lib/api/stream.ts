// The live events of one run (spec 0014, *Dropped streams*). EventSource cannot
// refresh a login and hides the reason of an error, so its own reconnect is not
// used: each failure closes it, and a new one opens after the login was checked.
import { getMe } from './auth';
import { ApiError } from './client';

export type StreamState = 'live' | 'reconnecting' | 'stopped' | 'ended';

export interface RunMessage {
  type?: 'update' | 'timeline' | 'screenshot' | 'status' | 'error' | 'complete';
  data?: any;
  /** Only on the first message, which is the whole run. */
  metadata?: { status: string };
}

const RETRY_WAITS_MS = [1000, 3000, 10_000];
// A connection that lasted this long was healthy, so the next drop starts over.
const HEALTHY_MS = 30_000;
const FINISHED = ['completed', 'failed', 'stopped', 'passed', 'error'];

export const isFinished = (status: string | undefined) => status !== undefined && FINISHED.includes(status);

function endsRun(message: RunMessage): boolean {
  return message.type === 'complete' || message.type === 'error' || isFinished(message.metadata?.status);
}

export interface StreamHandlers<M> {
  onMessage: (message: M) => void;
  onState: (state: StreamState) => void;
}

/** The live events of a workspace run. */
export function openRunStream(executionId: string, handlers: StreamHandlers<RunMessage>): { close: () => void } {
  return openEventStream(`/api/stream?id=${encodeURIComponent(executionId)}`, endsRun, handlers);
}

/**
 * Any stream of JSON events, with the reconnect rules above. `isEnd` names the
 * last event, after which it does not reconnect. A reconnect may send the events
 * again from the start, so `onState('live')` is the moment to forget the old ones.
 */
export function openEventStream<M>(
  url: string,
  isEnd: (message: M) => boolean,
  handlers: StreamHandlers<M>,
): { close: () => void } {
  let source: EventSource | null = null;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let tries = 0;
  let closed = false;

  const close = () => {
    closed = true;
    clearTimeout(timer);
    source?.close();
  };

  const finish = (state: StreamState) => {
    close();
    handlers.onState(state);
  };

  const reconnect = () => {
    if (tries >= RETRY_WAITS_MS.length) return finish('stopped');
    handlers.onState('reconnecting');
    timer = setTimeout(async () => {
      try {
        await getMe(); // refreshes the login when it ran out
      } catch (error) {
        // The client already announced that the login ended.
        if (error instanceof ApiError && error.status === 401) {
          if (!closed) finish('stopped');
          return;
        }
      }
      if (!closed) open();
    }, RETRY_WAITS_MS[tries++]);
  };

  const open = () => {
    let openedAt: number | null = null;
    const current = new EventSource(url);
    source = current;
    current.onopen = () => {
      openedAt = Date.now();
      handlers.onState('live');
    };
    current.onmessage = (event) => {
      let message: M;
      try {
        message = JSON.parse(event.data);
      } catch {
        return;
      }
      handlers.onMessage(message);
      if (!closed && isEnd(message)) finish('ended');
    };
    current.onerror = () => {
      current.close(); // turns off the browser's own reconnect
      if (closed) return;
      if (openedAt !== null && Date.now() - openedAt >= HEALTHY_MS) tries = 0;
      reconnect();
    };
  };

  open();
  return { close };
}
