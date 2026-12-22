'use client';

import { type ReactNode, useEffect, useRef, useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { CheckIcon, ChevronRightIcon, DownloadIcon, XIcon } from 'lucide-react';
import { toast } from 'sonner';
import { AiLabel } from '@/components/ai-label';
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip';
import { QualityBadge } from '@/components/quality-badge';
import { RejectWithFeedback } from '@/components/reject-with-feedback';
import { ReviewNotes } from '@/components/review-notes';
import { useCan } from '@/components/shell/providers';
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Checkbox } from '@/components/ui/checkbox';
import { Field, FieldDescription, FieldLabel } from '@/components/ui/field';
import { Spinner } from '@/components/ui/spinner';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import type { Requirement } from '@/lib/api/requirements';
import type { Scenario } from '@/lib/api/scenarios';
import { type GoldenMatch, type TestCase, addTestCaseNote, deleteTestCase, listTestCaseNotes, updateTestCase } from '@/lib/api/test-cases';
import { downloadText } from '@/lib/download';
import type { Edge } from '@/lib/edge';
import { keys } from '@/lib/query';
import { goldenMatchOf } from '@/lib/golden';
import { requirementLabel } from '@/lib/requirements';
import { exportFileName, testCasesCsv } from '@/lib/test-case-export';
import { EVALUATION, healBadge, runBadge } from '@/lib/test-cases';
import { useDecisions } from '@/lib/use-decisions';
import { EditTestCaseDialog } from './edit-test-case-dialog';
import { useChatListView, useChatRow, useChatRowEditing } from '@/lib/chat-context';
import { GoldenMatchCell } from './golden-dataset';
import { GenerateTestData, ScriptActions } from './script-actions';
import { ScriptHealSection } from './script-heal';

const EDGE: Record<TestCase['evaluation_status'], Edge> = {
  approved: 'success', rejected: 'destructive', needs_review: 'warning', pending: 'warning',
};

interface ListProps {
  projectId: string;
  testCases: TestCase[];
  scenarios: Scenario[];
  requirements: Requirement[];
  /** The review queue: test cases of many requirements, with the decision in the row. */
  isQueue?: boolean;
  /** Shown instead of the table when there is nothing in it. */
  empty: ReactNode;
  /** More buttons for the selected test cases, such as the batch runs. */
  actions?: (selectedIds: string[]) => ReactNode;
  /** The golden dataset comparison, keyed by test case ID. Null or missing hides the Golden match column. */
  golden?: Record<string, GoldenMatch> | null;
}

