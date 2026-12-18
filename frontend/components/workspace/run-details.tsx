'use client';

import { type KeyboardEvent, type ReactNode, useCallback, useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { ChevronLeftIcon, CircleAlertIcon, FileTextIcon, RotateCwIcon } from 'lucide-react';
import { ArtifactPreview } from '@/components/artifact-preview';
import { RunFilesProvider, screenshotUrl } from '@/components/evidence';
import { BrowserViewer } from '@/components/browser-viewer';
import { ExecutionTimeline } from '@/components/execution-timeline';
import { PageLoading } from '@/components/page';
import { ResultsSummary } from '@/components/results-summary';
import { useCan } from '@/components/shell/providers';
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
import { Badge } from '@/components/ui/badge';
import { Button, buttonVariants } from '@/components/ui/button';
import { Card, CardContent } from '@/components/ui/card';
import { Spinner } from '@/components/ui/spinner';
import type { Execution } from '@/lib/playwright/execution-queue';
import { type StreamState, isFinished, openRunStream } from '@/lib/api/stream';
import { controlRun, getRun, startRun } from '@/lib/api/workspace';
import { routes } from '@/lib/routes';
import { formatDuration, formatStarted, runStatusLook } from '@/lib/run-status';
import { cn } from '@/lib/utils';

const messageOf = (error: unknown) => (error instanceof Error ? error.message : String(error));

const TABS = [
  { id: 'results', label: 'Results' },
  { id: 'browser', label: 'Browser' },
  { id: 'timeline', label: 'Timeline' },
  { id: 'artifacts', label: 'Evidence' },
] as const;
type Tab = (typeof TABS)[number]['id'];

export function RunDetails({ projectId, executionId }: { projectId: string; executionId: string }) {
  const router = useRouter();
  const canRun = useCan('Executions.create');

  const [execution, setExecution] = useState<Execution | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState('Execution not found');
  const [actionError, setActionError] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<Tab>('results');
  const [isRerunning, setIsRerunning] = useState(false);
  const [liveScreenshot, setLiveScreenshot] = useState<string | null>(null);
  const [streamState, setStreamState] = useState<StreamState | null>(null);
  const [streamTry, setStreamTry] = useState(0);
  const tabRefs = useRef<Partial<Record<Tab, HTMLButtonElement | null>>>({});

  const fetchExecution = useCallback(async () => {
    try {
      setExecution(await getRun(executionId));
    } catch (error) {
      setLoadError(messageOf(error));
    } finally {
      setIsLoading(false);
    }
  }, [executionId]);

  useEffect(() => {
    void fetchExecution();
  }, [fetchExecution]);

  // The page's only stream. A finished run has nothing more to send.
  const isActive = execution !== null && !isFinished(execution.metadata.status);
  useEffect(() => {
    if (!isActive) return;
    const stream = openRunStream(executionId, {
      onMessage: (message) => {
        if (message.type === 'screenshot') {
          if (message.data?.url) setLiveScreenshot(message.data.url);
        } else if (message.type) {
          void fetchExecution();
        }
      },
      onState: (state) => {
        setStreamState(state);
        if (state === 'stopped' || state === 'ended') void fetchExecution();
      },
    });
    return () => stream.close();
  }, [executionId, isActive, streamTry, fetchExecution]);

  if (isLoading) return <PageLoading />;

  if (!execution) {
    return (
      <Alert variant="destructive">
        <CircleAlertIcon />
        <AlertTitle>This run could not be loaded</AlertTitle>
        <AlertDescription className="flex flex-col items-start gap-3">
          {loadError}
          <Link href={routes.workspace(projectId)} className={cn(buttonVariants({ variant: 'outline', size: 'sm' }))}>
            Back to the workspace
          </Link>
        </AlertDescription>
      </Alert>
    );
  }

  const { metadata } = execution;
  const look = runStatusLook(metadata.status);
  const isRunning = metadata.status === 'running';
  const isPaused = metadata.status === 'paused';
  const latestSaved = execution.artifacts?.screenshots?.at(-1) ?? null;

  const handleRerun = async () => {
    setIsRerunning(true);
    setActionError(null);
    try {
      const { executionId: newId } = await startRun({
        script: execution.script,
        projectId,
        requirementId: metadata.requirementId,
        scenarioIds: metadata.scenarioIds,
        testCaseIds: metadata.testCaseIds ?? [],
        browser: metadata.browser || 'chromium',
      });
      router.push(routes.workspaceRun(projectId, newId));
    } catch (error) {
      setActionError(`The run could not be started again: ${messageOf(error)}`);
    } finally {
      setIsRerunning(false);
    }
  };

  const handleStatusChange = async (action: string) => {
    setActionError(null);
    try {
      await controlRun(executionId, action);
      await fetchExecution();
    } catch (error) {
      setActionError(messageOf(error));
    }
  };

  // Arrow keys, Home, and End move between tabs (WAI-ARIA tabs pattern).
  const onTabKey = (event: KeyboardEvent<HTMLDivElement>) => {
    const at = TABS.findIndex((tab) => tab.id === activeTab);
    const next = { ArrowRight: at + 1, ArrowLeft: at - 1, Home: 0, End: TABS.length - 1 }[event.key];
    if (next === undefined) return;
    event.preventDefault();
    const tab = TABS[(next + TABS.length) % TABS.length].id;
    setActiveTab(tab);
    tabRefs.current[tab]?.focus();
  };

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="flex items-start gap-3">
          <Link
            href={routes.workspace(projectId, { test_case_id: metadata.testCaseIds?.[0] })}
            aria-label="Back to the workspace"
            className={cn(buttonVariants({ variant: 'ghost', size: 'icon' }), 'mt-0.5')}
          >
            <ChevronLeftIcon />
          </Link>
          <div className="flex flex-col gap-1">
            <h1 className="font-heading text-3xl font-extrabold tracking-tight">
              Run <span className="font-mono">{executionId.slice(0, 8)}</span>
            </h1>
            <p className="flex items-center gap-2 text-muted-foreground">
              Workspace run, status <Badge variant={look.badge}>{look.label}</Badge>
            </p>
          </div>
        </div>
        <div className="flex flex-wrap gap-2">
          {canRun && (
            <Button onClick={() => void handleRerun()} disabled={isRerunning || !execution.script || isActive}>
              {isRerunning ? <Spinner data-icon="inline-start" /> : <RotateCwIcon data-icon="inline-start" />}
              {isRerunning ? 'Starting' : 'Rerun'}
            </Button>
          )}
          <Link href={routes.executionReport(projectId, executionId)} className={cn(buttonVariants({ variant: 'outline' }))}>
            <FileTextIcon data-icon="inline-start" />Report
          </Link>
        </div>
      </div>

      {actionError && (
        <Alert variant="destructive">
          <CircleAlertIcon />
          <AlertDescription>{actionError}</AlertDescription>
        </Alert>
      )}
      {isActive && streamState === 'reconnecting' && (
        <p role="status" className="flex items-center gap-2 text-sm text-muted-foreground"><Spinner />Reconnecting</p>
      )}
      {isActive && streamState === 'stopped' && (
        <div role="status" className="flex items-center gap-3 text-sm text-muted-foreground">
          Live updates stopped
          <Button size="sm" variant="outline" onClick={() => setStreamTry((count) => count + 1)}>Retry</Button>
        </div>
      )}

      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <Fact label="Status" edge={look.edge ?? undefined}>{look.label}</Fact>
        <Fact label="Started" mono>{formatStarted(metadata.started)}</Fact>
        <Fact label="Duration" mono>{formatDuration(metadata.duration)}</Fact>
        <Fact label="Browser">
          <span className="capitalize">{metadata.browser}</span>
          {metadata.browserVersion && <span className="font-mono text-sm text-muted-foreground"> {metadata.browserVersion}</span>}
        </Fact>
      </div>

      <div role="tablist" aria-label="Run details" className="flex gap-1 border-b" onKeyDown={onTabKey}>
        {TABS.map((tab) => {
          const selected = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              ref={(node) => {
                tabRefs.current[tab.id] = node;
              }}
              type="button"
              role="tab"
              id={`run-tab-${tab.id}`}
              aria-selected={selected}
              aria-controls={`run-panel-${tab.id}`}
              tabIndex={selected ? 0 : -1}
              onClick={() => setActiveTab(tab.id)}
              className={cn(
                '-mb-px border-b-2 px-4 py-2 text-sm font-medium transition-colors outline-none focus-visible:rounded-t-md focus-visible:ring-3 focus-visible:ring-ring/50',
                selected ? 'border-primary text-foreground' : 'border-transparent text-muted-foreground hover:text-foreground',
              )}
            >
              {tab.label}
            </button>
          );
        })}
      </div>

      {/* A run that has not reported to FastAPI has no file list there yet. */}
      <RunFilesProvider projectId={metadata.reported === false ? undefined : metadata.projectId} executionId={executionId}>
      <div role="tabpanel" id={`run-panel-${activeTab}`} aria-labelledby={`run-tab-${activeTab}`}>
        {activeTab === 'results' && (
          <ResultsSummary
            status={metadata.status}
            duration={metadata.duration || 0}
            screenshots={execution.artifacts?.screenshots || []}
            timeline={execution.timeline || []}
            executionId={executionId}
          />
        )}
        {activeTab === 'browser' && (
          <div className="h-[28rem]">
            <BrowserViewer
              executionId={executionId}
              isRunning={isRunning}
              isPaused={isPaused}
              liveScreenshot={liveScreenshot}
              savedScreenshot={latestSaved ? screenshotUrl(executionId, latestSaved) : null}
              hasVideo={Boolean(execution.artifacts?.video)}
              onPause={canRun ? () => void handleStatusChange('pause') : undefined}
              onResume={canRun ? () => void handleStatusChange('resume') : undefined}
            />
          </div>
        )}
        {activeTab === 'timeline' && <ExecutionTimeline events={execution.timeline} isLoading={isRunning} />}
        {activeTab === 'artifacts' && <ArtifactPreview executionId={executionId} artifacts={execution.artifacts} />}
      </div>
      </RunFilesProvider>

      {execution.error && (
        <Alert variant="destructive">
          <CircleAlertIcon />
          <AlertTitle>The run ended with an error</AlertTitle>
          <AlertDescription className="font-mono text-xs break-all">{execution.error}</AlertDescription>
        </Alert>
      )}
    </div>
  );
}

function Fact({ label, children, mono, edge }: {
  label: string; children: ReactNode; mono?: boolean; edge?: Parameters<typeof Card>[0]['edge'];
}) {
  return (
    <Card size="sm" edge={edge}>
      <CardContent className="flex flex-col gap-1">
        <span className="text-xs font-medium tracking-wide text-muted-foreground uppercase">{label}</span>
        <span className={cn('text-lg font-semibold', mono && 'font-mono text-base')}>{children}</span>
      </CardContent>
    </Card>
  );
}
