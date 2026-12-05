'use client';

import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useIsMutating, useMutation, useMutationState, useQueryClient } from '@tanstack/react-query';
import { DownloadIcon, FileTextIcon, PlayIcon, SparklesIcon } from 'lucide-react';
import { toast } from 'sonner';
import { AgentActivity } from '@/components/agent-activity';
import { LoadError, PageHeader, PageLoading } from '@/components/page';
import { RequirementPicker } from '@/components/requirements/requirement-picker';
import { useCan } from '@/components/shell/providers';
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
import { Badge } from '@/components/ui/badge';
import { Button, buttonVariants } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Empty, EmptyContent, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from '@/components/ui/empty';
import { Spinner } from '@/components/ui/spinner';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { withActivity } from '@/lib/activity';
import type { Requirement } from '@/lib/api/requirements';
import { generateTestDataCases, generateTestDataWithScripts } from '@/lib/api/test-data';
import { offerRun } from '@/lib/auto-run';
import { useReleaseChoice } from '@/lib/use-project';
import { keys } from '@/lib/query';
import { routes } from '@/lib/routes';
import { TEST_DATA_ROWS, type TestDataSummary, cellText, summarizeTestData } from '@/lib/test-data';
import { useRequirementChoice } from '@/lib/use-requirement';
import { cn } from '@/lib/utils';

/** The agent activity of one requirement on this page. */
const testDataArea = (requirementId: string) => `test-data/${requirementId}`;
const mutationKeyOf = (projectId: string, requirementId: string) => ['generate-test-data-cases', projectId, requirementId];

export function TestDataPage({ projectId }: { projectId: string }) {
  const canCreate = useCan('TestCases.create');
  const { isPending, error, retry, choices, requirement, choose } = useRequirementChoice(projectId);

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="TestDataAgent"
        description={`Generate and save a ${TEST_DATA_ROWS} row test data set and its approved test cases. Write the scripts and run them from Test Cases.`}
      >
        <Link href={routes.testCases(projectId, { requirement: requirement?.id })} className={cn(buttonVariants({ variant: 'outline' }))}>
          Open test cases
        </Link>
      </PageHeader>

      {error && <LoadError what="The requirements" error={error} onRetry={retry} />}
      {!error && isPending && <PageLoading />}
      {!error && !isPending && !requirement && (
        <Empty className="border">
          <EmptyHeader>
            <EmptyMedia variant="icon"><FileTextIcon /></EmptyMedia>
            <EmptyTitle><h2>No requirements in this release</h2></EmptyTitle>
            <EmptyDescription>Test data is generated from a requirement.</EmptyDescription>
          </EmptyHeader>
          <EmptyContent><Link href={routes.requirements(projectId)} className={cn(buttonVariants())}>Open requirements</Link></EmptyContent>
        </Empty>
      )}
      {requirement && (
        <>
          <div className="flex flex-wrap items-center justify-between gap-4">
            <RequirementPicker requirements={choices} chosen={requirement} onChoose={choose} placeholder="Choose a requirement" />
            {canCreate && <GenerateTestData key={requirement.id} projectId={projectId} requirement={requirement} />}
          </div>
          <AgentActivity projectId={projectId} area={testDataArea(requirement.id)} />
          <LastResult key={requirement.id} projectId={projectId} requirement={requirement} />
        </>
      )}
    </div>
  );
}

/**
 * Goes on when you leave the page (AC-16), one at a time per requirement. With
 * `run`, the scripts are written too, and the workspace opens with an offer to
 * run them that lives in memory only (spec 0014, Auto run).
 */
