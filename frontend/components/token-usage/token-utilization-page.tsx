'use client';

import { type ReactNode, useState } from 'react';
import { usePathname, useRouter, useSearchParams } from 'next/navigation';
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { CircleAlertIcon, DownloadIcon, RefreshCwIcon, TriangleAlertIcon, XIcon } from 'lucide-react';
import { PageHeader, PageLoading } from '@/components/page';
import { useMe } from '@/components/shell/providers';
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Checkbox } from '@/components/ui/checkbox';
import { Field, FieldLabel } from '@/components/ui/field';
import { Input } from '@/components/ui/input';
import { Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Spinner } from '@/components/ui/spinner';
import {
  type Bucket, type Period, type Summary, type Totals, exportCsv, getBreakdown, getCalls, getFacets, getPeriods, getSummary, getTimeseries,
} from '@/lib/api/token-usage';
import type { Edge } from '@/lib/edge';
import { can } from '@/lib/permissions';
import { keys } from '@/lib/query';
import { routes } from '@/lib/routes';
import { useStored } from '@/lib/stored';
import {
  BUCKETS, FILTER_KEYS, type FilterKey, type Filters, GROUPS, NO_FILTERS, PERIOD_LABELS, PREFS_KEY, type Prefs, RANGES, SPLITS,
  defaultBucket, deltaOf, formatCost, formatCount, formatMetric, formatMs, formatTokens, labelFor, nextCallSort,
  parsePrefs, timelineRows, usageQuery,
} from '@/lib/token-usage';
import { useProjects } from '@/lib/use-project';
import { cn } from '@/lib/utils';
import { BudgetCard, PricingSection } from './budget-pricing';
import { AgentChart, Legend, ModelChart, TimelineChart } from './charts';
import { BreakdownTable, CallsTable } from './tables';

const ALL = '__all__';
const FILTER_NAMES: Record<FilterKey, [string, string]> = {
  project_id: ['Project', 'All projects'], agent: ['Agent', 'All agents'], model: ['Model', 'All models'],
  role: ['Role', 'All roles'], status: ['Status', 'All statuses'],
};

/** A group of toggle buttons, one of them pressed. */
function Toggles<T extends string>({ label, options, value, onChange }: {
  label: string; options: readonly (readonly [T, string])[]; value: T; onChange: (value: T) => void;
}) {
  return (
    <div role="group" aria-label={label} className="flex flex-wrap gap-1">
      {options.map(([id, text]) => (
        <Button
          key={id} type="button" size="sm" variant={value === id ? 'secondary' : 'ghost'} aria-pressed={value === id}
          className={cn(value === id && 'text-primary')} onClick={() => onChange(id)}
        >
          {text}
        </Button>
      ))}
    </div>
  );
}

function Metric({ label, value, edge, children }: { label: string; value: string; edge: Edge; children?: ReactNode }) {
  return (
    <Card size="sm" edge={edge}>
      <CardContent className="flex flex-col gap-1">
        <span className="text-xs font-medium tracking-wide text-muted-foreground uppercase">{label}</span>
        <span className="font-mono text-2xl font-semibold">{value}</span>
        {children}
      </CardContent>
    </Card>
  );
}

function DeltaLine({ summary, field, upIsBad = true }: { summary: Summary; field: keyof Totals; upIsBad?: boolean }) {
  const delta = deltaOf(summary.deltas[field], summary.previous !== null, upIsBad);
  if (!delta) return null;
  const tone = delta.tone === 'bad' ? 'text-destructive' : delta.tone === 'good' ? 'text-success' : 'text-muted-foreground';
  return <span className={cn('text-sm', tone)}>{delta.text}</span>;
}

