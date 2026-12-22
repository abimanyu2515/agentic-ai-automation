'use client';

import { type ComponentType, type ReactNode, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { CheckIcon, CircleDotIcon, CircleIcon, FileTextIcon, FlaskConicalIcon, ListChecksIcon } from 'lucide-react';
import { LoadError, PageHeader, PageLoading } from '@/components/page';
import { ScanPanel } from '@/components/scans/scan-panels';
import { Badge } from '@/components/ui/badge';
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { ApiError } from '@/lib/api/client';
import { type DashboardMetrics, type DashboardScope, getAllMetrics, getProjectMetrics } from '@/lib/api/dashboard';
import { listSavedRuns } from '@/lib/api/executions';
import { getProject } from '@/lib/api/projects';
import { listRequirements } from '@/lib/api/requirements';
import { listScenarios } from '@/lib/api/scenarios';
import { listTestCases } from '@/lib/api/test-cases';
import { STEP_LOOK, domainRows, failRatio, formatSeconds, percentOf, scopeChoice, trendRows, workflowSteps } from '@/lib/dashboard';
import { keys } from '@/lib/query';
import { useReleaseChoice } from '@/lib/use-project';
import { cn } from '@/lib/utils';
import { ActivityFeed } from './activity-feed';
import { DomainChart, ProgressRows, RingGauge, type Slice, TrendChart } from './charts';

// The dashboard in the look of docs/specs/nextjs-frontend/design/des_3.png:
// a colored summary card, icon tiles, a trend line, bars, a gauge, progress
// lists and soft status pills. Both themes take their colors from the tokens.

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
    <div className="dash-neon flex flex-col gap-6">
      <PageHeader title="QA Testing Dashboard" description={<>{project.data?.name ?? 'Project'} · {choice.label}</>}>
        <LastRun metrics={metrics.data} />
      </PageHeader>
      <div role="group" aria-label="Dashboard scope" className="flex w-fit max-w-full flex-wrap gap-1 rounded-full border bg-muted p-1">
        {SCOPES.map(({ scope, label }) => (
          <button
            key={scope} type="button" aria-pressed={tab === scope} onClick={() => setTab(scope)}
            className={cn(
              'rounded-full px-4 py-1.5 text-sm font-medium transition-colors outline-none focus-visible:ring-3 focus-visible:ring-ring/50',
              tab === scope ? 'bg-card text-foreground shadow-sm' : 'text-muted-foreground hover:text-foreground',
            )}
          >
            {label}{scope === 'release' && release ? `: ${release.name}` : ''}{scope === 'cycle' && cycle ? `: ${cycle.name}` : ''}
          </button>
        ))}
      </div>
      <Metrics query={metrics} projectName={project.data?.name ?? ''}>
        <WorkflowProgress projectId={projectId} />
      </Metrics>
      {/* Its own full width row; the release and cycle tabs never narrow it. */}
      <ActivityFeed projectId={projectId} />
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
    <div className="dash-neon flex flex-col gap-6">
      <PageHeader title="QA Testing Dashboard" description="All projects, combined">
        <LastRun metrics={metrics.data} />
      </PageHeader>
      <Metrics query={metrics} projectName="All projects (combined)" beside={<ActivityFeed />} />
    </div>
  );
}

function LastRun({ metrics }: { metrics: DashboardMetrics | undefined }) {
  if (!metrics) return null;
  const last = metrics.recentExecutions[0];
  return (
    <p className="rounded-full border bg-card px-4 py-1.5 text-sm text-muted-foreground shadow-sm dark:shadow-none">
      Last execution: <span className="font-mono font-medium text-foreground">{last ? last.executed_at : 'No executions'}</span>
    </p>
  );
}

