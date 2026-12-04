'use client';

import { zodResolver } from '@hookform/resolvers/zod';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useRouter } from 'next/navigation';
import { Controller, useForm } from 'react-hook-form';
import { toast } from 'sonner';
import { z } from 'zod';
import { Alert, AlertTitle } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { Combobox, ComboboxContent, ComboboxEmpty, ComboboxInput, ComboboxItem, ComboboxList } from '@/components/ui/combobox';
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Field, FieldError, FieldGroup, FieldLabel } from '@/components/ui/field';
import { Input } from '@/components/ui/input';
import { Spinner } from '@/components/ui/spinner';
import { Textarea } from '@/components/ui/textarea';
import { type Project, createProject } from '@/lib/api/projects';
import { projectErrors } from '@/lib/project-errors';
import { keys } from '@/lib/query';
import { routes } from '@/lib/routes';

const LINES_OF_BUSINESS = [
  'Aerospace', 'Agriculture', 'Automotive', 'Banking', 'Biotechnology', 'Chemicals', 'Construction', 'E-commerce', 'Education',
  'Energy & Utilities', 'Entertainment & Media', 'Fashion & Apparel', 'Finance', 'Food & Beverage', 'General', 'Government',
  'Healthcare', 'Hospitality', 'Insurance', 'Logistics', 'Manufacturing', 'Mining', 'Pharmaceutical', 'Real Estate', 'Retail',
  'Software & Technology', 'Telecom', 'Transportation',
];

// FastAPI owns the rules of spec 0002. These catch the plain mistakes early.
const schema = z.object({
  name: z.string().trim().min(1, 'Project name is required.'),
  description: z.string().trim().min(1, 'Project description is required.'),
  target_url: z.string().trim().min(1, 'Target URL is required.')
    .regex(/^https?:\/\/\S+$/i, { message: 'Enter a valid absolute HTTP or HTTPS URL.', abort: true }),
  line_of_business: z.string().min(1, 'Choose a line of business.'),
});

interface Props {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

export function CreateProjectDialog({ open, onOpenChange }: Props) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Create new project</DialogTitle>
          <DialogDescription>One project is one application under test.</DialogDescription>
        </DialogHeader>
        <ProjectForm onDone={() => onOpenChange(false)} />
      </DialogContent>
    </Dialog>
  );
}

function ProjectForm({ onDone }: { onDone: () => void }) {
  const router = useRouter();
  const client = useQueryClient();
  const { control, register, handleSubmit, setError, formState: { errors } } = useForm({
    resolver: zodResolver(schema),
    defaultValues: { name: '', description: '', target_url: '', line_of_business: 'General' },
  });

  const create = useMutation({
    mutationFn: createProject,
    meta: { ownsErrors: true },
    onSuccess: (project) => {
      client.setQueryData<Project[]>(keys.projects, (projects) => projects && [...projects, project]);
      void client.invalidateQueries({ queryKey: keys.projects });
      toast.success(`Project ${project.name} created`);
      onDone();
      router.push(routes.dashboard(project.id));
    },
    onError: (error) => {
      projectErrors(error).forEach(({ field, message }, index) => setError(field, { message }, { shouldFocus: index === 0 }));
    },
  });

  const submit = handleSubmit((values) => {
    // The old UI saves the default in lower case, and so do the projects that exist.
    const line = values.line_of_business === 'General' ? 'general' : values.line_of_business;
    create.mutate({ ...values, line_of_business: line });
  });

  return (
    <form onSubmit={submit} noValidate className="contents">
      <FieldGroup>
        {errors.root && <Alert variant="destructive"><AlertTitle>{errors.root.message}</AlertTitle></Alert>}
        <Field data-invalid={errors.name ? true : undefined}>
          <FieldLabel htmlFor="project-name">Project name</FieldLabel>
          <Input
            id="project-name" placeholder="Healthcare portal"
            aria-required aria-invalid={!!errors.name} aria-describedby={errors.name && 'project-name-error'} {...register('name')}
          />
          <FieldError id="project-name-error" errors={[errors.name]} />
        </Field>
        <Field data-invalid={errors.description ? true : undefined}>
          <FieldLabel htmlFor="project-description">Description</FieldLabel>
          <Textarea
            id="project-description"
            aria-required aria-invalid={!!errors.description} aria-describedby={errors.description && 'project-description-error'}
            {...register('description')}
          />
          <FieldError id="project-description-error" errors={[errors.description]} />
        </Field>
        <Field data-invalid={errors.target_url ? true : undefined}>
          <FieldLabel htmlFor="project-url">Target URL</FieldLabel>
          <Input
            id="project-url" type="url" placeholder="https://example.com"
            aria-required aria-invalid={!!errors.target_url} aria-describedby={errors.target_url && 'project-url-error'}
            {...register('target_url')}
          />
          <FieldError id="project-url-error" errors={[errors.target_url]} />
        </Field>
        <Controller
          control={control}
          name="line_of_business"
          render={({ field, fieldState }) => (
            <Field data-invalid={fieldState.invalid || undefined}>
              <FieldLabel htmlFor="project-line">Line of business</FieldLabel>
              <Combobox items={LINES_OF_BUSINESS} value={field.value || null} onValueChange={(value) => field.onChange(value ?? '')}>
                <ComboboxInput
                  id="project-line" ref={field.ref} onBlur={field.onBlur} placeholder="Search"
                  aria-required aria-invalid={fieldState.invalid} aria-describedby={fieldState.error && 'project-line-error'}
                />
                <ComboboxContent>
                  <ComboboxEmpty>No line of business matches</ComboboxEmpty>
                  <ComboboxList>{(line: string) => <ComboboxItem key={line} value={line}>{line}</ComboboxItem>}</ComboboxList>
                </ComboboxContent>
              </Combobox>
              <FieldError id="project-line-error" errors={[fieldState.error]} />
            </Field>
          )}
        />
      </FieldGroup>
      <DialogFooter>
        <DialogClose render={<Button type="button" variant="outline" />}>Cancel</DialogClose>
        <Button type="submit" disabled={create.isPending}>
          {create.isPending && <Spinner data-icon="inline-start" />}Create project
        </Button>
      </DialogFooter>
    </form>
  );
}
