'use client';

import { type FormEvent, useMemo, useState } from 'react';
import { usePathname, useRouter, useSearchParams } from 'next/navigation';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowRightIcon, LayersIcon, PlusIcon, RadarIcon, SparklesIcon, Trash2Icon, TriangleAlertIcon } from 'lucide-react';
import { toast } from 'sonner';
import { Confirm } from '@/components/confirm';
import { LoadError, PageHeader, PageLoading } from '@/components/page';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from '@/components/ui/empty';
import { Field, FieldDescription, FieldError, FieldLabel } from '@/components/ui/field';
import { Input } from '@/components/ui/input';
import { Spinner } from '@/components/ui/spinner';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import {
  type Heal, type Health, type ObjectPage, createObjectPage, deleteObjectPage, getObjectPermissions, getObjectScan, listHeals, listObjectPages,
  startObjectScan,
} from '@/lib/api/object-repository';
import {
  HEALTH, HEALTHS, PAGE_NAME, PAGE_PREVIEW, SCORE_VARIANT, countsOf, elementTotal, firstAttention, formatRelative, matchesPage,
  newestFirst, pageForHeal, pageStatus, plural, scoreLevel, scoreText,
} from '@/lib/object-repository';
import { useChatItem } from '@/lib/chat-context';
import { keys } from '@/lib/query';
import { cn } from '@/lib/utils';
import { ElementsSection } from './elements';

const SCAN_POLL_MS = 1500;
// The scan of a project, kept in the cache while the app is open, so leaving the
// page and coming back still shows it (spec 0014, AC-16).
const scanIdKey = (projectId: string) => ['object-scan-id', projectId];

export interface Can {
  create: boolean;
  edit: boolean;
  delete: boolean;
}

// The object repository (specs 0004 and 0011), moved in spec 0014, task 9.
export function ObjectRepositoryPage({ projectId }: { projectId: string }) {
  const permissions = useQuery({ queryKey: keys.objectPermissions(projectId), queryFn: () => getObjectPermissions(projectId) });
  const actions = permissions.data?.actions ?? [];
  const can: Can = { create: actions.includes('create'), edit: actions.includes('edit'), delete: actions.includes('delete') };

  return (
    <div className="dash-neon flex flex-col gap-6">
      <PageHeader title="Object Repository" description="The pages and elements of the project's site, and the locators scripts use to find them." />
      {permissions.isPending && <PageLoading />}
      {permissions.error && (
        <LoadError what="The object repository" error={permissions.error} onRetry={() => void permissions.refetch()} />
      )}
      {permissions.data && <Repository projectId={projectId} can={can} />}
    </div>
  );
}