function Metrics({ query, projectName, beside, children }: {
  query: { data?: DashboardMetrics; error: Error | null; isPending: boolean; refetch: () => unknown };
  projectName: string;
  /** A card that takes the half row beside Recent executions; the execution summary then moves below them. */
  beside?: ReactNode;
  children?: ReactNode;
}) {
  const data = query.data;
  if (!data && query.isPending) return <PageLoading />;
  if (!data) return <LoadError what="The dashboard" error={query.error!} onRetry={() => void query.refetch()} />;
  const hasCases = !data.isEmpty && data.totalTestCases > 0;
  const trend = trendRows(data);
  const best = trend.reduce<(typeof trend)[number] | null>((top, row) => (row.passed > (top?.passed ?? 0) ? row : top), null);
  const passedShare = hasCases ? Math.round((data.passedCount / data.totalTestCases) * 100) : 0;

  return (
    <>
      <ul aria-label="Key numbers" className="grid grid-cols-1 gap-4 sm:grid-cols-3 xl:grid-cols-5">
        <SummaryHero data={data} />
        <Tile icon={FileTextIcon} tone="primary" label="Requirements" value={data.totalReqs}
          note={`${data.domainLabels.length} ${data.domainLabels.length === 1 ? 'domain' : 'domains'}`} />
        <Tile icon={ListChecksIcon} tone="success" label="Scenarios" value={data.totalScenarios} note={`${data.approvedCount} approved`} />
        <Tile icon={FlaskConicalIcon} tone="destructive" label="Test cases" value={data.totalTestCases} note={`${data.priorityHighCount} high priority`} />
      </ul>

      <div className="grid gap-6 xl:grid-cols-5">
        <DashCard
          className="xl:col-span-3" title="Execution trend" description="Passed and failed runs, the last seven days with runs"
          action={best && <Pill tone="primary">Best day · {best.day}</Pill>}
        >
          <TrendChart rows={trend} />
        </DashCard>
        <DashCard className="xl:col-span-2" title="Requirement distribution" description="Requirements per business domain">
          <DomainChart rows={domainRows(data)} />
        </DashCard>
      </div>

      <div className="grid gap-6 md:grid-cols-2 xl:grid-cols-4">
        <DashCard title="Execution status" description="Test cases by their latest run">
          {hasCases ? (
            <div className="flex flex-col items-center gap-4">
              <RingGauge percent={passedShare} label="passed" color="var(--success)" />
              <Legend slices={[
                { key: 'passed', label: 'Passed', value: data.passedCount, color: 'var(--success)' },
                { key: 'failed', label: 'Failed', value: data.failedCount, color: 'var(--destructive)' },
                { key: 'yet', label: 'Yet to execute', value: data.yetToExecuteCount, color: 'var(--muted-foreground)' },
              ]} />
            </div>
          ) : <p className="text-sm text-muted-foreground">No executions yet. Create a release and a test cycle to begin.</p>}
        </DashCard>
        <DashCard title="Test case priority" description="Test cases by priority">
          <ProgressRows
            empty="No test cases yet."
            slices={[
              { key: 'high', label: 'High', value: data.totalTestCases ? data.priorityHighCount : 0, color: 'var(--chart-1)' },
              { key: 'medium', label: 'Medium', value: data.totalTestCases ? data.priorityMediumCount : 0, color: 'var(--chart-2)' },
              { key: 'low', label: 'Low', value: data.totalTestCases ? data.priorityLowCount : 0, color: 'var(--chart-3)' },
            ]}
          />
        </DashCard>
        <DashCard title="Scenario approval" description="Scenarios by decision">
          <HealthRows
            empty="No scenarios generated yet."
            rows={[
              { key: 'approved', label: 'Approved', value: data.approvedCount, color: 'var(--success)', tone: 'success' },
              { key: 'pending', label: 'Pending', value: data.pendingCount, color: 'var(--warning)', tone: 'warning' },
              { key: 'rejected', label: 'Rejected', value: data.rejectedCount, color: 'var(--destructive)', tone: 'destructive' },
            ]}
          />
        </DashCard>
        <DashCard title="Defect status" description="From the latest runs and their retests">
          <DefectTable rows={[
            { key: 'open', label: 'Open', value: data.defectOpenCount, tone: 'destructive' },
            { key: 'retest', label: 'Retest pending', value: data.defectRetestCount, tone: 'warning' },
            { key: 'resolved', label: 'Resolved', value: data.defectResolvedCount, tone: 'success' },
            { key: 'closed', label: 'Closed', value: data.defectClosedCount, tone: 'muted' },
          ]} />
        </DashCard>
      </div>

      {beside ? (
        <>
          <div className="grid gap-6 xl:grid-cols-2">
            <RecentExecutions data={data} />
            {beside}
          </div>
          <div className="grid gap-6 xl:grid-cols-2">
            <ExecutionSummary data={data} projectName={projectName} />
          </div>
        </>
      ) : (
        <div className="grid gap-6 xl:grid-cols-5">
          <RecentExecutions data={data} className="xl:col-span-3" />
          <ExecutionSummary data={data} projectName={projectName} className="xl:col-span-2" />
        </div>
      )}

      {children}
    </>
  );
}

