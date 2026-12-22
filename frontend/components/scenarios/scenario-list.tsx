'use client';

import { type ReactNode, useEffect, useRef, useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { CheckIcon, ChevronRightIcon, XIcon } from 'lucide-react';
import { toast } from 'sonner';
import { AiLabel } from '@/components/ai-label';
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip';
import { QualityBadge } from '@/components/quality-badge';
import { RejectWithFeedback } from '@/components/reject-with-feedback';
import { SyncToJiraDialog } from '@/components/requirements/sync-to-jira-dialog';
import { useCan } from '@/components/shell/providers';
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Checkbox } from '@/components/ui/checkbox';
import { Spinner } from '@/components/ui/spinner';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import type { Requirement } from '@/lib/api/requirements';
import { type Scenario, deleteScenario, duplicateScenario, updateScenario } from '@/lib/api/scenarios';
import { keys } from '@/lib/query';
import { requirementLabel } from '@/lib/requirements';
import { isPositive, isWaiting } from '@/lib/scenarios';
import { useChatListView, useChatRow, useChatRowEditing } from '@/lib/chat-context';
import { useDecisions } from '@/lib/use-decisions';
import { EditScenarioDialog } from './edit-scenario-dialog';
import { ScenarioNotes } from './scenario-notes';

interface ListProps {
  projectId: string;
  scenarios: Scenario[];
  requirements: Requirement[];
  /** The review queue: scenarios of many requirements, with the decision in the row. */
  isQueue?: boolean;
  /** Shown instead of the table when there is nothing in it. */
  empty: ReactNode;
}

export function ScenarioList({ projectId, scenarios, requirements, isQueue = false, empty }: ListProps) {
  const client = useQueryClient();
  // Deciding needs the approve permission as well as the edit one (spec 0015, AC-6).
  const canDecide = useCanDecide();
  const section = useRef<HTMLElement>(null);
  const [isAsking, setIsAsking] = useState(false);
  // A reviewer's reason for one reject, sent with it (spec 0027).
  const feedbackFor = useRef(new Map<string, string>());

  const { selected, select, reasons, isSaving, decide } = useDecisions({
    mutationKey: ['decide-scenarios', projectId],
    save: async (id, decision) => {
      const feedback = decision === 'reject' ? feedbackFor.current.get(id) : undefined;
      feedbackFor.current.delete(id);
      const saved = await updateScenario(
        projectId, id,
        decision === 'approve' ? { approved: true } : { approved: false, rejected: true, ...(feedback ? { feedback } : {}) },
      );
      client.setQueryData<Scenario[]>(keys.scenarios(projectId), (list) => list?.map((item) => (item.id === id ? saved : item)));
    },
    onSettled: () => client.invalidateQueries({ queryKey: keys.scenarios(projectId) }),
  });

  // A decided row leaves the queue and takes the keyboard focus with it.
  const { length } = scenarios;
  const lastLength = useRef(length);
  useEffect(() => {
    if (length < lastLength.current && document.activeElement === document.body) section.current?.focus({ preventScroll: true });
    lastLength.current = length;
  }, [length]);

  const chosen = scenarios.filter(({ id }) => selected.has(id));
  const toApprove = chosen.filter(({ approved }) => !approved).map(({ id }) => id);
  const toReject = chosen.filter(({ rejected }) => !rejected).map(({ id }) => id);
  // Rejecting a scenario deletes its test cases, and only an approved one has any.
  const approvedToReject = chosen.filter(({ approved }) => approved).length;

  return (
    <section ref={section} tabIndex={-1} aria-label="Scenarios" className="flex flex-col gap-3 outline-none">
      {!length && empty}
      {length > 0 && canDecide && (
        <div className="flex flex-wrap items-center gap-2">
          <p role="status" className="mr-auto text-muted-foreground">{chosen.length} of {length} selected</p>
          {isSaving && <Spinner />}
          <Button variant="outline" size="sm" disabled={isSaving || !toApprove.length} onClick={() => decide(toApprove, 'approve')}>
            <CheckIcon data-icon="inline-start" />Approve selected
          </Button>
          <Button
            variant="outline" size="sm" disabled={isSaving || !toReject.length}
            onClick={() => (approvedToReject ? setIsAsking(true) : decide(toReject, 'reject'))}
          >
            <XIcon data-icon="inline-start" />Reject selected
          </Button>
        </div>
      )}
      {length > 0 && (
        <Card className="overflow-hidden py-0">
          <Table>
            <TableHeader>
              <TableRow>
                {canDecide && (
                  <TableHead className="w-10">
                    <Checkbox
                      aria-label="Select all scenarios" checked={chosen.length === length} disabled={isSaving}
                      onCheckedChange={(isChecked) => select(scenarios.map(({ id }) => id), isChecked)}
                    />
                  </TableHead>
                )}
                <TableHead>ID</TableHead>
                <TableHead>Scenario</TableHead>
                <TableHead>
                  <Tooltip>
                    <TooltipTrigger render={<span className="cursor-help underline decoration-dotted underline-offset-4" tabIndex={0} />}>
                      Confidence
                    </TooltipTrigger>
                    <TooltipContent>The generator&apos;s own rating of this scenario. The Quality badge is the independent check.</TooltipContent>
                  </Tooltip>
                </TableHead>
                <TableHead>Type</TableHead>
                <TableHead>{isQueue ? 'Decision' : 'Status'}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {scenarios.map((scenario) => (
                <ScenarioRows
                  key={scenario.id}
                  projectId={projectId}
                  scenario={scenario}
                  requirement={requirements.find(({ id }) => id === scenario.requirement_id) ?? null}
                  isQueue={isQueue}
                  isSelected={selected.has(scenario.id)}
                  onSelect={(isSelected) => select([scenario.id], isSelected)}
                  reason={reasons.get(scenario.id) ?? null}
                  isSaving={isSaving}
                  onDecide={(decision, feedback) => {
                    if (feedback) feedbackFor.current.set(scenario.id, feedback);
                    decide([scenario.id], decision);
                  }}
                />
              ))}
            </TableBody>
          </Table>
        </Card>
      )}
      <AlertDialog open={isAsking} onOpenChange={setIsAsking}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Reject approved scenarios?</AlertDialogTitle>
            <AlertDialogDescription>
              {approvedToReject} of the selected {approvedToReject === 1 ? 'scenarios is' : 'scenarios are'} approved already. Rejecting also
              deletes the test cases written from {approvedToReject === 1 ? 'it' : 'them'}.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              variant="destructive"
              onClick={() => {
                setIsAsking(false);
                decide(toReject, 'reject');
              }}
            >
              Reject
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </section>
  );
}

