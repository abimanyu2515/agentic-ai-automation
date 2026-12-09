'use client';

import { useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { SparklesIcon } from 'lucide-react';
import { LoadError } from '@/components/page';
import { Badge } from '@/components/ui/badge';
import { Button, buttonVariants } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { type HealingRun, listHealingRuns } from '@/lib/api/executions';
import {
  type HealCard, HEAL_OUTCOMES, changeSummary, describeChange, healOutcomeVariant, healState, shownHealingRuns,
} from '@/lib/executions';
import { keys } from '@/lib/query';
import { routes } from '@/lib/routes';
import { formatStarted, runStatusLook } from '@/lib/run-status';
import { cn } from '@/lib/utils';

const POLL_MS = 5000;

/** What self healing did or is doing in one run (spec 0011). */
export function HealCardView({ projectId, card, note }: { projectId: string; card: HealCard; note?: string }) {
  const locators = card.healing.locator_heals ?? [];
  const scripts = card.healing.script_heals ?? [];
  return (
    <Card edge={card.state === 'healed' ? 'success' : card.state === 'running' ? 'primary' : undefined}>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <h2 className="flex items-center gap-2"><SparklesIcon aria-hidden className="size-4 text-primary" />Self healing</h2>
          <Badge role="status" variant={healOutcomeVariant(card.state)}>{HEAL_OUTCOMES[card.state] ?? card.state}</Badge>
        </CardTitle>
        <CardDescription>{card.text}</CardDescription>
      </CardHeader>
      {(locators.length > 0 || scripts.length > 0 || note) && (
        <CardContent className="flex flex-col gap-3">
          {(locators.length > 0 || scripts.length > 0) && (
            <ul className="flex flex-col gap-1 text-sm">
              {locators.map((heal, index) => (
                <li key={`l${index}`}>
                  <strong>Locator</strong> <code className="font-mono text-xs">{heal.key}</code>
                  {heal.new_main_locator && <> to <code className="font-mono text-xs">{heal.new_main_locator}</code></>}
                  <span className="text-muted-foreground"> {describeChange(heal)}</span>
                </li>
              ))}
              {scripts.map((heal, index) => (
                <li key={`s${index}`}>
                  <strong>Script</strong> repaired from the failure analysis
                  <span className="text-muted-foreground"> {describeChange(heal)}</span>
                </li>
              ))}
            </ul>
          )}
          <div className="flex flex-wrap gap-2">
            {locators.length > 0 && (
              <Link href={routes.objectRepository(projectId)} className={cn(buttonVariants({ variant: 'outline', size: 'sm' }))}>Open the object repository</Link>
            )}
            {scripts.length > 0 && (
              <Link href={routes.testCases(projectId)} className={cn(buttonVariants({ variant: 'outline', size: 'sm' }))}>Open test cases</Link>
            )}
          </div>
          {note && <p className="text-sm text-muted-foreground">{note}</p>}
        </CardContent>
      )}
    </Card>
  );
}

/** The card of a saved, finished healing run. */
export function savedHealCard(run: HealingRun): { card: HealCard; note: string } {
  const changed = run.locator_heals.length + run.script_heals.length > 0;
  const ended = run.finished_at ? ` Ended ${formatStarted(run.finished_at)}.` : '';
  return {
    card: { state: run.outcome ?? 'skipped', text: run.message, healing: run, isFinal: true },
    note: `${run.test_case_title || 'Test case'}.${ended}${changed ? ' This is the result at the end of the run. Suggestions may have been reviewed since.' : ''}`,
  };
}

/** Runs started with "Run with self healing". Polls while one is running. */
export function HealingRunsSection({ projectId }: { projectId: string }) {
  const client = useQueryClient();
  const [showAll, setShowAll] = useState(false);
  const runs = useQuery({
    queryKey: keys.healingRuns(projectId),
    queryFn: () => listHealingRuns(projectId),
    refetchInterval: (query) => (query.state.data?.some((run) => run.status === 'running') ? POLL_MS : false),
  });

  // A run that ends while the page is open adds a row to the list below.
  const running = useRef(new Set<string>());
  useEffect(() => {
    if (!runs.data) return;
    const now = new Set(runs.data.filter((run) => run.status === 'running').map((run) => run.id));
    if ([...running.current].some((id) => !now.has(id))) void client.invalidateQueries({ queryKey: keys.savedRuns(projectId) });
    running.current = now;
  }, [runs.data, client, projectId]);

  const list = runs.data ?? [];
  const shown = shownHealingRuns(list, showAll);

  return (
    <section aria-labelledby="healing-runs-title" className="flex flex-col gap-3">
      <div>
        <h2 id="healing-runs-title" className="text-xl font-semibold">Self healing runs</h2>
        <p className="text-muted-foreground">
          Runs started with <strong>Run with self healing</strong>. Open a running one to follow it live, or a finished one to see what was healed.
        </p>
      </div>
      {runs.isPending && <Skeleton className="h-24 w-full" />}
      {runs.error && <LoadError what="The self healing runs" error={runs.error} onRetry={() => void runs.refetch()} />}
      {runs.data && !list.length && (
        <p className="text-muted-foreground">
          No self healing runs yet. Start one with <strong>Run with self healing</strong> on the{' '}
          <Link href={routes.testCases(projectId)} className="text-primary underline underline-offset-4">test cases</Link> page.
        </p>
      )}
      {list.length > 0 && (
        <Card className="py-0">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Test case</TableHead>
                <TableHead>Self healing</TableHead>
                <TableHead>Test result</TableHead>
                <TableHead>Changed</TableHead>
                <TableHead>Started</TableHead>
                <TableHead><span className="sr-only">Actions</span></TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {shown.map((run) => {
                const { state, label } = healState(run);
                const result = run.test_status ? runStatusLook(run.test_status) : null;
                const action = run.status === 'running' ? 'View live status' : 'View result';
                const title = run.test_case_title || 'Test case';
                return (
                  <TableRow key={run.id} edge={state === 'running' ? 'primary' : undefined}>
                    <TableCell className="font-medium whitespace-normal">{title}</TableCell>
                    <TableCell><Badge variant={healOutcomeVariant(state)} title={run.message}>{label}</Badge></TableCell>
                    <TableCell>{result ? <Badge variant={result.badge}>{result.label}</Badge> : '-'}</TableCell>
                    <TableCell>{changeSummary(run)}</TableCell>
                    <TableCell className="font-mono text-xs text-muted-foreground">{formatStarted(run.started_at)}</TableCell>
                    <TableCell className="text-right">
                      <Link
                        href={routes.execution(projectId, run.id)} aria-label={`${action}: ${title}`}
                        className={cn(buttonVariants({ variant: 'outline', size: 'sm' }))}
                      >
                        {action}
                      </Link>
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        </Card>
      )}
      {list.length > shown.length || showAll ? (
        <Button variant="outline" size="sm" className="self-start" aria-expanded={showAll} onClick={() => setShowAll(!showAll)}>
          {showAll ? 'Show fewer' : `Show all (${list.length})`}
        </Button>
      ) : null}
    </section>
  );
}
