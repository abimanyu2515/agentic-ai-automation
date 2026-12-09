'use client';

import { useState } from 'react';
import Link from 'next/link';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { HistoryIcon, Trash2Icon } from 'lucide-react';
import { toast } from 'sonner';
import { Confirm } from '@/components/confirm';
import { LoadError, PageHeader, PageLoading } from '@/components/page';
import { useCan } from '@/components/shell/providers';
import { Badge } from '@/components/ui/badge';
import { Button, buttonVariants } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Empty, EmptyContent, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from '@/components/ui/empty';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { type SavedRun, deleteFailedRuns, deleteRun, listSavedRuns } from '@/lib/api/executions';
import { analysisInterval, isAnalysisPending, useAnalysisTimeout } from '@/lib/analysis';
import { type TestCase, listTestCases } from '@/lib/api/test-cases';
import { listRuns } from '@/lib/api/workspace';
import { type RunRow, categoryVariant, inCycle, isFailure, isFlaky, mergeRuns, triagePercent } from '@/lib/executions';
import { useChatItem } from '@/lib/chat-context';
import { keys } from '@/lib/query';
import { routes } from '@/lib/routes';
import { formatDuration, formatStarted, runStatusLook } from '@/lib/run-status';
import { useReleaseChoice } from '@/lib/use-project';
import { cn } from '@/lib/utils';
import { HealingRunsSection } from './healing';
import { AnalysisTag, BugReportButton, JiraLink, TriageDialog } from './triage';

/** A failed run of the shown cycle still waits for its analysis. */
function hasPendingAnalysis(runs: SavedRun[] | undefined, cycleId: string | null): boolean {
  return (runs ?? []).some((run) => isAnalysisPending(run) && (!cycleId || run.test_cycle_id === cycleId));
}

const POLL_MS = 5000;
const ACTIVE = ['queued', 'running', 'paused'];

/** The test case of a run as "US01-TC02: Title", the way the old list named it. */
export function caseName(testCases: TestCase[] | undefined, testCaseId: string | undefined): string {
  const testCase = testCases?.find(({ id }) => id === testCaseId);
  const ref = testCase?.test_case_ref_id ?? `TC-${String(testCaseId ?? '').slice(0, 4).toUpperCase()}`;
  return `${ref}: ${testCase?.title ?? 'Test case'}`;
}

/**
 * Saved runs from FastAPI and the runs the workspace queue knows, as one list (AC-14).
 * While a run of the shown cycle (`null`: every cycle) waits for its failure analysis,
 * the saved runs are read again every 5 seconds, for up to 10 minutes (spec 0024, AC-14).
 */
export function useRunRows(projectId: string, shownCycleId: string | null) {
  const [isAnalysing, setIsAnalysing] = useState(false);
  const isTimedOut = useAnalysisTimeout(isAnalysing);
  const saved = useQuery({
    queryKey: keys.savedRuns(projectId),
    queryFn: () => listSavedRuns(projectId),
    refetchInterval: (query) =>
      analysisInterval({ isPending: hasPendingAnalysis(query.state.data, shownCycleId), error: query.state.error, isTimedOut }),
  });
  const isPendingNow = hasPendingAnalysis(saved.data, shownCycleId);
  if (isPendingNow !== isAnalysing) setIsAnalysing(isPendingNow);
  const live = useQuery({
    queryKey: keys.liveRuns(projectId),
    queryFn: () => listRuns(projectId),
    refetchInterval: (query) => (query.state.data?.executions.some((run) => ACTIVE.includes(run.metadata.status)) ? POLL_MS : false),
  });
  return {
    rows: saved.data ? mergeRuns(saved.data, live.data ?? null) : null,
    saved: saved.data ?? null,
    error: saved.error,
    // The workspace list is extra: without it the backend runs still show, as backend runs.
    liveError: live.error,
    isPending: saved.isPending,
    isAnalysisTimedOut: isTimedOut,
    refetch: () => { void saved.refetch(); void live.refetch(); },
  };
}

