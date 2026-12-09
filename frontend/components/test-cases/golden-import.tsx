'use client';

import { useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { toast } from 'sonner';
import { AiLabel } from '@/components/ai-label';
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Field, FieldDescription, FieldError, FieldLabel } from '@/components/ui/field';
import { Input } from '@/components/ui/input';
import { Spinner } from '@/components/ui/spinner';
import { Textarea } from '@/components/ui/textarea';
import {
  type GoldenCaseList, type GoldenImportPreview, type GoldenImportSource, type GoldenRow, confirmGoldenImport, previewGoldenJiraImport,
} from '@/lib/api/golden';
import { getProject } from '@/lib/api/projects';
import { checkGoldenRows, defaultGoldenJql, goldenLines, replaceWarning } from '@/lib/golden';
import { keys } from '@/lib/query';
import { cn } from '@/lib/utils';

/** A preview to confirm, and where it came from. */
export interface GoldenPreview {
  preview: GoldenImportPreview;
  source: GoldenImportSource;
}

/** Asks for a JQL query and previews the issues it finds (spec 0023, AC-8). */
export function GoldenJiraDialog({ projectId, open, onClose, onPreview }: {
  projectId: string; open: boolean; onClose: () => void; onPreview: (preview: GoldenPreview) => void;
}) {
  const project = useQuery({ queryKey: keys.project(projectId), queryFn: () => getProject(projectId), enabled: open });
  // Null until the tester types, so the project's Jira key fills the box once it has loaded.
  const [typed, setTyped] = useState<string | null>(null);
  const [error, setError] = useState('');
  const jql = typed ?? defaultGoldenJql(project.data?.jira_project_key);
  const read = useMutation({
    mutationFn: (query: string) => previewGoldenJiraImport(projectId, query),
    meta: { ownsErrors: true },
    onSuccess: (preview) => {
      setTyped(null);
      onPreview({ preview, source: 'jira' });
    },
    onError: (failure) => setError(failure.message),
  });

  const close = () => {
    if (read.isPending) return;
    setTyped(null);
    setError('');
    onClose();
  };
  const submit = () => {
    const query = jql.trim();
    if (!query) {
      setError('Enter a JQL query.');
      return;
    }
    setError('');
    read.mutate(query);
  };

  return (
    <Dialog open={open} onOpenChange={(isOpen) => { if (!isOpen) close(); }}>
      <DialogContent>
        <form className="flex flex-col gap-4" onSubmit={(event) => { event.preventDefault(); submit(); }}>
          <DialogHeader>
            <DialogTitle>Import golden cases from Jira</DialogTitle>
            <DialogDescription>Each issue the query finds becomes one golden case, read by the AI. Nothing is saved until you confirm the preview.</DialogDescription>
          </DialogHeader>
          <Field data-invalid={error ? true : undefined}>
            <FieldLabel htmlFor="golden-jira-jql">JQL query</FieldLabel>
            <Textarea
              id="golden-jira-jql" className="min-h-20 font-mono text-sm" value={jql} disabled={read.isPending}
              placeholder="project = QA AND issuetype = Test"
              aria-invalid={!!error} aria-describedby={error ? 'golden-jira-error' : 'golden-jira-hint'}
              onChange={(event) => setTyped(event.target.value)}
            />
            {error ? <FieldError id="golden-jira-error">{error}</FieldError> : (
              <FieldDescription id="golden-jira-hint">Up to 2,000 issues. Their key becomes the ref ID, so a later Merge updates them.</FieldDescription>
            )}
          </Field>
          <DialogFooter>
            <Button type="button" variant="outline" disabled={read.isPending} onClick={close}>Cancel</Button>
            <Button type="submit" disabled={read.isPending}>
              {read.isPending && <Spinner data-icon="inline-start" />}
              {read.isPending ? 'Reading the issues' : 'Preview'}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

/** One preview row as the tester edits it: steps and preconditions stay as typed text. */
interface DraftRow {
  ref_id: string;
  title: string;
  preconditions: string;
  steps: string;
  expected_result: string;
  ai_provenance: GoldenRow['ai_provenance'];
  source_ref: string | null;
}

const toDraft = (row: GoldenRow): DraftRow => ({
  ref_id: row.ref_id ?? '', title: row.title, preconditions: row.preconditions.join('\n'), steps: row.steps.join('\n'),
  expected_result: row.expected_result, ai_provenance: row.ai_provenance, source_ref: row.source_ref,
});

const toRow = (draft: DraftRow): Omit<GoldenRow, 'errors'> => ({
  ref_id: draft.ref_id.trim() || null, title: draft.title, preconditions: goldenLines(draft.preconditions), steps: goldenLines(draft.steps),
  expected_result: draft.expected_result, ai_provenance: draft.ai_provenance, source_ref: draft.source_ref,
});

/**
 * The rows of a file or Jira import, editable before they are stored (AC-4). Rows with
 * errors are skipped. Replace says what it deletes before it is sent (AC-10).
 */
export function GoldenPreviewDialog({ projectId, current, list, onClose, onSaved }: {
  projectId: string; current: GoldenPreview; list: GoldenCaseList | undefined; onClose: () => void; onSaved: () => void;
}) {
  const { preview, source } = current;
  const [drafts, setDrafts] = useState<DraftRow[]>(() => preview.rows.map(toDraft));
  const [mode, setMode] = useState<'merge' | 'replace'>('merge');
  const [isAskingReplace, setIsAskingReplace] = useState(false);
  const rows = checkGoldenRows(drafts.map(toRow));
  const valid = rows.filter(({ errors }) => !errors.length).length;
  const fromAi = rows.some((row) => row.ai_provenance?.content);

  const store = useMutation({
    mutationFn: () => confirmGoldenImport(projectId, { mode, source, sourceRef: preview.source_ref, rows }),
    onSuccess: (result) => {
      toast.success(`Golden cases: ${result.added} added, ${result.updated} updated, ${result.deleted} deleted, ${result.skipped} skipped`);
      onSaved();
    },
  });
  const edit = (index: number, field: keyof DraftRow, value: string) =>
    setDrafts((current) => current.map((draft, at) => (at === index ? { ...draft, [field]: value } : draft)));
  const confirm = () => (mode === 'replace' ? setIsAskingReplace(true) : store.mutate());

  return (
    <Dialog open onOpenChange={(isOpen) => { if (!isOpen && !store.isPending) onClose(); }}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-6xl">
        <DialogHeader>
          <DialogTitle>Import {source === 'jira' ? 'from Jira' : preview.source_ref}</DialogTitle>
          <DialogDescription>
            {source === 'jira' && <>Query <span className="font-mono">{preview.source_ref}</span>. </>}
            <span role="status">
              {rows.length ? `${valid} valid, ${rows.length - valid} with errors. Rows with errors are skipped.` : 'Nothing was found to import.'}
            </span>
          </DialogDescription>
        </DialogHeader>
        {preview.warnings.length > 0 && (
          <ul className="list-disc pl-5 text-sm text-muted-foreground">{preview.warnings.map((warning) => <li key={warning}>{warning}</li>)}</ul>
        )}
        {fromAi && <p className="text-sm text-muted-foreground">The AI read these rows from the document. Check them before you confirm.</p>}
        {rows.length > 0 && (
          <div className="overflow-x-auto rounded-lg border">
            <table className="w-full min-w-[960px] text-sm">
              <caption className="sr-only">Rows to import. You can fix a row here before you confirm.</caption>
              <thead className="bg-muted/50 text-left">
                <tr>
                  <th scope="col" className="w-28 p-2 font-medium">Ref ID</th>
                  <th scope="col" className="p-2 font-medium">Title</th>
                  <th scope="col" className="p-2 font-medium">Preconditions</th>
                  <th scope="col" className="p-2 font-medium">Steps</th>
                  <th scope="col" className="p-2 font-medium">Expected result</th>
                  <th scope="col" className="w-44 p-2 font-medium">Problems</th>
                </tr>
              </thead>
              <tbody>
                {drafts.map((draft, index) => {
                  const { errors } = rows[index];
                  const label = (what: string) => `${what}, row ${index + 1}`;
                  return (
                    <tr key={index} className={cn('border-t align-top', errors.length > 0 && 'bg-destructive/5')}>
                      <td className="p-2"><Input aria-label={label('Ref ID')} value={draft.ref_id} onChange={(event) => edit(index, 'ref_id', event.target.value)} /></td>
                      <td className="flex flex-col items-start gap-1 p-2">
                        <Input aria-label={label('Title')} value={draft.title} onChange={(event) => edit(index, 'title', event.target.value)} />
                        <AiLabel provenance={draft.ai_provenance?.content} />
                      </td>
                      <td className="p-2">
                        <Textarea aria-label={label('Preconditions, one per line')} value={draft.preconditions} onChange={(event) => edit(index, 'preconditions', event.target.value)} />
                      </td>
                      <td className="p-2">
                        <Textarea aria-label={label('Steps, one per line')} value={draft.steps} onChange={(event) => edit(index, 'steps', event.target.value)} />
                      </td>
                      <td className="p-2">
                        <Textarea aria-label={label('Expected result')} value={draft.expected_result} onChange={(event) => edit(index, 'expected_result', event.target.value)} />
                      </td>
                      <td className="p-2 text-destructive">{errors.length ? errors.join('. ') : <span className="text-muted-foreground">None</span>}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
        <fieldset className="flex flex-col gap-2 text-sm">
          <legend className="mb-1 font-medium">How to store them</legend>
          <label className="flex items-start gap-2">
            <input type="radio" name="golden-import-mode" className="mt-1" checked={mode === 'merge'} onChange={() => setMode('merge')} />
            <span><strong>Merge</strong>: update golden cases with the same ref ID and add the rest.</span>
          </label>
          <label className="flex items-start gap-2">
            <input type="radio" name="golden-import-mode" className="mt-1" checked={mode === 'replace'} onChange={() => setMode('replace')} />
            <span><strong>Replace</strong>: delete every golden case of the project first.</span>
          </label>
        </fieldset>
        <DialogFooter>
          <Button variant="outline" disabled={store.isPending} onClick={onClose}>Cancel</Button>
          <Button disabled={!valid || store.isPending} onClick={confirm}>
            {store.isPending && <Spinner data-icon="inline-start" />}
            {mode === 'replace' ? 'Replace' : 'Merge'} {valid} {valid === 1 ? 'row' : 'rows'}
          </Button>
        </DialogFooter>

        <AlertDialog open={isAskingReplace} onOpenChange={setIsAskingReplace}>
          <AlertDialogContent>
            <AlertDialogHeader>
              <AlertDialogTitle>Replace the golden set?</AlertDialogTitle>
              <AlertDialogDescription>
                {replaceWarning(list?.summary.count ?? 0, list?.counts_by_source ?? {}, valid)} Every existing score becomes stale.
              </AlertDialogDescription>
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancel>Cancel</AlertDialogCancel>
              <AlertDialogAction variant="destructive" onClick={() => { setIsAskingReplace(false); store.mutate(); }}>Replace</AlertDialogAction>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>
      </DialogContent>
    </Dialog>
  );
}
