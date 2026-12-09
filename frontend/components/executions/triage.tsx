'use client';

import type { ReactNode } from 'react';
import { useRouter } from 'next/navigation';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { BugIcon, ExternalLinkIcon } from 'lucide-react';
import { AiLabel } from '@/components/ai-label';
import { LoadError } from '@/components/page';
import { useCan } from '@/components/shell/providers';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Skeleton } from '@/components/ui/skeleton';
import { Spinner } from '@/components/ui/spinner';
import { type SavedRun, draftBugReport, getRunDetail } from '@/lib/api/executions';
import { STILL_RUNNING_TEXT, analysisInterval, isAnalysisPending } from '@/lib/analysis';
import { categoryVariant, flakyText, isFailure, triagePercent } from '@/lib/executions';
import { keys } from '@/lib/query';
import { routes } from '@/lib/routes';

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-0.5">
      <dt className="text-xs font-medium tracking-wide text-muted-foreground uppercase">{label}</dt>
      <dd className="break-words">{children}</dd>
    </div>
  );
}

/** A link to the Jira bug of a run, opened in a new tab. */
export function JiraLink({ run }: { run: Pick<SavedRun, 'jira_bug_id' | 'jira_bug_url'> }) {
  if (!run.jira_bug_id || !run.jira_bug_url) return null;
  return (
    <a href={run.jira_bug_url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 font-mono text-primary hover:underline">
      {run.jira_bug_id}<ExternalLinkIcon aria-hidden className="size-3" /><span className="sr-only">(opens in a new tab)</span>
    </a>
  );
}

/**
 * Where the failure analysis stands (spec 0024): "Analysing" in lists and "Analysis running"
 * on a run while it is pending, "Fallback analysis" when the AI could not run. Else nothing.
 */
export function AnalysisTag({ run, isDetails = false, isTimedOut = false }: {
  run: Pick<SavedRun, 'analysis_status'>; isDetails?: boolean; isTimedOut?: boolean;
}) {
  if (isAnalysisPending(run)) {
    return (
      <Badge role="status" variant="secondary" title="The AI failure analysis is still running">
        {isTimedOut ? STILL_RUNNING_TEXT : isDetails ? 'Analysis running' : 'Analysing'}
      </Badge>
    );
  }
  if (run.analysis_status === 'fallback') {
    return <Badge variant="outline" title="The AI analysis could not run, so this is the fallback result">Fallback analysis</Badge>;
  }
  return null;
}

/** What the failure analysis found. Text from the run stays plain text. */
export function TriageFindings({ run, isFull = false, isTimedOut = false }: { run: SavedRun; isFull?: boolean; isTimedOut?: boolean }) {
  if (isAnalysisPending(run)) {
    return (
      <div className="flex flex-wrap items-center gap-3">
        <AnalysisTag run={run} isDetails isTimedOut={isTimedOut} />
        <p className="text-muted-foreground">The category and root cause appear here when the AI failure analysis finishes.</p>
      </div>
    );
  }
  if (!run.failure_category || run.failure_category === 'None') {
    return <p className="text-muted-foreground">No triage findings{isFailure(run.status) ? ' yet. The analysis may still be running.' : ' for a run that passed.'}</p>;
  }
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-2">
        <Badge variant={categoryVariant(run.failure_category)}>{run.failure_category}</Badge>
        <AnalysisTag run={run} />
        <AiLabel provenance={run.ai_provenance?.analysis} label="AI suggestion" />
      </div>
      <dl className="grid grid-cols-2 gap-3 text-sm">
        <Fact label="Suggest retry">{run.suggest_retry ? 'Yes' : 'No'}</Fact>
        <Fact label="Retest candidate">{run.retest_pending_candidate ? 'Yes' : 'No'}</Fact>
        <Fact label="Confidence"><span className="font-mono">{triagePercent(run.confidence)}</span></Fact>
        <Fact label="Flaky score"><span className="font-mono">{isFull ? flakyText(run) : triagePercent(run.flaky_score)}</span></Fact>
      </dl>
      <dl className="flex flex-col gap-3 text-sm">
        <Fact label="Root cause">{run.root_cause_summary || 'N/A'}</Fact>
        {run.failing_step && <Fact label="Failing step"><code className="font-mono text-xs">{run.failing_step}</code></Fact>}
        {isFull && (
          <>
            <Fact label="Trace analysis">{run.trace_analysis || 'N/A'}</Fact>
            <Fact label="Screenshot findings">{run.screenshot_findings || 'N/A'}</Fact>
            <Fact label="Frontend error">{run.frontend_error_detected ? run.frontend_error_details || 'Yes' : 'None found'}</Fact>
          </>
        )}
        {(isFull || Boolean(run.evidence?.length)) && (
          <Fact label="Evidence">
            {run.evidence?.length ? (
              <ul className="list-disc pl-5 font-mono text-xs">{run.evidence.map((line, index) => <li key={index}>{line}</li>)}</ul>
            ) : 'N/A'}
          </Fact>
        )}
      </dl>
    </div>
  );
}