export function ExecutionsPage({ projectId }: { projectId: string }) {
  const { cycle } = useReleaseChoice(projectId);
  const [isAllCycles, setIsAllCycles] = useState(false);
  const runs = useRunRows(projectId, isAllCycles ? null : cycle?.id ?? null);
  const testCases = useQuery({ queryKey: keys.testCases(projectId), queryFn: () => listTestCases(projectId) });
  const [triageId, setTriageId] = useState<string | null>(null);
  const shown = runs.rows ? inCycle(runs.rows, isAllCycles ? null : cycle?.id ?? null) : null;
  // The run whose triage is open is what a chat message is about.
  const triageCase = runs.rows?.find(({ id }) => id === triageId)?.testCaseIds[0];
  const triageName = testCases.data?.find(({ id }) => id === triageCase)?.title;
  useChatItem(triageId ? { type: 'execution', id: triageId, name: triageName || triageId.slice(0, 8) } : null);

  return (
    <div className="flex flex-col gap-8">
      <PageHeader title="Executions" description="Every run of this project, from the backend and from the workspace, newest first." />
      <HealingRunsSection projectId={projectId} />

      <section aria-labelledby="runs-title" className="flex flex-col gap-3">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h2 id="runs-title" className="text-xl font-semibold">Run history</h2>
            {cycle && (
              <p className="text-muted-foreground">
                {isAllCycles ? 'All runs of every cycle.' : <>Runs of the cycle <strong>{cycle.name}</strong>.</>}{' '}
                <Button variant="link" className="h-auto p-0" onClick={() => setIsAllCycles(!isAllCycles)}>
                  {isAllCycles ? `Show only ${cycle.name}` : 'Show every run'}
                </Button>
              </p>
            )}
          </div>
          {runs.saved?.some(({ status }) => isFailure(status)) && <DeleteFailed projectId={projectId} />}
        </div>
        {runs.liveError && <p className="text-sm text-muted-foreground">Runs of the workspace could not be read, so every run shows as a backend run: {runs.liveError.message}</p>}
        {runs.isPending && <PageLoading />}
        {runs.error && <LoadError what="The runs" error={runs.error} onRetry={runs.refetch} />}
        {shown && !shown.length && (
          <Empty className="border">
            <EmptyHeader>
              <EmptyMedia variant="icon"><HistoryIcon /></EmptyMedia>
              <EmptyTitle><h3>No runs yet</h3></EmptyTitle>
              <EmptyDescription>Run a script from the test cases page or the workspace, and it shows here.</EmptyDescription>
            </EmptyHeader>
            <EmptyContent>
              <Link href={routes.testCases(projectId)} className={cn(buttonVariants())}>Open test cases</Link>
            </EmptyContent>
          </Empty>
        )}
        {shown && shown.length > 0 && (
          <Card className="py-0">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Test case</TableHead>
                  <TableHead>Kind</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead>Failure category</TableHead>
                  <TableHead>Jira bug</TableHead>
                  <TableHead>Duration</TableHead>
                  <TableHead>Started</TableHead>
                  <TableHead><span className="sr-only">Actions</span></TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {shown.map((row) => (
                  <RunListRow
                    key={row.id} projectId={projectId} row={row} testCases={testCases.data} isAnalysisTimedOut={runs.isAnalysisTimedOut}
                    onTriage={() => setTriageId(row.id)}
                  />
                ))}
              </TableBody>
            </Table>
          </Card>
        )}
      </section>
      <TriageDialog projectId={projectId} executionId={triageId} onClose={() => setTriageId(null)} />
    </div>
  );
}

