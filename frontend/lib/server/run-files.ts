// Server side only (spec 0026). Where a run's files are read from. This app has
// them only until FastAPI has the result. After that FastAPI alone knows where
// they are, and whether they still exist.
import type { RunFiles } from '@/lib/api/executions';
import { executionQueue } from '@/lib/playwright/execution-queue';
import { backendUrl } from './backend';

const PASSED_ON_HEADERS = [
  'content-type', 'content-length', 'content-range', 'accept-ranges', 'etag', 'last-modified', 'cache-control', 'x-frame-options',
  'content-disposition', 'content-security-policy',
];

/** True while the run has not reported to FastAPI, so its files are only in this app's folder. */
export function isInProgress(executionId: string): boolean {
  return executionQueue.getExecution(executionId)?.metadata.reported === false;
}

/** A path of one saved run in FastAPI. */
export function savedRunPath(projectId: string, executionId: string, ...parts: string[]): string {
  return ['/api/v1/projects', projectId, 'executions', executionId, ...parts.map(encodeURIComponent)].join('/');
}

/** The answer for a saved run: its screenshots that still exist. A refusal or an outage keeps FastAPI's status. */
export async function savedScreenshotList(request: Request, projectId: string, executionId: string): Promise<Response> {
  const response = await forwardFile(request, savedRunPath(projectId, executionId, 'files'));
  if (response.status === 404) return Response.json({ error: 'Execution not found' }, { status: 404 });
  if (!response.ok) return response;
  const { items } = (await response.json()) as RunFiles;
  const screenshots = items
    .filter((file) => file.kind === 'screenshot' && file.state === 'available')
    .map((file) => `/api/artifacts/${executionId}/screenshot/${encodeURIComponent(file.file_name)}`);
  return Response.json({ executionId, screenshots, allScreenshots: screenshots });
}

/** FastAPI's answer to the caller, passed on as a stream. `path` comes from `savedRunPath`. */
export async function forwardFile(request: Request, path: string): Promise<Response> {
  const headers: Record<string, string> = { cookie: request.headers.get('cookie') ?? '' };
  const range = request.headers.get('range');
  if (range) headers.range = range;
  try {
    const response = await fetch(`${backendUrl()}${path}`, { headers, cache: 'no-store', redirect: 'manual', signal: request.signal });
    const passedOn = new Headers();
    for (const name of PASSED_ON_HEADERS) {
      const value = response.headers.get(name);
      if (value) passedOn.set(name, value);
    }
    return new Response(response.body, { status: response.status, headers: passedOn });
  } catch (error) {
    console.error('[Run files] FastAPI could not be reached:', error);
    return Response.json({ error: 'The file could not be read, because the backend is not available' }, { status: 503 });
  }
}
