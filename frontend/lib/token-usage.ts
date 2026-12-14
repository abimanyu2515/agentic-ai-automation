import type { Project } from '@/lib/api/projects';
import type { BreakdownRow, Bucket, Facets, PeriodKey, Price, PriceRow, Timeseries, UsageQuery } from '@/lib/api/token-usage';

// Token utilization (spec 0014, task 11): the rules of the old view in
// the old UI's `js/token-utilization.js` (deleted at cutover), without the DOM.

export const RANGES = [
  ['today', 'Today'], ['7d', '7 days'], ['30d', '30 days'], ['mtd', 'Month to date'], ['90d', '90 days'], ['all', 'All time'], ['custom', 'Custom'],
] as const;
export type Range = (typeof RANGES)[number][0];

export const GROUPS = [
  ['agent', 'Agent'], ['model', 'Model'], ['role', 'Role'], ['provider', 'Provider'], ['project_id', 'Project'], ['operation', 'Operation'],
] as const;
export type Group = (typeof GROUPS)[number][0];

export const SPLITS = [['', 'Total'], ['agent', 'By agent'], ['model', 'By model'], ['role', 'By role']] as const;
export type Split = (typeof SPLITS)[number][0];

/** The filters of the page. The project is in the address (`?project=`), the rest only in the page. */
export const FILTER_KEYS = ['project_id', 'agent', 'model', 'role', 'status'] as const;
export type FilterKey = (typeof FILTER_KEYS)[number];
export type Filters = Record<FilterKey, string>;
export const NO_FILTERS: Filters = { project_id: '', agent: '', model: '', role: '', status: '' };

export const BUCKETS = [['hour', 'Hourly'], ['day', 'Daily'], ['week', 'Weekly'], ['month', 'Monthly']] as const satisfies readonly (readonly [Bucket, string])[];

export const PERIOD_LABELS: Record<PeriodKey, string> = {
  today: 'Today', yesterday: 'Yesterday', this_week: 'This week', last_week: 'Last week', this_month: 'This month', last_month: 'Last month',
};

export type Metric = 'cost' | 'calls';

/** Remembered by the browser (spec 0014, *Browser storage*). */
export interface Prefs {
  range: Range;
  customFrom: string;
  customTo: string;
  /** Empty until the user picks one. The interval then fits the range. */
  bucket: '' | Bucket;
  metric: Metric;
  split: Split;
  groupBy: Group;
  autoRefresh: boolean;
}

export const PREFS_KEY = 'token_utilization_prefs';
export const DEFAULT_PREFS: Prefs = {
  range: '30d', customFrom: '', customTo: '', bucket: '', metric: 'cost', split: 'agent', groupBy: 'agent', autoRefresh: false,
};

const oneOf = <T extends string>(value: unknown, allowed: readonly (readonly [T, string])[] | readonly T[], fallback: T): T => {
  const values = allowed.map((entry) => (Array.isArray(entry) ? entry[0] : entry)) as T[];
  return values.includes(value as T) ? (value as T) : fallback;
};
const isDay = (value: unknown): value is string => typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value);

/**
 * Stored preferences, each one checked, so an old or broken value falls back to its default.
 * "Today" is never restored: a remembered one hid all earlier usage on every later visit.
 */
export function parsePrefs(text: string | null): Prefs {
  let stored: Record<string, unknown> = {};
  try {
    const parsed: unknown = JSON.parse(text ?? '{}');
    if (parsed && typeof parsed === 'object') stored = parsed as Record<string, unknown>;
  } catch {
    // a broken hint is ignored
  }
  return {
    range: stored.range === 'today' ? DEFAULT_PREFS.range : oneOf(stored.range, RANGES, DEFAULT_PREFS.range),
    customFrom: isDay(stored.customFrom) ? stored.customFrom : '',
    customTo: isDay(stored.customTo) ? stored.customTo : '',
    bucket: oneOf(stored.bucket, ['', 'hour', 'day', 'week', 'month'] as const, ''),
    metric: oneOf(stored.metric, ['cost', 'calls'] as const, DEFAULT_PREFS.metric),
    split: oneOf(stored.split, SPLITS, DEFAULT_PREFS.split),
    groupBy: oneOf(stored.groupBy, GROUPS, DEFAULT_PREFS.groupBy),
    autoRefresh: stored.autoRefresh === true,
  };
}

const DAY = 864e5;

