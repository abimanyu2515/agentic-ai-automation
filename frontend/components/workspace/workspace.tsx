'use client';

import { useCallback, useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import Editor from '@monaco-editor/react';
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog';
import { Button } from '@/components/ui/button';
import { ExecutionList } from '@/components/execution-list';
import { Play, Code2, Save, Sun, Moon, ChevronDown } from 'lucide-react';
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
import { routes } from '@/lib/routes';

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
  /** The old UI asks to run the batch at once. It only runs after a click. */
  askToRun: boolean;
}

export function Workspace({ projectId, initialTestCaseId, batchIds, testCycleId, askToRun }: WorkspaceProps) {
  const router = useRouter();
  const [script, setScript] = useState('');
  const [executions, setExecutions] = useState<Execution[]>([]);
  const [queue, setQueue] = useState<string[]>([]);
  const [current, setCurrent] = useState<string | null>(null);
  const [runsError, setRunsError] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Recent Executions starts collapsed; the user opens it when they want the history.
  const [showExecutions, setShowExecutions] = useState(false);

  const [testCaseId, setTestCaseId] = useState<string | null>(initialTestCaseId);
  const [testCases, setTestCases] = useState<TestCaseSummary[]>([]);
  const [testCaseTitle, setTestCaseTitle] = useState<string | null>(null);
  const [isSaving, setIsSaving] = useState(false);
  const [saveSuccess, setSaveSuccess] = useState(false);
  const [isFrozen, setIsFrozen] = useState(false);
  const [scenario, setScenario] = useState<WorkspaceScenario | null>(null);
  const [uploadTestData, setUploadTestData] = useState(false);
  const [testDataText, setTestDataText] = useState("");
  const [batchTestCases, setBatchTestCases] = useState<BatchTestCase[]>([]);
  const [currentBatchIndex, setCurrentBatchIndex] = useState<number | null>(null);
  const [isBatchRunning, setIsBatchRunning] = useState(false);
  const [batchResults, setBatchResults] = useState<Record<string, BatchResult>>({});
  const [isAskingToRun, setIsAskingToRun] = useState(false);

  const [theme, setTheme] = useState<'dark' | 'light'>('dark');

  useEffect(() => {
    // Default to dark theme to match portal
    document.documentElement.classList.add('dark');
  }, []);

  const toggleTheme = (e: React.MouseEvent<HTMLButtonElement>) => {
    const nextTheme = theme === 'dark' ? 'light' : 'dark';
    
    const changeTheme = () => {
      setTheme(nextTheme);
      if (typeof window !== 'undefined') {
        if (nextTheme === 'dark') {
          document.documentElement.classList.add('dark');
        } else {
          document.documentElement.classList.remove('dark');
        }
      }
    };

    if (!(document as any).startViewTransition) {
      changeTheme();
      return;
    }

    const rect = e.currentTarget.getBoundingClientRect();
    const x = rect.left + rect.width / 2;
    const y = rect.top + rect.height / 2;
    const endRadius = Math.hypot(
      Math.max(x, window.innerWidth - x),
      Math.max(y, window.innerHeight - y)
    );

    const transition = (document as any).startViewTransition(() => {
      changeTheme();
    });

    transition.ready.then(() => {
      document.documentElement.animate(
        {
          clipPath: [
            `circle(0px at ${x}px ${y}px)`,
            `circle(${endRadius}px at ${x}px ${y}px)`,
          ],
        },
        {
          duration: 400,
          easing: 'ease-out',
          pseudoElement: '::view-transition-new(root)',
        }
      );
    });
  };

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
          showBatchCase(test_cases[0], 'Batch Case');
          setIsAskingToRun(askToRun);
          return;
        }
        if (initialTestCaseId) {
          const data = await getWorkspaceTestCase(projectId, initialTestCaseId);
          if (left) return;
          setScript(data.playwright_script ?? '');
          setIsFrozen(data.is_frozen ?? false);
          setScenario(data.scenario ?? null);
          setTestCaseTitle(`Test Case: ${initialTestCaseId.substring(0, 8)}`);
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
  const handleSave = async () => {
    if (isFrozen || !testCaseId) return;
    setIsSaving(true);
    setSaveSuccess(false);
    setError(null);
    try {
      await saveScript(projectId, testCaseId, script);
      setSaveSuccess(true);
      setTimeout(() => setSaveSuccess(false), 2000);
    } catch (err) {
      setError(`Save failed: ${messageOf(err)}`);
    } finally {
      setIsSaving(false);
    }
  };

  const runBatchSequentially = async () => {
    if (batchTestCases.length === 0 || isBatchRunning) return;
    setIsBatchRunning(true);
    setBatchResults({});
    setError(null);

    // Spec 0012, AC-3: one batch id for every case of this run. The cycle is
    // sent only when a real one was selected.
    const batchId = crypto.randomUUID();
    const problems: string[] = [];

    for (const [i, testCase] of batchTestCases.entries()) {
      setCurrentBatchIndex(i);
      showBatchCase(testCase, `Batch Case [${i + 1}/${batchTestCases.length}]`);

      let result: BatchResult = 'skipped';
      if (!testCase.playwright_script) {
        problems.push(`${testCase.title}: no script yet`);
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

    setIsBatchRunning(false);
    setCurrentBatchIndex(null);
    setTestCaseTitle(`Batch Execution Completed (${batchTestCases.length} runs)`);
    if (problems.length > 0) setError(`Not run: ${problems.join('; ')}`);
    await fetchExecutions();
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
      // Auto-save script back to FastAPI before execution to keep it authoritative (if not frozen)
      if (testCaseId && !isFrozen && overrideScript === undefined) {
        await handleSave();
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

  // Answered once: a reload must not ask again.
  const closeQuestion = () => {
    setIsAskingToRun(false);
    window.history.replaceState(null, '', routes.workspace(projectId, {
      test_case_ids: batchIds,
      test_cycle_id: testCycleId,
    }));
  };

  return (
    <div className="min-h-screen bg-background text-foreground transition-colors duration-300">
      <AlertDialog open={isAskingToRun} onOpenChange={(open) => !open && closeQuestion()}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Run these test cases?</AlertDialogTitle>
            <AlertDialogDescription>
              {batchTestCases.length} test case{batchTestCases.length === 1 ? '' : 's'} will run one after the other.
              Nothing runs until you choose Run.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              onClick={() => {
                closeQuestion();
                void runBatchSequentially();
              }}
            >
              Run
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8">
        {/* Header */}
        <div className="mb-8 flex justify-between items-start">
          <div>
            <div className="flex items-center gap-3 mb-2">
              <Code2 className="w-8 h-8 text-blue-600" />
              <h1 className="text-4xl font-bold text-foreground">Playwright Workspace</h1>
            </div>
            <p className="text-muted-foreground">
              {testCaseTitle 
                ? `${testCaseTitle} — Persisted to the Enterprise Platform`
                : 'Author, verify, and run browser automation scripts'}
            </p>
          </div>
          <div className="flex items-center gap-3">
            <Button
              onClick={toggleTheme}
              variant="outline"
              size="icon"
              className="border-border text-foreground hover:bg-muted rounded-full w-10 h-10 flex items-center justify-center cursor-pointer"
              title="Toggle Theme"
            >
              {theme === 'dark' ? <Sun className="w-5 h-5" /> : <Moon className="w-5 h-5" />}
            </Button>
            {testCaseId && (
              <Button
                onClick={handleSave}
                disabled={isSaving || isLoading}
                variant="outline"
                className="border-border text-foreground hover:bg-muted"
              >
                <Save className="w-4 h-4 mr-2" />
                {isSaving ? 'Saving...' : 'Save Changes'}
              </Button>
            )}
          </div>
        </div>



        {/* Batch Queue View */}
        {batchTestCases.length > 0 && (
          <div className="mb-6 bg-card border border-border rounded-lg p-5 shadow-lg">
            <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 mb-4">
              <div>
                <h3 className="font-semibold text-xl text-foreground flex items-center gap-2">
                  📦 Batch Queue ({batchTestCases.length} Test Cases)
                </h3>
                <p className="text-muted-foreground text-sm">
                  Executing test cases sequentially within the Playwright Workspace using a shared browser session.
                </p>
              </div>
              <Button
                onClick={runBatchSequentially}
                disabled={isBatchRunning}
                className="bg-green-600 hover:bg-green-700 text-white font-semibold cursor-pointer px-6 py-2 rounded-lg"
              >
                {isBatchRunning ? 'Running Batch Sequential Queue...' : 'Run Selected Batch'}
              </Button>
            </div>
            
            <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-4 gap-4">
              {batchTestCases.map((tc, idx) => {
                const isActive = currentBatchIndex === idx;
                const result = batchResults[tc.id];
                const isCompleted = !isActive && result === 'completed';
                const isNotPassed = !isActive && result !== undefined && !isCompleted;
                const isPending = !isActive && result === undefined;
                
                return (
                  <div
                    key={tc.id}
                    className={`p-4 rounded-xl border text-sm flex items-center justify-between cursor-pointer transition-all duration-200 ${
                      isActive
                        ? 'border-blue-500 bg-blue-500/10 shadow-md ring-1 ring-blue-500/30'
                        : isCompleted
                        ? 'border-green-500/30 bg-green-500/5 hover:bg-green-500/10'
                        : 'border-border bg-muted/20 hover:bg-muted/40 hover:border-muted-foreground/30'
                    }`}
                    onClick={() => {
                      if (!isBatchRunning) {
                        showBatchCase(tc, `Batch Case [${idx + 1}/${batchTestCases.length}]`);
                      }
                    }}
                  >
                    <div className="truncate pr-2">
                      <p className="font-semibold truncate text-foreground">{tc.title}</p>
                      <p className="text-xs text-muted-foreground truncate font-mono mt-0.5">{tc.id.substring(0, 8)}</p>
                    </div>
                    <div>
                      {isActive && <span className="text-xs bg-blue-500/20 text-blue-400 font-semibold px-2.5 py-0.5 rounded-full animate-pulse border border-blue-500/30">Running</span>}
                      {isCompleted && <span className="text-xs bg-green-500/20 text-green-400 font-semibold px-2.5 py-0.5 rounded-full border border-green-500/30">Passed</span>}
                      {isNotPassed && <span className="text-xs bg-red-500/20 text-red-400 font-semibold px-2.5 py-0.5 rounded-full border border-red-500/30 capitalize">{result}</span>}
                      {isPending && <span className="text-xs bg-muted text-muted-foreground font-semibold px-2.5 py-0.5 rounded-full border border-border">Pending</span>}
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        )}

        <div className="grid grid-cols-1 gap-6">
          {/* Script Editor, then Recent Executions, then Status */}
          <div className="space-y-4">
            <div className="bg-card rounded-lg border border-border p-4 shadow-sm">
              <h2 className="text-lg font-semibold mb-3 flex items-center justify-between text-foreground">
                <span className="flex items-center gap-2">
                  <Code2 className="w-5 h-5" />
                  Monaco Editor
                </span>
                {isFrozen && <span className="text-xs bg-red-500/10 border border-red-500/30 text-red-400 px-2 py-0.5 rounded flex items-center gap-1 font-normal">🔒 Locked</span>}
                {!isFrozen && testCaseId && (
                  <Button
                    onClick={handleFreeze}
                    variant="outline"
                    className="h-7 text-xs border-red-500/30 text-red-400 hover:bg-red-500/10"
                  >
                    Freeze Code
                  </Button>
                )}
              </h2>

              {scenario && (
                <div className="p-3 bg-muted/30 border border-border rounded text-sm mb-3">
                  <div className="font-semibold text-foreground mb-1 flex items-center gap-1.5">
                    <span className="text-xs text-muted-foreground uppercase font-normal">Scenario:</span>
                    {scenario.scenario_name}
                  </div>
                  <p className="text-muted-foreground text-xs">{scenario.description}</p>
                </div>
              )}
              
              {!batchIds && (
                <div className="mb-3">
                  <label htmlFor="test-case" className="mb-1 block text-sm text-foreground">Test case</label>
                  <select
                    id="test-case"
                    value={testCaseId ?? ''}
                    disabled={isLoading || isSaving}
                    onChange={(e) =>
                      router.push(routes.workspace(projectId, {
                        test_case_id: e.target.value,
                        test_cycle_id: testCycleId,
                      }))
                    }
                    className="w-full rounded border border-border bg-card p-2 text-sm text-foreground"
                  >
                    <option value="">{testCases.length > 0 ? 'Choose a test case' : 'No test cases in this project'}</option>
                    {testCases.map((testCase) => (
                      <option key={testCase.id} value={testCase.id}>{testCase.title}</option>
                    ))}
                  </select>
                </div>
              )}

              <div className="border border-border rounded overflow-hidden">
                <Editor
                  height="400px"
                  defaultLanguage="typescript"
                  value={script}
                  onChange={(val) => setScript(val || '')}
                  theme={theme === 'dark' ? 'vs-dark' : 'vs'}
                  options={{
                    minimap: { enabled: false },
                    fontSize: 13,
                    lineNumbers: 'on',
                    automaticLayout: true,
                    tabSize: 2,
                    readOnly: false
                  }}
                />
              </div>

              <div className="mt-4 border-t border-border pt-3">
                <label className="flex items-center gap-2 text-sm text-foreground cursor-pointer">
                  <input
                    type="checkbox"
                    checked={uploadTestData}
                    onChange={(e) => setUploadTestData(e.target.checked)}
                    className="rounded border-border bg-card text-blue-600 focus:ring-blue-500 cursor-pointer"
                  />
                  <span>Are you willing to upload test data?</span>
                </label>
                
                {uploadTestData && (
                  <div className="mt-2 space-y-2">
                    <div className="flex items-center gap-2">
                      <input
                        type="file"
                        accept=".json,.csv,.txt"
                        onChange={(e) => {
                          const file = e.target.files?.[0];
                          if (file) {
                            const reader = new FileReader();
                            reader.onload = (evt) => {
                              setTestDataText(evt.target?.result as string || "");
                            };
                            reader.readAsText(file);
                          }
                        }}
                        className="text-xs text-muted-foreground file:mr-2 file:py-1 file:px-2 file:rounded file:border-0 file:text-xs file:font-semibold file:bg-blue-600/10 file:text-blue-400 hover:file:bg-blue-600/20 cursor-pointer"
                      />
                    </div>
                    <textarea
                      placeholder="Paste or upload test data (JSON, CSV or plain text) here before execution..."
                      value={testDataText}
                      onChange={(e) => setTestDataText(e.target.value)}
                      className="w-full h-24 p-2 bg-muted/30 border border-border rounded text-xs text-foreground font-mono focus:outline-none focus:ring-1 focus:ring-blue-500"
                    />
                  </div>
                )}
              </div>

              <div className="flex gap-2 mt-4">
                <Button
                  onClick={() => handleExecute()}
                  disabled={isLoading || isBatchRunning || !script.trim()}
                  className="w-full bg-blue-600 hover:bg-blue-700 text-white cursor-pointer"
                >
                  <Play className="w-4 h-4 mr-2" />
                  {isLoading || isBatchRunning ? 'Running...' : batchTestCases.length > 0 ? 'Run Selected Batch' : 'Execute Script'}
                </Button>
              </div>

              {saveSuccess && (
                <div className="mt-4 p-2 bg-green-500/10 border border-green-500/30 rounded text-green-400 text-sm text-center">
                  Changes successfully saved to Enterprise Platform!
                </div>
              )}

              {error && (
                <div role="alert" className="mt-4 p-3 bg-red-500/10 border border-red-500/30 rounded text-red-400 text-sm">
                  {error}
                </div>
              )}
            </div>

            {/* Recent Executions - below the Monaco Editor */}
            <div className="bg-card rounded-lg border border-border p-4 shadow-sm">
              <h2 className="text-lg font-semibold text-foreground">
                <button
                  type="button"
                  className="flex w-full items-center justify-between gap-2 text-left"
                  aria-expanded={showExecutions}
                  aria-controls="recent-executions"
                  onClick={() => setShowExecutions((open) => !open)}
                >
                  <span>
                    Recent Executions{' '}
                    <span className="text-sm font-normal text-muted-foreground">({executions.length})</span>
                  </span>
                  <ChevronDown
                    aria-hidden="true"
                    className={`h-5 w-5 text-muted-foreground transition-transform ${showExecutions ? 'rotate-180' : ''}`}
                  />
                </button>
              </h2>
              {runsError && (
                <p role="alert" className="mt-2 text-sm text-red-400">The runs could not be loaded: {runsError}</p>
              )}
              {showExecutions && (
              <div id="recent-executions" className="mt-4">
              <ExecutionList
                projectId={projectId}
                executions={executions}
                queue={queue}
                current={current}
                onStatusChange={handleStatusChange}
                onRerun={(rerunScript) => {
                  setScript(rerunScript);
                  handleExecute(rerunScript);
                }}
              />
              </div>
              )}
            </div>

            {/* Status Summary */}
            <div className="bg-card rounded-lg border border-border p-4 shadow-sm">
              <h3 className="font-semibold mb-3 text-foreground">Status</h3>
              <div className="space-y-2 text-sm">
                <div className="flex justify-between">
                  <span className="text-muted-foreground">Total Executions</span>
                  <span className="font-mono text-foreground">{executions.length}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-muted-foreground">Queued</span>
                  <span className="font-mono text-purple-600">{queue.length}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-muted-foreground">Running</span>
                  <span className="font-mono text-blue-600">
                    {current ? '1' : '0'}
                  </span>
                </div>
                <div className="flex justify-between">
                  <span className="text-muted-foreground">Completed</span>
                  <span className="font-mono text-green-600">
                    {executions.filter((e) => e?.metadata?.status === 'completed')
                      .length}
                  </span>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
