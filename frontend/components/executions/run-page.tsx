'use client';

import { type ReactNode, useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { CheckIcon, ChevronLeftIcon, CircleAlertIcon, CircleIcon, DotIcon, FileTextIcon, RotateCwIcon } from 'lucide-react';
import { type Activity } from '@/lib/activity';
import { ActivityPanel } from '@/components/agent-activity';
import { LoadError, PageLoading } from '@/components/page';
import { useCan } from '@/components/shell/providers';
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
import { Badge } from '@/components/ui/badge';
import { Button, buttonVariants } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Spinner } from '@/components/ui/spinner';
import { ApiError } from '@/lib/api/client';
import { type HealingRun, type RunDetail, type SavedRun, files, getHealingRun, getRunDetail, listRunFiles } from '@/lib/api/executions';
import { getProject } from '@/lib/api/projects';
import { analysisInterval, isAnalysisPending, useAnalysisTimeout } from '@/lib/analysis';
import { runWithHealing } from '@/lib/api/test-cases';
import { type HealCard, type LiveEvent, HEAL_STAGES, applyHealEvent, liveHealCard, runStages } from '@/lib/executions';
import { useChatItem } from '@/lib/chat-context';
import { keys } from '@/lib/query';
import { fileOfKind, removedNote, savedScreenshot } from '@/lib/run-files';
import { routes } from '@/lib/routes';
import { formatDuration, formatStarted, runStatusLook } from '@/lib/run-status';
import { cn } from '@/lib/utils';
import { HealCardView, savedHealCard } from './healing';
import { AppStateCard, Counts, ProgressCard, StreamStatus, useLiveStream } from './live';
import { BugReportButton, JiraLink, TriageFindings } from './triage';
import { RunScans } from '@/components/scans/run-scans';

/** Null for a 404, so "not there" and "could not load" stay apart. */
async function orNull<T>(load: () => Promise<T>): Promise<T | null> {
  try {
    return await load();
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) return null;
    throw error;
  }
}

export function RunHeader({ title, kind, back, children }: { title: ReactNode; kind: ReactNode; back: string; children?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-4">
      <div className="flex items-start gap-3">
        <Link href={back} aria-label="Back to the executions" className={cn(buttonVariants({ variant: 'ghost', size: 'icon' }), 'mt-0.5')}>
          <ChevronLeftIcon />
        </Link>
        <div className="flex flex-col gap-1">
          <h1 className="font-heading text-3xl font-extrabold tracking-tight">{title}</h1>
          <div className="flex flex-wrap items-center gap-2 text-muted-foreground">{kind}</div>
        </div>
      </div>
      {children && <div className="flex flex-wrap gap-2">{children}</div>}
    </div>
  );
}

/** A backend run: live while self healing follows it, else its saved result (AC-14). */
export function BackendRunPage({ projectId, executionId }: { projectId: string; executionId: string }) {
  const healing = useQuery({
    queryKey: keys.healingRun(projectId, executionId),
    queryFn: () => orNull(() => getHealingRun(projectId, executionId)),
  });
  const isRunning = healing.data?.status === 'running';
  useChatItem({ type: 'execution', id: executionId, name: healing.data?.test_case_title || executionId.slice(0, 8) });
  const [isAnalysing, setIsAnalysing] = useState(false);
  const isTimedOut = useAnalysisTimeout(isAnalysing);
  const detail = useQuery({
    queryKey: keys.runDetail(projectId, executionId),
    queryFn: () => orNull(() => getRunDetail(projectId, executionId)),
    enabled: healing.isSuccess && !isRunning,
    // Spec 0024, AC-13: the category and root cause land without a reload.
    refetchInterval: (query) =>
      analysisInterval({ isPending: isAnalysisPending(query.state.data?.execution), error: query.state.error, isTimedOut }),
  });
  const isPendingNow = isAnalysisPending(detail.data?.execution);
  if (isPendingNow !== isAnalysing) setIsAnalysing(isPendingNow);

  if (healing.error) return <LoadError what="This run" error={healing.error} onRetry={() => void healing.refetch()} />;
  if (healing.isPending) return <PageLoading />;
  if (isRunning) return <LiveRun projectId={projectId} executionId={executionId} run={healing.data!} />;
  if (detail.error) return <LoadError what="This run" error={detail.error} onRetry={() => void detail.refetch()} />;
  if (detail.isPending) return <PageLoading />;
  if (!detail.data && !healing.data) {
    return (
      <Alert variant="destructive">
        <CircleAlertIcon />
        <AlertTitle>Run not found</AlertTitle>
        <AlertDescription className="flex flex-col items-start gap-3">
          This project has no saved run with this ID. It may have been deleted.
          <Link href={routes.executions(projectId)} className={cn(buttonVariants({ variant: 'outline', size: 'sm' }))}>Back to the executions</Link>
        </AlertDescription>
      </Alert>
    );
  }
  return (
    <FinishedRun
      projectId={projectId} executionId={executionId} detail={detail.data ?? null} healing={healing.data ?? null} isAnalysisTimedOut={isTimedOut}
    />
  );
}