/** The start and end of a range, in the browser's own time zone. `to` is the moment after the last day. */
export function rangeBounds(range: Range, customFrom: string, customTo: string, now = new Date()): { from: Date | null; to: Date | null } {
  switch (range) {
    case 'today': return { from: new Date(now.getFullYear(), now.getMonth(), now.getDate()), to: null };
    case '7d': return { from: new Date(now.getTime() - 7 * DAY), to: null };
    case '30d': return { from: new Date(now.getTime() - 30 * DAY), to: null };
    case '90d': return { from: new Date(now.getTime() - 90 * DAY), to: null };
    case 'mtd': return { from: new Date(now.getFullYear(), now.getMonth(), 1), to: null };
    case 'custom': return {
      from: customFrom ? new Date(`${customFrom}T00:00:00`) : null,
      to: customTo ? new Date(new Date(`${customTo}T00:00:00`).getTime() + DAY) : null,
    };
    default: return { from: null, to: null };
  }
}

export function defaultBucket(range: Range): Bucket {
  if (range === 'today') return 'hour';
  if (range === '90d') return 'week';
  if (range === 'all') return 'month';
  return 'day';
}

/** The query every request of the page sends. Computed when it is sent, so "7 days" moves with the clock. */
export function usageQuery(prefs: Prefs, filters: Filters, now = new Date()): UsageQuery {
  const { from, to } = rangeBounds(prefs.range, prefs.customFrom, prefs.customTo, now);
  const query: UsageQuery = {};
  if (from) query.from = from.toISOString();
  if (to) query.to = to.toISOString();
  for (const key of FILTER_KEYS) if (filters[key]) query[key] = filters[key];
  return query;
}

const compact = new Intl.NumberFormat('en-US', { notation: 'compact', maximumFractionDigits: 1 });
const whole = new Intl.NumberFormat('en-US');

export const formatCount = (n: number | null | undefined) => whole.format(Number(n) || 0);

export function formatTokens(n: number | null | undefined): string {
  const value = Number(n) || 0;
  return value < 10000 ? whole.format(value) : compact.format(value);
}