/** Opens the run's bug report, drafting one first when it has none. Needs `Executions.edit` to draft. */
export function BugReportButton({ projectId, run, onDone }: { projectId: string; run: SavedRun; onDone?: () => void }) {
  const router = useRouter();
  const client = useQueryClient();
  const canEdit = useCan('Executions.edit');
  const draft = useMutation({
    mutationFn: () => draftBugReport(projectId, run.id),
    onSuccess: (report) => {
      void client.invalidateQueries({ queryKey: keys.savedRuns(projectId) });
      onDone?.();
      router.push(routes.bugs(projectId, { report: report.id }));
    },
  });
  if (!isFailure(run.status) || (!run.bug_report_id && !canEdit)) return null;
  if (run.bug_report_id) {
    return (
      <Button variant="outline" onClick={() => { onDone?.(); router.push(routes.bugs(projectId, { report: run.bug_report_id! })); }}>
        <BugIcon data-icon="inline-start" />View bug report
      </Button>
    );
  }
  return (
    <Button variant="outline" disabled={draft.isPending} onClick={() => draft.mutate()}>
      {draft.isPending ? <Spinner data-icon="inline-start" /> : <BugIcon data-icon="inline-start" />}
      {draft.isPending ? 'Drafting the bug report' : 'Report bug'}
    </Button>
  );
}

/** The triage of one run. It loads the run again, because the analysis is saved after the list. */
export function TriageDialog({ projectId, executionId, onClose }: { projectId: string; executionId: string | null; onClose: () => void }) {
  const detail = useQuery({
    queryKey: keys.runDetail(projectId, executionId ?? ''),
    queryFn: () => getRunDetail(projectId, executionId!),
    enabled: executionId !== null,
    staleTime: 0,
    refetchInterval: (query) =>
      analysisInterval({ isPending: isAnalysisPending(query.state.data?.execution), error: query.state.error, isTimedOut: false }),
  });
  const run = detail.data?.execution;

  return (
    <Dialog open={executionId !== null} onOpenChange={(open) => { if (!open) onClose(); }}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>Triage details</DialogTitle>
          <DialogDescription>Run <span className="font-mono">{executionId}</span></DialogDescription>
        </DialogHeader>
        {detail.isPending && <Skeleton className="h-48 w-full" />}
        {detail.error && <LoadError what="The triage" error={detail.error} onRetry={() => void detail.refetch()} />}
        {run && (
          <div className="flex flex-col gap-4">
            <TriageFindings run={run} isFull />
            {run.jira_bug_id && <p className="text-sm">Jira bug: <JiraLink run={run} /></p>}
          </div>
        )}
        <DialogFooter>
          {run && <BugReportButton projectId={projectId} run={run} onDone={onClose} />}
          <DialogClose render={<Button type="button" variant="outline" />}>Close</DialogClose>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
