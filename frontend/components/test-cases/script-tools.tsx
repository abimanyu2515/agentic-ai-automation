'use client';

import { useState } from 'react';
import { useRouter } from 'next/navigation';
import { useIsMutating, useMutation, useMutationState, useQuery, useQueryClient } from '@tanstack/react-query';
import { PlayIcon, ServerIcon, ShieldCheckIcon } from 'lucide-react';
import { toast } from 'sonner';
import { useCan } from '@/components/shell/providers';
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Spinner } from '@/components/ui/spinner';
import { withActivity } from '@/lib/activity';
import { getProject } from '@/lib/api/projects';
import { type TestCase, generateScript, listTestCases, runBackendBatch, validateScripts } from '@/lib/api/test-cases';
import { keys } from '@/lib/query';
import { routes } from '@/lib/routes';
import { VALIDATION, runSelectedState, validationProgress, writeMissingScripts } from '@/lib/test-cases';
import { useReleaseChoice } from '@/lib/use-project';
import { testCaseArea } from './generate-test-cases';

const CHECK_POLL_MS = 2000;
const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

interface Props {
  projectId: string;
  requirementId: string;
  /** The approved test cases of the requirement. */
  approved: TestCase[];
  /** Every test case of the project, as the page shows them. */
  testCases: TestCase[];
}

/** Writes and checks the scripts of every approved test case, on the live site. Goes on when you leave the page. */
export function ScriptCheck({ projectId, requirementId, approved, testCases: all }: Props) {
  const client = useQueryClient();
  const canWrite = useCan('Playwright.create');
  const project = useQuery({ queryKey: keys.project(projectId), queryFn: () => getProject(projectId) });
  const isSafe = project.data?.is_safe_test_environment === true;
  const [isAsking, setIsAsking] = useState(false);

  const mutationKey = ['check-scripts', projectId, requirementId];
  const isChecking = useIsMutating({ mutationKey }) > 0;
  // The test cases of the last check, also after you come back to the page.
  const [checkedIds] = useMutationState({ filters: { mutationKey }, select: ({ state }) => state.variables as string[] }).slice(-1);
  const check = useMutation({
    mutationKey,
    mutationFn: (ids: string[]) =>
      withActivity({ projectId, area: testCaseArea(requirementId), task: `Checking ${ids.length} scripts` }, async (activityId) => {
        await validateScripts(projectId, ids, activityId);
        for (;;) {
          const fresh = await listTestCases(projectId);
          client.setQueryData(keys.testCases(projectId), fresh);
          if (validationProgress(ids, fresh).isDone) return;
          await wait(CHECK_POLL_MS);
        }
      }),
    onSuccess: (_, ids) => toast.success(`The scripts of ${ids.length} test ${ids.length === 1 ? 'case are' : 'cases are'} checked`),
  });

  const progress = checkedIds ? validationProgress(checkedIds, all) : null;
  const checked = checkedIds ? all.filter(({ id }) => checkedIds.includes(id)) : [];

  if (!canWrite) return null;
  return (
    <Card>
      <CardHeader>
        <CardTitle><h2>Scripts for all approved test cases</h2></CardTitle>
        <CardDescription>
          {isSafe
            ? 'The agents inspect the site, write a script for each approved test case, and run it until it passes.'
            : 'Turned off until this project is marked as a safe test environment in its settings, because the checks submit forms on the site.'}
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <div>
          <Button disabled={!isSafe || isChecking || !approved.length} onClick={() => setIsAsking(true)}>
            {isChecking ? <Spinner data-icon="inline-start" /> : <ShieldCheckIcon data-icon="inline-start" />}
            {isChecking ? 'Checking scripts' : `Write and check ${approved.length} ${approved.length === 1 ? 'script' : 'scripts'}`}
          </Button>
        </div>
        {progress && (
          <div role="status" className="flex flex-col gap-1">
            <p>{progress.isDone && !isChecking ? 'Finished' : 'Checked'} {progress.finished} of {progress.total}.</p>
            <ul className="flex flex-col gap-1 text-muted-foreground">
              {checked.map((testCase) => (
                <li key={testCase.id} className="break-words">
                  {testCase.title}: {VALIDATION[testCase.script_validation_status]?.label ?? testCase.script_validation_status}
                  {!isChecking && ` (${testCase.script_validation_attempts} ${testCase.script_validation_attempts === 1 ? 'attempt' : 'attempts'})`}
                  {!isChecking && testCase.script_validation_diagnostic && `: ${testCase.script_validation_diagnostic}`}
                </li>
              ))}
            </ul>
          </div>
        )}
        {check.error && <p role="alert" className="text-destructive">{check.error.message}</p>}
      </CardContent>
      <AlertDialog open={isAsking} onOpenChange={setIsAsking}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Run scripts on the site?</AlertDialogTitle>
            <AlertDialogDescription>
              This inspects the target site and runs scripts for {approved.length} approved test{' '}
              {approved.length === 1 ? 'case' : 'cases'}. Form submissions may change data on the site. Continue only if it is a safe test
              environment.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              onClick={() => {
                setIsAsking(false);
                check.mutate(approved.map(({ id }) => id));
              }}
            >
              Run them
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </Card>
  );
}