function Repository({ projectId, can }: { projectId: string; can: Can }) {
  const router = useRouter();
  const pathname = usePathname();
  const chosenId = useSearchParams().get('page');
  const [health, setHealth] = useState<Health | null>(null);
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const [isAdding, setIsAdding] = useState(false);

  const pages = useQuery({ queryKey: keys.objectPages(projectId), queryFn: () => listObjectPages(projectId) });
  const suggestions = useQuery({ queryKey: keys.objectHeals(projectId, 'suggested'), queryFn: () => listHeals(projectId, 'suggested') });
  const applied = useQuery({ queryKey: keys.objectHeals(projectId, 'applied'), queryFn: () => listHeals(projectId, 'applied') });

  const list = useMemo(() => pages.data?.pages ?? [], [pages.data]);
  const selected = list.find(({ id }) => id === chosenId) ?? list[0] ?? null;
  useChatItem(selected ? { type: 'object_repository_page', id: selected.id, name: selected.name } : null);

  /** Open a page, with a health filter and an element opened when a shortcut asks. */
  const openPage = (pageId: string, filter: Health | null = null, elementId: string | null = null) => {
    setHealth(filter);
    setExpanded(new Set(elementId ? [elementId] : []));
    router.replace(`${pathname}?${new URLSearchParams({ page: pageId })}`, { scroll: false });
  };

  return (
    <>
      <div className="grid gap-4 md:grid-cols-2 2xl:grid-cols-4">
        {can.create && <ScanCard projectId={projectId} />}
        {can.create && (
          <ShortcutCard
            icon={<PlusIcon />} title="Add a page" text="Register a page by name and URL pattern so scripts can use it."
            action={isAdding ? 'Adding a page' : 'Add a page'} isDisabled={isAdding} onClick={() => setIsAdding(true)}
          />
        )}
        <ReviewCard pages={list} suggestions={suggestions} isLoading={pages.isPending} onOpen={openPage} />
        <HealedCard pages={list} applied={applied} isLoading={pages.isPending} onOpen={openPage} />
      </div>

      {isAdding && <AddPageForm projectId={projectId} onDone={(page) => { setIsAdding(false); if (page) openPage(page.id); }} />}

      {pages.isPending && <PageLoading />}
      {!pages.data && pages.error && <LoadError what="The pages" error={pages.error} onRetry={() => void pages.refetch()} />}
      {pages.data && (
        <PageList projectId={projectId} pages={list} selectedId={selected?.id ?? null} can={can} onOpen={(id) => openPage(id)} />
      )}
      {pages.data && (
        <ElementsSection
          key={selected?.id ?? 'none'}
          projectId={projectId} page={selected} can={can}
          health={health} onHealth={setHealth}
          expanded={expanded} onExpanded={setExpanded}
        />
      )}
    </>
  );
}

function ShortcutCard({ icon, title, text, action, isDisabled, onClick, status }: {
  icon: React.ReactNode; title: string; text: string; action: string; isDisabled: boolean; onClick: () => void; status?: React.ReactNode;
}) {
  return (
    <Card size="sm">
      <CardHeader>
        <CardTitle className="flex items-center gap-2 [&_svg]:size-4 [&_svg]:text-primary">{icon}<h2>{title}</h2></CardTitle>
        <CardDescription>{text}</CardDescription>
      </CardHeader>
      <CardContent className="mt-auto flex flex-col items-start gap-2">
        {status}
        <Button size="sm" variant="outline" disabled={isDisabled} onClick={onClick}>{action}<ArrowRightIcon data-icon="inline-end" /></Button>
      </CardContent>
    </Card>
  );
}

function ScanCard({ projectId }: { projectId: string }) {
  const client = useQueryClient();
  const scanId = useQuery<string | null>({ queryKey: scanIdKey(projectId), queryFn: () => null, staleTime: Infinity, gcTime: Infinity }).data ?? null;
  const scan = useQuery({
    queryKey: keys.objectScan(projectId, scanId ?? ''),
    queryFn: async () => {
      const answer = await getObjectScan(projectId, scanId!);
      if (answer.status !== 'queued' && answer.status !== 'running') void client.invalidateQueries({ queryKey: keys.objectPages(projectId) });
      return answer;
    },
    enabled: scanId !== null,
    refetchInterval: (query) => (['queued', 'running'].includes(query.state.data?.status ?? 'queued') && !query.state.error ? SCAN_POLL_MS : false),
  });
  const start = useMutation({
    mutationFn: () => startObjectScan(projectId),
    meta: { ownsErrors: true },
    onSuccess: ({ scan_id }) => client.setQueryData(scanIdKey(projectId), scan_id),
  });

  const status = scan.data?.status;
  const isRunning = start.isPending || (scanId !== null && !scan.error && (!scan.data || status === 'queued' || status === 'running'));
  let text = '';
  let isError = false;
  if (start.isPending) text = 'Starting scan…';
  else if (start.error) [text, isError] = [`Scan could not start: ${start.error.message}`, true];
  else if (scan.error) [text, isError] = [`Could not read scan progress: ${scan.error.message}`, true];
  else if (status === 'queued') text = 'Scan queued…';
  else if (status === 'running' || (scanId && !scan.data)) text = 'Scanning pages…';
  else if (status === 'succeeded') {
    const { pages_scanned, added, updated, marked_missing } = scan.data!;
    text = `Scan finished: ${plural(pages_scanned, 'page')}, ${added} added, ${updated} updated, ${marked_missing} marked missing.`;
  } else if (status) [text, isError] = [`Scan failed: ${scan.data?.error || 'unknown error'}`, true];

  return (
    <ShortcutCard
      icon={<RadarIcon />} title="Scan the site" text="Collect pages and elements from the project's target site."
      action={isRunning ? 'Scanning' : 'Scan now'} isDisabled={isRunning} onClick={() => start.mutate()}
      status={(
        <p role="status" className={cn('flex min-h-5 items-center gap-2 text-sm', isError ? 'text-destructive' : 'text-muted-foreground')}>
          {isRunning && <Spinner />}{text}
        </p>
      )}
    />
  );
}

