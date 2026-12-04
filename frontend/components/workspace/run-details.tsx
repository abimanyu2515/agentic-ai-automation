'use client';

import { useCallback, useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import type { Execution } from '@/lib/playwright/execution-queue';
import { BrowserViewer } from '@/components/browser-viewer';
import { ExecutionTimeline } from '@/components/execution-timeline';
import { ArtifactPreview } from '@/components/artifact-preview';
import { ResultsSummary } from '@/components/results-summary';
import { Button } from '@/components/ui/button';
import { ChevronLeft, Download } from 'lucide-react';
import { type StreamState, isFinished, openRunStream } from '@/lib/api/stream';
import { controlRun, getRun, startRun } from '@/lib/api/workspace';
import { routes } from '@/lib/routes';

const messageOf = (error: unknown) => (error instanceof Error ? error.message : String(error));

export function RunDetails({ projectId, executionId }: { projectId: string; executionId: string }) {
  const router = useRouter();

  const [execution, setExecution] = useState<Execution | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState('Execution not found');
  const [actionError, setActionError] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<'results' | 'browser' | 'timeline' | 'artifacts'>('results');
  const [isRerunning, setIsRerunning] = useState(false);
  const [liveScreenshot, setLiveScreenshot] = useState<string | null>(null);
  const [streamState, setStreamState] = useState<StreamState | null>(null);
  const [streamTry, setStreamTry] = useState(0);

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

  if (isLoading) {
    return (
      <div className="min-h-screen bg-background text-foreground flex items-center justify-center">
        <div className="text-center">
          <div className="w-12 h-12 border-4 border-blue-500 border-t-transparent rounded-full animate-spin mx-auto mb-4" />
          <p>Loading execution...</p>
        </div>
      </div>
    );
  }

  if (!execution) {
    return (
      <div className="min-h-screen bg-background text-foreground flex items-center justify-center">
        <div className="text-center">
          <p className="text-red-500 mb-4">{loadError}</p>
          <Button onClick={() => router.push(routes.workspace(projectId))} variant="outline">
            Back to the workspace
          </Button>
        </div>
      </div>
    );
  }

  const isRunning = execution.metadata.status === 'running';
  const isPaused = execution.metadata.status === 'paused';

  const handleRerun = async () => {
    setIsRerunning(true);
    setActionError(null);
    try {
      const { executionId: newId } = await startRun({
        script: execution.script,
        projectId,
        requirementId: execution.metadata.requirementId,
        scenarioIds: execution.metadata.scenarioIds,
        testCaseIds: execution.metadata.testCaseIds ?? [],
        browser: execution.metadata.browser || 'chromium',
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

  return (
    <div className="min-h-screen bg-background text-foreground">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8">
        {/* Header */}
        <div className="mb-8 flex items-center justify-between">
          <div className="flex items-center gap-4">
            <Button
              variant="ghost"
              onClick={() =>
                router.push(routes.workspace(projectId, { test_case_id: execution.metadata.testCaseIds?.[0] }))
              }
              aria-label="Back to the workspace"
              className="text-muted-foreground"
            >
              <ChevronLeft className="w-5 h-5 text-foreground" />
            </Button>
            <div>
              <h1 className="text-3xl font-bold text-foreground">Execution {executionId.slice(0, 8)}</h1>
              <p className="text-muted-foreground text-sm mt-1">
                Status: <span className="font-mono text-blue-600 dark:text-blue-400">{execution.metadata.status}</span>
              </p>
            </div>
          </div>
          <div className="flex gap-2">
            <Button
              onClick={handleRerun}
              disabled={isRerunning || !execution?.script}
              className="bg-blue-600 hover:bg-blue-700 text-white font-semibold flex items-center gap-2"
            >
              {isRerunning ? 'Rerunning...' : 'Rerun'}
            </Button>
            <a
              href={`/api/artifacts/${executionId}/report`}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-2 px-4 py-2 bg-slate-700 hover:bg-slate-800 border border-slate-600 rounded-lg text-white font-semibold"
            >
              <Download className="w-4 h-4" />
              Report
            </a>
          </div>
        </div>

        {actionError && (
          <p role="alert" className="mb-6 rounded border border-red-500/30 bg-red-500/10 p-3 text-sm text-red-400">
            {actionError}
          </p>
        )}
        {isActive && streamState === 'reconnecting' && (
          <p role="status" className="mb-6 text-sm text-muted-foreground">Reconnecting</p>
        )}
        {isActive && streamState === 'stopped' && (
          <div role="status" className="mb-6 flex items-center gap-3 text-sm text-muted-foreground">
            Live updates stopped
            <Button size="sm" variant="outline" onClick={() => setStreamTry((count) => count + 1)}>Retry</Button>
          </div>
        )}

        {/* Metadata */}
        <div className="grid grid-cols-2 md:grid-cols-4 gap-4 mb-8">
          <div className="bg-card rounded-lg p-4 border border-border shadow-sm">
            <p className="text-muted-foreground text-sm">Status</p>
            <p className="text-lg font-semibold text-blue-600 dark:text-blue-400">
              {execution.metadata.status}
            </p>
          </div>
          <div className="bg-card rounded-lg p-4 border border-border shadow-sm">
            <p className="text-muted-foreground text-sm">Started</p>
            <p className="text-lg font-semibold text-foreground">
              {new Date(execution.metadata.started).toLocaleTimeString()}
            </p>
          </div>
          <div className="bg-card rounded-lg p-4 border border-border shadow-sm">
            <p className="text-muted-foreground text-sm">Duration</p>
            <p className="text-lg font-semibold text-foreground">
              {execution.metadata.duration ? `${execution.metadata.duration.toFixed(2)}s` : '-'}
            </p>
          </div>
          <div className="bg-card rounded-lg p-4 border border-border shadow-sm">
            <p className="text-muted-foreground text-sm">Browser</p>
            <p className="text-lg font-semibold text-foreground capitalize">
              {execution.metadata.browser} {execution.metadata.browserVersion ? `(${execution.metadata.browserVersion})` : ''}
            </p>
          </div>
        </div>

        {/* Tabs */}
        <div className="flex gap-2 mb-6 border-b border-border">
          {(['results', 'browser', 'timeline', 'artifacts'] as const).map((tab) => (
            <button
              key={tab}
              onClick={() => setActiveTab(tab)}
              className={`px-4 py-2 border-b-2 capitalize font-medium transition-colors ${
                activeTab === tab
                  ? 'border-blue-600 text-foreground font-semibold'
                  : 'border-transparent text-muted-foreground hover:text-foreground'
              }`}
            >
              {tab}
            </button>
          ))}
        </div>

        {/* Tab Content */}
        <div className="bg-card rounded-lg border border-border p-6 shadow-sm">
          {activeTab === 'results' && (
            <ResultsSummary
              status={execution.metadata.status as any}
              duration={execution.metadata.duration || 0}
              screenshots={execution.artifacts?.screenshots || []}
              timeline={execution.timeline || []}
              executionId={executionId}
            />
          )}

          {activeTab === 'browser' && (
            <div className="h-96">
              <BrowserViewer
                executionId={executionId}
                isRunning={isRunning}
                isPaused={isPaused}
                liveScreenshot={liveScreenshot}
                onPause={() => handleStatusChange('pause')}
                onResume={() => handleStatusChange('resume')}
              />
            </div>
          )}

          {activeTab === 'timeline' && (
            <ExecutionTimeline
              events={execution.timeline}
              isLoading={isRunning}
            />
          )}

          {activeTab === 'artifacts' && (
            <ArtifactPreview
              executionId={executionId}
              artifacts={execution.artifacts}
            />
          )}
        </div>

        {/* Error Display */}
        {execution.error && (
          <div className="mt-6 p-4 bg-red-500/10 border border-red-500/30 rounded-lg">
            <p className="text-red-400 font-semibold mb-2">Execution Error</p>
            <p className="text-red-400/90 text-sm break-all">{execution.error}</p>
          </div>
        )}
      </div>
    </div>
  );
}