export function formatCost(v: number | null | undefined): string {
  const value = Number(v) || 0;
  if (value === 0) return '$0.00';
  if (Math.abs(value) < 0.01) return `$${value.toFixed(4)}`;
  if (Math.abs(value) >= 10000) return `$${compact.format(value)}`;
  return `$${value.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

export function formatMs(ms: number | null | undefined): string {
  const value = Number(ms) || 0;
  return value >= 1000 ? `${(value / 1000).toFixed(1)} s` : `${Math.round(value)} ms`;
}

export function prettyAgent(key: string | null | undefined): string {
  if (!key) return 'Unattributed';
  return key.replace(/_/g, ' ').replace(/\b\w/g, (letter) => letter.toUpperCase());
}

/** The name a value shows: an agent in words, a project by its name. */
export function labelFor(field: string | null, key: string, projects: Pick<Project, 'id' | 'name'>[]): string {
  if (field === 'agent') return prettyAgent(key);
  if (field === 'project_id') {
    if (key === '(none)') return 'No project';
    return projects.find(({ id }) => id === key)?.name ?? `${key.slice(0, 8)}…`;
  }
  return key === '(none)' ? 'None' : key;
}

const SLOTS = 5;
export const OTHER_COLOR = 'var(--muted-foreground)';

/**
 * The color of a value. It follows the value, not its place in one chart: the
 * order of all values ever seen (the facets) decides, so a filter never repaints
 * a series (design.md, *Charts*). After five slots, and for "Other", one muted color.
 */
export function colorOf(field: string | null, key: string, facets: Facets): string {
  if (key === 'Other') return OTHER_COLOR;
  if (!field) return 'var(--chart-1)';
  const index = (facets[field as keyof Facets] ?? []).indexOf(key);
  return index >= 0 && index < SLOTS ? `var(--chart-${index + 1})` : OTHER_COLOR;
}

export interface TimelineSeries {
  /** A safe chart key. A model name such as `gpt-4.1` would be read as a path. */
  id: string;
  key: string;
  label: string;
  color: string;
}

/** The name of an interval. Hours carry their day once the chart covers more than one. */
function intervalName(moment: Date, bucket: Bucket, isOneDay: boolean): string {
  if (bucket === 'month') return moment.toLocaleDateString('en-US', { month: 'short', year: 'numeric' });
  const day = moment.toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
  if (bucket !== 'hour') return day;
  const time = moment.toLocaleTimeString('en-US', { hour: '2-digit', minute: '2-digit' });
  return isOneDay ? time : `${day}, ${time}`;
}

/** One row per interval for Recharts, and the series that fill it. */
export function timelineRows(
  data: Timeseries, metric: Metric, facets: Facets, projects: Pick<Project, 'id' | 'name'>[],
): { rows: Record<string, string | number>[]; series: TimelineSeries[] } {
  const split = data.split_by || null;
  const series = data.series.map((entry, index) => ({
    id: `s${index}`,
    key: entry.key,
    label: split ? labelFor(split, entry.key, projects) : 'All',
    color: colorOf(split, entry.key, facets),
  }));
  const moments = data.labels.map((label) => new Date(label));
  const isOneDay = new Set(moments.map((moment) => moment.toDateString())).size === 1;
  const rows = moments.map((moment, at) => {
    const row: Record<string, string | number> = { label: intervalName(moment, data.bucket, isOneDay) };
    data.series.forEach((entry, index) => {
      row[`s${index}`] = (metric === 'calls' ? entry.calls : entry.cost_usd)[at] ?? 0;
    });
    return row;
  });
  return { rows, series };
}

export const formatMetric = (metric: Metric, value: number) => (metric === 'calls' ? formatCount(value) : formatCost(value));

export type SortKey = 'key' | 'stage' | 'calls' | 'prompt_tokens' | 'completion_tokens' | 'total_tokens' | 'cost_usd' | 'cost_share_pct'
  | 'avg_tokens_per_call' | 'avg_latency_ms' | 'errors';
export interface Sort { key: SortKey; dir: 'asc' | 'desc' }

export function sortRows(rows: BreakdownRow[], { key, dir }: Sort): BreakdownRow[] {
  return [...rows].sort((a, b) => {
    const av = a[key];
    const bv = b[key];
    const cmp = typeof av === 'string' || typeof bv === 'string'
      ? String(av ?? '').localeCompare(String(bv ?? ''))
      : (Number(av) || 0) - (Number(bv) || 0);
    return dir === 'asc' ? cmp : -cmp;
  });
}

/** A second press on the same column turns it around. A new column starts high to low. */
export const nextSort = (sort: Sort, key: SortKey): Sort => ({ key, dir: sort.key === key && sort.dir === 'desc' ? 'asc' : 'desc' });

/** The call log sorts on the server: `-created_at` is newest first. */
export const nextCallSort = (current: string, key: string) => (current === `-${key}` ? key : `-${key}`);

export interface Delta {
  text: string;
  tone: 'good' | 'bad' | 'neutral';
}

/** "▲ 12% vs prior period". Null without a prior period. For cost, up is bad. For calls, up is good. */
export function deltaOf(value: number | null | undefined, hasPrevious: boolean, upIsBad = true): Delta | null {
  if (!hasPrevious) return null;
  if (value === null || value === undefined) return { text: 'no prior data', tone: 'neutral' };
  if (value === 0) return { text: '• 0% vs prior period', tone: 'neutral' };
  const up = value > 0;
  return { text: `${up ? '▲' : '▼'} ${Math.abs(value)}% vs prior period`, tone: up === upIsBad ? 'bad' : 'good' };
}

export const BUDGET_STATES = {
  ok: 'On track', warning: 'Approaching budget', exceeded: 'Budget exceeded', none: 'No budget set',
} as const;

/** Why a budget cannot be saved, or null. */
export function budgetProblem(budget: number, threshold: number): string | null {
  return Number.isFinite(budget) && budget >= 0 && Number.isFinite(threshold) && threshold >= 0 && threshold <= 100
    ? null
    : 'Budget must be 0 or more, and the alert threshold between 0 and 100.';
}

/**
 * The custom prices to save. A price you changed becomes custom, a custom one
 * stays, and an untouched default stays a default. Null when a price is not a
 * number of 0 or more.
 */
export function priceOverrides(
  current: Record<string, Price>, before: PriceRow[], edits: Record<string, Price>,
): Record<string, Price> | null {
  const overrides = { ...current };
  for (const [model, price] of Object.entries(edits)) {
    if (!(price.input_per_1m >= 0 && price.output_per_1m >= 0)) return null;
    const was = before.find((row) => row.model === model);
    const changed = !was || was.input_per_1m !== price.input_per_1m || was.output_per_1m !== price.output_per_1m;
    if (changed || overrides[model]) overrides[model] = { input_per_1m: price.input_per_1m, output_per_1m: price.output_per_1m };
  }
  return overrides;
}

/** "26–50 of 120", and the number of pages. */
export function pageInfo(page: number, pageSize: number, total: number): { text: string; pages: number } {
  const pages = Math.max(1, Math.ceil(total / pageSize));
  const first = (page - 1) * pageSize + 1;
  const last = Math.min(page * pageSize, total);
  return { text: `${formatCount(first)}–${formatCount(last)} of ${formatCount(total)}`, pages };
}

export const STATUS_LABELS: Record<string, string> = { success: 'Success', error: 'Error', rate_limited: 'Rate limited' };
export const PRICE_SOURCES: Record<string, string> = { override: 'Custom price', litellm: 'LiteLLM price map', none: 'Unpriced' };
