import type {
  DetectionScore, ElementInput, Heal, HealDecision, Health, HealthCounts, LocatorInput, ObjectElement, ObjectPage,
} from '@/lib/api/object-repository';
import type { BadgeVariant } from '@/lib/run-status';

// The object repository page (spec 0014, task 9). The same words and rules as the old view.

export const STRATEGIES = ['role', 'label', 'placeholder', 'text', 'test_id', 'css', 'xpath'] as const;
export const ELEMENT_TYPES = ['button', 'link', 'input', 'select', 'checkbox', 'radio', 'textarea', 'nav'] as const;
export const MAX_LOCATORS = 5;
/** Pages shown before "Show all", when nobody is searching. */
export const PAGE_PREVIEW = 5;
/** Page names, as FastAPI checks them. */
export const PAGE_NAME = /^[a-z][a-z0-9_]*$/;

export const HEALTHS: Health[] = ['healthy', 'needs_review', 'broken', 'missing'];
export const HEALTH: Record<Health, { label: string; variant: BadgeVariant }> = {
  healthy: { label: 'Healthy', variant: 'success' },
  needs_review: { label: 'Needs review', variant: 'warning' },
  broken: { label: 'Broken', variant: 'destructive' },
  missing: { label: 'Missing', variant: 'secondary' },
};
export const healthLook = (health: string) => HEALTH[health as Health] ?? { label: health, variant: 'outline' as const };

export const HEAL_BADGES: Record<string, { label: string; title: string }> = {
  applied: { label: 'Healed', title: 'Self healing replaced locators that stopped working' },
  accepted: { label: 'Healed', title: 'A tester accepted a self healing suggestion' },
  suggested: { label: 'Suggestion', title: 'Self healing found a likely match that waits for review' },
};
export const HEAL_STATUS: Record<string, string> = {
  applied: 'Applied automatically',
  suggested: 'Waiting for review',
  accepted: 'Accepted',
  rejected: 'Rejected',
  reverted: 'Reverted',
};
export const HEAL_METHOD: Record<string, string> = { deterministic: 'Matching rules', llm: 'AI pick among page candidates' };
export const HEAL_DECISION: Record<HealDecision, { label: string; busy: string; done: string }> = {
  accept: { label: 'Accept', busy: 'Accepting…', done: 'Accepted the suggestion for' },
  reject: { label: 'Reject', busy: 'Rejecting…', done: 'Rejected the suggestion for' },
  revert: { label: 'Revert', busy: 'Reverting…', done: 'Put back the old locators for' },
};

/** Accept or reject a suggestion, revert an applied heal (spec 0011, AC-12). */
export function healDecisions({ status }: Pick<Heal, 'status'>): HealDecision[] {
  if (status === 'suggested') return ['accept', 'reject'];
  if (status === 'applied' || status === 'accepted') return ['revert'];
  return [];
}

export const plural = (count: number, word: string) => `${count} ${word}${count === 1 ? '' : 's'}`;

// ------------------------------------------------------------ locators

const jsString = (value: unknown) => `'${String(value ?? '').replace(/\\/g, '\\\\').replace(/'/g, "\\'")}'`;
export const hasName = (strategy: string | undefined) => strategy === 'role';
export const hasExact = (strategy: string | undefined) => ['role', 'label', 'text'].includes(strategy ?? '');

/** The Playwright call a locator resolves to, as scripts use it. */
export function playwrightCall(locator: Partial<LocatorInput> | null | undefined): string {
  if (!locator) return '';
  const options = locator.options ?? {};
  const value = jsString(locator.value);
  const extra: string[] = [];
  if (hasName(locator.strategy) && options.name) extra.push(`name: ${jsString(options.name)}`);
  if (options.exact && hasExact(locator.strategy)) extra.push('exact: true');
  const suffix = extra.length ? `, { ${extra.join(', ')} }` : '';
  switch (locator.strategy) {
    case 'role': return `getByRole(${value}${suffix})`;
    case 'label': return `getByLabel(${value}${suffix})`;
    case 'placeholder': return `getByPlaceholder(${value})`;
    case 'text': return `getByText(${value}${suffix})`;
    case 'test_id': return `getByTestId(${value})`;
    case 'xpath': return `locator(${jsString(`xpath=${locator.value ?? ''}`)})`;
    default: return `locator(${value})`;
  }
}

/** Only the options the strategy uses, so a switch from `role` to `css` drops the name. */
export function cleanLocator({ strategy, value, options }: LocatorInput): LocatorInput {
  const kept: LocatorInput['options'] = {};
  if (hasName(strategy) && options.name?.trim()) kept.name = options.name.trim();
  if (hasExact(strategy) && options.exact) kept.exact = true;
  return { strategy, value: value.trim(), options: kept };
}

export const newElement = (): ElementInput => ({
  name: '', element_type: 'button', description: '', locators: [{ strategy: 'role', value: 'button', options: {} }],
});