export function TestCaseList(props: ListProps) {
  const { projectId, testCases, scenarios, requirements, isQueue = false, empty, actions, golden = null } = props;
  const client = useQueryClient();
  // Deciding needs the approve permission as well as the edit one (spec 0015, AC-6).
  const canDecide = useCanDecide();
  const section = useRef<HTMLElement>(null);
  // A reviewer's reason for one reject, sent with it (spec 0027).
  const feedbackFor = useRef(new Map<string, string>());

  const { selected, select, reasons, isSaving, decide } = useDecisions({
    mutationKey: ['decide-test-cases', projectId],
    save: async (id, decision) => {
      const feedback = decision === 'reject' ? feedbackFor.current.get(id) : undefined;
      feedbackFor.current.delete(id);
      const saved = await updateTestCase(projectId, id, {
        evaluation_status: decision === 'approve' ? 'approved' : 'rejected', ...(feedback ? { feedback } : {}),
      });
      client.setQueryData<TestCase[]>(keys.testCases(projectId), (list) => list?.map((item) => (item.id === id ? saved : item)));
    },
    onSettled: () => client.invalidateQueries({ queryKey: keys.testCases(projectId) }),
  });

  // A decided row leaves the queue and takes the keyboard focus with it.
  const { length } = testCases;
  const lastLength = useRef(length);
  useEffect(() => {
    if (length < lastLength.current && document.activeElement === document.body) section.current?.focus({ preventScroll: true });
    lastLength.current = length;
  }, [length]);

  const chosen = testCases.filter(({ id }) => selected.has(id));
  const toApprove = chosen.filter(({ evaluation_status: status }) => status !== 'approved').map(({ id }) => id);
  const toReject = chosen.filter(({ evaluation_status: status }) => status !== 'rejected').map(({ id }) => id);
  const scenarioOf = (testCase: TestCase) => scenarios.find(({ id }) => id === testCase.scenario_id) ?? null;
  const requirementOf = (scenario: Scenario | null) => requirements.find(({ id }) => id === scenario?.requirement_id) ?? null;
  // Everyone who can read the test cases can export them, so everyone can select.
  const exportCsv = (items: TestCase[]) => {
    const rows = items.map((testCase) => {
      const scenario = scenarioOf(testCase);
      return { testCase, scenario, requirement: requirementOf(scenario) };
    });
    downloadText(testCasesCsv(rows), exportFileName(rows), 'text/csv;charset=utf-8');
  };

  return (
    <section ref={section} tabIndex={-1} aria-label="Test cases" className="flex flex-col gap-3 outline-none">
      {!length && empty}
      {length > 0 && (
        <div className="flex flex-wrap items-center gap-2">
          <p role="status" className="mr-auto text-muted-foreground">{chosen.length} of {length} selected</p>
          {isSaving && <Spinner />}
          {canDecide && (
            <>
              <Button variant="outline" size="sm" disabled={isSaving || !toApprove.length} onClick={() => decide(toApprove, 'approve')}>
                <CheckIcon data-icon="inline-start" />Approve selected
              </Button>
              <Button variant="outline" size="sm" disabled={isSaving || !toReject.length} onClick={() => decide(toReject, 'reject')}>
                <XIcon data-icon="inline-start" />Reject selected
              </Button>
            </>
          )}
          <Button variant="outline" size="sm" disabled={!chosen.length} onClick={() => exportCsv(chosen)}>
            <DownloadIcon data-icon="inline-start" />Export selected
          </Button>
          {actions?.(chosen.map(({ id }) => id))}
        </div>
      )}
      {length > 0 && (
        <Card className="overflow-hidden py-0">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead className="w-10">
                  <Checkbox
                    aria-label="Select all test cases" checked={chosen.length === length} disabled={isSaving}
                    onCheckedChange={(isChecked) => select(testCases.map(({ id }) => id), isChecked)}
                  />
                </TableHead>
                <TableHead>ID</TableHead>
                <TableHead>Test case</TableHead>
                <TableHead>Evaluation</TableHead>
                {/* Waiting test cases have no script yet: scripts are written for approved ones. */}
                {!isQueue && <TableHead>Last run</TableHead>}
                {golden && <TableHead>Golden match</TableHead>}
                {isQueue && <TableHead>Decision</TableHead>}
                <TableHead className="w-10">Export</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {testCases.map((testCase) => {
                const scenario = scenarioOf(testCase);
                return (
                  <TestCaseRows
                    key={testCase.id}
                    projectId={projectId}
                    testCase={testCase}
                    scenario={scenario}
                    requirement={requirementOf(scenario)}
                    isQueue={isQueue}
                    isSelected={selected.has(testCase.id)}
                    onSelect={(isSelected) => select([testCase.id], isSelected)}
                    onExport={() => exportCsv([testCase])}
                    reason={reasons.get(testCase.id) ?? null}
                    isSaving={isSaving}
                    onDecide={(decision, feedback) => {
                      if (feedback) feedbackFor.current.set(testCase.id, feedback);
                      decide([testCase.id], decision);
                    }}
                    golden={golden && goldenMatchOf(golden, testCase.id)}
                  />
                );
              })}
            </TableBody>
          </Table>
        </Card>
      )}
    </section>
  );
}

interface RowProps {
  projectId: string;
  testCase: TestCase;
  scenario: Scenario | null;
  requirement: Requirement | null;
  isQueue: boolean;
  isSelected: boolean;
  onSelect: (isSelected: boolean) => void;
  onExport: () => void;
  /** Why the last decision was not saved. */
  reason: string | null;
  isSaving: boolean;
  /** `feedback` is the reviewer's reason for a reject, if they gave one. */
  onDecide: (decision: 'approve' | 'reject', feedback?: string) => void;
  /** This row's golden match, or null when the column is hidden. */
  golden: GoldenMatch | null;
}

