'use client';

import { useEffect, useRef, useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { toast } from 'sonner';
import { useCan } from '@/components/shell/providers';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Spinner } from '@/components/ui/spinner';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import {
  type VisualPage, type VisualReport, approveAllVisualPages, approveVisualPage, rejectVisualPage, visualImageUrl,
} from '@/lib/api/scans';
import {
  REVIEW_LABEL, STATUS_LOOK, VERDICT_LABEL, VISUAL_DISCLAIMER, notCapturedReason, pendingChanges, visualChangeText,
} from '@/lib/scans';
import { GateBadge, ReportHeader } from './accessibility-report';
import { GuardedImage } from './guarded-image';

/** The pages of one visual report, with review, approve, and reject (spec 0013, AC-10). */
export function VisualReportView({ projectId, report, onUpdated, title = 'Visual regression', headingId }: {
  projectId: string;
  report: VisualReport;
  /** Gets the report FastAPI answers after a decision. */
  onUpdated: (report: VisualReport) => void;
  title?: string;
  headingId?: string;
}) {
  const canEdit = useCan('Executions.edit');
  const [openPageId, setOpenPageId] = useState<string | null>(null);
  const reviewButtons = useRef(new Map<string, HTMLButtonElement>());
  const pending = pendingChanges(report);
  const header = <ReportHeader title={title} headingId={headingId} gate={<GateBadge report={report} kind="visual" />} mode={report.gate_mode} />;

  const approveAll = useMutation({
    mutationFn: () => approveAllVisualPages(projectId, report.id!),
    onSuccess: (updated) => {
      toast.success('All pending changes approved.');
      onUpdated(updated);
    },
  });

  const reason = notCapturedReason(report);
  if (reason) {
    return (
      <div className="flex flex-col gap-3">
        {header}
        <p className="text-sm text-muted-foreground">{reason}</p>
      </div>
    );
  }
  const pages = report.pages ?? [];
  const counts = report.counts ?? {};
  const openPage = pages.find((page) => page.page_id === openPageId) ?? null;

  return (
    <div className="flex flex-col gap-4">
      {header}
      <p className="text-sm text-muted-foreground">
        Viewport {report.viewport}, threshold {report.threshold_percent}% of pixels. A new page&apos;s first screenshot becomes its baseline.
      </p>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <ul aria-label="Pages by result" className="flex flex-wrap gap-2 text-sm">
          <li className="rounded-md border px-3 py-1.5"><strong className="font-mono">{counts.changed ?? 0}</strong> changed</li>
          <li className="rounded-md border px-3 py-1.5"><strong className="font-mono">{counts.new ?? 0}</strong> new</li>
          <li className="rounded-md border px-3 py-1.5"><strong className="font-mono">{counts.unchanged ?? 0}</strong> unchanged</li>
          <li className="rounded-md border px-3 py-1.5"><strong className="font-mono">{(counts.error ?? 0) + (counts.skipped ?? 0)}</strong> not compared</li>
        </ul>
        {pending > 0 && canEdit && (
          <Button onClick={() => approveAll.mutate()} disabled={approveAll.isPending}>
            {approveAll.isPending && <Spinner data-icon="inline-start" />}Approve all {pending} change{pending === 1 ? '' : 's'}
          </Button>
        )}
      </div>
      {pages.length ? (
        <div className="overflow-x-auto rounded-md border">
          <Table>
            <caption className="sr-only">Captured pages and how they compare with their baselines</caption>
            <TableHeader>
              <TableRow>
                <TableHead>Page</TableHead>
                <TableHead>Result</TableHead>
                <TableHead>Change</TableHead>
                <TableHead>AI triage</TableHead>
                <TableHead><span className="sr-only">Actions</span></TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {pages.map((page) => {
                const look = STATUS_LOOK[page.status] ?? { label: page.status, badge: 'outline' as const };
                const canReview = page.status === 'changed' || page.status === 'new';
                return (
                  <TableRow key={page.page_id}>
                    <TableCell className="max-w-64 break-all whitespace-normal"><code className="font-mono text-xs">{page.path_key}</code></TableCell>
                    <TableCell>
                      <div className="flex flex-wrap gap-1">
                        <Badge variant={look.badge}>{look.label}</Badge>
                        {page.review && <Badge variant="outline">{REVIEW_LABEL[page.review] ?? page.review}</Badge>}
                      </div>
                    </TableCell>
                    <TableCell className="text-sm text-muted-foreground">{visualChangeText(page)}</TableCell>
                    <TableCell className="max-w-72 whitespace-normal">
                      {page.ai_verdict && <Badge variant="outline">{VERDICT_LABEL[page.ai_verdict] ?? page.ai_verdict}</Badge>}
                      {page.ai_summary && <p className="mt-1 text-xs text-muted-foreground">{page.ai_summary}</p>}
                    </TableCell>
                    <TableCell className="text-right">
                      {canReview && (
                        <Button
                          variant="outline" size="sm"
                          ref={(node) => { if (node) reviewButtons.current.set(page.page_id, node); }}
                          aria-expanded={openPageId === page.page_id}
                          onClick={() => setOpenPageId(page.page_id)}
                        >
                          Review<span className="sr-only"> {page.path_key}</span>
                        </Button>
                      )}
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        </div>
      ) : <p className="text-sm text-muted-foreground">No pages were captured.</p>}
      {openPage && (
        <ReviewPanel
          key={openPage.page_id} projectId={projectId} reportId={report.id!} page={openPage} canEdit={canEdit}
          onUpdated={onUpdated}
          onClose={() => {
            setOpenPageId(null);
            reviewButtons.current.get(openPage.page_id)?.focus();
          }}
        />
      )}
      <p className="text-xs text-muted-foreground">{VISUAL_DISCLAIMER}</p>
    </div>
  );
}

type View = 'side' | 'diff' | 'slider';

function ReviewPanel({ projectId, reportId, page, canEdit, onUpdated, onClose }: {
  projectId: string;
  reportId: string;
  page: VisualPage;
  canEdit: boolean;
  onUpdated: (report: VisualReport) => void;
  onClose: () => void;
}) {
  const [view, setView] = useState<View>('side');
  const [reveal, setReveal] = useState(50);
  const heading = useRef<HTMLHeadingElement>(null);
  // Focus moves to the panel once, when it opens.
  useEffect(() => heading.current?.focus(), []);
  const isChanged = page.status === 'changed';
  const image = (kind: 'baseline' | 'current' | 'diff') => visualImageUrl(projectId, reportId, kind, page.page_id);

  const decide = useMutation({
    mutationFn: (decision: 'approve' | 'reject') => (decision === 'approve'
      ? approveVisualPage(projectId, reportId, page.page_id)
      : rejectVisualPage(projectId, reportId, page.page_id)),
    onSuccess: (updated, decision) => {
      toast.success(decision === 'approve' ? 'Approved. This capture is now the baseline.' : 'Change rejected. The baseline is unchanged.');
      onUpdated(updated);
    },
  });

  return (
    <section aria-labelledby={`review-${page.page_id}`} className="flex flex-col gap-4 rounded-lg border bg-muted/30 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 id={`review-${page.page_id}`} tabIndex={-1} ref={heading} className="font-mono text-sm font-semibold break-all outline-none">
          {page.path_key}
        </h3>
        <Button variant="outline" size="sm" onClick={onClose}>Close<span className="sr-only"> review</span></Button>
      </div>
      {page.ai_summary && (
        <p className="text-sm">
          <Badge variant="outline">{VERDICT_LABEL[page.ai_verdict ?? 'unknown'] ?? ''}</Badge> {page.ai_summary}
        </p>
      )}
      {isChanged && (
        <div role="radiogroup" aria-label="Comparison view" className="flex flex-wrap gap-4 text-sm">
          {(['side', 'diff', 'slider'] as const).map((option) => (
            <label key={option} className="flex items-center gap-2">
              <input type="radio" name={`view-${page.page_id}`} value={option} checked={view === option} onChange={() => setView(option)} className="accent-primary" />
              {{ side: 'Side by side', diff: 'Diff', slider: 'Slider' }[option]}
            </label>
          ))}
        </div>
      )}
      {view === 'side' && (
        <div className="grid gap-4 md:grid-cols-2">
          <figure className="flex flex-col gap-1">
            <GuardedImage src={image('baseline')} alt={`Approved baseline of ${page.path_key}`} className="w-full rounded-md border" />
            <figcaption className="text-xs text-muted-foreground">Baseline{page.baseline_version ? ` v${page.baseline_version}` : ''}</figcaption>
          </figure>
          {isChanged && (
            <figure className="flex flex-col gap-1">
              <GuardedImage src={image('current')} alt={`New capture of ${page.path_key}`} className="w-full rounded-md border" />
              <figcaption className="text-xs text-muted-foreground">This run</figcaption>
            </figure>
          )}
        </div>
      )}
      {view === 'diff' && (
        <figure className="flex flex-col gap-1">
          <GuardedImage src={image('diff')} alt={`Changed pixels of ${page.path_key} shown in red`} className="w-full rounded-md border" />
          <figcaption className="text-xs text-muted-foreground">Changed pixels in red</figcaption>
        </figure>
      )}
      {view === 'slider' && (
        <div className="flex flex-col gap-2">
          <div className="relative overflow-hidden rounded-md border">
            <GuardedImage src={image('baseline')} alt="" aria-hidden className="block w-full" />
            {/* The new capture on top, cut off at the slider. */}
            <GuardedImage
              src={image('current')} alt="" aria-hidden
              className="absolute inset-0 block w-full"
              style={{ clipPath: `inset(0 ${100 - reveal}% 0 0)` }}
            />
          </div>
          <label className="flex items-center gap-3 text-sm">
            Reveal the new capture
            <input type="range" min={0} max={100} value={reveal} onChange={(event) => setReveal(Number(event.target.value))} className="flex-1 accent-primary" />
          </label>
        </div>
      )}
      {canEdit && page.review !== 'approved' && (
        <div className="flex flex-wrap gap-2">
          <Button onClick={() => decide.mutate('approve')} disabled={decide.isPending}>
            {decide.isPending && decide.variables === 'approve' && <Spinner data-icon="inline-start" />}
            {isChanged ? 'Approve as new baseline' : 'Approve baseline'}
          </Button>
          {isChanged && page.review !== 'rejected' && (
            <Button variant="outline" onClick={() => decide.mutate('reject')} disabled={decide.isPending}>
              {decide.isPending && decide.variables === 'reject' && <Spinner data-icon="inline-start" />}Reject change
            </Button>
          )}
        </div>
      )}
    </section>
  );
}