type Where = 'workspace' | 'backend';

/** Runs the selected test cases as a batch, after writing the scripts they lack. */
export function RunSelected({ projectId, requirementId, selectedIds }: { projectId: string; requirementId: string; selectedIds: string[] }) {
  const router = useRouter();
  const client = useQueryClient();
  const canRun = useCan('Executions.create');
  const canWrite = useCan('Playwright.create');
  const canOpenWorkspace = useCan('Playwright.view');
  const { cycle } = useReleaseChoice(projectId);
  const project = useQuery({ queryKey: keys.project(projectId), queryFn: () => getProject(projectId) });
  const testCases = useQuery({ queryKey: keys.testCases(projectId), queryFn: () => listTestCases(projectId) });
  const [written, setWritten] = useState<[number, number] | null>(null);

  const run = useMutation({
    mutationKey: ['run-selected', projectId],
    mutationFn: async ({ ids, where }: { ids: string[]; where: Where }) => {
      const testCases = client.getQueryData<TestCase[]>(keys.testCases(projectId)) ?? [];
      const framework = project.data?.framework ?? 'playwright';
      const count = await withActivity(
        { projectId, area: testCaseArea(requirementId), task: `Preparing ${ids.length} test cases` },
        (activityId) => writeMissingScripts(ids, testCases, (id) => generateScript(projectId, id, framework, activityId), (done, total) => setWritten([done, total])),
      );
      if (count) await client.invalidateQueries({ queryKey: keys.testCases(projectId) });
      if (where === 'workspace') return routes.workspace(projectId, { test_case_ids: ids, test_cycle_id: cycle?.id });
      const { batch_id } = await runBackendBatch(projectId, ids, cycle?.id ?? null);
      return routes.batch(projectId, batch_id);
    },
    onSuccess: (address) => router.push(address),
    onSettled: () => setWritten(null),
  });

  const { showBackend, showWorkspace, blocked } = runSelectedState(selectedIds, testCases.data ?? [], { canRun, canWrite, canOpenWorkspace });
  if (!showBackend) return null;
  const start = (where: Where) => run.mutate({ ids: selectedIds, where });
  const isBusy = run.isPending;
  const isOff = isBusy || !selectedIds.length || !!blocked;
  const reasonId = `run-selected-reason-${requirementId}`;
  const label = (where: Where, text: string) =>
    isBusy && run.variables?.where === where ? (written?.[1] ? `Writing scripts ${written[0]}/${written[1]}` : 'Starting') : text;

  return (
    <>
      {blocked && <p id={reasonId} className="basis-full text-right text-xs text-muted-foreground">{blocked}</p>}
      {showWorkspace && (
        <Button
          variant="outline" size="sm" disabled={isOff} onClick={() => start('workspace')} aria-describedby={blocked ? reasonId : undefined}
          title="Opens the selected test cases in the workspace, ready to run"
        >
          {isBusy && run.variables?.where === 'workspace' ? <Spinner data-icon="inline-start" /> : <PlayIcon data-icon="inline-start" />}
          {label('workspace', 'Run Selected Batch')}
        </Button>
      )}
      <Button
        variant="outline" size="sm" disabled={isOff} onClick={() => start('backend')} aria-describedby={blocked ? reasonId : undefined}
        title={cycle ? `Counts toward the cycle ${cycle.name}` : 'Runs on the backend, in no test cycle'}
      >
        {isBusy && run.variables?.where === 'backend' ? <Spinner data-icon="inline-start" /> : <ServerIcon data-icon="inline-start" />}
        {label('backend', 'Run Selected on Backend')}
      </Button>
    </>
  );
}
