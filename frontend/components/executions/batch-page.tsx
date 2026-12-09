'use client';

import { useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { FileTextIcon, RotateCwIcon } from 'lucide-react';
import { LoadError } from '@/components/page';
import { useCan } from '@/components/shell/providers';
import { Badge } from '@/components/ui/badge';
import { Button, buttonVariants } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import { Spinner } from '@/components/ui/spinner';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { files, listBatchRuns } from '@/lib/api/executions';
import { analysisInterval, isAnalysisPending, useAnalysisTimeout } from '@/lib/analysis';
import { listTestCases, runBackendBatch } from '@/lib/api/test-cases';
import { batchOf, categoryVariant, isFailure } from '@/lib/executions';
import { keys } from '@/lib/query';
import { routes } from '@/lib/routes';
import { formatDuration, formatStarted, runStatusLook } from '@/lib/run-status';
import { cn } from '@/lib/utils';
import { caseName } from './executions-page';
import { Counts, ProgressCard, StreamStatus, useLiveStream } from './live';
import { RunHeader } from './run-page';
import { AnalysisTag } from './triage';

/** A backend batch: its live progress while this server tracks it, and its saved runs. */
export function BatchPage({ projectId, batchId }: { projectId: string; batchId: string }) {
  const router = useRouter();
  const client = useQueryClient();
  const canRun = useCan('Executions.create');
  const [isAnalysing, setIsAnalysing] = useState(false);
  const isTimedOut = useAnalysisTimeout(isAnalysing);
  // Spec 0024, AC-15: only this batch's runs, read again while a failed one waits for its analysis.
  const saved = useQuery({
    queryKey: keys.batchRuns(projectId, batchId),
    queryFn: () => listBatchRuns(projectId, batchId),
    refetchInterval: (query) =>
      analysisInterval({ isPending: (query.state.data ?? []).some(isAnalysisPending), error: query.state.error, isTimedOut }),
  });
  const isPendingNow = (saved.data ?? []).some(isAnalysisPending);
  if (isPendingNow !== isAnalysing) setIsAnalysing(isPendingNow);
  const testCases = useQuery({ queryKey: keys.testCases(projectId), queryFn: () => listTestCases(projectId) });
  const batch = saved.data ? batchOf(saved.data, batchId) : null;

  const { live, state, retry } = useLiveStream(files.batchStream(projectId, batchId), (event) => {
    if (event.status === 'Completed' || event.status === 'Error') void client.invalidateQueries({ queryKey: keys.savedRuns(projectId) });
  });
  const isTracked = !live.untracked;
  // The old view offered the report once the batch ended, unless the server never knew it.
  const hasReport = (live.finished && isTracked) || Boolean(batch?.runs.length);

  // A new batch with the same test cases, in the cycle the first one counted toward.
  const rerun = useMutation({
    mutationFn: () => runBackendBatch(projectId, batch!.testCaseIds, batch!.testCycleId),
    onSuccess: ({ batch_id }) => router.push(routes.batch(projectId, batch_id)),
  });

  return (
    <div className="flex flex-col gap-6">
      <RunHeader
        title={<>Batch <span className="font-mono">{batchId.slice(0, 8)}</span></>}
        back={routes.executions(projectId)}
        kind={<>Backend batch {isTracked && <StreamStatus state={state} isFinished={live.finished} onRetry={retry} />}</>}
      >
        {canRun && batch && batch.testCaseIds.length > 0 && (
          <Button onClick={() => rerun.mutate()} disabled={rerun.isPending || (isTracked && !live.finished)}>
            {rerun.isPending ? <Spinner data-icon="inline-start" /> : <RotateCwIcon data-icon="inline-start" />}
            {rerun.isPending ? 'Starting' : 'Rerun'}
          </Button>
        )}
        {hasReport && (
          <Link href={routes.batchReport(projectId, batchId)} className={cn(buttonVariants({ variant: 'outline' }))}>
            <FileTextIcon data-icon="inline-start" />Batch report
          </Link>
        )}
      </RunHeader>

      {isTracked ? (
        <>
          <p className="text-muted-foreground">You can leave this page. The batch goes on, and opening it again shows where it is.</p>
          <div className="grid gap-6 lg:grid-cols-2">
            <ProgressCard
              title="Batch progress" value={live.progress}
              label={`Progress ${live.progress}%${live.total !== null ? ` (${live.done} of ${live.total} test cases)` : ''}`}
            >
              {live.etr && <p className="font-mono text-sm text-muted-foreground">Time left about {live.etr}</p>}
            </ProgressCard>
            <Counts counts={live.counts} />
          </div>
        </>
      ) : (
        <p className="text-muted-foreground">
          This server is not following the batch live, because it finished before the last restart or it belongs to another project. Its saved runs are below.
        </p>
      )}

      <section aria-labelledby="batch-runs" className="flex flex-col gap-3">
        <h2 id="batch-runs" className="text-xl font-semibold">Runs of this batch</h2>
        {saved.isPending && <Skeleton className="h-24 w-full" />}
        {saved.error && <LoadError what="The runs" error={saved.error} onRetry={() => void saved.refetch()} />}
        {batch && !batch.runs.length && <p className="text-muted-foreground">No run of this batch is saved yet.</p>}
        {batch && batch.runs.length > 0 && (
          <Card className="py-0">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Test case</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead>Failure analysis</TableHead>
                  <TableHead>Duration</TableHead>
                  <TableHead>Started</TableHead>
                  <TableHead><span className="sr-only">Actions</span></TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {batch.runs.map((run) => {
                  const look = runStatusLook(run.status);
                  const name = caseName(testCases.data, run.test_case_id);
                  return (
                    <TableRow key={run.id} edge={look.edge ?? undefined}>
                      <TableCell className="font-mono text-sm whitespace-normal">{name}</TableCell>
                      <TableCell><Badge variant={look.badge}>{look.label}</Badge></TableCell>
                      <TableCell>
                        {!isFailure(run.status) ? '-' : isAnalysisPending(run) ? <AnalysisTag run={run} isTimedOut={isTimedOut} /> : (
                          <div className="flex flex-wrap gap-1">
                            {run.failure_category ? <Badge variant={categoryVariant(run.failure_category)}>{run.failure_category}</Badge> : '-'}
                            <AnalysisTag run={run} />
                          </div>
                        )}
                      </TableCell>
                      <TableCell className="font-mono text-xs">{formatDuration(run.duration_seconds)}</TableCell>
                      <TableCell className="font-mono text-xs text-muted-foreground">{formatStarted(run.executed_at)}</TableCell>
                      <TableCell className="text-right">
                        <Link href={routes.execution(projectId, run.id)} className={cn(buttonVariants({ variant: 'outline', size: 'sm' }))} aria-label={`Open the run of ${name}`}>
                          Open
                        </Link>
                      </TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          </Card>
        )}
      </section>
    </div>
  );
}