function ExecutionSummary({ data, projectName, className }: { data: DashboardMetrics; projectName: string; className?: string }) {
  return (
    <DashCard className={className} title="Execution summary" description="Everything in this scope">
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
          <SummaryRow label="Pass rate"><Pill tone="success">{data.passRatio}</Pill></SummaryRow>
        </TableBody>
      </Table>
    </DashCard>
  );
}

/** The colored card of the design: executions, the pass rate ring, the fail rate and coverage. */
function SummaryHero({ data }: { data: DashboardMetrics }) {
  const coverage = Math.max(0, Math.min(100, percentOf(data.coveragePct)));
  return (
    <li className="sm:col-span-3 xl:col-span-2">
      <div className="neon-hero relative flex h-full items-center justify-between gap-6 overflow-hidden rounded-2xl bg-linear-to-br from-[#4f46e5] to-[#7c3aed] p-6 text-white shadow-lg shadow-indigo-500/25 dark:from-[#4338ca] dark:to-[#6d28d9] dark:shadow-none">
        <span aria-hidden className="pointer-events-none absolute -top-16 -right-10 size-48 rounded-full bg-white/10" />
        <span aria-hidden className="pointer-events-none absolute -bottom-20 left-1/3 size-40 rounded-full bg-white/5" />
        <div className="relative flex min-w-0 flex-col gap-1">
          <span className="text-[0.7rem] font-semibold tracking-widest uppercase">Execution summary</span>
          <span className="font-heading text-4xl font-bold tabular-nums">
            {data.totalExecutions} <span className="text-2xl font-semibold">{data.totalExecutions === 1 ? 'execution' : 'executions'}</span>
          </span>
          <span className="text-sm">
            <span>Fail rate</span> <span className="font-semibold tabular-nums">{failRatio(data)}</span>
            <span aria-hidden> · </span><span>latest run per test case</span>
          </span>
          <div className="mt-3 flex max-w-72 flex-col gap-1.5">
            <div className="flex justify-between text-xs font-medium">
              <span>Execution coverage</span>
              <span className="tabular-nums">{data.coveragePct}</span>
            </div>
            <div aria-hidden className="h-1.5 overflow-hidden rounded-full bg-white/25">
              <div className="h-full rounded-full bg-white" style={{ width: `${coverage}%` }} />
            </div>
            <span className="text-xs">{`UI ${data.uiCount} · API ${data.apiCount} · Manual ${data.manualCount}`}</span>
          </div>
        </div>
        <div className="relative">
          <RingGauge percent={percentOf(data.passRatio)} display={data.passRatio} label="pass rate" tone="inverse" />
        </div>
      </div>
    </li>
  );
}

type Tone = 'primary' | 'success' | 'warning' | 'destructive' | 'muted';

