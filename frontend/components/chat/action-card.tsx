'use client';

import { useId, useState } from 'react';
import Link from 'next/link';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import type { ChatAction } from '@/lib/api/chat';
import { ACTION_STATUS_TEXT, describeAction } from '@/lib/chat';
import { cn } from '@/lib/utils';

const STATUS_BADGE = {
  proposed: 'warning',
  queued: 'secondary',
  running: 'secondary',
  succeeded: 'success',
  failed: 'destructive',
  cancelled: 'outline',
  expired: 'outline',
} as const;

interface Props {
  action: ChatAction;
  /** A confirm or cancel is on its way. */
  isBusy: boolean;
  /** Why the last confirm or cancel was refused. */
  error: string | null;
  link: { href: string; label: string } | null;
  onRun: (confirmText: string | null) => void;
  onCancel: () => void;
  onOpenLink: () => void;
}

/**
 * What the assistant offers to do (spec 0005, AC-10 to AC-15). Nothing changes
 * until Run. Every field is plain text; none of it is Markdown.
 */
export function ActionCard({ action, isBusy, error, link, onRun, onCancel, onOpenLink }: Props) {
  const [typed, setTyped] = useState('');
  const inputId = useId();
  const { title, listLabel, list } = describeAction(action);
  const isDelete = action.danger === 'delete';
  const status = action.status ?? 'proposed';

  return (
    <div
      className={cn(
        'flex flex-col gap-2 rounded-xl border border-l-4 bg-card p-3 text-sm',
        isDelete ? 'border-l-destructive' : 'border-l-primary',
      )}
    >
      <div className="flex items-start justify-between gap-2">
        <p className="font-medium">{title}</p>
        <Badge variant={STATUS_BADGE[status] ?? 'outline'} className="shrink-0">{ACTION_STATUS_TEXT[status] ?? status}</Badge>
      </div>
      {listLabel && <p className="text-muted-foreground">{listLabel}</p>}
      {list.length > 0 && (
        <ul className="flex flex-col gap-1">
          {list.map((target, index) => (
            <li key={`${target.id ?? ''}-${index}`} className="flex items-baseline justify-between gap-2">
              <span className="min-w-0 break-words">{target.name ?? ''}</span>
              {/* A `children` row is a count ("and N more"), not a record. */}
              {target.id && target.type !== 'children' && (
                <code className="shrink-0 font-mono text-xs text-muted-foreground">{String(target.id).slice(0, 8)}</code>
              )}
            </li>
          ))}
        </ul>
      )}
      {action.summary && <p className="text-xs text-muted-foreground">{action.summary}</p>}

      {status === 'proposed' && (
        <>
          {isDelete && (
            <div className="flex flex-col gap-1">
              <label htmlFor={inputId} className="text-muted-foreground">Type DELETE to confirm</label>
              <Input
                id={inputId} value={typed} autoComplete="off" spellCheck={false} disabled={isBusy}
                onChange={(event) => setTyped(event.target.value)}
              />
            </div>
          )}
          <div className="flex justify-end gap-2">
            <Button variant="outline" size="sm" disabled={isBusy} onClick={onCancel}>Cancel</Button>
            <Button
              variant={isDelete ? 'destructive' : 'default'} size="sm" disabled={isBusy || (isDelete && typed !== 'DELETE')}
              onClick={() => onRun(isDelete ? typed : null)}
            >
              Run
            </Button>
          </div>
        </>
      )}
      {status === 'succeeded' && action.result?.summary && <p>{action.result.summary}</p>}
      {status === 'succeeded' && link && (
        <Link href={link.href} onClick={onOpenLink} className="self-start text-primary underline-offset-4 hover:underline">
          {link.label}
        </Link>
      )}
      {status === 'failed' && action.error && <p className="text-destructive">{action.error}</p>}
      {error && <p role="alert" className="text-destructive">{error}</p>}
    </div>
  );
}
