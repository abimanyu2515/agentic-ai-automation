'use client';

import { type DragEvent, type FormEvent, useRef, useState } from 'react';
import { useIsMutating, useMutation, useQueryClient } from '@tanstack/react-query';
import { UploadIcon } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Field, FieldLabel } from '@/components/ui/field';
import { Input } from '@/components/ui/input';
import { Spinner } from '@/components/ui/spinner';
import { withActivity } from '@/lib/activity';
import { importJiraStory, importRequirements } from '@/lib/api/requirements';
import { keys } from '@/lib/query';
import { cn } from '@/lib/utils';

const TYPES = ['.xlsx', '.xls', '.pdf', '.docx', '.doc', '.txt'];
// Next.js cuts a larger upload on its way to FastAPI.
const MAX_BYTES = 100 * 1024 * 1024;

interface Props {
  projectId: string;
  releaseId: string | null;
  /** The release is not known yet, so nothing can be added to it. */
  isWaiting: boolean;
}

/** Both imports go on when you leave the page, and their steps show in the agent activity. */
export function ImportCard({ projectId, releaseId, isWaiting }: Props) {
  const client = useQueryClient();
  const picker = useRef<HTMLInputElement>(null);
  const [issueKey, setIssueKey] = useState('');
  const [isOver, setIsOver] = useState(false);
  // An import that fails halfway has saved its first requirements.
  const onSettled = () => client.invalidateQueries({ queryKey: keys.requirements(projectId) });

  // Counted in the cache, so an import still shows as running when you come back.
  const fileKey = ['import-file', projectId];
  const jiraKey = ['import-jira', projectId];
  const isImportingFile = useIsMutating({ mutationKey: fileKey }) > 0;
  const isImportingJira = useIsMutating({ mutationKey: jiraKey }) > 0;

  const fromFile = useMutation({
    mutationKey: fileKey,
    mutationFn: (file: File) =>
      withActivity({ projectId, area: 'requirements', task: `Importing ${file.name}` }, (id) => importRequirements(projectId, releaseId, file, id)),
    onSuccess: ({ length }) => {
      if (length) toast.success(`${length} ${length === 1 ? 'requirement' : 'requirements'} imported`);
      else toast.info('No requirements were found in the file');
    },
    onSettled,
  });
  const fromJira = useMutation({
    mutationKey: jiraKey,
    mutationFn: (key: string) =>
      withActivity({ projectId, area: 'requirements', task: `Importing ${key}` }, (id) => importJiraStory(projectId, releaseId, key, id)),
    onSuccess: (requirement) => {
      setIssueKey('');
      toast.success(`Jira story ${requirement.jira_issue_key} imported`);
    },
    onSettled,
  });
  const isBusy = isWaiting || isImportingFile;

  const take = (file: File | undefined) => {
    if (!file || isBusy) return;
    if (!TYPES.some((type) => file.name.toLowerCase().endsWith(type))) toast.error(`Choose a file of these types: ${TYPES.join(', ')}`);
    else if (file.size > MAX_BYTES) toast.error('The file is larger than 100 MB. Split it and import the parts.');
    else fromFile.mutate(file);
  };
  const onDrop = (event: DragEvent) => {
    event.preventDefault();
    setIsOver(false);
    take(event.dataTransfer.files[0]);
  };
  const onJira = (event: FormEvent) => {
    event.preventDefault();
    if (issueKey.trim()) fromJira.mutate(issueKey.trim().toUpperCase());
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle><h2>Import requirements</h2></CardTitle>
        <CardDescription>The agents read the source and add what they find to the chosen release.</CardDescription>
      </CardHeader>
      <CardContent className="grid gap-6 lg:grid-cols-[3fr_2fr]">
        <div
          onDragOver={(event) => {
            event.preventDefault();
            setIsOver(true);
          }}
          onDragLeave={() => setIsOver(false)}
          onDrop={onDrop}
          className={cn('flex items-center gap-4 rounded-lg border border-dashed border-input p-4 transition-colors', isOver && 'border-primary bg-accent')}
        >
          <Button variant="outline" onClick={() => picker.current?.click()} disabled={isBusy}>
            {isImportingFile ? <Spinner data-icon="inline-start" /> : <UploadIcon data-icon="inline-start" />}Import Requirement File
          </Button>
          <p className="text-muted-foreground">Or drop it here. Excel, PDF, Word, or text.</p>
          <input
            ref={picker} type="file" hidden accept={TYPES.join(',')} aria-label="Requirement file"
            onChange={(event) => {
              take(event.target.files?.[0]);
              event.target.value = ''; // so the same file can be chosen again
            }}
          />
        </div>
        <form onSubmit={onJira} className="flex items-end gap-2">
          <Field className="min-w-0 flex-1">
            <FieldLabel htmlFor="jira-key">Jira story</FieldLabel>
            <Input id="jira-key" placeholder="QA-101" value={issueKey} onChange={(event) => setIssueKey(event.target.value)} />
          </Field>
          <Button type="submit" variant="outline" disabled={isWaiting || isImportingJira || !issueKey.trim()}>
            {isImportingJira && <Spinner data-icon="inline-start" />}Import JIRA Story
          </Button>
        </form>
      </CardContent>
    </Card>
  );
}
