'use client';

import { Fragment, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ChevronRightIcon, CopyIcon, PencilIcon, PlusIcon, Trash2Icon } from 'lucide-react';
import { toast } from 'sonner';
import { Confirm } from '@/components/confirm';
import { LoadError, PageLoading } from '@/components/page';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import {
  type Heal, type Health, type LocatorInput, type ObjectElement, type ObjectPage, deleteObjectElement, listObjectElements,
} from '@/lib/api/object-repository';
import {
  HEAL_BADGES, HEAL_METHOD, HEAL_STATUS, HEALTH, HEALTHS, SCORE_VARIANT, countsOf, elementTotal, formatRelative, healthLook,
  matchesElement, playwrightCall, plural, scoreLevel, scoreText,
} from '@/lib/object-repository';
import { keys } from '@/lib/query';
import { cn } from '@/lib/utils';
import { ElementDialog } from './element-dialog';
import type { Can } from './object-repository-page';

interface Props {
  projectId: string;
  page: ObjectPage | null;
  can: Can;
  health: Health | null;
  onHealth: (health: Health | null) => void;
  expanded: Set<string>;
  onExpanded: (expanded: Set<string>) => void;
}

/** The elements of the open page. */
export function ElementsSection({ projectId, page, can, health, onHealth, expanded, onExpanded }: Props) {
  const [query, setQuery] = useState('');
  // `null` closed, `'new'` adds one, else the element to edit.
  const [editing, setEditing] = useState<ObjectElement | 'new' | null>(null);
  const elements = useQuery({
    queryKey: keys.objectElements(projectId, page?.id ?? ''),
    queryFn: () => listObjectElements(projectId, page!.id),
    enabled: page !== null,
  });
  const all = elements.data?.elements ?? [];
  const shown = all.filter((element) => (!health || element.health === health) && matchesElement(element, query));
  const counts = page ? countsOf(page) : null;
  const score = scoreText(page?.score);
  // An element that is edited keeps its newest data, after a heal decision too.
  const edited = editing && editing !== 'new' ? all.find(({ id }) => id === editing.id) ?? editing : editing;

  const toggle = (id: string) => {
    const next = new Set(expanded);
    if (!next.delete(id)) next.add(id);
    onExpanded(next);
  };

  return (
    <section aria-labelledby="objrepo-elements" className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id="objrepo-elements" className="text-xl font-semibold">
          Elements{page && <code className="ml-2 font-mono text-base font-normal text-muted-foreground">{page.url_pattern}</code>}
        </h2>
        {page && (
          <div className="flex flex-wrap items-center gap-2">
            {all.length > 0 && (
              <Input type="search" aria-label="Search elements" placeholder="Search elements" value={query} onChange={(event) => setQuery(event.target.value)} className="w-64" />
            )}
            {can.create && <Button onClick={() => setEditing('new')}><PlusIcon data-icon="inline-start" />Add element</Button>}
          </div>
        )}
      </div>

      {!page && <p className="text-sm text-muted-foreground">Elements appear here once the project has a page.</p>}
      {page && counts && (
        <>
          <p className="text-sm text-muted-foreground">
            <Badge variant={SCORE_VARIANT[scoreLevel(page.score)]} title={score.title} className="mr-2">{score.label}</Badge>
            {scoreLevel(page.score) !== 'none' && score.title}
          </p>
          <div role="group" aria-label="Show elements by health" className="flex flex-wrap gap-2">
            <Button size="sm" variant={health === null ? 'default' : 'outline'} aria-pressed={health === null} onClick={() => onHealth(null)}>
              All ({elementTotal(page)})
            </Button>
            {HEALTHS.map((value) => (
              <Button
                key={value} size="sm" variant={health === value ? 'default' : 'outline'} aria-pressed={health === value}
                disabled={!counts[value] && health !== value} onClick={() => onHealth(health === value ? null : value)}
              >
                {HEALTH[value].label} ({counts[value]})
              </Button>
            ))}
          </div>
        </>
      )}

      {page && elements.isPending && <PageLoading />}
      {page && !elements.data && elements.error && (
        <LoadError what="The elements" error={elements.error} onRetry={() => void elements.refetch()} />
      )}
      {page && elements.data && !shown.length && (
        <p className="rounded-lg border p-6 text-center text-sm text-muted-foreground">
          {query.trim() ? <>No element matches &ldquo;{query}&rdquo;.</>
            : health ? `No ${HEALTH[health].label.toLowerCase()} elements on this page.` : 'This page has no elements yet.'}
        </p>
      )}
      {shown.length > 0 && (
        <>
          <Card className="border-0! py-0">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Element</TableHead>
                  <TableHead>Health</TableHead>
                  <TableHead>Main locator</TableHead>
                  <TableHead>Last used</TableHead>
                  {(can.edit || can.delete) && <TableHead><span className="sr-only">Actions</span></TableHead>}
                </TableRow>
              </TableHeader>
              <TableBody>
                {shown.map((element) => (
                  <ElementRows
                    key={element.id} projectId={projectId} element={element} can={can}
                    isOpen={expanded.has(element.id)} onToggle={() => toggle(element.id)} onEdit={() => setEditing(element)}
                  />
                ))}
              </TableBody>
            </Table>
          </Card>
          <p className="text-sm text-muted-foreground">Showing {shown.length} of {plural(all.length, 'element')}</p>
        </>
      )}

      {page && edited && (
        <ElementDialog
          key={edited === 'new' ? 'new' : `${edited.id}:${edited.updated_at}:${edited.latest_heal?.status ?? ''}`}
          projectId={projectId} page={page} element={edited === 'new' ? null : edited} canEdit={can.edit}
          onClose={() => setEditing(null)}
        />
      )}
    </section>
  );
}

