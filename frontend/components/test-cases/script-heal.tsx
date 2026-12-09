'use client';

import { type ReactNode, useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { AiLabel } from '@/components/ai-label';
import { useCan } from '@/components/shell/providers';
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog';
import { Button } from '@/components/ui/button';
import { Spinner } from '@/components/ui/spinner';
import { type HealDecision, type ScriptHeal, decideScriptHeal } from '@/lib/api/test-cases';
import { keys } from '@/lib/query';
import { HEAL_STATUS, diffLines, healDecisions } from '@/lib/test-cases';
import { cn } from '@/lib/utils';

const DECISIONS: Record<HealDecision, { label: string; done: string }> = {
  accept: { label: 'Accept', done: 'Accepted the repaired script' },
  reject: { label: 'Reject', done: 'Rejected the repaired script' },
  revert: { label: 'Revert', done: 'Restored the old script' },
};

/** The latest script repair of a test case (spec 0011, AC-12, AC-14). */
export function ScriptHealSection({ projectId, heal }: { projectId: string; heal: ScriptHeal }) {
  const client = useQueryClient();
  const canEdit = useCan('TestCases.edit');
  const [isAsking, setIsAsking] = useState(false);
  const decide = useMutation({
    mutationFn: (decision: HealDecision) => decideScriptHeal(projectId, heal.id, decision),
    meta: { ownsErrors: true },
    onSuccess: (_, decision) => {
      toast.success(DECISIONS[decision].done);
      return client.invalidateQueries({ queryKey: keys.testCases(projectId) });
    },
  });
  const decisions = canEdit ? healDecisions(heal.status) : [];

  return (
    <section aria-label="Script healing" className="flex flex-col gap-3 rounded-lg border p-4">
      <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1">
        <Fact term="Status">{HEAL_STATUS[heal.status] ?? heal.status}</Fact>
        <Fact term="Failure analysis">{heal.rca_category}</Fact>
        <Fact term="Root cause">{heal.root_cause_summary || 'Not given'}</Fact>
        {heal.failing_step && <Fact term="Failing step">{heal.failing_step}</Fact>}
        <Fact term="Reason">{heal.reason}</Fact>
      </dl>
      <div className="grid grid-cols-2 gap-3">
        <Script title="Old script" script={heal.old_script} other={heal.new_script} kind="removed" />
        <Script
          title="New script" script={heal.new_script} other={heal.old_script} kind="added"
          label={<AiLabel provenance={heal.ai_provenance?.new_script} label="AI repair" />}
        />
      </div>
      {decide.error && <p role="alert" className="text-destructive">Not saved: {decide.error.message}</p>}
      {decisions.length > 0 && (
        <div className="flex justify-end gap-2">
          {decide.isPending && <Spinner />}
          {decisions.map((decision) => (
            <Button
              key={decision} size="sm" variant={decision === 'accept' ? 'default' : 'outline'} disabled={decide.isPending}
              onClick={() => (decision === 'revert' ? setIsAsking(true) : decide.mutate(decision))}
            >
              {DECISIONS[decision].label}
            </Button>
          ))}
        </div>
      )}
      <AlertDialog open={isAsking} onOpenChange={setIsAsking}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Put back the old script?</AlertDialogTitle>
            <AlertDialogDescription>The repaired script is replaced by the one it had before self healing changed it.</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              onClick={() => {
                setIsAsking(false);
                decide.mutate('revert');
              }}
            >
              Revert
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </section>
  );
}

function Fact({ term, children }: { term: string; children: React.ReactNode }) {
  return (
    <>
      <dt className="text-muted-foreground">{term}</dt>
      <dd className="min-w-0 break-words">{children}</dd>
    </>
  );
}

function Script({ title, script, other, kind, label }: { title: string; script: string; other: string; kind: 'removed' | 'added'; label?: ReactNode }) {
  return (
    <figure className="flex min-w-0 flex-col gap-1">
      <figcaption className="flex flex-wrap items-center gap-2">
        <span className="text-xs font-medium tracking-wide text-muted-foreground uppercase">{title}</span>{label}
      </figcaption>
      {/* Scrolls inside itself, so it needs the keyboard focus (AC-21). */}
      <pre tabIndex={0} aria-label={title} className="max-h-80 overflow-auto rounded-lg border bg-field py-2 font-mono text-xs outline-none focus-visible:ring-2 focus-visible:ring-ring">
        {diffLines(script, other).map(({ text, isChanged }, index) => (
          <span
            key={index}
            className={cn('block px-3 whitespace-pre', isChanged && (kind === 'added' ? 'bg-success/15' : 'bg-destructive/15'))}
          >
            <span aria-hidden className="mr-2 inline-block w-3 select-none">{isChanged ? (kind === 'added' ? '+' : '−') : ' '}</span>
            {isChanged && <span className="sr-only">{kind}: </span>}
            {text || ' '}
          </span>
        ))}
      </pre>
    </figure>
  );
}
