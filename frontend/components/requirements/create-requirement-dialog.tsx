'use client';

import { zodResolver } from '@hookform/resolvers/zod';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useRouter } from 'next/navigation';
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
import { type NewRequirement, createRequirement } from '@/lib/api/requirements';
import { keys } from '@/lib/query';
import { routes } from '@/lib/routes';
import { useReleaseChoice } from '@/lib/use-project';

const PRIORITIES = [{ value: 'low', label: 'Low' }, { value: 'medium', label: 'Medium' }, { value: 'high', label: 'High' }];

const schema = z.object({
  title: z.string().trim().min(1, 'Enter a title.').max(200, 'Use 200 characters or fewer.'),
  description: z.string().trim().min(1, 'Describe what the application should do.'),
  priority: z.string(),
  business_domain: z.string().trim(),
});

interface Props {
  projectId: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

export function CreateRequirementDialog({ projectId, open, onOpenChange }: Props) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Add requirement</DialogTitle>
          <DialogDescription>The agents draft test scenarios from what you write here.</DialogDescription>
        </DialogHeader>
        <RequirementForm projectId={projectId} onDone={() => onOpenChange(false)} />
      </DialogContent>
    </Dialog>
  );
}

function RequirementForm({ projectId, onDone }: { projectId: string; onDone: () => void }) {
  const router = useRouter();
  const client = useQueryClient();
  const { release, isLoading } = useReleaseChoice(projectId);
  const { control, register, handleSubmit, formState: { errors } } = useForm({
    resolver: zodResolver(schema),
    defaultValues: { title: '', description: '', priority: 'medium', business_domain: 'general' },
  });

  const create = useMutation({
    mutationFn: (values: NewRequirement) => createRequirement(projectId, release?.id ?? null, values),
    onSuccess: (requirement) => {
      void client.invalidateQueries({ queryKey: keys.requirements(projectId) });
      toast.success(`Requirement ${requirement.title} added`);
      onDone();
      router.push(routes.requirements(projectId));
    },
  });

  const submit = handleSubmit((values) => create.mutate({ ...values, business_domain: values.business_domain || 'general' }));

  return (
    <form onSubmit={submit} noValidate className="contents">
      <FieldGroup>
        <Field data-invalid={errors.title ? true : undefined}>
          <FieldLabel htmlFor="requirement-title">Title</FieldLabel>
          <Input
            id="requirement-title" placeholder="Reset a forgotten password"
            aria-required aria-invalid={!!errors.title} aria-describedby={errors.title && 'requirement-title-error'} {...register('title')}
          />
          <FieldError id="requirement-title-error" errors={[errors.title]} />
        </Field>
        <Field data-invalid={errors.description ? true : undefined}>
          <FieldLabel htmlFor="requirement-description">Scope details (description)</FieldLabel>
          <Textarea
            id="requirement-description" className="max-h-72 min-h-28"
            aria-required aria-invalid={!!errors.description}
            aria-describedby={errors.description && 'requirement-description-error'} {...register('description')}
          />
          <FieldError id="requirement-description-error" errors={[errors.description]} />
        </Field>
        <div className="grid grid-cols-2 gap-4">
          <Controller
            control={control}
            name="priority"
            render={({ field }) => (
              <Field>
                <FieldLabel htmlFor="requirement-priority">Priority</FieldLabel>
                <Select items={PRIORITIES} value={field.value} onValueChange={field.onChange}>
                  <SelectTrigger id="requirement-priority" ref={field.ref} onBlur={field.onBlur} className="w-full"><SelectValue /></SelectTrigger>
                  <SelectContent>
                    <SelectGroup>
                      {PRIORITIES.map(({ value, label }) => <SelectItem key={value} value={value}>{label}</SelectItem>)}
                    </SelectGroup>
                  </SelectContent>
                </Select>
              </Field>
            )}
          />
          <Field>
            <FieldLabel htmlFor="requirement-domain">Business domain</FieldLabel>
            <Input id="requirement-domain" placeholder="Authentication" {...register('business_domain')} />
          </Field>
        </div>
      </FieldGroup>
      <DialogFooter>
        <DialogClose render={<Button type="button" variant="outline" />}>Cancel</DialogClose>
        <Button type="submit" disabled={create.isPending || isLoading}>
          {create.isPending && <Spinner data-icon="inline-start" />}Add requirement
        </Button>
      </DialogFooter>
    </form>
  );
}