function RerunButton({ projectId, testCaseId }: { projectId: string; testCaseId: string }) {
  const router = useRouter();
  const canRun = useCan('Executions.create');
  const rerun = useMutation({
    mutationFn: () => runWithHealing(projectId, testCaseId),
    onSuccess: ({ execution_id }) => router.push(routes.execution(projectId, execution_id)),
  });
  if (!canRun) return null;
  return (
    <Button onClick={() => rerun.mutate()} disabled={rerun.isPending}>
      {rerun.isPending ? <Spinner data-icon="inline-start" /> : <RotateCwIcon data-icon="inline-start" />}
      {rerun.isPending ? 'Starting' : 'Rerun'}
    </Button>
  );
}

function LiveRun({ projectId, executionId, run }: { projectId: string; executionId: string; run: HealingRun }) {
  const client = useQueryClient();
  const project = useQuery({ queryKey: keys.project(projectId), queryFn: () => getProject(projectId) });
  const isHealingOn = project.data?.self_healing_enabled !== false;
  const [card, setCard] = useState<HealCard>(() => liveHealCard(true));
  const [activity, setActivity] = useState<Activity | null>(null);

  const { live, state, retry } = useLiveStream(files.runStream(projectId, run.test_case_id), (event: LiveEvent, isFirst) => {
    if (isFirst) setActivity(null);
    setCard((current) => applyHealEvent(isFirst ? liveHealCard(true) : current, event));
    if (event.activity) {
      const step = event.activity;
      setActivity((current) => ({
        id: executionId, state: 'running', tasks: [],
        steps: [...(current?.steps ?? []), step],
      }));
    }
    if (event.status === 'Completed') {
      setActivity((current) => current && { ...current, state: event.artifact ? 'done' : 'failed' });
      // The saved result takes over once it is there.
      void client.invalidateQueries({ queryKey: keys.healingRun(projectId, executionId) });
      void client.invalidateQueries({ queryKey: keys.savedRuns(projectId) });
    }
  });
  const stageLabel = live.stage ? HEAL_STAGES[live.stage] : null;

  return (
    <div className="flex flex-col gap-6">
      <RunHeader
        title={<>Run <span className="font-mono">{executionId.slice(0, 8)}</span></>}
        back={routes.executions(projectId)}
        kind={<>Backend run of {run.test_case_title || 'the test case'} <StreamStatus state={state} isFinished={live.finished} onRetry={retry} /></>}
      />
      <p className="text-muted-foreground">You can leave this page. The run goes on, and opening it again shows where it is.</p>
      {activity && <ActivityPanel key={activity.id} activity={activity} />}
      <HealCardView projectId={projectId} card={isHealingOn ? card : liveHealCard(false)} />
      <div className="grid gap-6 lg:grid-cols-2">
        <ProgressCard title="Self healing progress" label={`Progress ${live.progress}%${stageLabel ? ` (${stageLabel})` : ''}`} value={live.progress} />
        <Counts counts={live.counts} />
      </div>
      <AppStateCard appState={live.appState} />
    </div>
  );
}

const STAGE_ICON = { done: CheckIcon, active: DotIcon, waiting: CircleIcon };
const STAGE_TONE = { done: 'border-success text-success', active: 'border-primary text-primary', waiting: 'border-border text-muted-foreground' };

function Stages({ run, hasReport }: { run: SavedRun; hasReport: boolean }) {
  return (
    <Card>
      <CardContent>
        <ol aria-label="Steps of the run" className="flex flex-wrap items-start justify-between gap-4">
          {runStages(run, hasReport).map(({ label, state }) => {
            const Icon = STAGE_ICON[state];
            return (
              <li key={label} className="flex min-w-20 flex-1 flex-col items-center gap-1.5 text-center">
                <span className={cn('flex size-7 items-center justify-center rounded-full border-2', STAGE_TONE[state])}>
                  <Icon aria-hidden className="size-4" />
                </span>
                <span className={cn('text-xs font-medium tracking-wide uppercase', STAGE_TONE[state].split(' ')[1])}>{label}</span>
                <span className="sr-only">{state === 'done' ? 'done' : state === 'active' ? 'in progress' : 'not reached'}</span>
              </li>
            );
          })}
        </ol>
      </CardContent>
    </Card>
  );
}

/** A file of the run, or a note when it is gone (AC-3). `removed` says why it was deleted (spec 0026, AC-16). */
function EvidenceItem({ title, href, kind, removed }: { title: string; href: string | null; kind: 'image' | 'video'; removed?: string | null }) {
  const [isMissing, setIsMissing] = useState(false);
  return (
    <div className="flex flex-col gap-2">
      <h3 className="font-medium">{title}</h3>
      {!href && !removed && <p className="text-sm text-muted-foreground">Nothing was recorded.</p>}
      {removed && <p className="text-sm text-muted-foreground">{removed}</p>}
      {href && isMissing && !removed && <p className="text-sm text-muted-foreground">Evidence is not available for this run.</p>}
      {href && !isMissing && !removed && kind === 'image' && (
        <a href={href} target="_blank" rel="noopener noreferrer" className="block overflow-hidden rounded-lg border">
          <img src={href} alt="The last screenshot of the run" className="max-h-80 w-full object-contain" onError={() => setIsMissing(true)} />
        </a>
      )}
      {href && !isMissing && !removed && kind === 'video' && (
        <video src={href} controls preload="metadata" className="max-h-80 w-full rounded-lg border" onError={() => setIsMissing(true)}>
          <track kind="captions" />
        </video>
      )}
    </div>
  );
}