function TestCaseRows(props: RowProps) {
  const { projectId, testCase, scenario, requirement, isQueue, isSelected, onSelect, onExport, reason, isSaving, onDecide, golden } = props;
  const canDecide = useCanDecide();
  const [isOpen, setIsOpen] = useState(false);
  const { id, title, evaluation_status: evaluation } = testCase;
  useChatRow(useChatListView(), id, title, isOpen);
  const detailsId = `test-case-${id}`;
  const heal = healBadge(testCase.latest_script_heal);
  const run = runBadge(testCase.status);

  const decisionButtons = canDecide && (
    <>
      {evaluation !== 'approved' && (
        <Button variant="outline" size="sm" disabled={isSaving} aria-label={`Approve ${title}`} onClick={() => onDecide('approve')}>
          <CheckIcon data-icon="inline-start" />Approve
        </Button>
      )}
      {evaluation !== 'approved' && evaluation !== 'rejected' && (
        <Button variant="outline" size="sm" disabled={isSaving} aria-label={`Reject ${title}`} onClick={() => onDecide('reject')}>
          <XIcon data-icon="inline-start" />Reject
        </Button>
      )}
    </>
  );

  return (
    <>
      <TableRow edge={EDGE[evaluation]} data-state={isSelected ? 'selected' : undefined}>
        <TableCell>
          <Checkbox aria-label={`Select ${title}`} checked={isSelected} disabled={isSaving} onCheckedChange={onSelect} />
        </TableCell>
        <TableCell className="font-mono">{testCase.test_case_ref_id ?? 'N/A'}</TableCell>
        <TableCell className="min-w-36 whitespace-normal">
          <button
            type="button" aria-expanded={isOpen} aria-controls={isOpen ? detailsId : undefined} onClick={() => setIsOpen(!isOpen)}
            className="flex items-start gap-2 rounded text-left font-medium outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring"
          >
            <ChevronRightIcon aria-hidden className={isOpen ? 'mt-0.5 size-4 shrink-0 rotate-90' : 'mt-0.5 size-4 shrink-0'} />
            {title}
          </button>
          <div className="mt-1 ml-6 flex flex-wrap gap-1">
            <AiLabel provenance={testCase.ai_provenance?.steps} unknownIsAI />
            <QualityBadge report={testCase.quality_report} />
          </div>
          {isQueue && (
            <p className="mt-1 ml-6 text-muted-foreground">
              {requirement ? requirementLabel(requirement) : 'Unknown requirement'}{scenario && ` · ${scenario.scenario_name}`}
            </p>
          )}
          {reason && <p className="mt-1 text-destructive">Not saved: {reason}</p>}
        </TableCell>
        <TableCell>
          <div className="flex flex-col items-start gap-1">
            <Badge variant={EVALUATION[evaluation].variant}>{EVALUATION[evaluation].label}</Badge>
            <Tooltip>
              <TooltipTrigger render={<span className="cursor-help font-mono text-xs text-muted-foreground" tabIndex={0} />}>
                Confidence {Math.round(testCase.confidence * 100)}%
              </TooltipTrigger>
              <TooltipContent>The generator&apos;s own rating of this test case. The Quality badge is the independent check.</TooltipContent>
            </Tooltip>
            {evaluation === 'approved' && testCase.reviewer && (
              <span className="text-xs text-muted-foreground">
                by {testCase.reviewer}{testCase.approved_at && ` on ${new Date(testCase.approved_at).toLocaleDateString()}`}
              </span>
            )}
          </div>
        </TableCell>
        {!isQueue && (
          <TableCell>
            <div className="flex flex-col items-start gap-1">
              <Badge variant={run.variant} className="capitalize">{run.label}</Badge>
              {heal && <Badge variant={heal.variant}>{heal.label}</Badge>}
            </div>
          </TableCell>
        )}
        {golden && <TableCell><GoldenMatchCell match={golden} title={title} /></TableCell>}
        {isQueue && <TableCell><div className="flex gap-2">{decisionButtons}</div></TableCell>}
        <TableCell>
          <Button variant="outline" size="icon-sm" aria-label={`Export ${title}`} title="Export as CSV" onClick={onExport}><DownloadIcon /></Button>
        </TableCell>
      </TableRow>
      {isOpen && (
        <TableRow id={detailsId} className="hover:bg-transparent">
          <TableCell colSpan={6 + Number(Boolean(golden))} className="whitespace-normal">
            <TestCaseDetails
              projectId={projectId} testCase={testCase} requirement={requirement} isQueue={isQueue} decisionButtons={decisionButtons}
            />
            {canDecide && evaluation !== 'approved' && evaluation !== 'rejected' && (
              <div className="pb-2">
                <RejectWithFeedback title={title} disabled={isSaving} onReject={(feedback) => onDecide('reject', feedback)} />
              </div>
            )}
          </TableCell>
        </TableRow>
      )}
    </>
  );
}

