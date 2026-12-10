'use client';

import Link from 'next/link';
import { useIsMutating, useMutation, useMutationState, useQueryClient } from '@tanstack/react-query';
import { DownloadIcon, FileTextIcon, SparklesIcon } from 'lucide-react';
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
import { generateTestDataCases } from '@/lib/api/test-data';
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
        description={`Generate and save a ${TEST_DATA_ROWS} row test data set and its test cases. A person approves them in Test Cases before their scripts are written and run.`}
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
            <div className="ml-auto flex flex-wrap items-start justify-end gap-4">
              {canCreate && <GenerateTestData key={requirement.id} projectId={projectId} requirement={requirement} />}
              <AgentActivity projectId={projectId} area={testDataArea(requirement.id)} />
            </div>
          </div>
          <LastResult key={requirement.id} projectId={projectId} requirement={requirement} />
        </>
      )}
    </div>
  );
}

/**
 * Goes on when you leave the page (AC-16), one at a time per requirement. The test
 * cases wait for review, so nothing runs from here (spec 0015, AC-10).
 */
function GenerateTestData({ projectId, requirement }: { projectId: string; requirement: Requirement }) {
  const client = useQueryClient();
  const mutationKey = mutationKeyOf(projectId, requirement.id);
  const isGenerating = useIsMutating({ mutationKey }) > 0;
  const generate = useMutation({
    mutationKey,
    mutationFn: async () => summarizeTestData(await withActivity(
      { projectId, area: testDataArea(requirement.id), task: `Generating ${TEST_DATA_ROWS} test data rows and test cases` },
      (activityId) => generateTestDataCases(projectId, requirement.id, activityId),
    )),
    onSuccess: ({ waiting }) => {
      toast.success(`${TEST_DATA_ROWS} test cases saved for ${requirement.title}${waiting ? `, ${waiting} waiting for review` : ''}`);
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

  return (
    <Button disabled={isGenerating} onClick={() => generate.mutate()}>
      {isGenerating ? <Spinner data-icon="inline-start" /> : <SparklesIcon data-icon="inline-start" />}
      {isGenerating ? 'Generating test data and cases' : 'Run TestDataAgent'}
    </Button>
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
          <Spinner />The agent is generating and saving {TEST_DATA_ROWS} test data rows and their test cases.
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
  return last.data ? <Result projectId={projectId} summary={last.data} requirementId={requirement.id} /> : null;
}

function Result({ projectId, summary, requirementId }: { projectId: string; summary: TestDataSummary; requirementId: string }) {
  const { columns, rows, csv, positive, negative, boundary, assumptions, waiting } = summary;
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
        <CardTitle><h2>Generated and saved {rows.length} test data rows and their test cases</h2></CardTitle>
        <CardDescription className="flex flex-wrap items-center gap-2">
          <Badge variant="success">Positive {positive}</Badge>
          <Badge variant="destructive">Negative {negative}</Badge>
          <Badge variant="warning">Boundary {boundary}</Badge>
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        {waiting > 0 && (
          <p>
            {waiting} of the test cases {waiting === 1 ? 'waits' : 'wait'} for review. They run only after a person approves them.{' '}
            <Link href={routes.testCases(projectId, { requirement: requirementId })} className="text-primary underline-offset-4 hover:underline">
              Review them in Test Cases
            </Link>
          </p>
        )}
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
