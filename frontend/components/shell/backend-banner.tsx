'use client';

import { useEffect, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { TriangleAlertIcon } from 'lucide-react';
import { onTrouble } from '@/lib/api/client';

const ASK_MS = 5000;

type Down = 'backend' | 'app';

/** Which server does not answer, or null when both do. */
async function findDown(): Promise<Down | null> {
  try {
    const response = await fetch('/api/backend-status', { signal: AbortSignal.timeout(4000) });
    const { reachable } = await response.json();
    return reachable ? null : 'backend';
  } catch {
    return 'app';
  }
}

const text: Record<Down, { problem: string; command: string }> = {
  backend: { problem: 'The backend does not answer. Start it from the project folder with', command: 'uvicorn backend.main:app --reload --port 8000' },
  app: { problem: 'The app server does not answer. Start it from the project folder with', command: 'pnpm --dir frontend dev' },
};

/** Names the server that is down. Goes away by itself, and the page then loads its data again (AC-19). */
export function BackendBanner() {
  const client = useQueryClient();
  const [down, setDown] = useState<Down | null>(null);

  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | undefined;
    let isAsking = false;
    let wasDown = false;
    let isOver = false;

    const ask = async () => {
      if (isAsking) return;
      isAsking = true;
      const found = await findDown();
      isAsking = false;
      if (isOver) return;
      setDown(found);
      if (found) timer = setTimeout(ask, ASK_MS);
      else if (wasDown) void client.invalidateQueries();
      wasDown = found !== null;
    };

    const stop = onTrouble(() => {
      if (!wasDown) void ask();
    });
    return () => {
      isOver = true;
      clearTimeout(timer);
      stop();
    };
  }, [client]);

  return (
    // Said out loud even while a dialog hides the page from screen readers.
    <div role="alert" aria-live="assertive">
      {down && (
        <p className="flex flex-wrap items-center justify-center gap-x-2 gap-y-1 bg-warning px-4 py-2 text-sm text-warning-foreground">
          <TriangleAlertIcon aria-hidden className="size-4" />
          <span>{text[down].problem}</span>
          <code className="font-mono font-medium">{text[down].command}</code>
        </p>
      )}
    </div>
  );
}
