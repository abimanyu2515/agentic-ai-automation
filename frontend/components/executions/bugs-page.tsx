'use client';

import { useState } from 'react';
import Link from 'next/link';
import { usePathname, useRouter, useSearchParams } from 'next/navigation';
import { zodResolver } from '@hookform/resolvers/zod';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { BugIcon, ExternalLinkIcon, XIcon } from 'lucide-react';
import { Controller, useForm } from 'react-hook-form';
import { toast } from 'sonner';
import { z } from 'zod';
import { LoadError, PageHeader, PageLoading } from '@/components/page';
import { useCan } from '@/components/shell/providers';
import { AiLabel } from '@/components/ai-label';
import { QualityBadge } from '@/components/quality-badge';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from '@/components/ui/empty';
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from '@/components/ui/field';
import { Input } from '@/components/ui/input';
import { Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Spinner } from '@/components/ui/spinner';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { Textarea } from '@/components/ui/textarea';
import { ApiError } from '@/lib/api/client';
import {
  type BugReport, type BugStatus, dismissBugReport, getBugReport, listBugReports, submitBugReport, updateBugReport,
} from '@/lib/api/executions';
import { BUG_FILTERS, BUG_STATUS, PRIORITIES, SEVERITIES, isEditableBug, severityVariant, triagePercent } from '@/lib/executions';
import { keys } from '@/lib/query';
import { routes } from '@/lib/routes';
import { formatStarted } from '@/lib/run-status';
import { stepsFromText } from '@/lib/test-cases';
import { cn } from '@/lib/utils';

const jiraKey = (report: BugReport) => report.jira_key ?? report.duplicate_of_jira_key ?? null;

