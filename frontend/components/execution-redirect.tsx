'use client';

import { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import { getRun, listRuns } from '@/lib/api/workspace';
import { routes } from '@/lib/routes';
import { LAST_PROJECT, readStored } from '@/lib/stored';

const BATCH = /^BATCH-/i;

/**
 * Links in reports and the old UI name only the run. This finds its project, then
 * opens the run page of its kind (spec 0014, *Route map*). An old `BATCH-<id>` link
 * names no project, so it opens in the last one.
 */
export function ExecutionRedirect({ executionId }: { executionId: string }) {
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (BATCH.test(executionId)) {
      const projectId = readStored(LAST_PROJECT);
      router.replace(projectId ? routes.batch(projectId, executionId.replace(BATCH, '')) : routes.projects());
      return;
    }
    (async () => {
      const run = await getRun(executionId);
      const projectId = run.metadata.projectId;
      if (!projectId) {
        setError('This run has no project');
        return;
      }
      const { workspaceIds } = await listRuns(projectId);
      router.replace(workspaceIds.includes(executionId) ? routes.workspaceRun(projectId, executionId) : routes.execution(projectId, executionId));
    })().catch((reason: Error) => setError(reason.message));
  }, [executionId, router]);

  return (
    <main className="p-8 text-center text-foreground">
      {error ? <p role="alert">{error}</p> : <p role="status">Opening the run...</p>}
    </main>
  );
}