function Kpis({ summary }: { summary: Summary }) {
  return (
    <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-6">
      <Metric label="Total cost" value={formatCost(summary.cost_usd)} edge="primary"><DeltaLine summary={summary} field="cost_usd" /></Metric>
      <Metric label="Total tokens" value={formatTokens(summary.total_tokens)} edge="teal">
        <span className="text-sm text-muted-foreground">{formatTokens(summary.prompt_tokens)} in, {formatTokens(summary.completion_tokens)} out</span>
        <DeltaLine summary={summary} field="total_tokens" />
      </Metric>
      <Metric label="LLM calls" value={formatCount(summary.calls)} edge="primary"><DeltaLine summary={summary} field="calls" upIsBad={false} /></Metric>
      <Metric label="Avg cost per call" value={formatCost(summary.avg_cost_per_call)} edge="teal">
        <span className="text-sm text-muted-foreground">{formatTokens(Math.round(summary.avg_tokens_per_call || 0))} tokens per call</span>
        <DeltaLine summary={summary} field="avg_cost_per_call" />
      </Metric>
      <Metric label="Error rate" value={`${((summary.error_rate || 0) * 100).toFixed(1)}%`} edge={summary.errors ? 'destructive' : 'success'}>
        <span className="text-sm text-muted-foreground">{formatCount(summary.errors)} failed, {formatCount(summary.retries)} retries</span>
        <DeltaLine summary={summary} field="error_rate" />
      </Metric>
      <Metric label="Avg latency" value={formatMs(summary.avg_latency_ms)} edge="warning"><DeltaLine summary={summary} field="avg_latency_ms" /></Metric>
    </div>
  );
}

/** Spend per day, week and month. It stays the same whatever date range is chosen. */
function PeriodCosts({ periods }: { periods: Period[] }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle><h2>Cost by period</h2></CardTitle>
        <CardDescription>Calendar days, weeks from Monday, and calendar months. The filters apply, the date range does not.</CardDescription>
      </CardHeader>
      <CardContent>
        <dl className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-6">
          {periods.map((period) => (
            <div key={period.key} className="flex flex-col gap-1">
              <dt className="text-xs font-medium tracking-wide text-muted-foreground uppercase">{PERIOD_LABELS[period.key]}</dt>
              <dd className="font-mono text-xl font-semibold">{formatCost(period.cost_usd)}</dd>
              <dd className="text-sm text-muted-foreground">{formatTokens(period.total_tokens)} tokens, {formatCount(period.calls)} calls</dd>
            </div>
          ))}
        </dl>
      </CardContent>
    </Card>
  );
}

function FilterSelect({ field, value, values, label, onChange }: {
  field: FilterKey; value: string; values: string[]; label: (value: string) => string; onChange: (value: string) => void;
}) {
  const [name, all] = FILTER_NAMES[field];
  // A chosen value stays in the list even when no call has it yet.
  const items = [{ value: ALL, label: all }, ...[...new Set([...values, ...(value ? [value] : [])])].map((v) => ({ value: v, label: label(v) }))];
  const id = `token-filter-${field}`;
  return (
    <Field className="min-w-40 flex-1">
      <FieldLabel htmlFor={id}>{name}</FieldLabel>
      <Select items={items} value={value || ALL} onValueChange={(next: string | null) => onChange(!next || next === ALL ? '' : next)}>
        <SelectTrigger id={id} className="w-full"><SelectValue /></SelectTrigger>
        <SelectContent>
          <SelectGroup>{items.map((item) => <SelectItem key={item.value} value={item.value}>{item.label}</SelectItem>)}</SelectGroup>
        </SelectContent>
      </Select>
    </Field>
  );
}