/** What the two cards read from a heal list query. */
type HealsQuery = { data?: Heal[]; error: Error | null; isPending: boolean };

function ReviewCard({ pages, suggestions, isLoading, onOpen }: {
  pages: ObjectPage[]; suggestions: HealsQuery; isLoading: boolean;
  onOpen: (pageId: string, health: Health | null, elementId: string | null) => void;
}) {
  const broken = pages.reduce((sum, page) => sum + countsOf(page).broken, 0);
  const review = pages.reduce((sum, page) => sum + countsOf(page).needs_review, 0);
  const waiting = suggestions.data ?? [];
  const target = firstAttention(pages, waiting);
  let text = isLoading || suggestions.isPending ? 'Checking element health…'
    : broken || review || waiting.length
      ? `${broken} broken, ${review} needing review, and ${plural(waiting.length, 'self healing suggestion')} waiting across all pages. Opens the first page with problems.`
      : 'Every element is healthy or missing, and no self healing suggestion is waiting. Nothing to review right now.';
  if (suggestions.error) text += ' Self healing suggestions could not be counted.';
  return (
    <ShortcutCard
      icon={<TriangleAlertIcon />} title="Review elements that need attention" text={text}
      action="Review" isDisabled={!target} onClick={() => target && onOpen(target.pageId, target.health, target.elementId)}
    />
  );
}

function HealedCard({ pages, applied, isLoading, onOpen }: {
  pages: ObjectPage[]; applied: HealsQuery; isLoading: boolean; onOpen: (pageId: string, health: Health | null, elementId: string | null) => void;
}) {
  const heals = newestFirst((applied.data ?? []).filter((heal) => pageForHeal(pages, heal)));
  const latest = heals[0];
  let text: string;
  if (isLoading || applied.isPending) text = 'Checking for healed locators…';
  else if (applied.error) text = 'Healed locators could not be loaded.';
  else if (!latest) text = 'No locator has been healed automatically yet.';
  else text = `${plural(heals.length, 'element')} healed automatically. Latest: ${latest.key}, ${formatRelative(latest.created_at)}. Opens it with old and new locators.`;
  return (
    <ShortcutCard
      icon={<SparklesIcon />} title="Healed by self healing" text={text}
      action="Show the latest" isDisabled={!latest} onClick={() => latest && onOpen(pageForHeal(pages, latest)!.id, null, latest.element_id)}
    />
  );
}

