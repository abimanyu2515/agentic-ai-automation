// Every address of the app (spec 0014, *Route map*). Grows with each view.

type Query = Record<string, string | string[] | null | undefined>;

function withQuery(path: string, query: Query = {}): string {
  const params = new URLSearchParams();
  for (const [name, value] of Object.entries(query)) {
    const text = Array.isArray(value) ? value.join(',') : value;
    if (text) params.set(name, text);
  }
  const search = params.toString();
  return search ? `${path}?${search}` : path;
}

export const routes = {
  login: (next?: string) => withQuery('/login', { next }),
  workspace: (projectId: string, query?: Query) =>
    withQuery(`/projects/${encodeURIComponent(projectId)}/workspace`, query),
  workspaceRun: (projectId: string, executionId: string) =>
    `/projects/${encodeURIComponent(projectId)}/workspace/runs/${encodeURIComponent(executionId)}`,
};

/** Where to go after sign in: a path inside this app, else the start page. */
export function safeNext(next: string | null | undefined): string {
  const base = 'http://app.invalid';
  if (!next?.startsWith('/')) return '/';
  try {
    const url = new URL(next, base);
    const path = `${url.pathname}${url.search}${url.hash}`;
    // A path such as `/.//evil.example` becomes `//evil.example`, another website.
    return url.origin === base && !path.startsWith('//') ? path : '/';
  } catch {
    return '/';
  }
}