function download(text: string) {
  const url = URL.createObjectURL(new Blob([text], { type: 'text/csv' }));
  const link = document.createElement('a');
  link.href = url;
  link.download = `token-usage-${new Date().toISOString().slice(0, 10)}.csv`;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

// Token utilization (spec 0014, task 11): the cost and tokens of every LLM call
// of the agents. `?project=` narrows it to one project. The view choices are
// remembered by the browser. FastAPI shows only projects the user can open.
export function TokenUtilizationPage() {
  const me = useMe();
  const canEdit = can(me, 'TokenUsage.edit');
  const router = useRouter();
  const pathname = usePathname();
  const projectFilter = useSearchParams().get('project') ?? '';
  const client = useQueryClient();
  const projects = useProjects().data ?? [];

  const [stored, store] = useStored(PREFS_KEY);
  const saved = parsePrefs(stored);
  // "Today" lasts for this visit only, so the page never opens without the earlier days.
  const [isToday, setToday] = useState(false);
  const prefs: Prefs = isToday ? { ...saved, range: 'today' } : saved;
  const [chosen, setChosen] = useState<Omit<Filters, 'project_id'>>(NO_FILTERS);
  const [callsPage, setCallsPage] = useState(1);
  const [callsSort, setCallsSort] = useState('-created_at');
  const filters: Filters = { ...chosen, project_id: projectFilter };

  const setPrefs = (change: Partial<Prefs>) => {
    store(JSON.stringify({ ...saved, ...change }));
    setCallsPage(1);
  };
  const setRange = (range: Prefs['range']) => {
    setToday(range === 'today');
    if (range === 'today') setCallsPage(1);
    else setPrefs({ range });
  };
  const setFilter = (field: FilterKey, value: string) => {
    setCallsPage(1);
    if (field === 'project_id') router.replace(routes.tokenUtilization(value ? { project: value } : undefined), { scroll: false });
    else setChosen((current) => ({ ...current, [field]: value }));
  };
  /** A second pick of the same value clears it. */
  const pick = (field: FilterKey, value: string) => setFilter(field, filters[field] === value ? '' : value);
  const clearFilters = () => {
    setChosen(NO_FILTERS);
    setCallsPage(1);
    if (projectFilter) router.replace(pathname, { scroll: false });
  };

  const scope = [prefs.range, prefs.customFrom, prefs.customTo, filters] as const;
  const query = () => usageQuery(prefs, filters);
  const bucket: Bucket = prefs.bucket || defaultBucket(prefs.range);
  const common = {
    placeholderData: keepPreviousData,
    // Asked again every 30 seconds while the tab is visible, when turned on.
    refetchInterval: prefs.autoRefresh ? 30_000 : (false as const),
  };
  const summary = useQuery({ queryKey: keys.tokenUsageView('summary', ...scope), queryFn: () => getSummary(query()), ...common });
  const periods = useQuery({ queryKey: keys.tokenUsageView('periods', filters), queryFn: () => getPeriods(query()), ...common });
  const series = useQuery({
    queryKey: keys.tokenUsageView('timeseries', ...scope, bucket, prefs.split),
    queryFn: () => getTimeseries(query(), bucket, prefs.split), ...common,
  });
  const breakdown = useQuery({ queryKey: keys.tokenUsageView('breakdown', ...scope, prefs.groupBy), queryFn: () => getBreakdown(query(), prefs.groupBy), ...common });
  const agents = useQuery({ queryKey: keys.tokenUsageView('breakdown', ...scope, 'agent'), queryFn: () => getBreakdown(query(), 'agent'), ...common });
  const models = useQuery({ queryKey: keys.tokenUsageView('breakdown', ...scope, 'model'), queryFn: () => getBreakdown(query(), 'model'), ...common });
  const calls = useQuery({
    queryKey: keys.tokenUsageView('calls', ...scope, callsPage, callsSort),
    queryFn: () => getCalls(query(), callsPage, callsSort), ...common,
  });
  const facets = useQuery({ queryKey: keys.tokenUsageView('facets'), queryFn: getFacets, ...common });

  const all = [summary, periods, series, breakdown, agents, models, calls, facets];
  const error = all.find((result) => result.error)?.error ?? null;
  const isFetching = all.some((result) => result.isFetching);
  const facetData = facets.data ?? {};
  const label = (field: string | null) => (value: string) => labelFor(field, value, projects);

  const exporting = useMutation({ mutationFn: () => exportCsv(query()), onSuccess: download });
  const timeline = series.data ? timelineRows(series.data, prefs.metric, facetData, projects) : null;
  const active = FILTER_KEYS.filter((key) => filters[key]);

  return (
    <div className="flex flex-col gap-6">
      <PageHeader title="Token Utilization" description="The real token use and cost of every AI call of the agents: scenarios, test cases, test data, scripts, and analysis.">
        <label className="flex items-center gap-2 text-sm">
          <Checkbox checked={prefs.autoRefresh} onCheckedChange={(isOn) => setPrefs({ autoRefresh: isOn === true })} />
          Refresh every 30 seconds
        </label>
        <Button variant="outline" onClick={() => void client.invalidateQueries({ queryKey: keys.tokenUsage })} disabled={isFetching}>
          {isFetching ? <Spinner data-icon="inline-start" /> : <RefreshCwIcon data-icon="inline-start" />}Refresh
        </Button>
        <Button onClick={() => exporting.mutate()} disabled={exporting.isPending}>
          {exporting.isPending ? <Spinner data-icon="inline-start" /> : <DownloadIcon data-icon="inline-start" />}Export CSV
        </Button>
      </PageHeader>

      <Card>
        <CardContent className="flex flex-col gap-4">
          <Toggles label="Date range" options={RANGES} value={prefs.range} onChange={setRange} />
          {prefs.range === 'custom' && (
            <div className="flex flex-wrap gap-3">
              <Field className="w-44">
                <FieldLabel htmlFor="token-from">From</FieldLabel>
                <Input id="token-from" type="date" value={prefs.customFrom} onChange={(event) => setPrefs({ customFrom: event.target.value })} />
              </Field>
              <Field className="w-44">
                <FieldLabel htmlFor="token-to">To</FieldLabel>
                <Input id="token-to" type="date" value={prefs.customTo} onChange={(event) => setPrefs({ customTo: event.target.value })} />
              </Field>
            </div>
          )}
          <div className="flex flex-wrap items-end gap-3">
            <FilterSelect field="project_id" value={filters.project_id} values={projects.map(({ id }) => id)} label={label('project_id')} onChange={(value) => setFilter('project_id', value)} />
            {(['agent', 'model', 'role', 'status'] as const).map((field) => (
              <FilterSelect key={field} field={field} value={filters[field]} values={facetData[field] ?? []} label={label(field)} onChange={(value) => setFilter(field, value)} />
            ))}
            <Button variant="outline" onClick={clearFilters} disabled={!active.length}>Clear filters</Button>
          </div>
          {active.length > 0 && (
            <ul aria-label="Active filters" className="flex flex-wrap gap-2">
              {active.map((field) => (
                <li key={field}>
                  <Button variant="outline" size="sm" onClick={() => setFilter(field, '')} aria-label={`Remove the filter ${FILTER_NAMES[field][0]}: ${labelFor(field, filters[field], projects)}`}>
                    {FILTER_NAMES[field][0]}: <strong>{labelFor(field, filters[field], projects)}</strong><XIcon data-icon="inline-end" />
                  </Button>
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>

      {error && (
        <Alert variant="destructive">
          <CircleAlertIcon />
          <AlertTitle>Token usage could not be loaded</AlertTitle>
          <AlertDescription>{error.message}</AlertDescription>
        </Alert>
      )}
      {exporting.error && (
        <Alert variant="destructive"><CircleAlertIcon /><AlertTitle>Export failed</AlertTitle><AlertDescription>{exporting.error.message}</AlertDescription></Alert>
      )}
      {!!summary.data?.unpriced_models.length && (
        <Alert>
          <TriangleAlertIcon />
          <AlertTitle>{summary.data.unpriced_models.length === 1 ? '1 model has no price' : `${summary.data.unpriced_models.length} models have no price`}</AlertTitle>
          <AlertDescription>
            {summary.data.unpriced_models.join(', ')}. Their tokens are counted, but their cost shows as $0. Add a price under Model pricing below.
          </AlertDescription>
        </Alert>
      )}

      {!summary.data && !error && <PageLoading />}
      {summary.data && (
        <>
          {periods.data && <PeriodCosts periods={periods.data.periods} />}

          <Kpis summary={summary.data} />

          <div className="grid gap-6 xl:grid-cols-[2fr_1fr]">
            <Card>
              <CardHeader className="flex flex-col gap-3">
                <CardTitle><h2>Usage over time</h2></CardTitle>
                <div className="flex flex-wrap items-end gap-3">
                  <Toggles label="Measure" options={[['cost', 'Cost'], ['calls', 'Calls']] as const} value={prefs.metric} onChange={(metric) => setPrefs({ metric })} />
                  <Toggles label="Split by" options={SPLITS} value={prefs.split} onChange={(split) => setPrefs({ split })} />
                  <Field className="w-36">
                    <FieldLabel htmlFor="token-bucket" className="sr-only">Interval</FieldLabel>
                    <Select
                      items={BUCKETS.map(([value, text]) => ({ value, label: text }))} value={bucket}
                      onValueChange={(next: string | null) => next && setPrefs({ bucket: next as Bucket })}
                    >
                      <SelectTrigger id="token-bucket" aria-label="Interval" className="w-full"><SelectValue /></SelectTrigger>
                      <SelectContent>
                        <SelectGroup>{BUCKETS.map(([value, text]) => <SelectItem key={value} value={value}>{text}</SelectItem>)}</SelectGroup>
                      </SelectContent>
                    </Select>
                  </Field>
                </div>
              </CardHeader>
              <CardContent className="flex flex-col gap-3">
                {timeline && timeline.series.length > 1 && <Legend items={timeline.series.map(({ label: text, color }) => ({ label: text, color }))} />}
                {timeline
                  ? <TimelineChart rows={timeline.rows} series={timeline.series} isSplit={!!series.data?.split_by} format={(value) => formatMetric(prefs.metric, value)} />
                  : <div className="h-72" />}
                {series.data?.truncated && (
                  <p className="text-sm text-muted-foreground">
                    Only the latest {series.data.labels.length} intervals are shown. Choose a longer interval to see the whole range.
                  </p>
                )}
              </CardContent>
            </Card>
            {/* Fresh form values after a save, but an open form survives the 30 second refresh. */}
            <BudgetCard key={`${summary.data.budget.monthly_budget_usd}:${summary.data.budget.alert_threshold_pct}`}budget={summary.data.budget} isProject={!!filters.project_id} canEdit={canEdit} />
          </div>

          <div className="grid gap-6 xl:grid-cols-2">
            <Card>
              <CardHeader>
                <CardTitle><h2>Cost by agent</h2></CardTitle>
                <CardDescription>Choose a bar, or a name in the breakdown, to filter by that agent.</CardDescription>
              </CardHeader>
              <CardContent><AgentChart rows={agents.data?.rows ?? []} selected={filters.agent} onPick={(agent) => pick('agent', agent)} /></CardContent>
            </Card>
            <Card>
              <CardHeader>
                <CardTitle><h2>Tokens by model</h2></CardTitle>
                <CardDescription>Input against output. Choose a bar to filter by that model.</CardDescription>
              </CardHeader>
              <CardContent className="flex flex-col gap-3">
                <Legend items={[{ label: 'Input tokens', color: 'var(--chart-1)' }, { label: 'Output tokens', color: 'var(--chart-2)' }]} />
                <ModelChart rows={models.data?.rows ?? []} onPick={(model) => pick('model', model)} />
              </CardContent>
            </Card>
          </div>

          <Card>
            <CardHeader className="flex flex-col gap-3">
              <CardTitle><h2>Breakdown</h2></CardTitle>
              <Toggles label="Group by" options={GROUPS} value={prefs.groupBy} onChange={(groupBy) => setPrefs({ groupBy })} />
            </CardHeader>
            <CardContent>
              {breakdown.data && (
                <BreakdownTable rows={breakdown.data.rows} field={prefs.groupBy} facets={facetData} projects={projects} onPick={pick} />
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle><h2>Call log</h2></CardTitle>
              <CardDescription>Every LLM attempt, retries and failures included. Open a row for its details.</CardDescription>
            </CardHeader>
            <CardContent>
              {calls.data && (
                <CallsTable
                  page={calls.data} sort={callsSort} facets={facetData} projects={projects}
                  onSort={(key) => { setCallsSort(nextCallSort(callsSort, key)); setCallsPage(1); }}
                  onPage={setCallsPage}
                />
              )}
            </CardContent>
          </Card>

          <PricingSection canEdit={canEdit} />
        </>
      )}
    </div>
  );
}
