'use client';

import { useState } from 'react';
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { PencilIcon, StarIcon, Trash2Icon } from 'lucide-react';
import { toast } from 'sonner';
import { AiLabel } from '@/components/ai-label';
import { Confirm } from '@/components/confirm';
import { LoadError } from '@/components/page';
import { useCan } from '@/components/shell/providers';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Field, FieldDescription, FieldError, FieldLabel } from '@/components/ui/field';
import { Input } from '@/components/ui/input';
import { Skeleton } from '@/components/ui/skeleton';
import { Spinner } from '@/components/ui/spinner';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { Textarea } from '@/components/ui/textarea';
import {
  type GoldenCase, type GoldenCaseInput, type GoldenSource, addGoldenCase, deleteGoldenCase, listGoldenCases, promoteToGolden, updateGoldenCase,
} from '@/lib/api/golden';
import { GOLDEN_PAGE_SIZE, checkGoldenRows, goldenLines, promoteSummary } from '@/lib/golden';
import { keys } from '@/lib/query';

const SOURCE_TEXT: Record<GoldenSource, string> = { upload: 'File', promote: 'Promoted', manual: 'By hand', jira: 'Jira' };

/** Any golden change makes every score stale (AC-20): read the panel and the Golden match column again. */
export function useGoldenRefresh(projectId: string) {
  const client = useQueryClient();
  return () => Promise.all([
    client.invalidateQueries({ queryKey: keys.goldenCases(projectId) }),
    client.invalidateQueries({ queryKey: keys.goldenComparison(projectId) }),
  ]);
}

