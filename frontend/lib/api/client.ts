// Every request of the app goes through here, to FastAPI and to the Next.js
// routes, so they share one login refresh (spec 0014, AC-6). The login itself is
// in cookies that scripts cannot read. No token is stored or read here.

export class ApiError extends Error {
  constructor(
    /** The HTTP status, or 0 when the server could not be reached. */
    public readonly status: number,
    message: string,
    public readonly detail?: unknown,
  ) {
    super(message);
    this.name = 'ApiError';
  }
}

export type SessionState = 'signed-in' | 'signed-out';
const sessionListeners = new Set<(state: SessionState) => void>();

/** Told when the login ended and could not be refreshed, and when it works again. */
export function onSession(listener: (state: SessionState) => void): () => void {
  sessionListeners.add(listener);
  return () => {
    sessionListeners.delete(listener);
  };
}

function announce(state: SessionState) {
  sessionListeners.forEach((listener) => listener(state));
}

let refreshing: Promise<boolean> | null = null;
// Counts finished refreshes, so a request that was sent before one and fails
// after it is repeated without a second refresh.
let refreshes = 0;

/** Refresh the login once, however many requests ask at the same time. */
export function refreshLogin(): Promise<boolean> {
  refreshing ??= (async () => {
    try {
      const response = await fetch('/api/v1/auth/refresh', { method: 'POST' });
      if (response.ok) {
        refreshes += 1;
        announce('signed-in');
        return true;
      }
      // Only a 401 ends the login. A backend that is down does not.
      if (response.status === 401) announce('signed-out');
    } catch {
      // FastAPI or Next.js is not reachable
    } finally {
      refreshing = null;
    }
    return false;
  })();
  return refreshing;
}

async function send(path: string, init: RequestInit): Promise<Response> {
  try {
    return await fetch(path, init);
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error;
    throw new ApiError(0, 'The server could not be reached');
  }
}

function messageOf(body: any, status: number): string {
  const detail = body?.detail ?? body?.error;
  if (typeof detail === 'string' && detail) return detail;
  if (typeof detail?.message === 'string') return detail.message;
  // FastAPI validation errors are a list
  if (Array.isArray(detail) && typeof detail[0]?.msg === 'string') return detail[0].msg;
  return `Request failed (${status})`;
}

export interface RequestOptions {
  method?: string;
  /** Sent as JSON. */
  json?: unknown;
  signal?: AbortSignal;
}

/** Send a request and read its JSON answer. Throws `ApiError` when it is refused. */
export async function api<T>(path: string, { method = 'GET', json, signal }: RequestOptions = {}): Promise<T> {
  const init: RequestInit = { method, signal };
  if (json !== undefined) {
    init.headers = { 'Content-Type': 'application/json' };
    init.body = JSON.stringify(json);
  }

  const before = refreshes;
  let response = await send(path, init);
  // A wrong password is also a 401, and no refresh can fix it.
  if (response.status === 401 && path !== '/api/v1/auth/login') {
    if (refreshes !== before || (await refreshLogin())) response = await send(path, init);
  }

  const body = await response.json().catch(() => null);
  if (!response.ok) throw new ApiError(response.status, messageOf(body, response.status), body?.detail);
  return body as T;
}
