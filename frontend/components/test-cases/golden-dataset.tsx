'use client';

import { useRef, useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { ChevronDownIcon, CircleAlertIcon, DownloadIcon, GaugeIcon, PlusIcon, Trash2Icon, UploadIcon } from 'lucide-react';
import { toast } from 'sonner';
import { useCan } from '@/components/shell/providers';
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog';
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
import { Badge } from '@/components/ui/badge';
import { Button, buttonVariants } from '@/components/ui/button';
import { Spinner } from '@/components/ui/spinner';
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip';
import { ApiError } from '@/lib/api/client';
import {
  type GoldenCase, deleteAllGoldenCases, getGoldenScoringRun, goldenTemplateUrl, listGoldenCases, previewGoldenImport, startGoldenScoring,
} from '@/lib/api/golden';
import { type GoldenMatch, getGoldenComparison } from '@/lib/api/test-cases';
import { GOLDEN_ACCEPT, GOLDEN_MAX_BYTES, goldenTone, hasGoldenCases } from '@/lib/golden';
import { keys } from '@/lib/query';
import { cn } from '@/lib/utils';
import { GoldenCaseDialog, GoldenCaseTable, useGoldenRefresh } from './golden-cases';
import { type GoldenPreview, GoldenJiraDialog, GoldenPreviewDialog } from './golden-import';

export interface GoldenView {
  /** Shown as the Golden match column, keyed by test case ID. Null hides the column. */
  comparison: Record<string, GoldenMatch> | null;
  /** Why the column is hidden although it should show. */
  problem: string | null;
}

/** The stored golden scores of the project's test cases (spec 0023, AC-21). */
export function useGolden(projectId: string): GoldenView {
  const comparison = useQuery({ queryKey: keys.goldenComparison(projectId), queryFn: () => getGoldenComparison(projectId) });
  if (comparison.error) return { comparison: null, problem: comparison.error.message };
  return { comparison: hasGoldenCases(comparison.data) ? comparison.data! : null, problem: null };
}

const plural = (count: number, one: string) => `${count} ${one}${count === 1 ? '' : 's'}`;

/** The golden set of the project: summary, template, file and Jira import, hand edits, scoring, and delete all (spec 0023). */
export function GoldenDatasetPanel({ projectId }: { projectId: string }) {
  const canView = useCan('GoldenDataset.view');
  const canCreate = useCan('GoldenDataset.create');
  const canDelete = useCan('GoldenDataset.delete');
  const input = useRef<HTMLInputElement>(null);
  const [preview, setPreview] = useState<GoldenPreview | null>(null);
  const [isJiraOpen, setIsJiraOpen] = useState(false);
  const [isListOpen, setIsListOpen] = useState(false);
  // Undefined: closed. Null: a new case.
  const [editing, setEditing] = useState<GoldenCase | null | undefined>(undefined);
  const [isDeleting, setIsDeleting] = useState(false);
  const [runId, setRunId] = useState<string | null>(null);

  const list = useQuery({ queryKey: keys.goldenCases(projectId), queryFn: () => listGoldenCases(projectId, { limit: 1 }), enabled: canView });
  const refresh = useGoldenRefresh(projectId);

  const run = useQuery({
    queryKey: keys.goldenRun(projectId, runId ?? ''),
    queryFn: async () => {
      const progress = await getGoldenScoringRun(projectId, runId!);
      if (progress.status !== 'running') {
        setRunId(null);
        await refresh();
        if (progress.status === 'completed' && progress.failed_count === 0) toast.success(`Scored ${plural(progress.done, 'test case')}`);
        else toast.error(`Scoring finished with ${plural(progress.failed_count, 'failure')}`);
      }
      return progress;
    },
    enabled: runId !== null,
    refetchInterval: 1500,
  });

  const read = useMutation({
    mutationFn: (file: File) => previewGoldenImport(projectId, file),
    onSuccess: (data) => setPreview({ preview: data, source: 'upload' }),
  });
  const score = useMutation({
    mutationFn: () => startGoldenScoring(projectId),
    onSuccess: ({ run_id: id }) => setRunId(id),
    onError: (error) => {
      // One run per project: follow the run that is already going.
      const going = error instanceof ApiError && error.status === 409 ? (error.detail as { run_id?: string } | undefined)?.run_id : undefined;
      if (going) setRunId(going);
      else toast.error(error.message);
    },
  });
  const removeAll = useMutation({
    mutationFn: () => deleteAllGoldenCases(projectId),
    onSuccess: ({ deleted }) => toast.success(`Removed ${plural(deleted, 'golden case')}`),
    onError: (error) => toast.error(error.message),
    onSettled: refresh,
  });

  const choose = (file: File | undefined) => {
    if (input.current) input.current.value = '';
    if (!file) return;
    if (!/\.(csv|xlsx|json|pdf|docx)$/i.test(file.name)) {
      toast.error('Import a .csv, .xlsx, .json, .pdf, or .docx file.');
      return;
    }
    if (file.size > GOLDEN_MAX_BYTES) {
      toast.error('The file is larger than 10 MB.');
      return;
    }
    read.mutate(file);
  };

  if (!canView) return null;
  const summary = list.data?.summary;
  const count = summary?.count ?? 0;
  const isScoring = runId !== null || score.isPending;
  const isBusy = read.isPending || removeAll.isPending;

  return (
    <div className="flex flex-wrap items-center gap-2 text-sm" role="group" aria-label="Golden dataset">
      <span className="font-medium">Golden dataset</span>
      <span className="text-muted-foreground">
        {list.isPending && 'Loading…'}
        {list.error && `Could not load: ${list.error.message}`}
        {summary && (count === 0
          ? 'None. Import reference test cases to score the generated ones.'
          : [
            plural(count, 'golden case'),
            summary.average_score !== null && `average score ${Math.round(summary.average_score)}%`,
            summary.coverage_gaps !== null && plural(summary.coverage_gaps, 'coverage gap'),
          ].filter(Boolean).join(' · '))}
      </span>
      {(isBusy || isScoring) && <Spinner />}
      {isScoring && (
        <span className="text-muted-foreground" aria-live="polite">
          {run.data ? `Scoring ${run.data.done} of ${run.data.total}` : 'Starting scoring'}
        </span>
      )}
      <a href={goldenTemplateUrl(projectId)} download className={cn(buttonVariants({ variant: 'ghost', size: 'sm' }))}>
        <DownloadIcon data-icon="inline-start" />Template
      </a>
      {canCreate && (
        <>
          <input
            ref={input} type="file" accept={GOLDEN_ACCEPT} className="sr-only" tabIndex={-1} aria-hidden
            onChange={(event) => choose(event.target.files?.[0])}
          />
          <Button variant="outline" size="sm" disabled={isBusy} onClick={() => input.current?.click()}>
            {read.isPending ? <Spinner data-icon="inline-start" /> : <UploadIcon data-icon="inline-start" />}
            {read.isPending ? (/\.(pdf|docx)$/i.test(read.variables?.name ?? '') ? 'Reading the document' : 'Reading the file') : 'Import file'}
          </Button>
          <Button variant="outline" size="sm" disabled={isBusy} onClick={() => setIsJiraOpen(true)}>
            <UploadIcon data-icon="inline-start" />Import from Jira
          </Button>
          <Button variant="outline" size="sm" disabled={isBusy} onClick={() => setEditing(null)}>
            <PlusIcon data-icon="inline-start" />Add case
          </Button>
          {/* AC-2: no golden cases, nothing to score against. */}
          <Button
            variant="outline" size="sm" disabled={isScoring || count === 0} title={count === 0 ? 'Add golden cases first' : undefined}
            onClick={() => score.mutate()}
          >
            <GaugeIcon data-icon="inline-start" />Score test cases
          </Button>
        </>
      )}
      {canDelete && count > 0 && (
        <Button variant="outline" size="sm" disabled={isBusy} onClick={() => setIsDeleting(true)}>
          <Trash2Icon data-icon="inline-start" />Delete all
        </Button>
      )}

{count > 0 && (
        <Button variant="ghost" size="sm" aria-expanded={isListOpen} aria-controls="golden-case-list" onClick={() => setIsListOpen(!isListOpen)}>
          <ChevronDownIcon data-icon="inline-start" className={cn('transition-transform', isListOpen && 'rotate-180')} />
          {isListOpen ? 'Hide golden cases' : 'Show golden cases'}
        </Button>
      )}
      {count > 0 && isListOpen && (
        <div id="golden-case-list" className="basis-full">
          <GoldenCaseTable projectId={projectId} isScored={(summary?.scored_count ?? 0) > 0} onEdit={setEditing} />
        </div>
      )}

      <GoldenJiraDialog
        projectId={projectId} open={isJiraOpen} onClose={() => setIsJiraOpen(false)}
        onPreview={(next) => { setIsJiraOpen(false); setPreview(next); }}
      />
      {preview && (
        <GoldenPreviewDialog
          projectId={projectId} current={preview} list={list.data} onClose={() => setPreview(null)}
          onSaved={() => { setPreview(null); setIsListOpen(true); void refresh(); }}
        />
      )}
      <GoldenCaseDialog projectId={projectId} item={editing} onClose={() => setEditing(undefined)} />

      <AlertDialog open={isDeleting} onOpenChange={setIsDeleting}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete every golden case?</AlertDialogTitle>
            <AlertDialogDescription>
              {plural(count, 'golden case')} and their scores are deleted, and the Test Cases table stops showing the Golden match column.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              variant="destructive"
              onClick={() => {
                setIsDeleting(false);
                removeAll.mutate();
              }}
            >
              Delete all
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}

/** Says why the Golden match column is hidden. Never shows a made up score on every row instead. */
export function GoldenProblem({ problem }: { problem: string }) {
  return (
    <Alert variant="destructive">
      <CircleAlertIcon />
      <AlertTitle>The Golden match column is hidden</AlertTitle>
      <AlertDescription>{problem}</AlertDescription>
    </Alert>
  );
}

const VERDICT = { match: 'Match', partial: 'Partial', no_match: 'No match' } as const;

/** The stored score as a badge, with the judge's reason on hover or keyboard focus (spec 0023, AC-21). */
export function GoldenMatchCell({ match, title }: { match: GoldenMatch; title: string }) {
  if (match.status === 'na') return <span className="text-muted-foreground">N/A</span>;
  if (match.status === 'not_scored' || match.similarity_percentage === null) return <span className="text-muted-foreground">Not scored</span>;
  const score = Math.round(match.similarity_percentage);
  const verdict = match.verdict ? VERDICT[match.verdict] : '';
  const against = match.golden_test_case ? `, against ${match.golden_test_case.ref_id}` : '';
  return (
    <Tooltip>
      <TooltipTrigger
        render={<button type="button" className="inline-flex items-center gap-1 rounded-4xl outline-none focus-visible:ring-2 focus-visible:ring-ring" />}
        aria-label={`Golden match ${score}% (${verdict}) for ${title}${against}${match.stale ? ', out of date' : ''}`}
      >
        <Badge variant={goldenTone(score)} className="font-mono">{score}%</Badge>
        {match.stale && <span className="text-xs text-muted-foreground">stale</span>}
      </TooltipTrigger>
      <TooltipContent side="left" className="max-w-sm flex-col items-start gap-1">
        {match.golden_test_case && <span className="font-medium">{match.golden_test_case.ref_id}: {match.golden_test_case.title}</span>}
        <span>{verdict}{match.reason ? `: ${match.reason}` : ''}</span>
        {match.stale && <span>Changed since it was scored. Score again to refresh.</span>}
      </TooltipContent>
    </Tooltip>
  );
}