function GenerateTestData({ projectId, requirement }: { projectId: string; requirement: Requirement }) {
  const client = useQueryClient();
  const router = useRouter();
  const { cycle } = useReleaseChoice(projectId);
  const canExecute = useCan('Executions.create');
  const canOpenWorkspace = useCan('Playwright.view');
  const canRun = canExecute && canOpenWorkspace;
  const mutationKey = mutationKeyOf(projectId, requirement.id);
  const isGenerating = useIsMutating({ mutationKey }) > 0;
  const generate = useMutation({
    mutationKey,
    mutationFn: async ({ run }: { run: boolean; cycleId: string | null }) => {
      const result = await withActivity(
        {
          projectId,
          area: testDataArea(requirement.id),
          task: run
            ? `Generating ${TEST_DATA_ROWS} test data rows, test cases, and scripts`
            : `Generating ${TEST_DATA_ROWS} test data rows and test cases`,
        },
        (activityId) => (run ? generateTestDataWithScripts : generateTestDataCases)(projectId, requirement.id, activityId),
      );
      return { ...summarizeTestData(result), testCaseIds: result.test_case_ids };
    },
    onSuccess: ({ testCaseIds }, { run, cycleId }) => {
      if (!run) {
        toast.success(`${TEST_DATA_ROWS} test data rows and test cases saved for ${requirement.title}`);
        return;
      }
      offerRun(projectId, testCaseIds);
      const address = routes.workspace(projectId, { test_case_ids: testCaseIds, test_cycle_id: cycleId });
      // Shown when you left the page meanwhile, so it never pulls you away.
      toast.success(`${TEST_DATA_ROWS} test cases and scripts are ready for ${requirement.title}`, {
        action: { label: 'Open workspace', onClick: () => router.push(address) },
      });
    },
    // The agent adds scenarios and test cases, and a failed run may have saved some.
    onSettled: () => Promise.all([
      client.invalidateQueries({ queryKey: keys.scenarios(projectId) }),
      client.invalidateQueries({ queryKey: keys.testCases(projectId) }),
    ]),
    // The result card shows the error, so no toast as well.
    meta: { ownsErrors: true },
    // The card below reads the newest run, so it stays until the app closes.
    gcTime: Infinity,
  });

  const start = (run: boolean) => {
    const cycleId = cycle?.id ?? null;
    generate.mutate({ run, cycleId }, {
      // Only while this page is still open: then the workspace opens at once.
      onSuccess: ({ testCaseIds }) => {
        if (run) router.push(routes.workspace(projectId, { test_case_ids: testCaseIds, test_cycle_id: cycleId }));
      },
    });
  };

  return (
    <div className="flex flex-wrap items-center gap-2">
      {canRun && (
        <Button variant="outline" disabled={isGenerating} onClick={() => start(true)}>
          <PlayIcon data-icon="inline-start" />Generate test data and run
        </Button>
      )}
      <Button disabled={isGenerating} onClick={() => start(false)}>
        {isGenerating ? <Spinner data-icon="inline-start" /> : <SparklesIcon data-icon="inline-start" />}
        {isGenerating ? 'Generating test data and cases' : 'Run TestDataAgent'}
      </Button>
    </div>
  );
}

/** The newest run for this requirement, kept while the app is open, as the old view showed it. */
function LastResult({ projectId, requirement }: { projectId: string; requirement: Requirement }) {
  const last = useMutationState({
    filters: { mutationKey: mutationKeyOf(projectId, requirement.id) },
    select: ({ state }) => ({ status: state.status, data: state.data as TestDataSummary | undefined, error: state.error }),
  }).at(-1);

  if (!last) return null;
  if (last.status === 'pending') {
    return (
      <Card>
        <CardContent className="flex items-center gap-3 text-muted-foreground" role="status">
          <Spinner />The agent is generating and saving {TEST_DATA_ROWS} test data rows and approved test cases.
        </CardContent>
      </Card>
    );
  }
  if (last.status === 'error') {
    return (
      <Alert variant="destructive">
        <AlertTitle>TestDataAgent failed</AlertTitle>
        <AlertDescription>{last.error?.message ?? 'The request failed.'}</AlertDescription>
      </Alert>
    );
  }
  return last.data ? <Result summary={last.data} requirementId={requirement.id} /> : null;
}

function Result({ summary, requirementId }: { summary: TestDataSummary; requirementId: string }) {
  const { columns, rows, csv, positive, negative, boundary, assumptions } = summary;
  const download = () => {
    const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8' }));
    const link = document.createElement('a');
    link.href = url;
    link.download = `test-data-${requirementId}.csv`;
    link.click();
    URL.revokeObjectURL(url);
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle><h2>Generated and saved {rows.length} test data rows and approved test cases</h2></CardTitle>
        <CardDescription className="flex flex-wrap items-center gap-2">
          <Badge variant="success">Positive {positive}</Badge>
          <Badge variant="destructive">Negative {negative}</Badge>
          <Badge variant="warning">Boundary {boundary}</Badge>
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        {assumptions.length > 0 && <p className="text-muted-foreground">{assumptions.join(' ')}</p>}
        <div>
          <Button variant="outline" size="sm" disabled={!csv} onClick={download}>
            <DownloadIcon data-icon="inline-start" />Download generated CSV
          </Button>
        </div>
        {/* Scrolls inside itself, so it needs the keyboard focus (AC-21). */}
        <div
          tabIndex={0} role="region" aria-label="Generated test data"
          className="max-h-96 overflow-auto rounded-lg border outline-none focus-visible:ring-2 focus-visible:ring-ring"
        >
          <Table>
            <TableHeader>
              <TableRow>{columns.map((column) => <TableHead key={column}>{column}</TableHead>)}</TableRow>
            </TableHeader>
            <TableBody>
              {rows.map((row, index) => (
                <TableRow key={index}>
                  {columns.map((column) => <TableCell key={column}>{cellText(row[column])}</TableCell>)}
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      </CardContent>
    </Card>
  );
}