interface DetailsProps {
  projectId: string;
  testCase: TestCase;
  requirement: Requirement | null;
  isQueue: boolean;
  decisionButtons: ReactNode;
}

function TestCaseDetails({ projectId, testCase, requirement, isQueue, decisionButtons }: DetailsProps) {
  const canEdit = useCan('TestCases.edit');
  // Its route checks Playwright.create, not TestCases.edit (spec 0014, *Permission map*).
  const canWriteScripts = useCan('Playwright.create');
  const { id, preconditions, steps, test_data_sets: dataSets } = testCase;

  return (
    <div className="flex flex-col gap-5 py-2">
      {preconditions.length > 0 && (
        <Detail title="Preconditions">
          <ul className="list-disc pl-5">{preconditions.map((item, index) => <li key={index}>{item}</li>)}</ul>
        </Detail>
      )}
      <Detail title="Steps">
        <ol className="list-decimal pl-5">{steps.map((step, index) => <li key={index} className=" wrap-break-word">{step}</li>)}</ol>
      </Detail>
      <Detail title="Expected result"><p className=" wrap-break-word whitespace-pre-wrap">{testCase.expected_result}</p></Detail>
      {testCase.evaluation_reason && <Detail title="Evaluation"><p className=" wrap-break-word">{testCase.evaluation_reason}</p></Detail>}
      {dataSets.length > 0 && <Detail title={`Generated test data (${dataSets.length})`}><TestData testCase={testCase} /></Detail>}
      <div className="grid grid-cols-[2fr_1fr] gap-4">
        <Detail title="Automation script">
          {testCase.playwright_script && (
            <div className="mb-2 flex flex-wrap gap-1">
              <AiLabel provenance={testCase.ai_provenance?.script} label="AI script" />
              <QualityBadge report={testCase.script_quality_report} label="Script quality" />
            </div>
          )}
          {requirement
            ? <ScriptActions projectId={projectId} requirementId={requirement.id} testCase={testCase} />
            : <p className="text-muted-foreground">The requirement of this test case is gone.</p>}
          {testCase.script_validation_diagnostic && (
            <p className="mt-2  wrap-break-word text-muted-foreground">
              Last check ({testCase.script_validation_attempts} {testCase.script_validation_attempts === 1 ? 'attempt' : 'attempts'}):{' '}
              {testCase.script_validation_diagnostic}
            </p>
          )}
          <RecordVideo projectId={projectId} testCase={testCase} />
        </Detail>
        <Detail title="Jira defect">
          {testCase.jira_issue_key ? (
            <span className="flex flex-wrap items-center gap-2">
              {testCase.jira_issue_url
                ? <a href={testCase.jira_issue_url} target="_blank" rel="noreferrer" className="text-primary underline-offset-4 hover:underline">{testCase.jira_issue_key}</a>
                : testCase.jira_issue_key}
              {testCase.jira_sync_status && <span className="text-muted-foreground">{testCase.jira_sync_status}</span>}
            </span>
          ) : <span className="text-muted-foreground">No open defects</span>}
        </Detail>
      </div>
      {testCase.latest_script_heal && (
        <Detail title="Script healing"><ScriptHealSection projectId={projectId} heal={testCase.latest_script_heal} /></Detail>
      )}
      <Detail title="Review comments">
        <ReviewNotes
          queryKey={keys.testCaseNotes(projectId, id)} list={() => listTestCaseNotes(id)} add={(note) => addTestCaseNote(id, note)}
          canAdd={canEdit}
        />
      </Detail>
      <div className="flex flex-wrap justify-end gap-2">
        {!isQueue && decisionButtons}
        {canWriteScripts && requirement && <GenerateTestData projectId={projectId} requirementId={requirement.id} testCase={testCase} />}
        <TestCaseActions projectId={projectId} testCase={testCase} />
      </div>
    </div>
  );
}