// Soft fills under strong text. Warning text uses the foreground, since amber text fails contrast on light cards.
const PILL: Record<Tone, string> = {
  primary: 'bg-primary/10 text-primary [--glow:var(--primary)]',
  success: 'bg-success/10 text-success [--glow:var(--success)]',
  warning: 'bg-warning/20 text-foreground [--glow:var(--warning)]',
  destructive: 'bg-destructive/10 text-destructive [--glow:var(--destructive)]',
  muted: 'bg-muted text-muted-foreground [--glow:var(--muted-foreground)]',
};

const CHIP: Record<Exclude<Tone, 'muted'>, string> = {
  primary: 'bg-primary/10 text-primary [--glow:var(--primary)]',
  success: 'bg-success/10 text-success [--glow:var(--success)]',
  warning: 'bg-warning/20 text-foreground [--glow:var(--warning)]',
  destructive: 'bg-destructive/10 text-destructive [--glow:var(--destructive)]',
};

function Pill({ tone, children }: { tone: Tone; children: ReactNode }) {
  return <span className={cn('neon-pill inline-flex h-6 items-center rounded-full px-2.5 text-xs font-semibold whitespace-nowrap', PILL[tone])}>{children}</span>;
}

function Tile({ icon: Icon, tone, label, value, note }: {
  icon: ComponentType<{ className?: string }>;
  tone: Exclude<Tone, 'muted' | 'warning'>;
  label: string;
  value: number | string;
  note: string;
}) {
  return (
    <li>
      <Card className="h-full shadow-sm dark:shadow-none">
        <CardContent className="flex h-full flex-col gap-3">
          <span aria-hidden className={cn('neon-pill flex size-9 items-center justify-center rounded-full', CHIP[tone])}>
            <Icon className="size-4" />
          </span>
          <div className="flex flex-col">
            <span className="font-heading text-3xl font-bold tabular-nums">{value}</span>
            <span className="text-sm text-muted-foreground">{label}</span>
          </div>
          <span className={cn('mt-auto text-xs font-semibold', tone === 'primary' ? 'text-primary' : tone === 'success' ? 'text-success' : 'text-destructive')}>{note}</span>
        </CardContent>
      </Card>
    </li>
  );
}

function DashCard({ title, description, action, className, children }: {
  title: string;
  description: string;
  action?: ReactNode;
  className?: string;
  children: ReactNode;
}) {
  return (
    <Card className={cn('h-full shadow-sm dark:shadow-none', className)}>
      <CardHeader>
        <CardTitle><h2>{title}</h2></CardTitle>
        <CardDescription>{description}</CardDescription>
        {action && <CardAction>{action}</CardAction>}
      </CardHeader>
      <CardContent className="flex-1">{children}</CardContent>
    </Card>
  );
}

function Legend({ slices }: { slices: Slice[] }) {
  return (
    <ul className="flex w-full flex-col gap-2 text-sm">
      {slices.map((slice) => (
        <li key={slice.key} className="flex items-center gap-2">
          <span aria-hidden className="size-2.5 shrink-0 rounded-full" style={{ background: slice.color }} />
          <span className="text-muted-foreground">{slice.label}</span>
          <span className="ml-auto pl-4 font-mono font-semibold tabular-nums">{slice.value}</span>
        </li>
      ))}
    </ul>
  );
}

/** Boxed rows with a count and a bar, like the health list of the design. */
function HealthRows({ rows, empty }: { rows: (Slice & { tone: Tone })[]; empty: string }) {
  const total = rows.reduce((sum, row) => sum + row.value, 0);
  if (!total) return <p className="text-sm text-muted-foreground">{empty}</p>;
  return (
    <ul className="flex flex-col gap-3">
      {rows.map((row) => (
        <li key={row.key} className="flex flex-col gap-2 rounded-xl border bg-muted/40 px-3 py-2.5">
          <div className="flex items-center justify-between gap-2 text-sm">
            <span className="font-medium">{row.label}</span>
            <Pill tone={row.tone}>{row.value}</Pill>
          </div>
          <div aria-hidden className="h-1.5 overflow-hidden rounded-full bg-muted">
            <div className="h-full rounded-full" style={{ width: `${Math.round((row.value / total) * 100)}%`, background: row.color }} />
          </div>
        </li>
      ))}
    </ul>
  );
}

