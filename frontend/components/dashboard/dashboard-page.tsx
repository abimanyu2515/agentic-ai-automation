'use client';

import { type ReactNode, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { CheckIcon, CircleDotIcon, CircleIcon } from 'lucide-react';
import { LoadError, PageHeader, PageLoading } from '@/components/page';
import { ScanPanel } from '@/components/scans/scan-panels';
import { Badge } from '@/components/ui/badge';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { ApiError } from '@/lib/api/client';
import { type DashboardMetrics, type DashboardScope, getAllMetrics, getProjectMetrics } from '@/lib/api/dashboard';
import { listSavedRuns } from '@/lib/api/executions';
import { getProject } from '@/lib/api/projects';
import { listRequirements } from '@/lib/api/requirements';
import { listScenarios } from '@/lib/api/scenarios';
import { listTestCases } from '@/lib/api/test-cases';
import { STEP_LOOK, domainRows, failRatio, formatSeconds, scopeChoice, trendRows, workflowSteps } from '@/lib/dashboard';
import type { Edge } from '@/lib/edge';
import { keys } from '@/lib/query';
import { useReleaseChoice } from '@/lib/use-project';
import { cn } from '@/lib/utils';
import { DomainChart, PartsChart, TrendChart } from './charts';

const SCOPES: { scope: DashboardScope; label: string }[] = [
  { scope: 'project', label: 'Project overview' },
  { scope: 'release', label: 'Release' },
  { scope: 'cycle', label: 'Test cycle' },
];

/** The dashboard of one project, narrowed to the release or cycle chosen in the top bar (spec 0014, task 10). */
export function ProjectDashboard({ projectId }: { projectId: string }) {
  const [tab, setTab] = useState<DashboardScope>('project');
  const project = useQuery({ queryKey: keys.project(projectId), queryFn: () => getProject(projectId) });
  const { release, cycle } = useReleaseChoice(projectId);
  const choice = scopeChoice(tab, release, cycle);
  const metrics = useQuery({
    queryKey: keys.dashboard(projectId, choice.scope, choice.id),
    queryFn: () => getProjectMetrics(projectId, choice.scope, choice.id),
    placeholderData: (previous) => previous,
  });

  return (
    <div className="flex flex-col gap-6">
      <PageHeader title="QA testing dashboard" description={<>{project.data?.name ?? 'Project'} · {choice.label}</>}>
        <LastRun metrics={metrics.data} />
      </PageHeader>
      <div role="group" aria-label="Dashboard scope" className="flex flex-wrap gap-1 border-b">
        {SCOPES.map(({ scope, label }) => (
          <button
            key={scope} type="button" aria-pressed={tab === scope} onClick={() => setTab(scope)}
            className={cn(
              '-mb-px border-b-2 px-4 py-2 text-sm font-medium outline-none focus-visible:ring-3 focus-visible:ring-ring/50',
              tab === scope ? 'border-primary text-foreground' : 'border-transparent text-muted-foreground hover:text-foreground',
            )}
          >
            {label}{scope === 'release' && release ? `: ${release.name}` : ''}{scope === 'cycle' && cycle ? `: ${cycle.name}` : ''}
          </button>
        ))}
      </div>
      <Metrics query={metrics} projectName={project.data?.name ?? ''}>
        <WorkflowProgress projectId={projectId} />
      </Metrics>
      {project.data && (
        <div className="grid gap-6 xl:grid-cols-2">
          <ScanPanel kind="accessibility" project={project.data} />
          <ScanPanel kind="visual" project={project.data} />
        </div>
      )}
    </div>
  );
}

/** Every project the user may open, together. Superadmin and Admin only. */
export function AllProjectsDashboard() {
  const metrics = useQuery({ queryKey: keys.allDashboard, queryFn: getAllMetrics });
  return (
    <div className="flex flex-col gap-6">
      <PageHeader title="QA testing dashboard" description="All projects, combined">
        <LastRun metrics={metrics.data} />
      </PageHeader>
      <Metrics query={metrics} projectName="All projects (combined)" />
    </div>
  );
}

function LastRun({ metrics }: { metrics: DashboardMetrics | undefined }) {
  if (!metrics) return null;
  const last = metrics.recentExecutions[0];
  return (
    <p className="text-sm text-muted-foreground">
      Last execution: <span className="font-mono font-medium text-foreground">{last ? last.executed_at : 'No executions'}</span>
    </p>
  );
}

function Metrics({ query, projectName, children }: {
  query: { data?: DashboardMetrics; error: Error | null; isPending: boolean; refetch: () => unknown };
  projectName: string;
  children?: ReactNode;
}) {
  const data = query.data;
  if (!data && query.isPending) return <PageLoading />;
  if (!data) return <LoadError what="The dashboard" error={query.error!} onRetry={() => void query.refetch()} />;
  const hasRuns = data.totalExecutions > 0;
  const hasCases = !data.isEmpty && data.totalTestCases > 0;

  return (
    <>
      <ul aria-label="Key numbers" className="grid grid-cols-2 gap-4 md:grid-cols-4 2xl:grid-cols-7">
        <Metric label="Requirements" value={data.totalReqs} note="Uploaded and written" edge="primary" />
        <Metric label="Scenarios" value={data.totalScenarios} note="Generated" edge="primary" />
        <Metric label="Test cases" value={data.totalTestCases} note="Generated" edge="primary" />
        <Metric label="Executions" value={data.totalExecutions} note="Runs" edge="teal" />
        <Metric label="Pass rate" value={data.passRatio} note="Latest run per test case" edge="success" />
        <Metric label="Fail rate" value={failRatio(data)} note="Latest run per test case" edge={hasRuns ? 'destructive' : 'teal'} />
        <Metric label="Execution coverage" value={data.coveragePct} note={`UI ${data.uiCount} · API ${data.apiCount} · Manual ${data.manualCount}`} edge="teal" />
      </ul>

      <div className="grid gap-6 lg:grid-cols-2">
        <ChartCard title="Execution status" description="Test cases by their latest run">
          <PartsChart
            empty="No executions yet. Create a release and a test cycle to begin."
            slices={[
              { key: 'passed', label: 'Passed', value: hasCases ? data.passedCount : 0, color: 'var(--success)' },
              { key: 'failed', label: 'Failed', value: hasCases ? data.failedCount : 0, color: 'var(--destructive)' },
              { key: 'yet', label: 'Yet to execute', value: hasCases ? data.yetToExecuteCount : 0, color: 'var(--muted-foreground)' },
            ]}
          />
        </ChartCard>
        <Card>
          <CardHeader><CardTitle><h2>Execution summary</h2></CardTitle></CardHeader>
          <CardContent>
            <Table>
              <caption className="sr-only">Execution summary</caption>
              <TableBody>
                <SummaryRow label="Project">{<span className="font-semibold">{projectName}</span>}</SummaryRow>
                <SummaryRow label="Requirements">{data.totalReqs}</SummaryRow>
                <SummaryRow label="Scenarios">{data.totalScenarios}</SummaryRow>
                <SummaryRow label="Test cases">{data.totalTestCases}</SummaryRow>
                <SummaryRow label="Executed">{data.totalExecutions}</SummaryRow>
                <SummaryRow label="Passed">{data.passedCount}</SummaryRow>
                <SummaryRow label="Failed">{data.failedCount}</SummaryRow>
                <SummaryRow label="Yet to execute">{data.yetToExecuteCount}</SummaryRow>
                <SummaryRow label="Pass rate"><Badge variant="success">{data.passRatio}</Badge></SummaryRow>
              </TableBody>
            </Table>
          </CardContent>
        </Card>
      </div>

      <div className="grid gap-6 lg:grid-cols-5">
        <div className="lg:col-span-3">
          <ChartCard title="Execution trend" description="Passed and failed runs, the last seven days with runs">
            <TrendChart rows={trendRows(data)} />
          </ChartCard>
        </div>
        <div className="lg:col-span-2">
          <ChartCard title="Scenario approval" description="Scenarios by decision">
            <PartsChart
              empty="No scenarios generated yet."
              slices={[
                { key: 'approved', label: 'Approved', value: data.approvedCount, color: 'var(--success)' },
                { key: 'rejected', label: 'Rejected', value: data.rejectedCount, color: 'var(--destructive)' },
                { key: 'pending', label: 'Pending', value: data.pendingCount, color: 'var(--warning)' },
              ]}
            />
          </ChartCard>
        </div>
      </div>

      <div className={cn('grid gap-6', children ? 'lg:grid-cols-2' : '')}>
        <RecentExecutions data={data} />
        {children}
      </div>

      <div className="grid gap-6 lg:grid-cols-3">
        <ChartCard title="Requirement distribution" description="Requirements per business domain">
          <DomainChart rows={domainRows(data)} />
        </ChartCard>
        <ChartCard title="Test case priority" description="Test cases by priority">
          <PartsChart
            empty="No test cases yet."
            slices={[
              { key: 'high', label: 'High', value: data.totalTestCases ? data.priorityHighCount : 0, color: 'var(--chart-1)' },
              { key: 'medium', label: 'Medium', value: data.totalTestCases ? data.priorityMediumCount : 0, color: 'var(--chart-2)' },
              { key: 'low', label: 'Low', value: data.totalTestCases ? data.priorityLowCount : 0, color: 'var(--chart-3)' },
            ]}
          />
        </ChartCard>
        <ChartCard title="Defect status" description="From the latest runs and their retests">
          <PartsChart
            empty="No defects yet."
            slices={[
              { key: 'open', label: 'Open', value: data.defectOpenCount, color: 'var(--destructive)' },
              { key: 'resolved', label: 'Resolved', value: data.defectResolvedCount, color: 'var(--success)' },
              { key: 'retest', label: 'Retest pending', value: data.defectRetestCount, color: 'var(--warning)' },
              { key: 'closed', label: 'Closed', value: data.defectClosedCount, color: 'var(--muted-foreground)' },
            ]}
          />
        </ChartCard>
      </div>
    </>
  );
}

function Metric({ label, value, note, edge }: { label: string; value: number | string; note: string; edge: Edge }) {
  return (
    <li>
      <Card size="sm" edge={edge} className="h-full">
        <CardContent className="flex flex-col gap-1">
          <span className="text-xs font-medium tracking-wide text-muted-foreground uppercase">{label}</span>
          <span className="font-mono text-2xl font-semibold tabular-nums">{value}</span>
          <span className="text-xs text-muted-foreground">{note}</span>
        </CardContent>
      </Card>
    </li>
  );
}

function ChartCard({ title, description, children }: { title: string; description: string; children: ReactNode }) {
  return (
    <Card className="h-full">
      <CardHeader>
        <CardTitle><h2>{title}</h2></CardTitle>
        <CardDescription>{description}</CardDescription>
      </CardHeader>
      <CardContent>{children}</CardContent>
    </Card>
  );
}

function SummaryRow({ label, children }: { label: string; children: ReactNode }) {
  return (
    <TableRow>
      <TableHead scope="row" className="font-normal text-muted-foreground">{label}</TableHead>
      <TableCell className="text-right font-mono font-medium">{children}</TableCell>
    </TableRow>
  );
}

function RecentExecutions({ data }: { data: DashboardMetrics }) {
  return (
    <Card>
      <CardHeader><CardTitle><h2>Recent executions</h2></CardTitle></CardHeader>
      <CardContent>
        {data.recentExecutions.length ? (
          <div className="overflow-x-auto">
            <Table>
              <caption className="sr-only">The five latest runs, newest first</caption>
              <TableHeader>
                <TableRow>
                  <TableHead>Test case</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead className="text-right">Duration</TableHead>
                  <TableHead className="text-right">Time</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {data.recentExecutions.map((run) => {
                  const isPassed = run.status === 'passed';
                  return (
                    <TableRow key={run.id} edge={isPassed ? 'success' : 'destructive'}>
                      <TableCell className="max-w-64 whitespace-normal">
                        <span className="font-mono text-xs text-muted-foreground">{run.tcCustomId}</span> {run.tcName}
                      </TableCell>
                      <TableCell><Badge variant={isPassed ? 'success' : 'destructive'}>{run.status}</Badge></TableCell>
                      <TableCell className="text-right font-mono text-xs">{formatSeconds(run.duration_seconds)}</TableCell>
                      <TableCell className="text-right font-mono text-xs">{run.executed_at}</TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          </div>
        ) : (
          <p className="text-sm text-muted-foreground">No executions yet. Choose a release and a test cycle, then run test cases.</p>
        )}
      </CardContent>
    </Card>
  );
}

/** A list the role may not read counts as empty, as in the old dashboard. */
function countOf<T>(query: { data?: T[]; error: Error | null }): T[] | null {
  if (query.data) return query.data;
  return query.error instanceof ApiError && query.error.status === 403 ? [] : null;
}

/** The seven steps from requirement to report, from the whole project's lists. */
function WorkflowProgress({ projectId }: { projectId: string }) {
  const requirements = useQuery({ queryKey: keys.requirements(projectId), queryFn: () => listRequirements(projectId) });
  const scenarios = useQuery({ queryKey: keys.scenarios(projectId), queryFn: () => listScenarios(projectId) });
  const testCases = useQuery({ queryKey: keys.testCases(projectId), queryFn: () => listTestCases(projectId) });
  const runs = useQuery({ queryKey: keys.savedRuns(projectId), queryFn: () => listSavedRuns(projectId) });
  const lists = [countOf(requirements), countOf(scenarios), countOf(testCases), countOf(runs)] as const;
  const [requirementList, scenarioList, testCaseList, runList] = lists;
  const isReady = lists.every((list) => list !== null);

  return (
    <Card>
      <CardHeader>
        <CardTitle><h2>Workflow progress</h2></CardTitle>
        <CardDescription>The whole project, step by step</CardDescription>
      </CardHeader>
      <CardContent>
        {!isReady ? <p className="text-sm text-muted-foreground">{[requirements, scenarios, testCases, runs].some((query) => query.isPending) ? 'Loading…' : 'The workflow could not be loaded.'}</p> : (
          <ol className="flex flex-col gap-3">
            {workflowSteps({
              requirements: requirementList!.length,
              scenarios: scenarioList!.length,
              hasApprovedScenario: scenarioList!.some((scenario) => scenario.approved),
              testCases: testCaseList!.length,
              hasScript: testCaseList!.some((testCase) => Boolean(testCase.playwright_script?.trim())),
              executions: runList!.length,
            }).map(({ label, state }) => {
              const look = STEP_LOOK[state];
              const Icon = state === 'completed' ? CheckIcon : state === 'active' ? CircleDotIcon : CircleIcon;
              return (
                <li key={label} className="flex items-center justify-between gap-3">
                  <span className="flex items-center gap-2 text-sm">
                    <Icon aria-hidden className={cn('size-4', state === 'completed' ? 'text-success' : state === 'active' ? 'text-warning' : 'text-muted-foreground')} />
                    {label}
                  </span>
                  <Badge variant={look.badge}>{look.text}</Badge>
                </li>
              );
            })}
          </ol>
        )}
      </CardContent>
    </Card>
  );
}