function FinishedRun({ projectId, executionId, detail, healing, isAnalysisTimedOut }: {
  projectId: string; executionId: string; detail: RunDetail | null; healing: HealingRun | null; isAnalysisTimedOut: boolean;
}) {
  const run = detail?.execution ?? null;
  const look = runStatusLook(run?.status ?? healing?.test_status ?? undefined);
  const testCaseId = run?.test_case_id ?? healing?.test_case_id;
  const saved = healing && savedHealCard(healing);
  const runFiles = useQuery({
    queryKey: keys.runFiles(projectId, executionId),
    queryFn: () => listRunFiles(projectId, executionId),
    enabled: Boolean(run),
  });
  const lastScreenshot = savedScreenshot(runFiles.data, run?.screenshot_path ?? null);

  return (
    <div className="flex flex-col gap-6">
      <RunHeader
        title={<>Run <span className="font-mono">{executionId.slice(0, 8)}</span></>}
        back={routes.executions(projectId)}
        kind={<>Backend run{healing ? ` of ${healing.test_case_title || 'the test case'}, started with self healing` : ''}, status <Badge variant={look.badge}>{look.label}</Badge></>}
      >
        {testCaseId && <RerunButton projectId={projectId} testCaseId={testCaseId} />}
        {run && (
          <Link href={routes.executionReport(projectId, executionId)} className={cn(buttonVariants({ variant: 'outline' }))}>
            <FileTextIcon data-icon="inline-start" />Report
          </Link>
        )}
      </RunHeader>

      {saved && <HealCardView projectId={projectId} card={saved.card} note={saved.note} />}
      {!run && <p className="text-muted-foreground">This run was interrupted or broke before it saved a result.</p>}
      {run && (
        <>
          <div className="grid grid-cols-2 gap-4 lg:grid-cols-3">
            <Fact label="Started">{formatStarted(run.executed_at)}</Fact>
            <Fact label="Duration">{formatDuration(run.duration_seconds)}</Fact>
            {run.heal_rerun_of && (
              <Fact label="Rerun of">
                <Link href={routes.execution(projectId, run.heal_rerun_of)} className="font-mono text-primary hover:underline">{run.heal_rerun_of.slice(0, 8)}</Link>
              </Fact>
            )}
          </div>
          <Stages run={run} hasReport={Object.keys(detail!.report ?? {}).length > 0} />
          {run.error_message && (
            <Alert variant="destructive">
              <CircleAlertIcon />
              <AlertTitle>The run ended with an error</AlertTitle>
              <AlertDescription className="font-mono text-xs break-all">{run.error_message}</AlertDescription>
            </Alert>
          )}
          <div className="grid gap-6 lg:grid-cols-2">
            <Card>
              <CardHeader><CardTitle><h2>Triage findings</h2></CardTitle></CardHeader>
              <CardContent><TriageFindings run={run} isTimedOut={isAnalysisTimedOut} /></CardContent>
            </Card>
            <Card>
              <CardHeader><CardTitle><h2>Defect</h2></CardTitle></CardHeader>
              <CardContent className="flex flex-col items-start gap-3">
                {run.jira_bug_id ? <p>Jira bug <JiraLink run={run} /></p> : <p className="text-muted-foreground">No Jira issue is linked.</p>}
                <BugReportButton projectId={projectId} run={run} />
              </CardContent>
            </Card>
          </div>
          <Card>
            <CardHeader><CardTitle><h2>Evidence</h2></CardTitle></CardHeader>
            <CardContent className="grid gap-6 md:grid-cols-2">
              <EvidenceItem
                title="Last screenshot"
                kind="image"
                href={run.screenshot_path ? files.runScreenshot(projectId, executionId) : lastScreenshot?.url ?? null}
                removed={removedNote(runFiles.data, lastScreenshot)}
              />
              <EvidenceItem
                title="Video"
                kind="video"
                href={run.video_path ? files.runVideo(projectId, executionId) : null}
                removed={removedNote(runFiles.data, fileOfKind(runFiles.data, 'video'))}
              />
            </CardContent>
          </Card>
          <RunScans projectId={projectId} executionId={executionId} />
        </>
      )}
    </div>
  );
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <Card size="sm">
      <CardContent className="flex flex-col gap-1">
        <span className="text-xs font-medium tracking-wide text-muted-foreground uppercase">{label}</span>
        <span className="font-mono text-base font-semibold">{children}</span>
      </CardContent>
    </Card>
  );
}