function AddPageForm({ projectId, onDone }: { projectId: string; onDone: (page: ObjectPage | null) => void }) {
  const client = useQueryClient();
  const [name, setName] = useState('');
  const [pattern, setPattern] = useState('');
  const [errors, setErrors] = useState<{ name?: string; pattern?: string; form?: string }>({});
  const create = useMutation({
    mutationFn: () => createObjectPage(projectId, { name: name.trim(), url_pattern: pattern.trim() }),
    meta: { ownsErrors: true },
    onSuccess: (page) => {
      toast.success(`Added ${page.name}`);
      void client.invalidateQueries({ queryKey: keys.objectPages(projectId) });
      onDone(page);
    },
    onError: (error) => setErrors({ form: error.message }),
  });
  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    const found = {
      name: PAGE_NAME.test(name.trim()) ? undefined : 'Use lowercase letters, numbers and underscores, starting with a letter.',
      pattern: pattern.trim() ? undefined : 'Enter the URL pattern this page matches.',
    };
    setErrors(found);
    if (!found.name && !found.pattern) create.mutate();
  };
  return (
    <Card>
      <CardHeader><CardTitle><h2>Add a page</h2></CardTitle></CardHeader>
      <CardContent>
        <form noValidate onSubmit={onSubmit} className="flex flex-col gap-4">
          <div className="grid gap-4 md:grid-cols-2">
            <Field data-invalid={errors.name ? true : undefined}>
              <FieldLabel htmlFor="objrepo-page-name">Name</FieldLabel>
              <Input
                id="objrepo-page-name" autoFocus placeholder="login_page" autoComplete="off" value={name} onChange={(event) => setName(event.target.value)}
                aria-required aria-invalid={!!errors.name} aria-describedby={errors.name ? 'objrepo-page-name-error' : 'objrepo-page-name-hint'}
              />
              <FieldDescription id="objrepo-page-name-hint">Lowercase with underscores. Scripts refer to the page by this name.</FieldDescription>
              <FieldError id="objrepo-page-name-error">{errors.name}</FieldError>
            </Field>
            <Field data-invalid={errors.pattern ? true : undefined}>
              <FieldLabel htmlFor="objrepo-page-pattern">URL pattern</FieldLabel>
              <Input
                id="objrepo-page-pattern" placeholder="/login or /orders/*" autoComplete="off" value={pattern} onChange={(event) => setPattern(event.target.value)}
                aria-required aria-invalid={!!errors.pattern} aria-describedby={errors.pattern ? 'objrepo-page-pattern-error' : undefined}
              />
              <FieldError id="objrepo-page-pattern-error">{errors.pattern}</FieldError>
            </Field>
          </div>
          {errors.form && <p role="alert" className="text-sm text-destructive">{errors.form}</p>}
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={() => onDone(null)}>Cancel</Button>
            <Button type="submit" disabled={create.isPending}>{create.isPending && <Spinner data-icon="inline-start" />}Add page</Button>
          </div>
        </form>
      </CardContent>
    </Card>
  );
}

function PageList({ projectId, pages, selectedId, can, onOpen }: {
  projectId: string; pages: ObjectPage[]; selectedId: string | null; can: Can; onOpen: (pageId: string) => void;
}) {
  const [query, setQuery] = useState('');
  const [isAll, setIsAll] = useState(false);
  const found = pages.filter((page) => matchesPage(page, query));
  const isSearching = query.trim() !== '';
  // Collapsed when nobody searches, but the open page always shows.
  const shown = isSearching || isAll ? found : found.filter((page, index) => index < PAGE_PREVIEW || page.id === selectedId);

  return (
    <section aria-labelledby="objrepo-pages" className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id="objrepo-pages" className="text-xl font-semibold">Pages <span className="font-normal text-muted-foreground">({pages.length})</span></h2>
        {pages.length > 0 && (
          <Input type="search" aria-label="Search pages" placeholder="Search pages" value={query} onChange={(event) => setQuery(event.target.value)} className="w-64" />
        )}
      </div>
      {!pages.length && (
        <Empty className="border">
          <EmptyHeader>
            <EmptyMedia variant="icon"><LayersIcon /></EmptyMedia>
            <EmptyTitle><h3>No pages yet</h3></EmptyTitle>
            <EmptyDescription>
              {can.create ? 'Scan the site to collect pages and elements, or add a page by hand.' : 'Pages appear here after someone scans the site.'}
            </EmptyDescription>
          </EmptyHeader>
        </Empty>
      )}
      {pages.length > 0 && !found.length && <p className="text-sm text-muted-foreground">No page matches &ldquo;{query}&rdquo;.</p>}
      {found.length > 0 && (
        <Card className="border-0! py-0">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Page</TableHead>
                <TableHead>URL pattern</TableHead>
                <TableHead>Elements</TableHead>
                <TableHead>Health</TableHead>
                <TableHead>Detection</TableHead>
                <TableHead>Status</TableHead>
                {can.delete && <TableHead><span className="sr-only">Actions</span></TableHead>}
              </TableRow>
            </TableHeader>
            <TableBody>
              {shown.map((page) => (
                <PageRow key={page.id} projectId={projectId} page={page} isSelected={page.id === selectedId} canDelete={can.delete} onOpen={() => onOpen(page.id)} />
              ))}
            </TableBody>
          </Table>
          {!isSearching && found.length > PAGE_PREVIEW && (
            <div className="border-t p-2 text-center">
              <Button variant="ghost" size="sm" aria-expanded={isAll} onClick={() => setIsAll(!isAll)}>
                {isAll ? 'Show fewer pages' : `Show all ${found.length} pages`}
              </Button>
            </div>
          )}
        </Card>
      )}
    </section>
  );
}

