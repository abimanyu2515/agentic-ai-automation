// Every request of the app goes through here, to FastAPI and to the Next.js
// routes, so they share one session check (spec 0014, AC-6; spec 0027). The login itself is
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

const troubleListeners = new Set<() => void>();

/** Told when a request failed in a way that FastAPI being down would explain. */
export function onTrouble(listener: () => void): () => void {
  troubleListeners.add(listener);
  return () => {
    troubleListeners.delete(listener);
  };
}

function reportTrouble() {
  troubleListeners.forEach((listener) => listener());
}

function announce(state: SessionState) {
  sessionListeners.forEach((listener) => listener(state));
}

let refreshing: Promise<boolean> | null = null;
// Counts finished refreshes, so a request that was sent before one and fails
// after it is repeated without a second refresh.
let refreshes = 0;

/** Better Auth's session check (spec 0027). It also extends a session that is in use. */
export const SESSION_PATH = '/api/auth/get-session';

/** Check the login once, however many requests ask at the same time. True when it still holds. */
export function refreshLogin(): Promise<boolean> {
  refreshing ??= (async () => {
    try {
      const response = await fetch(SESSION_PATH, { cache: 'no-store' });
      if (response.ok) {
        // Better Auth answers 200 with null when there is no session.
        const body = await response.json().catch(() => null);
        if (body?.session) {
          refreshes += 1;
          announce('signed-in');
          return true;
        }
        announce('signed-out');
      } else if (response.status === 401) announce('signed-out');
      // A server that is down does not end the login.
      else if (response.status >= 500) reportTrouble();
    } catch {
      reportTrouble();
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
    reportTrouble();
    throw new ApiError(0, 'The server could not be reached');
  }
}

/** The `detail` of FastAPI. A few routes send their error object as the body itself. */
function detailOf(body: any): unknown {
  return body?.detail ?? (typeof body?.code === 'string' ? body : undefined);
}

function messageOf(body: any, status: number): string {
  const detail: any = detailOf(body) ?? body?.error;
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
  /** Sent as it is, for a file upload. */
  body?: FormData;
  headers?: Record<string, string>;
  signal?: AbortSignal;
}

/** Send a request, refreshing the login once on a 401, and throw `ApiError` when it is refused. */
async function request(path: string, { method = 'GET', json, body: form, headers, signal }: RequestOptions): Promise<Response> {
  const init: RequestInit = { method, signal, headers, body: form };
  if (json !== undefined) {
    init.headers = { ...headers, 'Content-Type': 'application/json' };
    init.body = JSON.stringify(json);
  }

  const before = refreshes;
  let response = await send(path, init);
  // Sign in itself is Better Auth's (/api/auth/*), so every 401 here means the login may have ended.
  if (response.status === 401 && !path.startsWith('/api/auth/')) {
    if (refreshes !== before || (await refreshLogin())) response = await send(path, init);
  }

  if (response.status >= 500) reportTrouble();
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new ApiError(response.status, messageOf(body, response.status), detailOf(body));
  }
  return response;
}

/** Send a request and read its JSON answer. Throws `ApiError` when it is refused. */
export async function api<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const response = await request(path, options);
  return (await response.json().catch(() => null)) as T;
}

/** Send a request and hand back the answer unread, for a stream such as a chat reply. */
export function apiResponse(path: string, options: RequestOptions = {}): Promise<Response> {
  return request(path, options);
}

/** Send a request and read its answer as text, for a file such as a CSV export. */
export async function apiText(path: string, options: RequestOptions = {}): Promise<string> {
  return (await request(path, options)).text();
}
