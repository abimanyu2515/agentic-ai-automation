'use client';

import { useCallback, useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import Editor from '@monaco-editor/react';
import { useTheme } from 'next-themes';
import { toast } from 'sonner';
import { ChevronDownIcon, CircleAlertIcon, LockIcon, PlayIcon, SaveIcon, SnowflakeIcon } from 'lucide-react';
import { ExecutionList } from '@/components/execution-list';
import { PageHeader } from '@/components/page';
import { useCan } from '@/components/shell/providers';
import { Alert, AlertDescription } from '@/components/ui/alert';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Checkbox } from '@/components/ui/checkbox';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Spinner } from '@/components/ui/spinner';
import { Textarea } from '@/components/ui/textarea';
import { type Edge, edgeColor } from '@/lib/edge';
import type { Execution, ExecutionStatus } from '@/lib/playwright/execution-queue';
import { ApiError } from '@/lib/api/client';
import { isFinished } from '@/lib/api/stream';
import {
  type BatchTestCase,
  type TestCaseSummary,
  type WorkspaceScenario,
  controlRun,
  freezeScript,
  getRun,
  getWorkspaceBatch,
  getWorkspaceTestCase,
  listRuns,
  listTestCases,
  saveScript,
  startRun,
} from '@/lib/api/workspace';
import { runBackendBatch } from '@/lib/api/test-cases';
import { useChatItem } from '@/lib/chat-context';
import { routes } from '@/lib/routes';
import { runStatusLook } from '@/lib/run-status';
import { SCRIPT_KIND_LABEL, editorLanguage, runsOnBackend, scriptKind } from '@/lib/script-language';
import { cn } from '@/lib/utils';

// How a case of the batch ended. `skipped` has no script or could not start.
type BatchResult = ExecutionStatus | 'error' | 'skipped';

const POLL_MS = 2000;
const messageOf = (error: unknown) => (error instanceof Error ? error.message : String(error));

/** Wait for one run to end. Gives up after 45 failed reads in a row. */
async function waitForRun(executionId: string): Promise<BatchResult> {
  for (let failures = 0; failures <= 45; ) {
    await new Promise((resolve) => setTimeout(resolve, 1000));
    try {
      const status = (await getRun(executionId)).metadata.status;
      if (isFinished(status)) return status;
      failures = 0;
    } catch {
      failures += 1;
    }
  }
  return 'error';
}

interface WorkspaceProps {
  projectId: string;
  initialTestCaseId: string | null;
  /** A comma separated list of test case IDs, for a batch. */
  batchIds: string | null;
  testCycleId: string | null;
}