function PageRow({ projectId, page, isSelected, canDelete, onOpen }: {
  projectId: string; page: ObjectPage; isSelected: boolean; canDelete: boolean; onOpen: () => void;
}) {
  const client = useQueryClient();
  const counts = countsOf(page);
  const total = elementTotal(page);
  const status = pageStatus(page);
  const score = scoreText(page.score);
  const remove = useMutation({
    mutationFn: () => deleteObjectPage(projectId, page.id),
    onSuccess: ({ referencing_test_cases: count }) => {
      if (count) toast.warning(`Deleted ${page.name}. ${plural(count, 'test case script')} still reference its elements.`);
      else toast.success(`Deleted ${page.name}`);
    },
    onSettled: () => client.invalidateQueries({ queryKey: keys.objectPages(projectId) }),
  });

  return (
    <TableRow data-state={isSelected ? 'selected' : undefined}>
      <TableCell>
        <button
          type="button" onClick={onOpen} aria-current={isSelected ? 'true' : undefined}
          className="rounded text-left font-mono font-medium outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring"
        >
          {page.name}<span className="sr-only">{isSelected ? ' (open)' : ', open its elements'}</span>
        </button>
      </TableCell>
      <TableCell className="font-mono text-xs text-muted-foreground">{page.url_pattern}</TableCell>
      <TableCell className="font-mono">{total}</TableCell>
      <TableCell>
        <HealthBar counts={counts} total={total} />
      </TableCell>
      <TableCell>
        <Badge variant={SCORE_VARIANT[scoreLevel(page.score)]} title={score.title}>{score.label}</Badge>
      </TableCell>
      <TableCell><Badge variant={status.variant}>{status.label}</Badge></TableCell>
      {canDelete && (
        <TableCell className="text-right">
          <Confirm
            title={`Delete page "${page.name}"?`} description="All of its elements are deleted with it. Scripts that use them will stop finding them."
            action="Delete page" isPending={remove.isPending} onConfirm={() => remove.mutate()}
            trigger={<Button variant="ghost" size="icon-sm" aria-label={`Delete page ${page.name}`}><Trash2Icon /></Button>}
          />
        </TableCell>
      )}
    </TableRow>
  );
}

const BAR_COLOR: Record<Health, string> = { healthy: 'bg-success', needs_review: 'bg-warning', broken: 'bg-destructive', missing: 'bg-muted-foreground' };

function HealthBar({ counts, total }: { counts: Record<Health, number>; total: number }) {
  const summary = HEALTHS.filter((health) => counts[health]).map((health) => `${counts[health]} ${HEALTH[health].label.toLowerCase()}`).join(', ');
  if (!total) return <span className="text-sm text-muted-foreground">No elements</span>;
  return (
    <div className="flex min-w-32 flex-col gap-1">
      <div aria-hidden className="flex h-2 w-full overflow-hidden rounded-full bg-muted">
        {HEALTHS.map((health) => counts[health] > 0 && (
          <span key={health} className={BAR_COLOR[health]} style={{ width: `${(counts[health] / total) * 100}%` }} />
        ))}
      </div>
      <span className="text-xs text-muted-foreground">{summary}</span>
    </div>
  );
}

