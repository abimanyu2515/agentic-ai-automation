'use client';

import { zodResolver } from '@hookform/resolvers/zod';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Controller, useForm } from 'react-hook-form';
import { toast } from 'sonner';
import { z } from 'zod';
import { Button } from '@/components/ui/button';
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Field, FieldError, FieldGroup, FieldLabel } from '@/components/ui/field';
import { Input } from '@/components/ui/input';
import { Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Spinner } from '@/components/ui/spinner';
import { Textarea } from '@/components/ui/textarea';
import { type Scenario, updateScenario } from '@/lib/api/scenarios';
import { keys } from '@/lib/query';

const PRIORITIES = [{ value: 'low', label: 'Low' }, { value: 'medium', label: 'Medium' }, { value: 'high', label: 'High' }];

const schema = z.object({
  scenario_name: z.string().trim().min(1, 'Enter a name.'),
  description: z.string().trim().min(1, 'Describe the steps.'),
  priority: z.string(),
});

interface Props {
  projectId: string;
  scenario: Scenario;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

export function EditScenarioDialog({ projectId, scenario, open, onOpenChange }: Props) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Edit scenario</DialogTitle>
          <DialogDescription>The agents write test cases from this text.</DialogDescription>
        </DialogHeader>
        <ScenarioForm projectId={projectId} scenario={scenario} onDone={() => onOpenChange(false)} />
      </DialogContent>
    </Dialog>
  );
}

function ScenarioForm({ projectId, scenario, onDone }: { projectId: string; scenario: Scenario; onDone: () => void }) {
  const client = useQueryClient();
  const { control, register, handleSubmit, formState: { errors } } = useForm({
    resolver: zodResolver(schema),
    defaultValues: { scenario_name: scenario.scenario_name, description: scenario.description, priority: scenario.priority },
  });
  const save = useMutation({
    mutationFn: (change: z.infer<typeof schema>) => updateScenario(projectId, scenario.id, change),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: keys.scenarios(projectId) });
      toast.success('Scenario saved');
      onDone();
    },
  });

  return (
    <form onSubmit={handleSubmit((values) => save.mutate(values))} noValidate className="contents">
      <FieldGroup>
        <Field data-invalid={errors.scenario_name ? true : undefined}>
          <FieldLabel htmlFor="scenario-name">Name</FieldLabel>
          <Input
            id="scenario-name" aria-required aria-invalid={!!errors.scenario_name}
            aria-describedby={errors.scenario_name && 'scenario-name-error'} {...register('scenario_name')}
          />
          <FieldError id="scenario-name-error" errors={[errors.scenario_name]} />
        </Field>
        <Field data-invalid={errors.description ? true : undefined}>
          <FieldLabel htmlFor="scenario-description">Description and steps</FieldLabel>
          <Textarea
            id="scenario-description" className="max-h-72 min-h-28" aria-required aria-invalid={!!errors.description}
            aria-describedby={errors.description && 'scenario-description-error'} {...register('description')}
          />
          <FieldError id="scenario-description-error" errors={[errors.description]} />
        </Field>
        <Controller
          control={control}
          name="priority"
          render={({ field }) => (
            <Field>
              <FieldLabel htmlFor="scenario-priority">Priority</FieldLabel>
              <Select items={PRIORITIES} value={field.value} onValueChange={field.onChange}>
                <SelectTrigger id="scenario-priority" ref={field.ref} onBlur={field.onBlur} className="w-full"><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectGroup>
                    {PRIORITIES.map(({ value, label }) => <SelectItem key={value} value={value}>{label}</SelectItem>)}
                  </SelectGroup>
                </SelectContent>
              </Select>
            </Field>
          )}
        />
      </FieldGroup>
      <DialogFooter>
        <DialogClose render={<Button type="button" variant="outline" />}>Cancel</DialogClose>
        <Button type="submit" disabled={save.isPending}>{save.isPending && <Spinner data-icon="inline-start" />}Save</Button>
      </DialogFooter>
    </form>
  );
}
