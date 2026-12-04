'use client';

import { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import { getRun } from '@/lib/api/workspace';
import { routes } from '@/lib/routes';

/**
 * Links in old reports name only the run. Until the backend run page exists
 * (spec 0014, task 8), both kinds of run open on the workspace run page.
 */
export function ExecutionRedirect({ executionId }: { executionId: string }) {
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    getRun(executionId).then(
      (run) => {
        if (run.metadata.projectId) router.replace(routes.workspaceRun(run.metadata.projectId, executionId));
        else setError('This run has no project');
      },
      (reason) => setError(reason.message),
    );
  }, [executionId, router]);

  return (
    <main className="p-8 text-center text-foreground">
      {error ? <p role="alert">{error}</p> : <p>Opening the run...</p>}
    </main>
  );
}