function DefectTable({ rows }: { rows: { key: string; label: string; value: number; tone: Tone }[] }) {
  if (!rows.some((row) => row.value > 0)) return <p className="text-sm text-muted-foreground">No defects yet.</p>;
  return (
    <Table>
      <caption className="sr-only">Defects by status</caption>
      <TableHeader>
        <TableRow>
          <TableHead className="text-xs tracking-wide uppercase">Status</TableHead>
          <TableHead className="text-right text-xs tracking-wide uppercase">Defects</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {rows.map((row) => (
          <TableRow key={row.key}>
            <TableCell><Pill tone={row.tone}>{row.label}</Pill></TableCell>
            <TableCell className="text-right font-mono font-semibold tabular-nums">{row.value}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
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

function RecentExecutions({ data, className }: { data: DashboardMetrics; className?: string }) {
  return (
    <DashCard className={className} title="Recent executions" description="The five latest runs, newest first">
      {data.recentExecutions.length ? (
        <div className="overflow-x-auto">
          <Table>
            <caption className="sr-only">The five latest runs, newest first</caption>
            <TableHeader>
              <TableRow>
                <TableHead className="text-xs tracking-wide uppercase">Test case</TableHead>
                <TableHead className="text-xs tracking-wide uppercase">Status</TableHead>
                <TableHead className="text-right text-xs tracking-wide uppercase">Duration</TableHead>
                <TableHead className="text-right text-xs tracking-wide uppercase">Time</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {data.recentExecutions.map((run) => {
                const isPassed = run.status === 'passed';
                return (
                  <TableRow key={run.id}>
                    <TableCell className="max-w-64 whitespace-normal font-medium">
                      <span className="font-mono text-xs font-normal text-muted-foreground">{run.tcCustomId}</span> {run.tcName}
                    </TableCell>
                    <TableCell><Pill tone={isPassed ? 'success' : 'destructive'}>{run.status}</Pill></TableCell>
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
    </DashCard>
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
    <DashCard title="Workflow progress" description="The whole project, step by step">
      {!isReady ? <p className="text-sm text-muted-foreground">{[requirements, scenarios, testCases, runs].some((query) => query.isPending) ? 'Loading…' : 'The workflow could not be loaded.'}</p> : (
        <ol className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4 2xl:grid-cols-7">
          {workflowSteps({
            requirements: requirementList!.length,
            scenarios: scenarioList!.length,
            hasApprovedScenario: scenarioList!.some((scenario) => scenario.approved),
            testCases: testCaseList!.length,
            hasScript: testCaseList!.some((testCase) => Boolean(testCase.playwright_script?.trim())),
            executions: runList!.length,
          }).map(({ label, state }, index) => {
            const look = STEP_LOOK[state];
            const Icon = state === 'completed' ? CheckIcon : state === 'active' ? CircleDotIcon : CircleIcon;
            return (
              <li key={label} className="flex flex-col gap-3 rounded-xl border bg-muted/40 p-3">
                <div className="flex items-center justify-between gap-2">
                  <span aria-hidden className={cn(
                    'neon-pill flex size-8 items-center justify-center rounded-full',
                    state === 'completed' ? 'bg-success/10 text-success [--glow:var(--success)]' : state === 'active' ? 'bg-warning/20 text-foreground [--glow:var(--warning)]' : 'bg-muted text-muted-foreground',
                  )}>
                    <Icon className="size-4" />
                  </span>
                  <span aria-hidden className="font-mono text-xs text-muted-foreground">{String(index + 1).padStart(2, '0')}</span>
                </div>
                <span className="text-sm font-medium">{label}</span>
                <Badge variant={look.badge} className="mt-auto">{look.text}</Badge>
              </li>
            );
          })}
        </ol>
      )}
    </DashCard>
  );
}