interface RowProps {
  projectId: string;
  scenario: Scenario;
  requirement: Requirement | null;
  isQueue: boolean;
  isSelected: boolean;
  onSelect: (isSelected: boolean) => void;
  /** Why the last decision was not saved. */
  reason: string | null;
  isSaving: boolean;
  /** `feedback` is the reviewer's reason for a reject, if they gave one. */
  onDecide: (decision: 'approve' | 'reject', feedback?: string) => void;
}

function ScenarioRows({ projectId, scenario, requirement, isQueue, isSelected, onSelect, reason, isSaving, onDecide }: RowProps) {
  const canDecide = useCanDecide();
  const [isOpen, setIsOpen] = useState(false);
  const { id, scenario_name: name, approved, rejected } = scenario;
  useChatRow(useChatListView(), id, name, isOpen);
  const detailsId = `scenario-${id}`;

  const decisionButtons = canDecide && (
    <>
      {!approved && (
        <Button variant="outline" size="sm" disabled={isSaving} aria-label={`Approve ${name}`} onClick={() => onDecide('approve')}>
          <CheckIcon data-icon="inline-start" />Approve
        </Button>
      )}
      {!approved && !rejected && (
        <Button variant="outline" size="sm" disabled={isSaving} aria-label={`Reject ${name}`} onClick={() => onDecide('reject')}>
          <XIcon data-icon="inline-start" />Reject
        </Button>
      )}
    </>
  );

  return (
    <>
      <TableRow edge={approved ? 'success' : rejected ? 'destructive' : 'warning'} data-state={isSelected ? 'selected' : undefined}>
        {canDecide && (
          <TableCell>
            <Checkbox aria-label={`Select ${name}`} checked={isSelected} disabled={isSaving} onCheckedChange={onSelect} />
          </TableCell>
        )}
        <TableCell className="font-mono">{scenario.scenario_ref_id ?? 'N/A'}</TableCell>
        <TableCell className="min-w-40 whitespace-normal">
          <button
            type="button" aria-expanded={isOpen} aria-controls={isOpen ? detailsId : undefined} onClick={() => setIsOpen(!isOpen)}
            className="flex items-start gap-2 rounded text-left font-medium outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring"
          >
            <ChevronRightIcon aria-hidden className={isOpen ? 'mt-0.5 size-4 shrink-0 rotate-90' : 'mt-0.5 size-4 shrink-0'} />
            {name}
          </button>
          <div className="mt-1 ml-6 flex flex-wrap gap-1">
            <AiLabel provenance={scenario.ai_provenance?.content} unknownIsAI />
            <QualityBadge report={scenario.quality_report} />
          </div>
          {isQueue && <p className="mt-1 ml-6 text-muted-foreground">{requirement ? requirementLabel(requirement) : 'Unknown requirement'}</p>}
          {reason && <p className="mt-1 text-destructive">Not saved: {reason}</p>}
        </TableCell>
        <TableCell className="font-mono">{Math.round(scenario.confidence * 100)}%</TableCell>
        <TableCell><Badge variant="outline">{isPositive(scenario) ? 'Positive' : 'Negative'}</Badge></TableCell>
        <TableCell>{isQueue ? <div className="flex gap-2">{decisionButtons}</div> : <Status scenario={scenario} />}</TableCell>
      </TableRow>
      {isOpen && (
        <TableRow id={detailsId} className="hover:bg-transparent">
          <TableCell colSpan={5 + Number(canDecide)} className="whitespace-normal">
            <div className="flex flex-col gap-5 py-2">
              <Detail title="Description and steps">
                <pre className="rounded-lg border bg-field p-3 font-mono text-sm break-words whitespace-pre-wrap">{scenario.description}</pre>
              </Detail>
              <div className="grid grid-cols-2 gap-4">
                <Detail title="Requirement">{requirement ? requirementLabel(requirement) : 'Unknown'}</Detail>
                <Detail title="Jira"><JiraStory projectId={projectId} scenario={scenario} requirement={requirement} /></Detail>
              </div>
              <Detail title="Review comments"><ScenarioNotes projectId={projectId} scenarioId={id} /></Detail>
              {canDecide && !approved && !rejected && (
                <RejectWithFeedback title={name} disabled={isSaving} onReject={(feedback) => onDecide('reject', feedback)} />
              )}
              <div className="flex flex-wrap justify-end gap-2">
                {!isQueue && decisionButtons}
                <ScenarioActions projectId={projectId} scenario={scenario} />
              </div>
            </div>
          </TableCell>
        </TableRow>
      )}
    </>
  );
}

