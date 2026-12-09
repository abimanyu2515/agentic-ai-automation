'use client';

import { useState } from 'react';
import Link from 'next/link';
import { useQuery } from '@tanstack/react-query';
import { DownloadIcon, FileBarChartIcon, FileTextIcon } from 'lucide-react';
import { LoadError, PageHeader, PageLoading } from '@/components/page';
import { Button, buttonVariants } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from '@/components/ui/empty';
import { Field, FieldDescription, FieldLabel } from '@/components/ui/field';
import { Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { files, listSavedRuns } from '@/lib/api/executions';
import { listTestCases } from '@/lib/api/test-cases';
import type { Edge } from '@/lib/edge';
import { type ReportChoice, type ReportFilters, filterReports, refOptions, reportChoices, reportTotals } from '@/lib/executions';
import { keys } from '@/lib/query';
import { routes } from '@/lib/routes';
import { formatStarted } from '@/lib/run-status';
import { cn } from '@/lib/utils';

const ALL = '__all__';
const NO_FILTERS: ReportFilters = { us: '', tc: '', status: '' };
const STATUSES = [['passed', 'Passed'], ['failed', 'Failed'], ['error', 'Error'], ['skipped', 'Skipped']] as const;

function FilterSelect({ id, label, all, value, options, onChange }: {
  id: string; label: string; all: string; value: string; options: readonly (readonly [string, string])[]; onChange: (value: string) => void;
}) {
  const items = [{ value: ALL, label: all }, ...options.map(([v, l]) => ({ value: v, label: l }))];
  return (
    <Field>
      <FieldLabel htmlFor={id}>{label}</FieldLabel>
      <Select items={items} value={value || ALL} onValueChange={(next: string | null) => onChange(!next || next === ALL ? '' : next)}>
        <SelectTrigger id={id} className="w-full"><SelectValue /></SelectTrigger>
        <SelectContent>
          <SelectGroup>{items.map((item) => <SelectItem key={item.value} value={item.value}>{item.label}</SelectItem>)}</SelectGroup>
        </SelectContent>
      </Select>
    </Field>
  );
}

function Metric({ label, value, footer, edge }: { label: string; value: string; footer?: string; edge: Edge }) {
  return (
    <Card size="sm" edge={edge}>
      <CardContent className="flex flex-col gap-1">
        <span className="text-xs font-medium tracking-wide text-muted-foreground uppercase">{label}</span>
        <span className="font-mono text-2xl font-semibold">{value}</span>
        {footer && <span className="text-sm text-muted-foreground">{footer}</span>}
      </CardContent>
    </Card>
  );
}

const choiceLabel = (choice: ReportChoice, titleOf: (testCaseId: string) => string) => choice.kind === 'batch'
  ? `Batch, ${formatStarted(choice.at)}: ${choice.cases} test cases, ${choice.passed} passed`
  : `${formatStarted(choice.at)}: ${titleOf(choice.run.test_case_id)}, ${choice.run.status}`;

export function ReportsPage({ projectId }: { projectId: string }) {
  const runs = useQuery({ queryKey: keys.savedRuns(projectId), queryFn: () => listSavedRuns(projectId) });
  const testCases = useQuery({ queryKey: keys.testCases(projectId), queryFn: () => listTestCases(projectId) });
  const [filters, setFilters] = useState<ReportFilters>(NO_FILTERS);
  const [chosenId, setChosenId] = useState<string | null>(null);

  const refOf = (testCaseId: string) => testCases.data?.find(({ id }) => id === testCaseId)?.test_case_ref_id ?? null;
  const titleOf = (testCaseId: string) => testCases.data?.find(({ id }) => id === testCaseId)?.title ?? 'Test case';
  const all = runs.data ?? [];
  const shown = filterReports(all, filters, refOf);
  const totals = reportTotals(shown);
  const choices = reportChoices(shown);
  const chosen = choices.find(({ id }) => id === chosenId) ?? choices[0] ?? null;
  const refs = refOptions(all, refOf);
  const isFiltered = filters.us || filters.tc || filters.status;

  return (
    <div className="flex flex-col gap-6">
      <PageHeader title="Reports" description="Results of the saved runs, and their reports as HTML, PDF, and JUnit XML." />
      {runs.isPending && <PageLoading />}
      {runs.error && <LoadError what="The runs" error={runs.error} onRetry={() => void runs.refetch()} />}
      {runs.data && !all.length && (
        <Empty className="border">
          <EmptyHeader>
            <EmptyMedia variant="icon"><FileBarChartIcon /></EmptyMedia>
            <EmptyTitle><h2>No reports yet</h2></EmptyTitle>
            <EmptyDescription>Run some test cases first, and their reports show here.</EmptyDescription>
          </EmptyHeader>
        </Empty>
      )}
      {all.length > 0 && (
        <>
          <Card>
            <CardHeader><CardTitle><h2>Filter</h2></CardTitle></CardHeader>
            <CardContent className="flex flex-col gap-3">
              <div className="grid items-end gap-4 md:grid-cols-[1fr_1fr_1fr_auto]">
                <FilterSelect id="report-us" label="User story" all="All user stories" value={filters.us} options={refs.us.map((us) => [us, us])} onChange={(us) => setFilters({ ...filters, us })} />
                <FilterSelect id="report-tc" label="Test case" all="All test cases" value={filters.tc} options={refs.tc.map((tc) => [tc, tc])} onChange={(tc) => setFilters({ ...filters, tc })} />
                <FilterSelect id="report-status" label="Status" all="All statuses" value={filters.status} options={STATUSES} onChange={(status) => setFilters({ ...filters, status })} />
                <Button variant="outline" disabled={!isFiltered} onClick={() => setFilters(NO_FILTERS)}>Clear</Button>
              </div>
              {isFiltered && <p role="status" className="text-sm text-muted-foreground">{shown.length} of {all.length} runs match.</p>}
            </CardContent>
          </Card>

          {!shown.length ? (
            <p className="text-muted-foreground">No run matches these filters. Change or clear them.</p>
          ) : (
            <>
              <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
                <Metric label="Passed of all runs" value={`${totals.passed} / ${totals.total}`} footer={`${totals.passRate}% passed`} edge="success" />
                <Metric label="Failed runs" value={String(totals.failed)} edge="destructive" />
                <Metric label="Errors and skipped" value={String(totals.blocked)} edge="warning" />
                <Metric label="Average duration" value={`${totals.averageSeconds.toFixed(2)}s`} edge="primary" />
              </div>
              <Card>
                <CardHeader>
                  <CardTitle><h2>Export a report</h2></CardTitle>
                  <CardDescription>A batch has one HTML report. PDF and JUnit XML are made per run.</CardDescription>
                </CardHeader>
                <CardContent className="flex flex-col gap-4">
                  <Field className="max-w-xl">
                    <FieldLabel htmlFor="report-run">Run</FieldLabel>
                    <Select
                      items={choices.map((choice) => ({ value: choice.id, label: choiceLabel(choice, titleOf) }))}
                      value={chosen?.id ?? null} onValueChange={(value: string | null) => setChosenId(value)}
                    >
                      <SelectTrigger id="report-run" className="w-full"><SelectValue /></SelectTrigger>
                      <SelectContent>
                        <SelectGroup>
                          {choices.map((choice) => <SelectItem key={choice.id} value={choice.id}>{choiceLabel(choice, titleOf)}</SelectItem>)}
                        </SelectGroup>
                      </SelectContent>
                    </Select>
                    {chosen?.kind === 'batch' && <FieldDescription>PDF and JUnit XML are not made for a batch. Open its HTML report.</FieldDescription>}
                  </Field>
                  {chosen && (
                    <div className="flex flex-wrap gap-2">
                      <Link
                        href={chosen.kind === 'batch' ? routes.batchReport(projectId, chosen.id) : routes.executionReport(projectId, chosen.id)}
                        className={cn(buttonVariants())}
                      >
                        <FileTextIcon data-icon="inline-start" />View the HTML report
                      </Link>
                      {chosen.kind === 'run' && (
                        <>
                          <a href={files.runPdf(projectId, chosen.id)} download className={cn(buttonVariants({ variant: 'outline' }))}>
                            <DownloadIcon data-icon="inline-start" />Download PDF
                          </a>
                          <a href={files.runJunit(projectId, chosen.id)} download className={cn(buttonVariants({ variant: 'outline' }))}>
                            <DownloadIcon data-icon="inline-start" />Download JUnit XML
                          </a>
                        </>
                      )}
                    </div>
                  )}
                </CardContent>
              </Card>
            </>
          )}
        </>
      )}
    </div>
  );
}
