'use client';

import { zodResolver } from '@hookform/resolvers/zod';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Controller, useForm } from 'react-hook-form';
import { toast } from 'sonner';
import { z } from 'zod';
import { useCan } from '@/components/shell/providers';
import { Button } from '@/components/ui/button';
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from '@/components/ui/field';
import { Input } from '@/components/ui/input';
import { Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Spinner } from '@/components/ui/spinner';
import { Textarea } from '@/components/ui/textarea';
import { type EvaluationStatus, type TestCase, updateTestCase } from '@/lib/api/test-cases';
import { keys } from '@/lib/query';
import { EVALUATION, stepsFromText } from '@/lib/test-cases';

const STATUSES = (Object.keys(EVALUATION) as EvaluationStatus[]).map((value) => ({ value, label: EVALUATION[value].label }));

const schema = z.object({
  title: z.string().trim().min(1, 'Enter a title.'),
  steps: z.string().refine((text) => stepsFromText(text).length > 0, 'Write at least one step.'),
  expected_result: z.string().trim().min(1, 'Describe the expected result.'),
  evaluation_status: z.enum(['pending', 'approved', 'needs_review', 'rejected']),
  confidence: z.coerce.number<string>({ error: 'Enter a number.' }).min(0, 'From 0 to 100.').max(100, 'From 0 to 100.'),
});

interface Props {
  projectId: string;
  testCase: TestCase;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

export function EditTestCaseDialog({ projectId, testCase, open, onOpenChange }: Props) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>Edit test case</DialogTitle>
          <DialogDescription>Scripts are written from these steps.</DialogDescription>
        </DialogHeader>
        <TestCaseForm projectId={projectId} testCase={testCase} onDone={() => onOpenChange(false)} />
      </DialogContent>
    </Dialog>
  );
}

function TestCaseForm({ projectId, testCase, onDone }: { projectId: string; testCase: TestCase; onDone: () => void }) {
  const client = useQueryClient();
  // Approving and rejecting need the approve permission (spec 0015, AC-6). Keeping
  // the current status is not a decision, so it stays in the list.
  const canApprove = useCan('TestCases.approve');
  const statuses = STATUSES.filter(({ value }) =>
    canApprove || value === testCase.evaluation_status || (value !== 'approved' && value !== 'rejected'));
  const { control, register, handleSubmit, formState: { errors } } = useForm({
    resolver: zodResolver(schema),
    defaultValues: {
      title: testCase.title,
      steps: testCase.steps.join('\n'),
      expected_result: testCase.expected_result,
      evaluation_status: testCase.evaluation_status,
      confidence: String(Math.round(testCase.confidence * 100)),
    },
  });
  const save = useMutation({
    mutationFn: ({ steps, confidence, ...rest }: z.infer<typeof schema>) =>
      updateTestCase(projectId, testCase.id, { ...rest, steps: stepsFromText(steps), confidence: confidence / 100 }),
    onSuccess: (saved) => {
      void client.invalidateQueries({ queryKey: keys.testCases(projectId) });
      // A changed approved test case goes back to review (spec 0015, AC-8).
      if (testCase.evaluation_status === 'approved' && saved.evaluation_status === 'needs_review') {
        toast.info('Saved. The test case changed, so it needs a new approval before it can run.');
      } else {
        toast.success('Test case saved');
      }
      onDone();
    },
  });

  const described = (name: keyof typeof errors, hint?: string) =>
    [errors[name] && `test-case-${name}-error`, hint].filter(Boolean).join(' ') || undefined;

  return (
    <form onSubmit={handleSubmit((values) => save.mutate(values))} noValidate className="contents">
      <FieldGroup>
        <Field data-invalid={errors.title ? true : undefined}>
          <FieldLabel htmlFor="test-case-title">Title</FieldLabel>
          <Input id="test-case-title" aria-required aria-invalid={!!errors.title} aria-describedby={described('title')} {...register('title')} />
          <FieldError id="test-case-title-error" errors={[errors.title]} />
        </Field>
        <Field data-invalid={errors.steps ? true : undefined}>
          <FieldLabel htmlFor="test-case-steps">Steps</FieldLabel>
          <Textarea
            id="test-case-steps" className="max-h-72 min-h-32 font-mono" aria-required aria-invalid={!!errors.steps}
            aria-describedby={described('steps', 'test-case-steps-hint')} {...register('steps')}
          />
          <FieldDescription id="test-case-steps-hint">One step per line.</FieldDescription>
          <FieldError id="test-case-steps-error" errors={[errors.steps]} />
        </Field>
        <Field data-invalid={errors.expected_result ? true : undefined}>
          <FieldLabel htmlFor="test-case-expected">Expected result</FieldLabel>
          <Textarea
            id="test-case-expected" className="max-h-40 min-h-16" aria-required aria-invalid={!!errors.expected_result}
            aria-describedby={described('expected_result')} {...register('expected_result')}
          />
          <FieldError id="test-case-expected_result-error" errors={[errors.expected_result]} />
        </Field>
        <div className="grid grid-cols-2 gap-4">
          <Controller
            control={control}
            name="evaluation_status"
            render={({ field }) => (
              <Field>
                <FieldLabel htmlFor="test-case-evaluation">Evaluation</FieldLabel>
                <Select items={statuses} value={field.value} onValueChange={field.onChange}>
                  <SelectTrigger id="test-case-evaluation" ref={field.ref} onBlur={field.onBlur} className="w-full"><SelectValue /></SelectTrigger>
                  <SelectContent>
                    <SelectGroup>
                      {statuses.map(({ value, label }) => <SelectItem key={value} value={value}>{label}</SelectItem>)}
                    </SelectGroup>
                  </SelectContent>
                </Select>
              </Field>
            )}
          />
          <Field data-invalid={errors.confidence ? true : undefined}>
            <FieldLabel htmlFor="test-case-confidence">Score (%)</FieldLabel>
            <Input
              id="test-case-confidence" type="number" min={0} max={100} aria-invalid={!!errors.confidence}
              aria-describedby={described('confidence')} {...register('confidence')}
            />
            <FieldError id="test-case-confidence-error" errors={[errors.confidence]} />
          </Field>
        </div>
      </FieldGroup>
      <DialogFooter>
        <DialogClose render={<Button type="button" variant="outline" />}>Cancel</DialogClose>
        <Button type="submit" disabled={save.isPending}>{save.isPending && <Spinner data-icon="inline-start" />}Save</Button>
      </DialogFooter>
    </form>
  );
}