function ElementRows({ projectId, element, can, isOpen, onToggle, onEdit }: {
  projectId: string; element: ObjectElement; can: Can; isOpen: boolean; onToggle: () => void; onEdit: () => void;
}) {
  const client = useQueryClient();
  const health = healthLook(element.health);
  const healBadge = element.latest_heal ? HEAL_BADGES[element.latest_heal.status] : undefined;
  const [main, ...others] = [...element.locators].sort((a, b) => a.position - b.position);
  const detailsId = `objrepo-element-${element.id}`;
  const remove = useMutation({
    mutationFn: () => deleteObjectElement(projectId, element.id),
    onSuccess: ({ referencing_test_cases: count }) => {
      if (count) toast.warning(`Deleted ${element.key}. ${plural(count, 'test case script')} still reference it.`);
      else toast.success(`Deleted ${element.key}`);
    },
    onSettled: () => {
      void client.invalidateQueries({ queryKey: ['object-elements', projectId] });
      void client.invalidateQueries({ queryKey: keys.objectPages(projectId) });
    },
  });
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(element.key);
      toast.success(`Copied ${element.key}`);
    } catch {
      toast.error('Could not copy. Select the key and copy it by hand.');
    }
  };

  return (
    <Fragment>
      <TableRow data-state={isOpen ? 'selected' : undefined}>
        <TableCell className="min-w-56 whitespace-normal">
          <div className="flex items-start gap-1">
            <Button variant="ghost" size="icon-sm" aria-expanded={isOpen} aria-controls={detailsId} aria-label={`${isOpen ? 'Hide' : 'Show'} the details of ${element.key}`} onClick={onToggle}>
              <ChevronRightIcon className={cn('transition-transform', isOpen && 'rotate-90')} />
            </Button>
            <div className="flex min-w-0 flex-col">
              <span className="flex items-center gap-1">
                <code className="font-mono text-sm font-medium break-all">{element.key}</code>
                <Button variant="ghost" size="icon-xs" aria-label={`Copy ${element.key}`} onClick={() => void copy()}><CopyIcon /></Button>
              </span>
              <span className="text-xs text-muted-foreground">
                {element.element_type}{element.manually_edited && <Badge variant="outline" className="ml-2">edited</Badge>}
              </span>
            </div>
          </div>
        </TableCell>
        <TableCell>
          <div className="flex flex-wrap gap-1">
            <Badge variant={health.variant}>{health.label}</Badge>
            {healBadge && <Badge variant="outline" className="border-primary text-primary" title={healBadge.title}>{healBadge.label}</Badge>}
          </div>
        </TableCell>
        <TableCell className="max-w-80 whitespace-normal">
          {main ? <code className="font-mono text-xs break-all">{playwrightCall(main)}</code> : <span className="text-muted-foreground">None</span>}
          {others.length > 0 && <span className="ml-1 text-xs text-muted-foreground">+{plural(others.length, 'option')}</span>}
        </TableCell>
        <TableCell className="text-sm text-muted-foreground" title={element.last_used_at ? new Date(element.last_used_at).toLocaleString() : undefined}>
          {formatRelative(element.last_used_at)}
        </TableCell>
        {(can.edit || can.delete) && (
          <TableCell className="text-right whitespace-nowrap">
            {can.edit && <Button variant="ghost" size="icon-sm" aria-label={`Edit ${element.key}`} onClick={onEdit}><PencilIcon /></Button>}
            {can.delete && (
              <Confirm
                title={`Delete element "${element.key}"?`} description="Scripts that use this key will stop finding the element."
                action="Delete element" isPending={remove.isPending} onConfirm={() => remove.mutate()}
                trigger={<Button variant="ghost" size="icon-sm" aria-label={`Delete ${element.key}`}><Trash2Icon /></Button>}
              />
            )}
          </TableCell>
        )}
      </TableRow>
      {isOpen && (
        <TableRow id={detailsId} className="hover:bg-transparent">
          <TableCell colSpan={5} className="whitespace-normal bg-muted/30">
            <div className="flex flex-col gap-4 p-2">
              {element.description && <p className="text-sm">{element.description}</p>}
              <div>
                <h3 className="text-sm font-medium">Locators</h3>
                <LocatorList locators={[main, ...others].filter(Boolean)} />
                <p className="mt-1 text-xs text-muted-foreground">Scripts try these in order and use the first one that finds the element.</p>
              </div>
              <HealSection heal={element.latest_heal} />
            </div>
          </TableCell>
        </TableRow>
      )}
    </Fragment>
  );
}