export function Workspace({ projectId, initialTestCaseId, batchIds, testCycleId }: WorkspaceProps) {
  const router = useRouter();
  // Each button follows the FastAPI or Next.js route it calls (spec 0014, *Permission map*).
  const canRun = useCan('Executions.create');
  const canEdit = useCan('TestCases.edit');

  const [script, setScript] = useState('');
  const [executions, setExecutions] = useState<Execution[]>([]);
  const [queue, setQueue] = useState<string[]>([]);
  const [current, setCurrent] = useState<string | null>(null);
  const [runsError, setRunsError] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Recent runs start collapsed; the user opens them when they want the history.
  const [showExecutions, setShowExecutions] = useState(false);

  const [testCaseId, setTestCaseId] = useState<string | null>(initialTestCaseId);
  const [testCases, setTestCases] = useState<TestCaseSummary[]>([]);
  const [testCaseTitle, setTestCaseTitle] = useState<string | null>(null);
  // The test case whose script is open is what a chat message is about.
  useChatItem(testCaseId ? { type: 'test_case', id: testCaseId, name: testCaseTitle } : null);
  const [isSaving, setIsSaving] = useState(false);
  const [isFrozen, setIsFrozen] = useState(false);
  // Spec 0015: a test case runs only after a person approved it. The backend decides; this only explains.
  const [isApproved, setIsApproved] = useState(false);
  const [scenario, setScenario] = useState<WorkspaceScenario | null>(null);
  const [uploadTestData, setUploadTestData] = useState(false);
  const [testDataText, setTestDataText] = useState("");
  const [batchTestCases, setBatchTestCases] = useState<BatchTestCase[]>([]);
  const [currentBatchIndex, setCurrentBatchIndex] = useState<number | null>(null);
  const [isBatchRunning, setIsBatchRunning] = useState(false);
  const [batchResults, setBatchResults] = useState<Record<string, BatchResult>>({});

  const { resolvedTheme } = useTheme();

  // Fetch executions. Answers true when asking again cannot help.
  const fetchExecutions = useCallback(async () => {
    try {
      const data = await listRuns(projectId);
      setExecutions(data.executions);
      setQueue(data.queue);
      setCurrent(data.current);
      setRunsError(null);
      return false;
    } catch (err) {
      setRunsError(messageOf(err));
      return err instanceof ApiError && [400, 403, 404].includes(err.status);
    }
  }, [projectId]);

  const showBatchCase = (testCase: BatchTestCase, label: string) => {
    setScript(testCase.playwright_script ?? '');
    setTestCaseId(testCase.id);
    setTestCaseTitle(`${label}: ${testCase.title}`);
    setIsFrozen(testCase.is_frozen);
    setIsApproved(testCase.is_approved);
  };

  // Load the batch, the chosen test case, or the cases to choose from. The page
  // remounts this component when the project or the test cases change.
  useEffect(() => {
    let left = false;
    const load = async () => {
      try {
        if (batchIds) {
          const { test_cases } = await getWorkspaceBatch(projectId, batchIds);
          if (left || test_cases.length === 0) return;
          setBatchTestCases(test_cases);
          // A batch opens ready to run. Nothing in the address starts it: since the
          // cutover the old UI's `auto_run=1` is ignored, so only a click runs.
          showBatchCase(test_cases[0], 'Batch case');
          return;
        }
        if (initialTestCaseId) {
          const data = await getWorkspaceTestCase(projectId, initialTestCaseId);
          if (left) return;
          setScript(data.playwright_script ?? '');
          setIsFrozen(data.is_frozen ?? false);
          setIsApproved(data.is_approved === true);
          setScenario(data.scenario ?? null);
          setTestCaseTitle(`Test case ${initialTestCaseId.substring(0, 8)}`);
        }
        const cases = await listTestCases(projectId);
        if (!left) setTestCases(cases);
      } catch (err) {
        if (!left) setError(`The test cases could not be loaded: ${messageOf(err)}`);
      }
    };
    void load();
    return () => {
      left = true;
    };
  }, []);

  // Load and poll executions history
  useEffect(() => {
    const refresh = async () => {
      if (document.visibilityState === 'hidden') return;
      if (await fetchExecutions()) clearInterval(poll);
    };
    const poll = setInterval(refresh, POLL_MS);
    void refresh();
    return () => clearInterval(poll);
  }, [fetchExecutions]);

  const handleFreeze = async () => {
    if (!testCaseId) return;
    try {
      await freezeScript(testCaseId);
      setIsFrozen(true);
    } catch (err) {
      setError(`Freeze failed: ${messageOf(err)}`);
    }
  };

  // Save script back to FastAPI
  const handleSave = async (quiet = false) => {
    if (isFrozen || !testCaseId) return;
    setIsSaving(true);
    setError(null);
    try {
      await saveScript(projectId, testCaseId, script);
      if (!quiet) toast.success('Script saved');
    } catch (err) {
      setError(`Save failed: ${messageOf(err)}`);
    } finally {
      setIsSaving(false);
    }
  };

  const unapprovedInBatch = batchTestCases.filter((tc) => !tc.is_approved);
  const blockedReason =
    unapprovedInBatch.length > 0
      ? `Not approved yet: ${unapprovedInBatch.map((tc) => tc.title).join(', ')}. Approve them, then reload this page.`
      : batchTestCases.length === 0 && testCaseId && !isApproved
        ? 'This test case is not approved yet. Approve it, then reload this page.'
        : null;

  const runBatchSequentially = async () => {
    if (batchTestCases.length === 0 || isBatchRunning) return;
    // One unapproved case stops the whole batch, as in the backend.
    if (unapprovedInBatch.length > 0) {
      setError(blockedReason);
      return;
    }
    setIsBatchRunning(true);
    setBatchResults({});
    setError(null);

    // Spec 0012, AC-3: one batch id for every case of this run. The cycle is
    // sent only when a real one was selected.
    const batchId = crypto.randomUUID();
    const problems: string[] = [];
    // Spec 0029: Selenium scripts can't run in this engine; they go to one backend batch after the rest.
    const onBackend: BatchTestCase[] = [];

    for (const [i, testCase] of batchTestCases.entries()) {
      setCurrentBatchIndex(i);
      showBatchCase(testCase, `Batch case ${i + 1} of ${batchTestCases.length}`);

      let result: BatchResult = 'skipped';
      if (!testCase.playwright_script) {
        problems.push(`${testCase.title}: no script yet`);
      } else if (runsOnBackend(testCase.playwright_script)) {
        onBackend.push(testCase);
        continue;
      } else {
        try {
          const { executionId } = await startRun({
            script: testCase.playwright_script,
            projectId,
            testCaseIds: [testCase.id],
            browser: 'chromium',
            testData: uploadTestData ? testDataText : null,
            batchId,
            ...(testCycleId ? { testCycleId } : {}),
          });
          result = await waitForRun(executionId);
        } catch (err) {
          problems.push(`${testCase.title}: ${messageOf(err)}`);
        }
      }
      setBatchResults((results) => ({ ...results, [testCase.id]: result }));
    }

    let backendBatchId: string | null = null;
    if (onBackend.length > 0) {
      try {
        ({ batch_id: backendBatchId } = await runBackendBatch(projectId, onBackend.map(({ id }) => id), testCycleId ?? null));
      } catch (err) {
        problems.push(`${onBackend.map(({ title }) => title).join(', ')}: ${messageOf(err)}`);
      }
    }

    setIsBatchRunning(false);
    setCurrentBatchIndex(null);
    setTestCaseTitle(`Batch finished, ${batchTestCases.length - onBackend.length} runs here`);
    if (problems.length > 0) setError(`Not run: ${problems.join('; ')}`);
    await fetchExecutions();
    if (backendBatchId) {
      toast.success(`${onBackend.length} Selenium script(s) started on the backend`, {
        action: { label: 'Open the batch', onClick: () => router.push(routes.batch(projectId, backendBatchId!)) },
      });
    }
  };

  // Handle script execution
  const handleExecute = async (overrideScript?: string) => {
    if (batchTestCases.length > 0) {
      await runBatchSequentially();
      return;
    }
    setIsLoading(true);
    setError(null);

    try {
      // Save first, so FastAPI keeps the script that ran (unless it is frozen).
      if (testCaseId && canEdit && !isFrozen && overrideScript === undefined) {
        await handleSave(true);
      }
      // Spec 0029: a Selenium script runs on the backend, which runs the saved
      // script, and its live log shows on the batch page.
      if (runsOnBackend(overrideScript ?? script)) {
        if (!testCaseId) {
          setError('A Selenium script runs on the backend from its test case. Open it from a test case to run it.');
          return;
        }
        const { batch_id } = await runBackendBatch(projectId, [testCaseId], testCycleId ?? null);
        router.push(routes.batch(projectId, batch_id));
        return;
      }
      await startRun({
        script: overrideScript ?? script,
        projectId,
        testCaseIds: testCaseId ? [testCaseId] : [],
        browser: 'chromium',
        testData: uploadTestData ? testDataText : null,
        ...(testCycleId ? { testCycleId } : {}),
      });
      await fetchExecutions();
    } catch (err) {
      setError(messageOf(err));
    } finally {
      setIsLoading(false);
    }
  };

  // Handle status change
  const handleStatusChange = async (executionId: string, action: string) => {
    try {
      await controlRun(executionId, action);
      await fetchExecutions();
    } catch (err) {
      setError(messageOf(err));
    }
  };

  const isBatch = batchTestCases.length > 0;
  const isBusy = isLoading || isBatchRunning;
  const passed = executions.filter((e) => e?.metadata?.status === 'completed').length;

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Playwright workspace"
        description={testCaseTitle ?? 'Write, check, and run browser automation scripts for this project.'}
      >
        {testCaseId && canEdit && (
          <Button variant="outline" onClick={() => void handleSave()} disabled={isFrozen || isSaving || isBusy}>
            {isSaving ? <Spinner data-icon="inline-start" /> : <SaveIcon data-icon="inline-start" />}
            {isSaving ? 'Saving' : 'Save changes'}
          </Button>
        )}
      </PageHeader>

      {/* Counts of this project's workspace runs */}
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <Metric label="Runs" value={executions.length} edge="primary" />
        <Metric label="Queued" value={queue.length} edge="teal" />
        <Metric label="Running" value={current ? 1 : 0} edge="warning" />
        <Metric label="Completed" value={passed} edge="success" />
      </div>

      {error && (
        <Alert variant="destructive">
          <CircleAlertIcon />
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}

      {isBatch && (
        <Card>
          <CardHeader>
            <CardTitle><h2>Batch queue, {batchTestCases.length} test case{batchTestCases.length === 1 ? '' : 's'}</h2></CardTitle>
            <CardDescription>The cases run one after the other in this workspace, in one shared browser session.</CardDescription>
            {canRun && (
              <CardAction>
                <Button onClick={() => void runBatchSequentially()} disabled={isBatchRunning || blockedReason !== null}>
                  {isBatchRunning ? <Spinner data-icon="inline-start" /> : <PlayIcon data-icon="inline-start" />}
                  {isBatchRunning ? 'Running the batch' : 'Run selected batch'}
                </Button>
              </CardAction>
            )}
          </CardHeader>
          <CardContent>
            <ol className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
              {batchTestCases.map((tc, idx) => {
                const isActive = currentBatchIndex === idx;
                const result = batchResults[tc.id];
                const look = runStatusLook(isActive ? 'running' : result);
                const isShown = testCaseId === tc.id;
                return (
                  <li key={tc.id}>
                    <button
                      type="button"
                      disabled={isBatchRunning}
                      aria-current={isShown ? 'true' : undefined}
                      onClick={() => showBatchCase(tc, `Batch case ${idx + 1} of ${batchTestCases.length}`)}
                      className={cn(
                        'flex w-full items-center justify-between gap-3 rounded-xl border border-l-4 bg-card p-3 text-left text-sm transition-colors outline-none hover:bg-muted/50 focus-visible:ring-3 focus-visible:ring-ring/50 disabled:cursor-default',
                        look.edge ? edgeColor[look.edge] : 'border-l-border',
                        isShown && 'bg-muted/50',
                      )}
                    >
                      <span className="min-w-0">
                        <span className="block truncate font-medium">{tc.title}</span>
                        <span className="block truncate font-mono text-xs text-muted-foreground">{tc.id.substring(0, 8)}</span>
                      </span>
                      {result === undefined && !isActive && !tc.is_approved ? (
                        <Badge variant="outline">Needs approval</Badge>
                      ) : (
                        <Badge variant={result === undefined && !isActive ? 'outline' : look.badge}>
                          {result === undefined && !isActive ? 'Waiting' : look.label}
                        </Badge>
                      )}
                    </button>
                  </li>
                );
              })}
            </ol>
          </CardContent>
        </Card>
      )}

      <Card>
        <CardHeader>
          <CardTitle><h2>Script</h2></CardTitle>
          <CardDescription>
            {isFrozen ? 'This script is frozen. It runs as it is and cannot be saved.' : 'Saved to the test case before each run.'}
            {runsOnBackend(script) && ' Selenium scripts run on the backend; Run opens the batch page with the live log.'}
          </CardDescription>
          <CardAction>
            {script && <Badge variant="secondary">{SCRIPT_KIND_LABEL[scriptKind(script)]}</Badge>}
            {testCaseId && !isApproved && <Badge variant="outline">Needs approval</Badge>}
            {isFrozen && <Badge variant="outline"><LockIcon />Frozen</Badge>}
            {!isFrozen && testCaseId && canEdit && (
              <Button variant="outline" size="sm" onClick={() => void handleFreeze()}>
                <SnowflakeIcon data-icon="inline-start" />Freeze script
              </Button>
            )}
          </CardAction>
        </CardHeader>
        <CardContent className="flex flex-col gap-4">
          {scenario && (
            <div className="rounded-lg border bg-muted/40 p-3 text-sm">
              <p className="text-xs font-medium tracking-wide text-muted-foreground uppercase">Scenario</p>
              <p className="font-medium">{scenario.scenario_name}</p>
              {scenario.description && <p className="text-muted-foreground">{scenario.description}</p>}
            </div>
          )}

          {!batchIds && (
            <div className="flex flex-col gap-2">
              <Label htmlFor="test-case">Test case</Label>
              <select
                id="test-case"
                value={testCaseId ?? ''}
                disabled={isBusy || isSaving}
                onChange={(e) =>
                  router.push(routes.workspace(projectId, {
                    test_case_id: e.target.value,
                    test_cycle_id: testCycleId,
                  }))
                }
                className="h-9 w-full max-w-xl rounded-lg border border-input bg-field px-2.5 text-sm outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 disabled:opacity-50"
              >
                <option value="">{testCases.length > 0 ? 'Choose a test case' : 'No test cases in this project'}</option>
                {testCases.map((testCase) => (
                  <option key={testCase.id} value={testCase.id}>{testCase.title}</option>
                ))}
              </select>
            </div>
          )}

          <div className="overflow-hidden rounded-lg border focus-within:border-ring focus-within:ring-3 focus-within:ring-ring/50">
            <Editor
              height="420px"
              language={editorLanguage(script)}
              value={script}
              onChange={(val) => setScript(val || '')}
              theme={resolvedTheme === 'light' ? 'vs' : 'vs-dark'}
              // Tab moves on to the next control, so the editor never traps the keyboard (AC-21).
              // Set through Monaco's own toggle, not the `tabFocusMode` option: the option overrides
              // the toggle, and `Ctrl+M` could then never switch back to typing tabs.
              onMount={(editor, monaco) => {
                if (!editor.getOption(monaco.editor.EditorOption.tabFocusMode)) {
                  editor.trigger('workspace', 'editor.action.toggleTabFocusMode', null);
                }
              }}
              options={{
                minimap: { enabled: false },
                fontSize: 13,
                lineNumbers: 'on',
                automaticLayout: true,
                tabSize: 2,
                readOnly: isFrozen,
                ariaLabel: 'Playwright script',
              }}
            />
          </div>
          <p className="-mt-2 text-xs text-muted-foreground">
            Tab moves to the next control. Press <kbd className="font-mono">Ctrl+M</kbd> in the editor to type tabs instead.
          </p>

          <div className="flex flex-col gap-3 border-t pt-4">
            <Label className="cursor-pointer">
              <Checkbox checked={uploadTestData} onCheckedChange={(checked) => setUploadTestData(checked === true)} />
              Send test data with the run
            </Label>
            {uploadTestData && (
              <div className="flex flex-col gap-2">
                <Input
                  type="file"
                  accept=".json,.csv,.txt"
                  aria-label="Test data file"
                  className="max-w-sm"
                  onChange={(e) => {
                    const file = e.target.files?.[0];
                    if (file) void file.text().then(setTestDataText);
                  }}
                />
                <Textarea
                  aria-label="Test data"
                  placeholder="Paste or upload test data (JSON, CSV, or plain text)"
                  value={testDataText}
                  onChange={(e) => setTestDataText(e.target.value)}
                  className="min-h-24 font-mono text-xs"
                />
              </div>
            )}
          </div>

          {canRun && (
            <div className="flex flex-col gap-2">
              <Button className="self-start" onClick={() => void handleExecute()} disabled={isBusy || !script.trim() || blockedReason !== null}>
                {isBusy ? <Spinner data-icon="inline-start" /> : <PlayIcon data-icon="inline-start" />}
                {isBusy ? 'Running' : isBatch ? 'Run selected batch' : 'Execute Script'}
              </Button>
              {blockedReason && blockedReason !== error && (
                <p className="text-sm text-muted-foreground">{blockedReason}</p>
              )}
            </div>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>
            <h2>
              <button
                type="button"
                className="flex items-center gap-2 rounded-md outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
                aria-expanded={showExecutions}
                aria-controls="recent-executions"
                onClick={() => setShowExecutions((open) => !open)}
              >
                Recent runs <span className="font-normal text-muted-foreground">({executions.length})</span>
                <ChevronDownIcon aria-hidden="true" className={cn('size-4 text-muted-foreground transition-transform', showExecutions && 'rotate-180')} />
              </button>
            </h2>
          </CardTitle>
          <CardDescription>Open a run for its live view, timeline, and evidence.</CardDescription>
        </CardHeader>
        {(runsError || showExecutions) && (
          <CardContent id="recent-executions" className="flex flex-col gap-3">
            {runsError && <p role="alert" className="text-sm text-destructive">The runs could not be loaded: {runsError}</p>}
            {showExecutions && (
              <ExecutionList
                projectId={projectId}
                executions={executions}
                onStatusChange={canRun ? handleStatusChange : undefined}
                onRerun={canRun ? (rerunScript) => {
                  setScript(rerunScript);
                  void handleExecute(rerunScript);
                } : undefined}
              />
            )}
          </CardContent>
        )}
      </Card>
    </div>
  );
}

function Metric({ label, value, edge }: { label: string; value: number; edge: Edge }) {
  return (
    <Card size="sm" edge={edge}>
      <CardContent className="flex flex-col gap-1">
        <span className="text-xs font-medium tracking-wide text-muted-foreground uppercase">{label}</span>
        <span className="font-mono text-2xl font-semibold">{value}</span>
      </CardContent>
    </Card>
  );
}
