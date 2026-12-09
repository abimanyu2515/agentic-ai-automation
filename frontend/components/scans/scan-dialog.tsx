'use client';

import { type FormEvent, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { PlusIcon } from 'lucide-react';
import { toast } from 'sonner';
import { Alert, AlertDescription } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Field, FieldDescription, FieldGroup, FieldLabel, FieldLegend, FieldSet } from '@/components/ui/field';
import { Input } from '@/components/ui/input';
import { Skeleton } from '@/components/ui/skeleton';
import { Spinner } from '@/components/ui/spinner';
import type { Project } from '@/lib/api/projects';
import { type ScanKind, type ScanPage, getScanPages, startScan } from '@/lib/api/scans';
import { keys } from '@/lib/query';
import { LOGIN_HELP, SCAN_WORDS, customPage, sourceLabel } from '@/lib/scans';

interface Props {
  kind: ScanKind;
  project: Project;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

/** Choose the pages of a standalone scan or visual check, as in the old dialog. */
export function ScanDialog({ kind, project, open, onOpenChange }: Props) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>{SCAN_WORDS[kind].start}</DialogTitle>
          <DialogDescription>{SCAN_WORDS[kind].intro}</DialogDescription>
        </DialogHeader>
        {/* Mounted only while open, so each opening starts with the server's list. */}
        {open && <ScanForm kind={kind} project={project} onDone={() => onOpenChange(false)} />}
      </DialogContent>
    </Dialog>
  );
}

interface Row extends ScanPage {
  isChosen: boolean;
}

function ScanForm({ kind, project, onDone }: { kind: ScanKind; project: Project; onDone: () => void }) {
  const client = useQueryClient();
  const pages = useQuery({ queryKey: ['scan-pages', project.id, kind], queryFn: () => getScanPages(project.id, kind), staleTime: 0 });
  // The server's pages, then the paths added here.
  const [changes, setChanges] = useState<{ added: ScanPage[]; unticked: string[] }>({ added: [], unticked: [] });
  const [path, setPath] = useState('');
  const [message, setMessage] = useState('');
  const [includeLogin, setIncludeLogin] = useState(false);

  const rows: Row[] = [...(pages.data?.pages ?? []), ...changes.added].map((page) => ({
    ...page,
    isChosen: !page.skipped_reason && !changes.unticked.includes(page.url),
  }));
  const chosen = rows.filter((row) => row.isChosen).map((row) => row.url);
  const maxPages = pages.data?.max_pages ?? 10;
  const isOver = chosen.length > maxPages;
  const isSafe = project.is_safe_test_environment;

  const start = useMutation({
    mutationFn: () => startScan(project.id, kind, chosen, isSafe && includeLogin),
    meta: { ownsErrors: true },
    onSuccess: () => {
      toast.success(SCAN_WORDS[kind].started);
      void client.invalidateQueries({ queryKey: keys.scanReports(project.id, kind) });
      onDone();
    },
    onError: (error) => setMessage(error.message),
  });

  const toggle = (url: string, isOn: boolean) => setChanges((current) => ({
    ...current,
    unticked: isOn ? current.unticked.filter((item) => item !== url) : [...current.unticked, url],
  }));

  const add = () => {
    const result = customPage(path, project.target_url, rows.map((row) => row.url));
    if ('error' in result) {
      setMessage(result.error);
      return;
    }
    setMessage('');
    setChanges((current) => ({ ...current, added: [...current.added, { url: result.url, source: 'custom', skipped_reason: null }] }));
    setPath('');
  };

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (chosen.length && !isOver) start.mutate();
  };

  return (
    <form onSubmit={submit} noValidate className="contents">
      <FieldGroup>
        <FieldSet>
          <FieldLegend variant="label">Pages</FieldLegend>
          {pages.isPending && <Skeleton className="h-24 w-full" />}
          {pages.error && <p className="text-sm text-destructive">Could not load the pages: {pages.error.message}</p>}
          {pages.data && !rows.length && <p className="text-sm text-muted-foreground">No pages found. Add a path below.</p>}
          {rows.length > 0 && (
            <ul className="flex max-h-64 flex-col gap-2 overflow-y-auto pr-1">
              {rows.map((row, index) => {
                const id = `${kind}-page-${index}`;
                return (
                  <li key={row.url} className="flex items-start gap-2">
                    <Checkbox
                      id={id} checked={row.isChosen} disabled={Boolean(row.skipped_reason)}
                      onCheckedChange={(isOn) => toggle(row.url, isOn)} className="mt-0.5"
                      aria-describedby={row.skipped_reason ? `${id}-note` : undefined}
                    />
                    <label htmlFor={id} className="flex min-w-0 flex-col text-sm">
                      <code className="font-mono text-xs break-all">{row.url}</code>
                      <span id={`${id}-note`} className="text-xs text-muted-foreground">
                        {row.skipped_reason ? `skipped, a wildcard pattern cannot be opened (${sourceLabel(row.source)})` : sourceLabel(row.source)}
                      </span>
                    </label>
                  </li>
                );
              })}
            </ul>
          )}
          <p role="status" className={isOver ? 'text-sm font-medium text-destructive' : 'text-sm text-muted-foreground'}>
            {chosen.length} of at most {maxPages} pages chosen{isOver ? '. Untick some pages to continue.' : '.'}
          </p>
        </FieldSet>
        <Field>
          <FieldLabel htmlFor={`${kind}-path`}>Add a path</FieldLabel>
          <div className="flex gap-2">
            <Input
              id={`${kind}-path`} value={path} placeholder="/checkout"
              onChange={(event) => setPath(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === 'Enter') {
                  event.preventDefault();
                  add();
                }
              }}
            />
            <Button type="button" variant="outline" onClick={add}><PlusIcon data-icon="inline-start" />Add</Button>
          </div>
          <FieldDescription>A page on {project.target_url ? new URL(project.target_url).origin : "the project's site"}.</FieldDescription>
        </Field>
        <Field orientation="horizontal">
          <Checkbox id={`${kind}-login`} checked={isSafe && includeLogin} disabled={!isSafe} onCheckedChange={setIncludeLogin} />
          <div className="flex flex-col gap-1">
            <FieldLabel htmlFor={`${kind}-login`}>Include pages behind login</FieldLabel>
            <FieldDescription>{isSafe ? LOGIN_HELP[kind].safe : LOGIN_HELP[kind].unsafe}</FieldDescription>
          </div>
        </Field>
        {message && (
          <Alert variant="destructive" aria-live="polite"><AlertDescription>{message}</AlertDescription></Alert>
        )}
      </FieldGroup>
      <DialogFooter>
        <DialogClose render={<Button type="button" variant="outline" />}>Cancel</DialogClose>
        <Button type="submit" disabled={!chosen.length || isOver || start.isPending}>
          {start.isPending && <Spinner data-icon="inline-start" />}{SCAN_WORDS[kind].start}
        </Button>
      </DialogFooter>
    </form>
  );
}