export const elementDraft = (element: ObjectElement): ElementInput => ({
  name: element.name,
  element_type: element.element_type,
  description: element.description ?? '',
  locators: element.locators.map(({ strategy, value, options }) => ({ strategy, value, options: { ...options } })),
});

// ------------------------------------------------------------ scores and status

export type ScoreLevel = 'high' | 'medium' | 'low' | 'none';

/** The share of run lookups where a locator found the element. */
export function scoreLevel(score: DetectionScore | null | undefined): ScoreLevel {
  if (score?.percent === null || score?.percent === undefined) return 'none';
  if (score.percent >= 90) return 'high';
  if (score.percent >= 70) return 'medium';
  return 'low';
}

export const SCORE_VARIANT: Record<ScoreLevel, BadgeVariant> = { high: 'success', medium: 'warning', low: 'destructive', none: 'outline' };

export const formatPercent = (percent: number) => `${Number.isInteger(percent) ? percent : percent.toFixed(1)}%`;

export function scoreText(score: DetectionScore | null | undefined): { label: string; title: string } {
  if (scoreLevel(score) === 'none') return { label: 'Not run yet', title: "No test run has used this page's elements yet" };
  return { label: `${formatPercent(score!.percent!)} detected`, title: `${score!.successes} of ${score!.lookups} lookups in test runs found the element` };
}

const zero: HealthCounts = { healthy: 0, needs_review: 0, broken: 0, missing: 0 };
export const countsOf = (page: Pick<ObjectPage, 'counts'>): HealthCounts => ({ ...zero, ...page.counts });
export const elementTotal = (page: Pick<ObjectPage, 'counts'>) => HEALTHS.reduce((sum, health) => sum + countsOf(page)[health], 0);

/** The worst state of a page: broken, then needs review, then missing when nothing is healthy. */
export function pageStatus(page: Pick<ObjectPage, 'counts'>): { label: string; variant: BadgeVariant } {
  const counts = countsOf(page);
  if (counts.broken) return { label: `${counts.broken} broken`, variant: 'destructive' };
  if (counts.needs_review) return { label: `${counts.needs_review} to review`, variant: 'warning' };
  if (counts.missing && !counts.healthy) return { label: 'Missing', variant: 'secondary' };
  return { label: 'All healthy', variant: 'success' };
}

// ------------------------------------------------------------ search and shortcuts

const includes = (text: string, query: string) => text.toLowerCase().includes(query.trim().toLowerCase());

export const matchesPage = (page: Pick<ObjectPage, 'name' | 'url_pattern'>, query: string) =>
  !query.trim() || includes(`${page.name} ${page.url_pattern}`, query);

export function matchesElement(element: ObjectElement, query: string): boolean {
  if (!query.trim()) return true;
  const text = [
    element.key, element.name, element.description ?? '', element.element_type,
    ...element.locators.flatMap((locator) => [locator.value, locator.options?.name ?? '', playwrightCall(locator)]),
  ].join(' ');
  return includes(text, query);
}

/** The page of a heal, from its key, `page.element`. */
export const pageForHeal = <P extends Pick<ObjectPage, 'name'>>(pages: P[], heal: Pick<Heal, 'key'>): P | null =>
  pages.find(({ name }) => name === String(heal.key ?? '').split('.')[0]) ?? null;

export const newestFirst = <H extends Pick<Heal, 'created_at'>>(heals: H[]) =>
  [...heals].sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at));

export interface Attention {
  pageId: string;
  health: Health | null;
  /** An element to open, when only a suggestion is waiting. */
  elementId: string | null;
}

/** Where "Review elements" goes: the first page with broken, then needing review, elements, else the first suggestion. */
export function firstAttention(pages: ObjectPage[], suggestions: Heal[]): Attention | null {
  for (const health of ['broken', 'needs_review'] as const) {
    const page = pages.find((item) => countsOf(item)[health] > 0);
    if (page) return { pageId: page.id, health, elementId: null };
  }
  for (const heal of suggestions) {
    const page = pageForHeal(pages, heal);
    if (page) return { pageId: page.id, health: null, elementId: heal.element_id };
  }
  return null;
}

/** FastAPI validation errors are a list of `{msg}`. */
export function saveError(error: { message: string; detail?: unknown }): string {
  return Array.isArray(error.detail)
    ? error.detail.map((item) => (typeof item?.msg === 'string' ? item.msg : String(item))).join('; ')
    : error.message;
}

/** The time since a moment, in words. */
export function formatRelative(when: string | null | undefined, now = Date.now()): string {
  if (!when) return 'Never';
  const seconds = Math.round((now - Date.parse(when)) / 1000);
  if (!Number.isFinite(seconds)) return 'Never';
  if (seconds < 60) return 'just now';
  const steps: [number, string][] = [[60, 'minute'], [60, 'hour'], [24, 'day'], [30, 'month'], [12, 'year']];
  let value = seconds;
  let unit = 'second';
  for (const [size, name] of steps) {
    if (Math.floor(value / size) < 1) break;
    value = Math.floor(value / size);
    unit = name;
  }
  return `${plural(value, unit)} ago`;
}