/** The golden cases of the project, a page at a time, with edit and delete (spec 0023, AC-13, AC-22). */
export function GoldenCaseTable({ projectId, isScored, onEdit }: { projectId: string; isScored: boolean; onEdit: (item: GoldenCase) => void }) {
  const canEdit = useCan('GoldenDataset.edit');
  const canDelete = useCan('GoldenDataset.delete');
  const refresh = useGoldenRefresh(projectId);
  const [offset, setOffset] = useState(0);
  const [isGapsOnly, setIsGapsOnly] = useState(false);
  const gapsOnly = isGapsOnly && isScored;
  const page = useQuery({
    queryKey: keys.goldenCaseList(projectId, offset, gapsOnly),
    queryFn: () => listGoldenCases(projectId, { limit: GOLDEN_PAGE_SIZE, offset, gapsOnly }),
    placeholderData: keepPreviousData,
  });
  const remove = useMutation({
    mutationFn: (item: GoldenCase) => deleteGoldenCase(projectId, item.id),
    onSuccess: (_result, item) => toast.success(`Golden case ${item.ref_id} deleted. Existing scores are now stale.`),
    onSettled: refresh,
  });

  const total = page.data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / GOLDEN_PAGE_SIZE));
  const current = Math.floor(offset / GOLDEN_PAGE_SIZE) + 1;
  // A delete can empty the last page: step back to the one before.
  if (page.data && offset > 0 && offset >= total) setOffset(Math.max(0, (pages - 1) * GOLDEN_PAGE_SIZE));

  return (
    <section aria-labelledby="golden-cases-title" className="flex w-full flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h3 id="golden-cases-title" className="font-medium">Golden cases</h3>
        <label className="flex items-center gap-2 text-sm" title={isScored ? undefined : 'Score the test cases first'}>
          <Checkbox checked={gapsOnly} disabled={!isScored} onCheckedChange={(checked) => { setIsGapsOnly(checked); setOffset(0); }} />
          Only coverage gaps
        </label>
      </div>
      {page.isPending && <Skeleton className="h-24 w-full" />}
      {page.error && <LoadError what="The golden cases" error={page.error} onRetry={() => void page.refetch()} />}
      {page.data && !total && (
        <p className="text-sm text-muted-foreground">
          {gapsOnly ? 'Every golden case is covered by a fresh match or partial score.' : 'No golden cases yet.'}
        </p>
      )}
      {page.data && total > 0 && (
        <div className="overflow-x-auto rounded-lg border">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Ref ID</TableHead>
                <TableHead>Title</TableHead>
                <TableHead>Source</TableHead>
                {(canEdit || canDelete) && <TableHead><span className="sr-only">Actions</span></TableHead>}
              </TableRow>
            </TableHeader>
            <TableBody>
              {page.data.items.map((item) => (
                <TableRow key={item.id}>
                  <TableCell className="font-mono text-sm">{item.ref_id}</TableCell>
                  <TableCell className="whitespace-normal">
                    <div className="flex flex-wrap items-center gap-2">{item.title}<AiLabel provenance={item.ai_provenance?.content} /></div>
                  </TableCell>
                  <TableCell>{SOURCE_TEXT[item.source] ?? item.source}{item.source_ref ? <span className="block font-mono text-xs text-muted-foreground">{item.source_ref}</span> : null}</TableCell>
                  {(canEdit || canDelete) && (
                    <TableCell>
                      <div className="flex justify-end gap-1">
                        {canEdit && (
                          <Button variant="ghost" size="icon-sm" aria-label={`Edit golden case ${item.ref_id}`} onClick={() => onEdit(item)}>
                            <PencilIcon />
                          </Button>
                        )}
                        {canDelete && (
                          <Confirm
                            title={`Delete golden case ${item.ref_id}?`} description={`"${item.title}" is deleted, and every existing score becomes stale.`}
                            action="Delete" isPending={remove.isPending} onConfirm={() => remove.mutate(item)}
                            trigger={<Button variant="ghost" size="icon-sm" aria-label={`Delete golden case ${item.ref_id}`}><Trash2Icon /></Button>}
                          />
                        )}
                      </div>
                    </TableCell>
                  )}
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}
      {total > GOLDEN_PAGE_SIZE && (
        <nav aria-label="Pages of golden cases" className="flex items-center justify-end gap-2 text-sm">
          <Button variant="outline" size="sm" disabled={current <= 1} onClick={() => setOffset(offset - GOLDEN_PAGE_SIZE)}>Previous</Button>
          <span aria-live="polite">Page {current} of {pages}</span>
          <Button variant="outline" size="sm" disabled={current >= pages} onClick={() => setOffset(offset + GOLDEN_PAGE_SIZE)}>Next</Button>
        </nav>
      )}
    </section>
  );
}

interface CaseForm {
  ref_id: string;
  title: string;
  preconditions: string;
  steps: string;
  expected_result: string;
}

const formOf = (item: GoldenCase | null): CaseForm => ({
  ref_id: item?.ref_id ?? '', title: item?.title ?? '', preconditions: (item?.preconditions ?? []).join('\n'),
  steps: (item?.steps ?? []).join('\n'), expected_result: item?.expected_result ?? '',
});

/**
 * Adds a golden case by hand, or edits one (AC-13). An edit keeps the case's source.
 * `item` undefined: closed. Null: a new case.
 */
export function GoldenCaseDialog({ projectId, item, onClose }: { projectId: string; item: GoldenCase | null | undefined; onClose: () => void }) {
  const isOpen = item !== undefined;
  return (
    <Dialog open={isOpen} onOpenChange={(open) => { if (!open) onClose(); }}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-2xl">
        {/* Keyed, so opening another case starts from its own values. */}
        {isOpen && <CaseFormBody key={item?.id ?? 'new'} projectId={projectId} item={item} onClose={onClose} />}
      </DialogContent>
    </Dialog>
  );
}

function CaseFormBody({ projectId, item, onClose }: { projectId: string; item: GoldenCase | null; onClose: () => void }) {
  const refresh = useGoldenRefresh(projectId);
  const [form, setForm] = useState<CaseForm>(() => formOf(item));
  const [error, setError] = useState('');
  const save = useMutation({
    mutationFn: (input: GoldenCaseInput) => (item ? updateGoldenCase(projectId, item.id, input) : addGoldenCase(projectId, input)),
    meta: { ownsErrors: true },
    onSuccess: () => {
      toast.success(`${item ? 'Golden case saved' : 'Golden case added'}. Existing scores are now stale.`);
      void refresh();
      onClose();
    },
    onError: (failure) => setError(failure.message),
  });
  const set = (field: keyof CaseForm) => (event: { target: { value: string } }) => setForm({ ...form, [field]: event.target.value });

  const submit = () => {
    const input: GoldenCaseInput = {
      ref_id: form.ref_id.trim() || null, title: form.title, preconditions: goldenLines(form.preconditions),
      steps: goldenLines(form.steps), expected_result: form.expected_result,
    };
    const [{ errors }] = checkGoldenRows([input]);
    if (errors.length) {
      setError(errors.join('. '));
      return;
    }
    setError('');
    save.mutate(input);
  };

  return (
    <form className="flex flex-col gap-4" onSubmit={(event) => { event.preventDefault(); submit(); }}>
      <DialogHeader>
        <DialogTitle>{item ? `Edit golden case ${item.ref_id}` : 'Add a golden case'}</DialogTitle>
        <DialogDescription>Any change to the golden set makes every existing score stale until the test cases are scored again.</DialogDescription>
      </DialogHeader>
      <Field>
        <FieldLabel htmlFor="golden-case-ref">Ref ID</FieldLabel>
        <Input id="golden-case-ref" className="font-mono" value={form.ref_id} onChange={set('ref_id')} aria-describedby="golden-case-ref-hint" />
        <FieldDescription id="golden-case-ref-hint">{item ? 'Leave it empty to keep the current one.' : 'Leave it empty for the next free GD- ID.'}</FieldDescription>
      </Field>
      <Field>
        <FieldLabel htmlFor="golden-case-title">Title</FieldLabel>
        <Input id="golden-case-title" value={form.title} onChange={set('title')} aria-required />
      </Field>
      <Field>
        <FieldLabel htmlFor="golden-case-preconditions">Preconditions, one per line</FieldLabel>
        <Textarea id="golden-case-preconditions" value={form.preconditions} onChange={set('preconditions')} />
      </Field>
      <Field>
        <FieldLabel htmlFor="golden-case-steps">Steps, one per line</FieldLabel>
        <Textarea id="golden-case-steps" className="min-h-28" value={form.steps} onChange={set('steps')} aria-required />
      </Field>
      <Field>
        <FieldLabel htmlFor="golden-case-expected">Expected result</FieldLabel>
        <Textarea id="golden-case-expected" value={form.expected_result} onChange={set('expected_result')} aria-required />
      </Field>
      {error && <FieldError role="alert">{error}</FieldError>}
      <DialogFooter>
        <Button type="button" variant="outline" disabled={save.isPending} onClick={onClose}>Cancel</Button>
        <Button type="submit" disabled={save.isPending}>
          {save.isPending && <Spinner data-icon="inline-start" />}
          {item ? 'Save' : 'Add'}
        </Button>
      </DialogFooter>
    </form>
  );
}

/** Stores frozen copies of the chosen approved test cases as golden cases (AC-14). Needs `GoldenDataset.create`. */
export function PromoteSelected({ projectId, selectedIds }: { projectId: string; selectedIds: string[] }) {
  const canCreate = useCan('GoldenDataset.create');
  const refresh = useGoldenRefresh(projectId);
  const promote = useMutation({
    mutationFn: () => promoteToGolden(projectId, selectedIds),
    onSuccess: (result) => {
      const text = promoteSummary(result);
      if (result.promoted || result.refreshed) {
        toast.success(text);
        void refresh();
      } else {
        toast.info(text);
      }
    },
  });
  if (!canCreate) return null;
  return (
    <Button
      variant="outline" size="sm" disabled={!selectedIds.length || promote.isPending} onClick={() => promote.mutate()}
      title="Copies the approved test cases among the selected ones into the golden set"
    >
      {promote.isPending ? <Spinner data-icon="inline-start" /> : <StarIcon data-icon="inline-start" />}
      Promote to golden
    </Button>
  );
}