export function LocatorList({ locators }: { locators: Partial<LocatorInput>[] }) {
  if (!locators.length) return <p className="text-sm text-muted-foreground">None</p>;
  return (
    <ol className="mt-1 flex flex-col gap-1">
      {locators.map((locator, index) => (
        <li key={index} className="flex items-baseline gap-2 text-sm">
          <span className="w-16 shrink-0 text-xs text-muted-foreground">{index === 0 ? 'Main' : `Option ${index}`}</span>
          <code className="font-mono text-xs break-all">{playwrightCall(locator)}</code>
        </li>
      ))}
    </ol>
  );
}

/** What self healing did for an element (spec 0011). Decisions are in the edit dialog. */
export function HealSection({ heal, children }: { heal: Heal | null; children?: React.ReactNode }) {
  if (!heal) {
    return (
      <section aria-label="Healing" className="flex flex-col gap-1">
        <h3 className="text-sm font-medium">Healing</h3>
        <p className="text-sm text-muted-foreground">
          No self healing for this element yet. When every locator fails in a run, self healing looks for the element on the page and shows what it found here.
        </p>
      </section>
    );
  }
  return (
    <section aria-label="Healing" className="flex flex-col gap-3 rounded-lg border p-3">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-sm font-medium">Healing</h3>
        <Badge variant={heal.status === 'suggested' ? 'warning' : heal.status === 'rejected' || heal.status === 'reverted' ? 'secondary' : 'success'}>
          {HEAL_STATUS[heal.status] ?? heal.status}
        </Badge>
      </div>
      <dl className="grid grid-cols-3 gap-2 text-sm">
        <div><dt className="text-xs text-muted-foreground">Confidence</dt><dd className="font-mono">{Math.round((Number(heal.confidence) || 0) * 100)}%</dd></div>
        <div><dt className="text-xs text-muted-foreground">Method</dt><dd>{HEAL_METHOD[heal.method] ?? heal.method}</dd></div>
        <div><dt className="text-xs text-muted-foreground">Found</dt><dd title={new Date(heal.created_at).toLocaleString()}>{formatRelative(heal.created_at)}</dd></div>
      </dl>
      <p className="text-sm"><span className="font-medium">Reason:</span> {heal.reason}</p>
      <div className="grid gap-3 md:grid-cols-2">
        <div><h4 className="text-xs font-medium text-muted-foreground">Old locators</h4><LocatorList locators={heal.old_locators} /></div>
        <div><h4 className="text-xs font-medium text-muted-foreground">New locators</h4><LocatorList locators={heal.new_locators} /></div>
      </div>
      {children}
    </section>
  );
}
