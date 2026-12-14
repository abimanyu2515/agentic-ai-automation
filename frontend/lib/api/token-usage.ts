import { api, apiText } from './client';

// Token utilization (spec 0014, task 11). FastAPI limits every answer to the
// projects the caller can open (spec 0020, AC-6).

/** The browser's time zone, so days, weeks and months start at the user's own midnight. */
const timeZone = () => Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';

/** Sent as query parameters. `from` and `to` are ISO times. */
export type UsageQuery = Partial<Record<'from' | 'to' | 'project_id' | 'agent' | 'model' | 'role' | 'status', string>>;

export interface Totals {
  calls: number;
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  cost_usd: number;
  avg_tokens_per_call: number;
  avg_cost_per_call: number;
  avg_latency_ms: number;
  errors: number;
  error_rate: number;
  retries: number;
  unpriced_calls: number;
}

export type BudgetState = 'ok' | 'warning' | 'exceeded' | 'none';

export interface Budget {
  monthly_budget_usd: number;
  alert_threshold_pct: number;
  month_to_date_usd: number;
  projected_month_end_usd: number;
  used_pct: number;
  projected_pct: number;
  state: BudgetState;
}

export interface Summary extends Totals {
  /** The same span just before, or null without a start date. */
  previous: Totals | null;
  /** Percent change against `previous`, null when it had none. */
  deltas: Partial<Record<keyof Totals, number | null>>;
  unpriced_models: string[];
  budget: Budget;
}

export type PeriodKey = 'today' | 'yesterday' | 'this_week' | 'last_week' | 'this_month' | 'last_month';

export interface Period extends Totals {
  key: PeriodKey;
  start: string;
  end: string;
}

export type Bucket = 'hour' | 'day' | 'week' | 'month';

export interface Series {
  key: string;
  tokens: number[];
  calls: number[];
  cost_usd: number[];
}

export interface Timeseries {
  bucket: Bucket;
  split_by: string | null;
  /** True when the range holds more intervals than the chart can show. Only the newest are sent. */
  truncated?: boolean;
  labels: string[];
  series: Series[];
}

export interface BreakdownRow extends Totals {
  key: string;
  cost_share_pct: number;
  models: string[];
  /** Only when grouped by agent. */
  stage?: string;
}

export interface Breakdown {
  group_by: string;
  rows: BreakdownRow[];
}

export interface Call {
  id: string;
  created_at: string;
  agent: string;
  operation: string | null;
  project_id: string | null;
  requirement_id: string | null;
  test_case_id: string | null;
  run_id: string | null;
  role: string | null;
  provider: string;
  model: string;
  prompt_tokens: number;
  completion_tokens: number;
  input_cost_usd: number;
  output_cost_usd: number;
  cost_usd: number;
  price_source: string;
  priced: boolean;
  latency_ms: number;
  status: string;
  attempt: number;
  error_type: string | null;
}

export interface CallsPage {
  page: number;
  page_size: number;
  total: number;
  items: Call[];
}

export type Facets = Partial<Record<'agent' | 'model' | 'role' | 'provider' | 'project_id' | 'operation' | 'status', string[]>>;

export interface PriceRow {
  provider: string;
  model: string;
  model_string: string;
  roles: string[];
  input_per_1m: number;
  output_per_1m: number;
  source: 'override' | 'litellm' | 'none' | string;
}

export interface Price {
  input_per_1m: number;
  output_per_1m: number;
}

export interface UsageSettings {
  /** 0 means no budget. */
  monthly_budget_usd: number;
  alert_threshold_pct: number;
  pricing_overrides: Record<string, Price>;
}

function path(view: string, query: Record<string, string | number | null | undefined> = {}): string {
  const params = new URLSearchParams();
  for (const [name, value] of Object.entries(query)) {
    if (value !== undefined && value !== null && value !== '') params.set(name, String(value));
  }
  const search = params.toString();
  return `/api/v1/token-usage/${view}${search ? `?${search}` : ''}`;
}

export const getSummary = (query: UsageQuery) => api<Summary>(path('summary', { ...query, tz: timeZone() }));
/** Today, this week, this month and the ones before. The date range does not change them, the other filters do. */
export const getPeriods = ({ from: _from, to: _to, ...query }: UsageQuery) =>
  api<{ tz: string; periods: Period[] }>(path('periods', { ...query, tz: timeZone() }));
export const getTimeseries = (query: UsageQuery, bucket: Bucket, splitBy: string) =>
  api<Timeseries>(path('timeseries', { ...query, bucket, split_by: splitBy, tz: timeZone() }));
export const getBreakdown = (query: UsageQuery, groupBy: string) => api<Breakdown>(path('breakdown', { ...query, group_by: groupBy }));
export const getCalls = (query: UsageQuery, page: number, sort: string) =>
  api<CallsPage>(path('calls', { ...query, page, page_size: 25, sort }));
/** Every value seen, for the filter lists, so they do not shrink as filters are chosen. */
export const getFacets = () => api<Facets>(path('facets'));
export const exportCsv = (query: UsageQuery) => apiText(path('export.csv', query));
export const getPricing = () => api<PriceRow[]>(path('pricing'));
export const getUsageSettings = () => api<UsageSettings>(path('settings'));
/** Needs `TokenUsage.edit`. */
export const saveUsageSettings = (settings: UsageSettings) => api<UsageSettings>(path('settings'), { method: 'PUT', json: settings });