function RunListRow({ projectId, row, testCases, isAnalysisTimedOut, onTriage }: {
  projectId: string; row: RunRow; testCases?: TestCase[]; isAnalysisTimedOut: boolean; onTriage: () => void;
}) {
  const canDelete = useCan('Executions.delete');
  const look = runStatusLook(row.status);
  const { saved } = row;
  const name = row.testCaseIds.length > 1 ? `${row.testCaseIds.length} test cases` : caseName(testCases, row.testCaseIds[0]);
  const href = row.kind === 'workspace' ? routes.workspaceRun(projectId, row.id) : routes.execution(projectId, row.id);
  const failed = saved !== null && isFailure(saved.status);

  return (
    <TableRow edge={look.edge ?? undefined}>
      <TableCell className="min-w-48 font-mono text-sm whitespace-normal">{name}</TableCell>
      <TableCell>
        <div className="flex flex-col items-start gap-1">
          <Badge variant="outline">{row.kind === 'workspace' ? 'Workspace' : 'Backend'}</Badge>
          {row.kind === 'backend' && saved?.batch_id && (
            <Link href={routes.batch(projectId, saved.batch_id)} className="text-xs text-primary underline underline-offset-4">Batch</Link>
          )}
        </div>
      </TableCell>
      <TableCell><Badge variant={look.badge}>{look.label}</Badge></TableCell>
      <TableCell>
        {failed && isAnalysisPending(saved) ? (
          <AnalysisTag run={saved} isTimedOut={isAnalysisTimedOut} />
        ) : failed && saved.failure_category ? (
          <div className="flex flex-wrap gap-1">
            <Badge variant={categoryVariant(saved.failure_category)}>{saved.failure_category}</Badge>
            <AnalysisTag run={saved} />
            {isFlaky(saved) && (
              <Badge variant="warning" title={`Flaky score ${triagePercent(saved.flaky_score)} from recent run history`}>flaky</Badge>
            )}
          </div>
        ) : '-'}
      </TableCell>
      <TableCell>{failed && saved.jira_bug_id ? <JiraLink run={saved} /> : '-'}</TableCell>
      <TableCell className="font-mono text-xs">{formatDuration(row.duration)}</TableCell>
      <TableCell className="font-mono text-xs text-muted-foreground">{formatStarted(row.started)}</TableCell>
      <TableCell>
        <div className="flex justify-end gap-2">
          {failed && <Button variant="outline" size="sm" onClick={onTriage} aria-label={`Triage of ${name}`}>Triage</Button>}
          {failed && !saved.jira_bug_id && saved.bug_report_id && <BugReportButton projectId={projectId} run={saved} />}
          <Link href={href} className={cn(buttonVariants({ variant: 'outline', size: 'sm' }))} aria-label={`Open the run of ${name}`}>Open</Link>
          {canDelete && saved && <DeleteRun projectId={projectId} executionId={row.id} name={name} />}
        </div>
      </TableCell>
    </TableRow>
  );
}

function useRemoval(projectId: string, work: () => Promise<{ detail: string }>) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: work,
    onSuccess: ({ detail }) => {
      toast.success(detail);
      void client.invalidateQueries({ queryKey: keys.savedRuns(projectId) });
      void client.invalidateQueries({ queryKey: keys.healingRuns(projectId) });
    },
  });
}

function DeleteRun({ projectId, executionId, name }: { projectId: string; executionId: string; name: string }) {
  const remove = useRemoval(projectId, () => deleteRun(projectId, executionId));
  return (
    <Confirm
      title="Delete this run?" description={`The saved result of ${name} and its triage are removed. This cannot be undone.`}
      action="Delete" onConfirm={() => remove.mutate()} isPending={remove.isPending}
      trigger={<Button variant="ghost" size="icon-sm" aria-label={`Delete the run of ${name}`}><Trash2Icon /></Button>}
    />
  );
}

function DeleteFailed({ projectId }: { projectId: string }) {
  const canDelete = useCan('Executions.delete');
  const remove = useRemoval(projectId, () => deleteFailedRuns(projectId));
  if (!canDelete) return null;
  return (
    <Confirm
      title="Delete every failed run?" description="Each failed or broken run of this project is removed, with its triage. This cannot be undone."
      action="Delete failed runs" onConfirm={() => remove.mutate()} isPending={remove.isPending}
      trigger={<Button variant="outline"><Trash2Icon data-icon="inline-start" />Delete failed runs</Button>}
    />
  );
}
