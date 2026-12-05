'use client';

import { useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { CircleAlertIcon, Trash2Icon, UploadIcon } from 'lucide-react';
import { toast } from 'sonner';
import { useCan } from '@/components/shell/providers';
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog';
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Spinner } from '@/components/ui/spinner';
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip';
import { getProject, removeGoldenDataset, uploadGoldenDataset } from '@/lib/api/projects';
import { type GoldenMatch, getGoldenComparison } from '@/lib/api/test-cases';
import { GOLDEN_ACCEPT, GOLDEN_MAX_BYTES, goldenTone } from '@/lib/golden';
import { keys } from '@/lib/query';

export interface GoldenView {
  /** Shown as the Golden match column, keyed by test case ID. Null hides the column. */
  comparison: Record<string, GoldenMatch> | null;
  /** Why the column is hidden although the project has a golden file. */
  problem: string | null;
}

/** The golden file of the project and its comparison (spec 0014, AC-26, AC-27). */
export function useGolden(projectId: string): GoldenView {
  const project = useQuery({ queryKey: keys.project(projectId), queryFn: () => getProject(projectId) });
  const hasFile = Boolean(project.data?.golden_dataset);
  const comparison = useQuery({
    queryKey: keys.goldenComparison(projectId),
    queryFn: () => getGoldenComparison(projectId),
    enabled: hasFile,
  });
  if (!hasFile) return { comparison: null, problem: null };
  if (comparison.error) return { comparison: null, problem: comparison.error.message };
  return { comparison: comparison.data ?? null, problem: null };
}

/** The file name and case count, with upload, replace, and remove for `Projects.edit` (AC-24). */
export function GoldenDatasetFile({ projectId }: { projectId: string }) {
  const client = useQueryClient();
  const canEdit = useCan('Projects.edit');
  const input = useRef<HTMLInputElement>(null);
  const [isConfirming, setIsConfirming] = useState(false);
  const project = useQuery({ queryKey: keys.project(projectId), queryFn: () => getProject(projectId) });
  const golden = project.data?.golden_dataset ?? null;

  const refresh = () => Promise.all([
    client.invalidateQueries({ queryKey: keys.project(projectId) }),
    client.invalidateQueries({ queryKey: keys.goldenComparison(projectId) }),
  ]);
  const upload = useMutation({
    mutationFn: (file: File) => uploadGoldenDataset(projectId, file),
    onSuccess: (saved) => toast.success(`Golden file saved with ${saved.case_count} test cases`),
    onSettled: refresh,
  });
  const remove = useMutation({
    mutationFn: () => removeGoldenDataset(projectId),
    onSuccess: () => toast.success('Golden file removed'),
    onSettled: refresh,
  });
  const isBusy = upload.isPending || remove.isPending;

  const choose = (file: File | undefined) => {
    if (input.current) input.current.value = '';
    if (!file) return;
    if (!/\.(pdf|csv)$/i.test(file.name)) {
      toast.error('Upload a .pdf or .csv file.');
      return;
    }
    if (file.size > GOLDEN_MAX_BYTES) {
      toast.error('The golden file is larger than 10 MB.');
      return;
    }
    upload.mutate(file);
  };

  if (!golden && !canEdit) return null;
  return (
    <div className="flex flex-wrap items-center gap-2 text-sm" role="group" aria-label="Golden dataset">
      <span className="font-medium">Golden dataset</span>
      <span className="text-muted-foreground">
        {golden
          ? `${golden.filename} · ${golden.case_count} test ${golden.case_count === 1 ? 'case' : 'cases'} · uploaded ${new Date(golden.uploaded_at).toLocaleDateString()}`
          : 'None. Upload reference test cases to score the generated ones.'}
      </span>
      {isBusy && <Spinner />}
      {canEdit && (
        <>
          <input
            ref={input} type="file" accept={GOLDEN_ACCEPT} className="sr-only" tabIndex={-1} aria-hidden
            onChange={(event) => choose(event.target.files?.[0])}
          />
          <Button variant="outline" size="sm" disabled={isBusy} onClick={() => input.current?.click()}>
            <UploadIcon data-icon="inline-start" />{golden ? 'Replace' : 'Upload PDF or CSV'}
          </Button>
          {golden && (
            <Button variant="outline" size="sm" disabled={isBusy} onClick={() => setIsConfirming(true)}>
              <Trash2Icon data-icon="inline-start" />Remove
            </Button>
          )}
        </>
      )}
      <AlertDialog open={isConfirming} onOpenChange={setIsConfirming}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Remove the golden file?</AlertDialogTitle>
            <AlertDialogDescription>
              {golden?.filename} is deleted, and the Test Cases table stops showing the Golden match column.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              variant="destructive"
              onClick={() => {
                setIsConfirming(false);
                remove.mutate();
              }}
            >
              Remove
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}

/** Says why the Golden match column is hidden (AC-26). Never shows "No match" on every row instead. */
export function GoldenProblem({ problem }: { problem: string }) {
  return (
    <Alert variant="destructive">
      <CircleAlertIcon />
      <AlertTitle>The Golden match column is hidden</AlertTitle>
      <AlertDescription>{problem}</AlertDescription>
    </Alert>
  );
}

/** The overall score as a badge, with the match details on hover or keyboard focus (AC-26). */
export function GoldenMatchCell({ match, title }: { match: GoldenMatch; title: string }) {
  if (!match.match_found) return <span className="text-muted-foreground">No match</span>;
  const score = match.similarity_percentage;
  return (
    <Tooltip>
      <TooltipTrigger
        render={<button type="button" className="rounded-4xl outline-none focus-visible:ring-2 focus-visible:ring-ring" />}
        aria-label={`Golden match ${score}% for ${title}, against ${match.golden_test_case.ref_id}`}
      >
        <Badge variant={goldenTone(score)} className="font-mono">{score}%</Badge>
      </TooltipTrigger>
      <TooltipContent side="left" className="flex-col items-start gap-1">
        <span className="font-medium">{match.golden_test_case.ref_id}: {match.golden_test_case.title}</span>
        <span>Title {match.title_similarity}% · Steps {match.steps_similarity}% · Expected result {match.expected_result_similarity}%</span>
      </TooltipContent>
    </Tooltip>
  );
}
