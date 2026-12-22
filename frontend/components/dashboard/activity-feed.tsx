'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { useInfiniteQuery } from '@tanstack/react-query';
import { CircleAlertIcon } from 'lucide-react';
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import {
  CATEGORY_LABEL, OUTCOME_LABEL, PAGE_SIZE, POLL_MS, activityLink, exactTime, feedEntries, relativeTime,
} from '@/lib/activity-feed';
import { type ActivityItem, type ActivityOutcome, getAllActivity, getProjectActivity } from '@/lib/api/activity';
import { keys } from '@/lib/query';
import { cn } from '@/lib/utils';

// The Activity card (spec dashboard-activity-feed): who did what, when.
// It polls every 30 seconds while the tab is visible and pages back with Load more.

const OUTCOME_TONE: Record<ActivityOutcome, string> = {
  passed: 'bg-success/10 text-success',
  failed: 'bg-destructive/10 text-destructive',
  error: 'bg-warning/20 text-foreground',
};

/** Re-renders every half minute, so "5 minutes ago" keeps up without a fetch. */
function useNow(): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), POLL_MS);
    return () => window.clearInterval(timer);
  }, []);
  return now;
}

/** One project's feed, or with no `projectId` every project the user may open, each entry labelled with its project. */
export function ActivityFeed({ projectId, className }: { projectId?: string; className?: string }) {
  const isAll = projectId === undefined;
  const feed = useInfiniteQuery({
    queryKey: keys.activity(projectId ?? 'all'),
    queryFn: ({ pageParam }) => (isAll ? getAllActivity(pageParam) : getProjectActivity(projectId, pageParam)),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor,
    refetchInterval: POLL_MS,
    refetchIntervalInBackground: false,
    refetchOnWindowFocus: true,
    maxPages: 5,
  });
  const now = useNow();
  const entries = feedEntries(feed.data?.pages);

  return (
    <Card className={cn('h-full shadow-sm dark:shadow-none', className)}>
      <CardHeader>
        <CardTitle><h2>Activity</h2></CardTitle>
        <CardDescription>{isAll ? 'Every project you can open' : 'Whole project'}</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-1 flex-col gap-3">
        {feed.isPending ? (
          <div role="status" aria-label="Loading activity" className="flex flex-col gap-3">
            {Array.from({ length: 4 }, (_, i) => <Skeleton key={i} className="h-10 w-full" />)}
          </div>
        ) : feed.isError && !feed.data ? (
          <Alert variant="destructive">
            <CircleAlertIcon />
            <AlertTitle>Activity could not be loaded</AlertTitle>
            <AlertDescription className="flex flex-col items-start gap-3">
              {feed.error.message}
              <Button variant="outline" size="sm" onClick={() => void feed.refetch()}>Retry</Button>
            </AlertDescription>
          </Alert>
        ) : entries.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            {isAll
              ? 'No activity yet. What you and your team do in your projects appears here.'
              : 'No activity yet. What you and your team do in this project appears here.'}
          </p>
        ) : (
          <>
            {feed.isRefetchError && (
              <p role="status" className="text-xs text-muted-foreground">Couldn&apos;t refresh. Trying again shortly.</p>
            )}
            <ol aria-label="Activity" className="flex flex-col divide-y">
              {entries.map((item) => <Entry key={item.id} item={item} now={now} showProject={isAll} />)}
            </ol>
            {feed.isFetchNextPageError && (
              <p role="status" className="text-xs text-destructive">Older activity could not be loaded.</p>
            )}
            {feed.hasNextPage && (
              <Button
                variant="outline" size="sm" className="self-start"
                disabled={feed.isFetchingNextPage} onClick={() => void feed.fetchNextPage()}
              >
                {feed.isFetchingNextPage ? 'Loading…' : 'Load more'}
              </Button>
            )}
          </>
        )}
      </CardContent>
    </Card>
  );
}

function Entry({ item, now, showProject }: { item: ActivityItem; now: number; showProject: boolean }) {
  const href = activityLink(item);
  return (
    <li className="flex flex-col gap-1 py-2.5 first:pt-0 last:pb-0">
      <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1">
        <span className="min-w-0 text-sm font-medium break-words">
          {href ? (
            <Link href={href} className="underline-offset-4 hover:underline focus-visible:underline">{item.summary}</Link>
          ) : item.summary}
        </span>
        {item.outcome && (
          <span className={cn('inline-flex h-5 items-center rounded-full px-2 text-xs font-semibold', OUTCOME_TONE[item.outcome])}>
            {OUTCOME_LABEL[item.outcome]}
          </span>
        )}
      </div>
      <div className="flex flex-wrap items-center gap-x-2 text-xs text-muted-foreground">
        {showProject && (
          <>
            <span className="font-medium text-foreground">{item.project.name}</span>
            <span aria-hidden>·</span>
          </>
        )}
        <span>{item.actor.name}</span>
        <span aria-hidden>·</span>
        <time dateTime={item.timestamp} title={exactTime(item.timestamp)}>{relativeTime(item.timestamp, now)}</time>
        <span aria-hidden>·</span>
        <span>{CATEGORY_LABEL[item.category]}</span>
      </div>
    </li>
  );
}
