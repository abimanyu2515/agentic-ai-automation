'use client';

import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { LoadError } from '@/components/page';
import { useCan } from '@/components/shell/providers';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import { Spinner } from '@/components/ui/spinner';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import type { Project } from '@/lib/api/projects';
import {
  type A11yReport, type ScanKind, type VisualBaseline, type VisualReport, baselineImageUrl, getA11yReport, getVisualReport,
  listBaselines, listScanReports, revertBaseline,
} from '@/lib/api/scans';
import { keys } from '@/lib/query';
import {
  POLL_MS, SCAN_WORDS, a11yStatusText, countsSummary, formatWhen, isActive, pagesText, visualListText,
} from '@/lib/scans';
import { AccessibilityReport, GateBadge } from './accessibility-report';
import { GuardedImage } from './guarded-image';
import { ScanDialog } from './scan-dialog';
import { VisualReportView } from './visual-report';

type AnyReport = A11yReport & VisualReport;

/**
 * Standalone accessibility scans (spec 0011, AC-10) or visual checks (spec 0013, AC-9)
 * on the project dashboard: start one, follow it, open its report.
 */
export function ScanPanel({ kind, project }: { kind: ScanKind; project: Project }) {
  const words = SCAN_WORDS[kind];
  const canStart = useCan('Executions.edit');
  const client = useQueryClient();
  const [isDialogOpen, setIsDialogOpen] = useState(false);
  const [openReportId, setOpenReportId] = useState<string | null>(null);

  // Asks again while a scan runs. Leaving the page ends the query, and with it the polling.
  const reports = useQuery({
    queryKey: keys.scanReports(project.id, kind),
    queryFn: () => listScanReports<AnyReport>(project.id, kind),
    refetchInterval: (query) => ((query.state.data?.items ?? []).some((report) => isActive(report.status)) ? POLL_MS : false),
  });
  const items = reports.data?.items ?? [];
  const activeCount = items.filter((report) => isActive(report.status)).length;

  // A visual check that ends may have made new baselines.
  const [lastActive, setLastActive] = useState(activeCount);
  if (lastActive !== activeCount) {
    setLastActive(activeCount);
    if (kind === 'visual' && activeCount < lastActive) void client.invalidateQueries({ queryKey: keys.baselines(project.id) });
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle><h2>{words.title}</h2></CardTitle>
        <CardDescription>{words.intro}</CardDescription>
        <CardAction>
          <Button
            onClick={() => setIsDialogOpen(true)} disabled={!canStart}
            title={canStart ? undefined : `You need permission to edit executions to start a ${words.noun}.`}
          >
            {words.start}
          </Button>
        </CardAction>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        {!canStart && <p className="text-sm text-muted-foreground">Starting a {words.noun} needs the permission Executions.edit.</p>}
        <div aria-live="polite">
          {reports.isPending && <Skeleton className="h-24 w-full" />}
          {reports.error && !reports.data && (
            <LoadError what={kind === 'visual' ? 'Past visual checks' : 'Past scans'} error={reports.error} onRetry={() => void reports.refetch()} />
          )}
          {reports.data && !items.length && <p className="text-sm text-muted-foreground">{words.empty}</p>}
          {items.length > 0 && (
            <div className="overflow-x-auto rounded-md border">
              <Table>
                <caption className="sr-only">Past {kind === 'visual' ? 'visual checks' : 'accessibility scans'}, newest first</caption>
                <TableHeader>
                  <TableRow>
                    <TableHead>Started</TableHead>
                    <TableHead>Gate</TableHead>
                    {kind === 'accessibility' && <TableHead>Status</TableHead>}
                    <TableHead>Pages</TableHead>
                    {kind === 'accessibility' && <TableHead>Findings</TableHead>}
                    <TableHead><span className="sr-only">Actions</span></TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {items.map((report) => (
                    <ReportRow
                      key={report.id} kind={kind} report={report} isOpen={openReportId === report.id}
                      onOpen={() => setOpenReportId(report.id ?? null)}
                    />
                  ))}
                </TableBody>
              </Table>
            </div>
          )}
        </div>
        {kind === 'visual' && <Baselines projectId={project.id} />}
        {openReportId && <OpenReport key={openReportId} kind={kind} projectId={project.id} reportId={openReportId} />}
      </CardContent>
      <ScanDialog kind={kind} project={project} open={isDialogOpen} onOpenChange={setIsDialogOpen} />
    </Card>
  );
}

function ReportRow({ kind, report, isOpen, onOpen }: { kind: ScanKind; report: AnyReport; isOpen: boolean; onOpen: () => void }) {
  const when = formatWhen(report.created_at);
  if (isActive(report.status)) {
    return (
      <TableRow>
        <TableCell className="font-mono text-xs">{when}</TableCell>
        <TableCell><Badge variant="outline"><Spinner />{report.status === 'queued' ? 'Queued' : 'Running'}</Badge></TableCell>
        <TableCell colSpan={kind === 'accessibility' ? 4 : 2} />
      </TableRow>
    );
  }
  return (
    <TableRow>
      <TableCell className="font-mono text-xs">{when}</TableCell>
      <TableCell><GateBadge report={report} kind={kind} /></TableCell>
      {kind === 'accessibility' && <TableCell className="text-sm">{a11yStatusText(report)}</TableCell>}
      <TableCell className="text-sm whitespace-normal">{kind === 'accessibility' ? pagesText(report.pages) : visualListText(report)}</TableCell>
      {kind === 'accessibility' && <TableCell className="text-sm whitespace-normal">{countsSummary(report.counts)}</TableCell>}
      <TableCell className="text-right">
        <Button variant="outline" size="sm" onClick={onOpen} aria-pressed={isOpen}>
          View<span className="sr-only"> {kind === 'visual' ? 'visual check' : 'scan'} from {when}</span>
        </Button>
      </TableCell>
    </TableRow>
  );
}

