import { useState } from 'react';
import { useIsMutating, useMutation } from '@tanstack/react-query';
import { toast } from 'sonner';
import { ApiError } from '@/lib/api/client';

export type Decision = 'approve' | 'reject';

/**
 * Save one item after the other. One that fails does not stop the rest, and its
 * reason is in the answer. Without a login or a server the rest cannot work either.
 */
export async function saveEach(ids: string[], save: (id: string) => Promise<unknown>): Promise<Map<string, string>> {
  const failed = new Map<string, string>();
  for (const [index, id] of ids.entries()) {
    try {
      await save(id);
    } catch (error) {
      const reason = error instanceof Error ? error.message : String(error);
      if (error instanceof ApiError && (error.status === 401 || error.status === 0)) {
        for (const rest of ids.slice(index)) failed.set(rest, reason);
        break;
      }
      failed.set(id, reason);
    }
  }
  return failed;
}

interface Options {
  /** Names the list, so decisions still show as running when you come back to the page. */
  mutationKey: string[];
  save: (id: string, decision: Decision) => Promise<unknown>;
  onSettled: () => Promise<unknown>;
}

/** The selection of a list, and approve or reject for one item or many (spec 0014, AC-13). */
export function useDecisions({ mutationKey, save, onSettled }: Options) {
  const [selected, setSelected] = useState<ReadonlySet<string>>(new Set());
  const [reasons, setReasons] = useState<ReadonlyMap<string, string>>(new Map());

  const decisions = useMutation({
    mutationKey,
    mutationFn: ({ ids, decision }: { ids: string[]; decision: Decision }) => saveEach(ids, (id) => save(id, decision)),
    onSuccess: (failed, { ids, decision }) => {
      const saved = ids.filter((id) => !failed.has(id));
      setSelected((before) => new Set([...before].filter((id) => !saved.includes(id))));
      setReasons(failed);
      const done = decision === 'approve' ? 'approved' : 'rejected';
      const [reason] = failed.values();
      if (!failed.size) toast.success(ids.length === 1 ? `1 item ${done}` : `${ids.length} items ${done}`);
      else toast.error(ids.length === 1 ? reason : `${failed.size} of ${ids.length} could not be ${done}. ${reason}`);
    },
    onSettled,
  });

  return {
    selected,
    select: (ids: string[], isSelected: boolean) =>
      setSelected((before) => {
        const after = new Set(before);
        for (const id of ids) {
          if (isSelected) after.add(id);
          else after.delete(id);
        }
        return after;
      }),
    /** Why the last decision about an item was not saved. */
    reasons,
    isSaving: useIsMutating({ mutationKey }) > 0,
    decide: (ids: string[], decision: Decision) => decisions.mutate({ ids, decision }),
  };
}