export function BugsPage({ projectId }: { projectId: string }) {
  const router = useRouter();
  const pathname = usePathname();
  const selectedId = useSearchParams().get('report');
  const [filter, setFilter] = useState<BugStatus | ''>('');
  const reports = useQuery({ queryKey: keys.bugReports(projectId, filter), queryFn: () => listBugReports(projectId, filter) });
  // The report of `?report=` may be outside the filter, so it loads on its own.
  const selected = useQuery({
    queryKey: keys.bugReport(projectId, selectedId ?? ''),
    queryFn: () => getBugReport(projectId, selectedId!),
    enabled: selectedId !== null,
  });
  const select = (id: string | null) => router.replace(id ? routes.bugs(projectId, { report: id }) : pathname, { scroll: false });
  const list = reports.data ?? [];

  return (
    <div className="flex flex-col gap-6">
      <PageHeader title="Bug reports" description="Drafted from product bug failures and serious accessibility problems. Review and edit a draft, then submit it to Jira." />
      <div role="group" aria-label="Show bug reports by status" className="flex flex-wrap gap-2">
        {BUG_FILTERS.map(([value, label]) => (
          <Button key={label} size="sm" variant={value === filter ? 'default' : 'outline'} aria-pressed={value === filter} onClick={() => setFilter(value)}>
            {label}
          </Button>
        ))}
      </div>
      <div className={cn('grid gap-6', selectedId && 'xl:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)]')}>
        <div className="flex min-w-0 flex-col gap-3">
          {reports.isPending && <PageLoading />}
          {reports.error && <LoadError what="The bug reports" error={reports.error} onRetry={() => void reports.refetch()} />}
          {reports.data && !list.length && (
            <Empty className="border">
              <EmptyHeader>
                <EmptyMedia variant="icon"><BugIcon /></EmptyMedia>
                <EmptyTitle><h2>No bug reports</h2></EmptyTitle>
                <EmptyDescription>
                  Product bug failures and serious accessibility problems are drafted here after a run. You can also use <strong>Report bug</strong> in the triage of a failed run.
                </EmptyDescription>
              </EmptyHeader>
            </Empty>
          )}
          {list.length > 0 && (
            <Card className="py-0">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Bug</TableHead>
                    <TableHead>Status</TableHead>
                    <TableHead>Severity</TableHead>
                    <TableHead>Jira</TableHead>
                    <TableHead>Updated</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {list.map((report) => (
                    <TableRow key={report.id} data-state={report.id === selectedId ? 'selected' : undefined}>
                      <TableCell className="min-w-48 whitespace-normal">
                        <button
                          type="button" aria-current={report.id === selectedId ? 'true' : undefined} onClick={() => select(report.id)}
                          className="rounded text-left font-medium outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring"
                        >
                          {report.title}
                        </button>
                        <p className="text-sm text-muted-foreground">
                          {report.failure_category || 'Manual report'} · {report.occurrences.length} {report.occurrences.length === 1 ? 'occurrence' : 'occurrences'}
                        </p>
                      </TableCell>
                      <TableCell><Badge variant={BUG_STATUS[report.status]?.variant ?? 'outline'}>{BUG_STATUS[report.status]?.label ?? report.status}</Badge></TableCell>
                      <TableCell><Badge variant={severityVariant(report.severity)} className="capitalize">{report.severity}</Badge></TableCell>
                      <TableCell><JiraKey report={report} /></TableCell>
                      <TableCell className="font-mono text-xs text-muted-foreground">{formatStarted(report.updated_at)}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </Card>
          )}
        </div>
        {selectedId && (
          <div className="min-w-0">
            {selected.isPending && <PageLoading />}
            {selected.error && (
              <LoadError
                what="This bug report" error={selected.error}
                onRetry={() => (selected.error instanceof ApiError && selected.error.status === 404 ? select(null) : void selected.refetch())}
              />
            )}
            {selected.data && <BugDetail key={`${selected.data.id}:${selected.data.updated_at}`} projectId={projectId} report={selected.data} onClose={() => select(null)} />}
          </div>
        )}
      </div>
    </div>
  );
}

function JiraKey({ report }: { report: BugReport }) {
  const key = jiraKey(report);
  if (!key) return <>-</>;
  if (!report.jira_url) return <span className="font-mono">{key}</span>;
  return (
    <a href={report.jira_url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 font-mono text-primary hover:underline">
      {key}<ExternalLinkIcon aria-hidden className="size-3" /><span className="sr-only">(opens in a new tab)</span>
    </a>
  );
}

const schema = z.object({
  title: z.string().trim().min(1, 'A bug report needs a title.').max(255, 'At most 255 characters.'),
  summary: z.string(),
  steps: z.string(),
  expected_result: z.string(),
  actual_result: z.string(),
  severity: z.string(),
  priority: z.string(),
});
type Values = z.infer<typeof schema>;

const toChange = ({ steps, ...rest }: Values) => ({ ...rest, steps_to_reproduce: stepsFromText(steps) });

function BugDetail({ projectId, report, onClose }: { projectId: string; report: BugReport; onClose: () => void }) {
  const client = useQueryClient();
  const canEdit = useCan('Executions.edit');
  const isEditable = canEdit && isEditableBug(report.status);
  const [isDismissing, setIsDismissing] = useState(false);
  const { control, register, handleSubmit, formState: { errors } } = useForm<Values>({
    resolver: zodResolver(schema),
    disabled: !isEditable,
    defaultValues: {
      title: report.title, summary: report.summary, steps: report.steps_to_reproduce.join('\n'),
      expected_result: report.expected_result, actual_result: report.actual_result,
      severity: report.severity, priority: report.priority,
    },
  });

  const show = (saved: BugReport) => {
    client.setQueryData(keys.bugReport(projectId, saved.id), saved);
    void client.invalidateQueries({ queryKey: ['bug-reports', projectId] });
  };
  const save = useMutation({
    mutationFn: (values: Values) => updateBugReport(projectId, report.id, toChange(values)),
    onSuccess: (saved) => { show(saved); toast.success('Bug report saved'); },
  });
  // Saves the edits first, so Jira gets what is on screen.
  const submit = useMutation({
    mutationFn: async (values: Values) => {
      show(await updateBugReport(projectId, report.id, toChange(values)));
      return submitBugReport(projectId, report.id);
    },
    onSuccess: (sent) => {
      show(sent);
      void client.invalidateQueries({ queryKey: keys.savedRuns(projectId) });
      if (sent.status === 'submit_failed') toast.error(`Jira submit failed: ${sent.submit_error || 'unknown error'}`);
      else if (sent.status === 'linked_duplicate') toast.success(`Linked to the existing Jira bug ${sent.duplicate_of_jira_key}`);
      else toast.success(`Filed in Jira as ${sent.jira_key}`);
    },
  });
  const isBusy = save.isPending || submit.isPending;
  const key = jiraKey(report);
  const described = (name: keyof Values) => (errors[name] ? `bug-${name}-error` : undefined);

  return (
    <Card>
      <CardHeader className="flex flex-row items-start justify-between gap-3">
        <CardTitle className="flex flex-wrap items-center gap-2">
          <h2 className="sr-only">Bug report</h2>
          <Badge variant={BUG_STATUS[report.status]?.variant ?? 'outline'}>{BUG_STATUS[report.status]?.label ?? report.status}</Badge>
          {key && <JiraKey report={report} />}
          {/* Who wrote the draft (spec 0017). The rule fallback is not AI (AC-3). */}
          {report.ai_provenance?.draft
            ? <AiLabel provenance={report.ai_provenance.draft} label="AI draft" />
            : <Badge variant="outline">Written from rules, not by AI</Badge>}
          <QualityBadge report={report.quality_report} />
        </CardTitle>
        <Button variant="ghost" size="icon-sm" aria-label="Close the bug report" onClick={onClose}><XIcon /></Button>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        {report.submit_error && <p role="alert" className="text-sm text-destructive">Jira submit failed: {report.submit_error}</p>}
        {report.dismiss_reason && <p className="text-sm text-muted-foreground">Dismissed: {report.dismiss_reason}</p>}
        <form noValidate onSubmit={handleSubmit((values) => save.mutate(values))} className="flex flex-col gap-4">
          <FieldGroup>
            <Field data-invalid={errors.title ? true : undefined}>
              <FieldLabel htmlFor="bug-title">Title</FieldLabel>
              <Input id="bug-title" aria-required aria-invalid={!!errors.title} aria-describedby={described('title')} {...register('title')} />
              <FieldError id="bug-title-error" errors={[errors.title]} />
            </Field>
            <Field>
              <FieldLabel htmlFor="bug-summary">Summary</FieldLabel>
              <Textarea id="bug-summary" className="min-h-16" {...register('summary')} />
            </Field>
            <Field>
              <FieldLabel htmlFor="bug-steps">Steps to reproduce</FieldLabel>
              <Textarea id="bug-steps" className="min-h-28 font-mono" aria-describedby="bug-steps-hint" {...register('steps')} />
              <FieldDescription id="bug-steps-hint">One step per line.</FieldDescription>
            </Field>
            <div className="grid gap-4 md:grid-cols-2">
              <Field>
                <FieldLabel htmlFor="bug-expected">Expected result</FieldLabel>
                <Textarea id="bug-expected" className="min-h-16" {...register('expected_result')} />
              </Field>
              <Field>
                <FieldLabel htmlFor="bug-actual">Actual result</FieldLabel>
                <Textarea id="bug-actual" className="min-h-16" {...register('actual_result')} />
              </Field>
            </div>
            <div className="grid gap-4 md:grid-cols-2">
              {(['severity', 'priority'] as const).map((name) => {
                const items = (name === 'severity' ? SEVERITIES : PRIORITIES).map((value) => ({ value, label: value }));
                return (
                  <Controller
                    key={name} control={control} name={name}
                    render={({ field }) => (
                      <Field>
                        <FieldLabel htmlFor={`bug-${name}`} className="capitalize">{name}</FieldLabel>
                        <Select items={items} value={field.value} onValueChange={field.onChange} disabled={field.disabled}>
                          <SelectTrigger id={`bug-${name}`} ref={field.ref} onBlur={field.onBlur} className="w-full capitalize"><SelectValue /></SelectTrigger>
                          <SelectContent>
                            <SelectGroup>{items.map(({ value }) => <SelectItem key={value} value={value} className="capitalize">{value}</SelectItem>)}</SelectGroup>
                          </SelectContent>
                        </Select>
                      </Field>
                    )}
                  />
                );
              })}
            </div>
          </FieldGroup>
          {isEditable && (
            <div className="flex flex-wrap justify-end gap-2">
              <Button type="button" variant="outline" disabled={isBusy} onClick={() => setIsDismissing(true)}>Dismiss</Button>
              <Button type="submit" variant="outline" disabled={isBusy}>{save.isPending && <Spinner data-icon="inline-start" />}Save draft</Button>
              <Button type="button" disabled={isBusy} onClick={handleSubmit((values) => submit.mutate(values))}>
                {submit.isPending && <Spinner data-icon="inline-start" />}Submit to Jira
              </Button>
            </div>
          )}
        </form>
        <details className="rounded-lg border p-3 text-sm">
          <summary className="cursor-pointer font-medium">Triage evidence</summary>
          <dl className="mt-3 flex flex-col gap-2">
            <div><dt className="inline font-medium">Failing step: </dt><dd className="inline">{report.failing_step || 'Unknown'}</dd></div>
            <div><dt className="inline font-medium">Root cause: </dt><dd className="inline">{report.root_cause || 'Not analysed'}</dd></div>
            <div><dt className="inline font-medium">Confidence: </dt><dd className="inline font-mono">{triagePercent(report.confidence)}</dd></div>
            {Object.entries(report.environment ?? {}).map(([name, value]) => (
              <div key={name}><dt className="inline font-medium">{name}: </dt><dd className="inline break-all">{value}</dd></div>
            ))}
            {report.a11y_rule_id && (
              <div>
                <dt className="inline font-medium">Accessibility rule: </dt>
                <dd className="inline">{report.a11y_rule_id}{report.wcag_criteria.length > 0 && ` · WCAG ${report.wcag_criteria.join(', ')}`}</dd>
              </div>
            )}
          </dl>
          <ul className="mt-2 list-disc pl-5 font-mono text-xs">
            {report.evidence.length ? report.evidence.map((line, index) => <li key={index}>{line}</li>) : <li>None captured</li>}
          </ul>
          {report.execution_id && (
            <Link href={routes.execution(projectId, report.execution_id)} className="mt-3 inline-block text-primary hover:underline">
              {report.failure_category === 'Accessibility Issue' ? 'Open the run it was found in' : 'Open the failed run'}
            </Link>
          )}
        </details>
      </CardContent>
      <DismissDialog projectId={projectId} report={report} open={isDismissing} onOpenChange={setIsDismissing} onDone={show} />
    </Card>
  );
}

function DismissDialog({ projectId, report, open, onOpenChange, onDone }: {
  projectId: string; report: BugReport; open: boolean; onOpenChange: (open: boolean) => void; onDone: (report: BugReport) => void;
}) {
  const [reason, setReason] = useState('');
  const dismiss = useMutation({
    mutationFn: () => dismissBugReport(projectId, report.id, reason.trim()),
    onSuccess: (saved) => {
      onDone(saved);
      toast.success('Bug report dismissed');
      onOpenChange(false);
    },
  });
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Dismiss this bug report?</DialogTitle>
          <DialogDescription>It stays in the list as dismissed, and is not sent to Jira.</DialogDescription>
        </DialogHeader>
        <Field>
          <FieldLabel htmlFor="bug-dismiss-reason">Reason (optional)</FieldLabel>
          <Textarea id="bug-dismiss-reason" maxLength={500} value={reason} onChange={(event) => setReason(event.target.value)} />
        </Field>
        <DialogFooter>
          <DialogClose render={<Button type="button" variant="outline" />}>Cancel</DialogClose>
          <Button variant="destructive" disabled={dismiss.isPending} onClick={() => dismiss.mutate()}>
            {dismiss.isPending && <Spinner data-icon="inline-start" />}Dismiss
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