function OpenReport({ kind, projectId, reportId }: { kind: ScanKind; projectId: string; reportId: string }) {
  const client = useQueryClient();
  const key = keys.scanReport(projectId, kind, reportId);
  const report = useQuery({
    queryKey: key,
    // One cache entry per kind, so the two shapes never mix.
    queryFn: () => (kind === 'accessibility' ? getA11yReport(projectId, reportId) : getVisualReport(projectId, reportId)) as Promise<AnyReport>,
  });
  const headingId = `${kind}-report-heading`;
  // Focus goes to the report heading once it is there, as in the old panel.
  const hasData = Boolean(report.data);
  useEffect(() => {
    if (hasData) document.getElementById(headingId)?.focus();
  }, [hasData, headingId]);

  if (report.isPending) return <Skeleton aria-busy className="h-40 w-full" />;
  if (!report.data) {
    return <LoadError what={kind === 'visual' ? 'The visual check' : 'The scan report'} error={report.error!} onRetry={() => void report.refetch()} />;
  }
  const title = `${kind === 'visual' ? 'Visual check' : 'Scan'} from ${formatWhen(report.data.created_at)}`;
  return (
    <div className="border-t pt-4">
      {kind === 'accessibility'
        ? <AccessibilityReport projectId={projectId} report={report.data} title={title} headingId={headingId} />
        : (
          <VisualReportView
            projectId={projectId} report={report.data} title={title} headingId={headingId}
            onUpdated={(updated) => {
              client.setQueryData(key, updated);
              void client.invalidateQueries({ queryKey: keys.scanReports(projectId, kind) });
              void client.invalidateQueries({ queryKey: keys.baselines(projectId) });
            }}
          />
        )}
    </div>
  );
}

/** The approved baseline of each page, with revert (spec 0013, AC-10). */
function Baselines({ projectId }: { projectId: string }) {
  const baselines = useQuery({ queryKey: keys.baselines(projectId), queryFn: () => listBaselines(projectId) });
  if (baselines.isPending) return null;
  if (!baselines.data) return <p className="text-sm text-muted-foreground">Could not load baselines: {baselines.error?.message}</p>;
  const items = baselines.data.items;
  if (!items.length) return <p className="text-sm text-muted-foreground">No baselines yet.</p>;
  return (
    <details className="rounded-md border px-3 py-2">
      <summary className="cursor-pointer text-sm font-medium">Baselines ({items.length})</summary>
      <div className="mt-3 overflow-x-auto">
        <Table>
          <caption className="sr-only">Approved baseline of each page</caption>
          <TableHeader>
            <TableRow>
              <TableHead>Page</TableHead>
              <TableHead>Version</TableHead>
              <TableHead>Approved</TableHead>
              <TableHead><span className="sr-only">Actions</span></TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {items.map((baseline) => <BaselineRow key={baseline.id} projectId={projectId} baseline={baseline} />)}
          </TableBody>
        </Table>
      </div>
    </details>
  );
}

function BaselineRow({ projectId, baseline }: { projectId: string; baseline: VisualBaseline }) {
  const client = useQueryClient();
  const canEdit = useCan('Executions.edit');
  const [isShown, setIsShown] = useState(false);
  const revert = useMutation({
    mutationFn: () => revertBaseline(projectId, baseline.id),
    onSuccess: () => toast.success('Baseline reverted to the previous version.'),
    onSettled: () => client.invalidateQueries({ queryKey: keys.baselines(projectId) }),
  });
  const rowId = `baseline-${baseline.id}`;
  return (
    <>
      <TableRow>
        <TableCell className="max-w-64 break-all whitespace-normal">
          <code className="font-mono text-xs">{baseline.path_key}</code> <span className="text-xs text-muted-foreground">{baseline.viewport}</span>
        </TableCell>
        <TableCell className="font-mono text-xs">v{baseline.version}</TableCell>
        <TableCell className="text-xs">
          {formatWhen(baseline.approved_at)}{!baseline.approved_by && <span className="text-muted-foreground"> (first capture)</span>}
        </TableCell>
        <TableCell className="text-right">
          <div className="flex justify-end gap-2">
            <Button variant="outline" size="sm" aria-expanded={isShown} aria-controls={rowId} onClick={() => setIsShown(!isShown)}>
              {isShown ? 'Hide' : 'Show'}<span className="sr-only"> baseline of {baseline.path_key}</span>
            </Button>
            {canEdit && baseline.version > 1 && (
              <Button variant="outline" size="sm" onClick={() => revert.mutate()} disabled={revert.isPending}>
                {revert.isPending && <Spinner data-icon="inline-start" />}Revert to v{baseline.version - 1}
              </Button>
            )}
          </div>
        </TableCell>
      </TableRow>
      {isShown && (
        <TableRow id={rowId}>
          <TableCell colSpan={4}>
            <GuardedImage
              src={baselineImageUrl(projectId, baseline.id)} alt={`Baseline v${baseline.version} of ${baseline.path_key}`}
              className="max-h-96 w-fit rounded-md border"
            />
          </TableCell>
        </TableRow>
      )}
    </>
  );
}
