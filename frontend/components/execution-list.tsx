'use client';

import Link from 'next/link';
import { PauseIcon, PlayIcon, RotateCwIcon, SquareIcon } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import type { Execution } from '@/lib/playwright/execution-queue';
import { routes } from '@/lib/routes';
import { formatDuration, formatStarted, isControllable, runStatusLook } from '@/lib/run-status';

interface ExecutionListProps {
  projectId: string;
  executions: Execution[];
  /** Pause, resume, and stop. Left out for a role without `Executions.create`. */
  onStatusChange?: (executionId: string, action: 'pause' | 'resume' | 'stop') => void;
  /** Left out for a role without `Executions.create`. */
  onRerun?: (script: string) => void;
}

/** The workspace runs of one project, newest first as the queue gives them. */
export function ExecutionList({ projectId, executions, onStatusChange, onRerun }: ExecutionListProps) {
  const runs = executions.filter((execution) => execution?.metadata?.executionId);

  return (
    // Scrolls inside itself, so it needs the keyboard focus (AC-21).
    <div tabIndex={0} role="region" aria-label="Workspace runs" className="overflow-auto rounded-lg border outline-none focus-visible:ring-2 focus-visible:ring-ring">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Execution</TableHead>
            <TableHead>Status</TableHead>
            <TableHead>Duration</TableHead>
            <TableHead>Started</TableHead>
            <TableHead className="text-right">Actions</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {runs.length === 0 ? (
            <TableRow>
              <TableCell colSpan={5} className="py-8 text-center text-muted-foreground">No runs yet</TableCell>
            </TableRow>
          ) : (
            runs.map(({ metadata, script }) => {
              const id = metadata.executionId;
              const look = runStatusLook(metadata.status);
              const short = id.slice(0, 8);
              return (
                <TableRow key={id} edge={look.edge ?? undefined}>
                  <TableCell>
                    <Link href={routes.workspaceRun(projectId, id)} className="font-mono text-xs text-primary underline-offset-4 hover:underline">
                      {short}
                    </Link>
                  </TableCell>
                  <TableCell><Badge variant={look.badge}>{look.label}</Badge></TableCell>
                  <TableCell className="font-mono text-xs">{formatDuration(metadata.duration)}</TableCell>
                  <TableCell className="font-mono text-xs text-muted-foreground">{formatStarted(metadata.started)}</TableCell>
                  <TableCell>
                    <div className="flex justify-end gap-1">
                      {onStatusChange && metadata.status === 'running' && (
                        <Button size="icon-sm" variant="ghost" aria-label={`Pause run ${short}`} onClick={() => onStatusChange(id, 'pause')}>
                          <PauseIcon />
                        </Button>
                      )}
                      {onStatusChange && metadata.status === 'paused' && (
                        <Button size="icon-sm" variant="ghost" aria-label={`Resume run ${short}`} onClick={() => onStatusChange(id, 'resume')}>
                          <PlayIcon />
                        </Button>
                      )}
                      {onStatusChange && isControllable(metadata.status) && (
                        <Button size="icon-sm" variant="ghost" aria-label={`Stop run ${short}`} onClick={() => onStatusChange(id, 'stop')}>
                          <SquareIcon />
                        </Button>
                      )}
                      {onRerun && !isControllable(metadata.status) && script && (
                        <Button size="icon-sm" variant="ghost" aria-label={`Run ${short} again`} onClick={() => onRerun(script)}>
                          <RotateCwIcon />
                        </Button>
                      )}
                    </div>
                  </TableCell>
                </TableRow>
              );
            })
          )}
        </TableBody>
      </Table>
    </div>
  );
}