function useCanDecide() {
  const canEdit = useCan('Scenarios.edit');
  const canApprove = useCan('Scenarios.approve');
  return canEdit && canApprove;
}

function Status({ scenario }: { scenario: Scenario }) {
  if (isWaiting(scenario)) return <Badge variant="warning">Review pending</Badge>;
  if (scenario.rejected) return <Badge variant="destructive">Rejected</Badge>;
  return (
    <div className="flex flex-col items-start gap-1">
      <Badge variant="success">Approved</Badge>
      {scenario.reviewer && (
        <span className="text-xs text-muted-foreground">
          by {scenario.reviewer}{scenario.approved_at && ` on ${new Date(scenario.approved_at).toLocaleDateString()}`}
        </span>
      )}
    </div>
  );
}

function Detail({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col gap-2">
      <h3 className="text-xs font-medium tracking-wide text-muted-foreground uppercase">{title}</h3>
      <div>{children}</div>
    </div>
  );
}

function JiraStory({ projectId, scenario, requirement }: { projectId: string; scenario: Scenario; requirement: Requirement | null }) {
  const canSync = useCan('Requirements.edit');
  const [isAsking, setIsAsking] = useState(false);
  const { jira_issue_key: key, jira_issue_url: url, jira_sync_status: state } = scenario;

  if (key) {
    return (
      <span className="flex items-center gap-2">
        {url ? <a href={url} target="_blank" rel="noreferrer" className="text-primary underline-offset-4 hover:underline">{key}</a> : key}
        {state && <span className="text-muted-foreground">{state}</span>}
      </span>
    );
  }
  if (!scenario.approved) return <span className="text-muted-foreground">Approve the scenario to sync it.</span>;
  if (!canSync || !requirement) return <span className="text-muted-foreground">Not synced yet.</span>;
  return (
    <>
      <Button variant="outline" size="sm" onClick={() => setIsAsking(true)}>Sync to Jira</Button>
      <SyncToJiraDialog projectId={projectId} requirement={requirement} open={isAsking} onOpenChange={setIsAsking} />
    </>
  );
}

function ScenarioActions({ projectId, scenario }: { projectId: string; scenario: Scenario }) {
  const client = useQueryClient();
  const canEdit = useCan('Scenarios.edit');
  const canCreate = useCan('Scenarios.create');
  const canDelete = useCan('Scenarios.delete');
  const [open, setOpen] = useState<'edit' | 'delete' | null>(null);
  useChatRowEditing(useChatListView(), scenario.id, open === 'edit');
  const refresh = () => client.invalidateQueries({ queryKey: keys.scenarios(projectId) });

  const duplicate = useMutation({
    mutationFn: () => duplicateScenario(projectId, scenario.id),
    onSuccess: ({ scenario_name }) => {
      toast.success(`${scenario_name} added`);
      return refresh();
    },
  });
  const remove = useMutation({
    mutationFn: () => deleteScenario(projectId, scenario.id),
    onSuccess: () => {
      toast.success(`${scenario.scenario_name} deleted`);
      return refresh();
    },
  });

  return (
    <>
      {canEdit && <Button variant="outline" size="sm" onClick={() => setOpen('edit')}>Edit</Button>}
      {canCreate && (
        <Button variant="outline" size="sm" disabled={duplicate.isPending} onClick={() => duplicate.mutate()}>Duplicate</Button>
      )}
      {canDelete && (
        <Button variant="outline" size="sm" disabled={remove.isPending} onClick={() => setOpen('delete')}>Delete</Button>
      )}
      <EditScenarioDialog
        projectId={projectId} scenario={scenario} open={open === 'edit'} onOpenChange={(isOpen) => setOpen(isOpen ? 'edit' : null)}
      />
      <AlertDialog open={open === 'delete'} onOpenChange={(isOpen) => setOpen(isOpen ? 'delete' : null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete this scenario?</AlertDialogTitle>
            <AlertDialogDescription>{scenario.scenario_name} is deleted with the test cases written from it.</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              variant="destructive"
              onClick={() => {
                setOpen(null);
                remove.mutate();
              }}
            >
              Delete
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  );
}
