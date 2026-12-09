'use client';

import { type FormEvent, useState } from 'react';
import { type QueryKey, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { LoadError } from '@/components/page';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Spinner } from '@/components/ui/spinner';

interface Props {
  queryKey: QueryKey;
  list: () => Promise<string[]>;
  add: (note: string) => Promise<unknown>;
  canAdd: boolean;
}

/** The review comments of one scenario or test case. Loaded when its row is opened. */
export function ReviewNotes({ queryKey, list, add, canAdd }: Props) {
  const client = useQueryClient();
  const [text, setText] = useState('');
  const notes = useQuery({ queryKey, queryFn: list });
  const adding = useMutation({
    mutationFn: add,
    onSuccess: () => {
      setText('');
      return client.invalidateQueries({ queryKey });
    },
  });
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (text.trim()) adding.mutate(text.trim());
  };

  return (
    <div className="flex flex-col gap-2">
      {!notes.data && notes.error && <LoadError what="The comments" error={notes.error} onRetry={() => void notes.refetch()} />}
      {notes.data?.length === 0 && <p className="text-muted-foreground">No comments yet.</p>}
      <ul className="flex flex-col gap-2 empty:hidden">
        {notes.data?.map((note, index) => {
          // FastAPI puts the time in front: "[2026-12-05 09:30 AM] The text"
          const [, time, rest] = /^\[([^\]]+)\] ([\s\S]*)$/.exec(note) ?? [null, null, note];
          return (
            <li key={index} className="flex flex-col gap-1 rounded-lg border px-3 py-2">
              {time && <span className="font-mono text-xs text-muted-foreground">{time}</span>}
              <span className="break-words whitespace-pre-wrap">{rest}</span>
            </li>
          );
        })}
      </ul>
      {canAdd && (
        <form onSubmit={submit} className="flex gap-2">
          <Input aria-label="Review comment" placeholder="Add a review comment" value={text} onChange={(event) => setText(event.target.value)} />
          <Button type="submit" variant="outline" disabled={adding.isPending || !text.trim()}>
            {adding.isPending && <Spinner data-icon="inline-start" />}Add comment
          </Button>
        </form>
      )}
    </div>
  );
}
