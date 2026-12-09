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
import { type NewRelease, type Release, createCycle, createRelease } from '@/lib/api/projects';
import { keys } from '@/lib/query';

const texts = {
  release: {
    title: 'Create release', hint: 'Requirements you add belong to the chosen release.', name: 'Release name', placeholder: 'Release 1.0',
    statuses: ['Active', 'Planned', 'Completed'],
  },
  cycle: {
    title: 'Create test cycle', hint: 'A round of test runs inside the chosen release.', name: 'Test cycle name', placeholder: 'Cycle 1',
    statuses: ['Active', 'Completed'],
  },
};

const schema = z.object({
  name: z.string().trim().min(1, 'Enter a name.'),
  description: z.string().trim(),
  status: z.string(),
});

interface Props {
  kind: 'release' | 'cycle';
  open: boolean;
  onOpenChange: (open: boolean) => void;
  projectId: string;
  /** The release a new cycle belongs to. */
  releaseId: string | null;
  onCreated: (id: string) => void;
}

/** Releases and test cycles have the same fields. */
export function CreateReleaseDialog({ open, onOpenChange, ...form }: Props) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{texts[form.kind].title}</DialogTitle>
          <DialogDescription>{texts[form.kind].hint}</DialogDescription>
        </DialogHeader>
        <ReleaseForm {...form} onDone={() => onOpenChange(false)} />
      </DialogContent>
    </Dialog>
  );
}

type FormProps = Omit<Props, 'open' | 'onOpenChange'> & { onDone: () => void };

function ReleaseForm({ kind, projectId, releaseId, onCreated, onDone }: FormProps) {
  const text = texts[kind];
  const client = useQueryClient();
  const { control, register, handleSubmit, formState: { errors } } = useForm({
    resolver: zodResolver(schema),
    defaultValues: { name: '', description: '', status: 'Active' },
  });

  const create = useMutation({
    mutationFn: (values: NewRelease) => (kind === 'release' ? createRelease(projectId, values) : createCycle(releaseId!, values)),
    onSuccess: (created) => {
      const key = kind === 'release' ? keys.releases(projectId) : keys.cycles(projectId, releaseId);
      client.setQueryData<Release[]>(key, (items = []) => [...items, created]);
      void client.invalidateQueries({ queryKey: key });
      onCreated(created.id);
      toast.success(`${created.name} created`);
      onDone();
    },
  });

  return (
    <form onSubmit={handleSubmit((values) => create.mutate(values))} noValidate className="contents">
      <FieldGroup>
        <Field data-invalid={errors.name ? true : undefined}>
          <FieldLabel htmlFor="release-name">{text.name}</FieldLabel>
          <Input
            id="release-name" placeholder={text.placeholder}
            aria-required aria-invalid={!!errors.name} aria-describedby={errors.name && 'release-name-error'} {...register('name')}
          />
          <FieldError id="release-name-error" errors={[errors.name]} />
        </Field>
        <Field>
          <FieldLabel htmlFor="release-description">Description</FieldLabel>
          <Textarea id="release-description" {...register('description')} />
        </Field>
        <Controller
          control={control}
          name="status"
          render={({ field }) => (
            <Field>
              <FieldLabel htmlFor="release-status">Status</FieldLabel>
              <Select value={field.value} onValueChange={field.onChange}>
                <SelectTrigger id="release-status" ref={field.ref} onBlur={field.onBlur} className="w-full"><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectGroup>{text.statuses.map((status) => <SelectItem key={status} value={status}>{status}</SelectItem>)}</SelectGroup>
                </SelectContent>
              </Select>
            </Field>
          )}
        />
      </FieldGroup>
      <DialogFooter>
        <DialogClose render={<Button type="button" variant="outline" />}>Cancel</DialogClose>
        <Button type="submit" disabled={create.isPending}>
          {create.isPending && <Spinner data-icon="inline-start" />}{text.title}
        </Button>
      </DialogFooter>
    </form>
  );
}
