'use client';

import { useQuery, useQueryClient } from '@tanstack/react-query';
import { LoadError } from '@/components/page';
import { Card, CardContent } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import { type A11yReport, type VisualReport, getRunA11y, getRunVisual } from '@/lib/api/scans';
import { keys } from '@/lib/query';
import { POLL_MS, isActive } from '@/lib/scans';
import { AccessibilityReport } from './accessibility-report';
import { VisualReportView } from './visual-report';

/** The accessibility and visual regression sections of a finished run (specs 0011 and 0013). */
export function RunScans({ projectId, executionId }: { projectId: string; executionId: string }) {
  const client = useQueryClient();
  const a11yKey = keys.runScan(projectId, 'accessibility', executionId);
  const visualKey = keys.runScan(projectId, 'visual', executionId);
  const a11y = useQuery({ queryKey: a11yKey, queryFn: () => getRunA11y(projectId, executionId) });
  // The visual check of a run may still be running when the run ends.
  const visual = useQuery({
    queryKey: visualKey,
    queryFn: () => getRunVisual(projectId, executionId),
    refetchInterval: (query) => (isActive(query.state.data?.status) ? POLL_MS : false),
  });

  return (
    <>
      <Card aria-busy={a11y.isPending}>
        <CardContent>
          <Section<A11yReport> query={a11y} title="Accessibility" what="The accessibility report">
            {(report) => <AccessibilityReport projectId={projectId} report={report} />}
          </Section>
        </CardContent>
      </Card>
      <Card aria-busy={visual.isPending}>
        <CardContent>
          <Section<VisualReport> query={visual} title="Visual regression" what="The visual regression report">
            {(report) => (
              <VisualReportView projectId={projectId} report={report} onUpdated={(updated) => client.setQueryData(visualKey, updated)} />
            )}
          </Section>
        </CardContent>
      </Card>
    </>
  );
}

function Section<T>({ query, title, what, children }: {
  query: { data?: T; error: Error | null; isPending: boolean; refetch: () => unknown };
  title: string;
  what: string;
  children: (report: T) => React.ReactNode;
}) {
  if (query.data) return children(query.data);
  return (
    <div className="flex flex-col gap-3">
      <h2 className="text-lg font-semibold">{title}</h2>
      {query.isPending ? <Skeleton className="h-16 w-full" /> : (
        <LoadError what={what} error={query.error!} onRetry={() => void query.refetch()} />
      )}
    </div>
  );
}