/** Video is off until it is turned on here, for this test case only. */
function RecordVideo({ projectId, testCase }: { projectId: string; testCase: TestCase }) {
  const client = useQueryClient();
  const canEdit = useCan('TestCases.edit');
  const { id } = testCase;
  const save = useMutation({
    mutationFn: (isOn: boolean) => updateTestCase(projectId, id, { record_video: isOn }),
    onSuccess: (saved) => {
      client.setQueryData<TestCase[]>(keys.testCases(projectId), (list) => list?.map((item) => (item.id === id ? saved : item)));
    },
  });
  if (!canEdit) return <p className="mt-3 text-muted-foreground">Video recording is {testCase.record_video ? 'on' : 'off'}.</p>;
  return (
    <Field orientation="horizontal" className="mt-3">
      <Checkbox
        id={`record-video-${id}`} aria-describedby={`record-video-${id}-hint`} disabled={save.isPending}
        checked={save.isPending ? save.variables : testCase.record_video} onCheckedChange={(isOn) => save.mutate(isOn)}
      />
      <div className="flex flex-col gap-1">
        <FieldLabel htmlFor={`record-video-${id}`}>Record video</FieldLabel>
        <FieldDescription id={`record-video-${id}-hint`}>Saves a video of each run of this test case.</FieldDescription>
      </div>
    </Field>
  );
}

function useCanDecide() {
  const canEdit = useCan('TestCases.edit');
  const canApprove = useCan('TestCases.approve');
  return canEdit && canApprove;
}

function TestData({ testCase }: { testCase: TestCase }) {
  const { id, test_data_sets: dataSets } = testCase;
  const fields = Object.keys(dataSets[0]);
  const prefix = `TD-${id.slice(0, 8).toUpperCase()}`;
  return (
    // Scrolls inside itself, so it needs the keyboard focus (AC-21).
    <div
      tabIndex={0} role="region" aria-label={`Generated test data for ${testCase.test_case_ref_id ?? testCase.title}`}
      className="max-h-80 overflow-auto rounded-lg border outline-none focus-visible:ring-2 focus-visible:ring-ring"
    >
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Data set</TableHead>
            {fields.map((field) => <TableHead key={field}>{field}</TableHead>)}
          </TableRow>
        </TableHeader>
        <TableBody>
          {dataSets.map((set, index) => (
            <TableRow key={index}>
              <TableCell className="font-mono">{prefix}-{String(index + 1).padStart(2, '0')}</TableCell>
              {fields.map((field) => <TableCell key={field}>{String(set[field] ?? '')}</TableCell>)}
            </TableRow>
          ))}
        </TableBody>
      </Table>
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

function TestCaseActions({ projectId, testCase }: { projectId: string; testCase: TestCase }) {
  const client = useQueryClient();
  const canEdit = useCan('TestCases.edit');
  const canDelete = useCan('TestCases.delete');
  const [open, setOpen] = useState<'edit' | 'delete' | null>(null);
  useChatRowEditing(useChatListView(), testCase.id, open === 'edit');
  const remove = useMutation({
    mutationFn: () => deleteTestCase(projectId, testCase.id),
    onSuccess: () => {
      toast.success(`${testCase.title} deleted`);
      return client.invalidateQueries({ queryKey: keys.testCases(projectId) });
    },
  });

  return (
    <>
      {canEdit && <Button variant="outline" size="sm" onClick={() => setOpen('edit')}>Edit</Button>}
      {canDelete && <Button variant="outline" size="sm" disabled={remove.isPending} onClick={() => setOpen('delete')}>Delete</Button>}
      <EditTestCaseDialog
        projectId={projectId} testCase={testCase} open={open === 'edit'} onOpenChange={(isOpen) => setOpen(isOpen ? 'edit' : null)}
      />
      <AlertDialog open={open === 'delete'} onOpenChange={(isOpen) => setOpen(isOpen ? 'delete' : null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete this test case?</AlertDialogTitle>
            <AlertDialogDescription>{testCase.title} is deleted with its script and test data.</AlertDialogDescription>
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
