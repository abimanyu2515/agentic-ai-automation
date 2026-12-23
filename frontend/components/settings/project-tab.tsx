'use client';

import type { ReactNode } from 'react';
import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { zodResolver } from '@hookform/resolvers/zod';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { FolderIcon } from 'lucide-react';
import { type Control, Controller, type FieldPath, useForm, useWatch } from 'react-hook-form';
import { toast } from 'sonner';
import { LoadError, PageLoading } from '@/components/page';
import { useMe } from '@/components/shell/providers';
import { Alert, AlertTitle } from '@/components/ui/alert';
import { Button, buttonVariants } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Checkbox } from '@/components/ui/checkbox';
import { Empty, EmptyContent, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from '@/components/ui/empty';
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel, FieldLegend, FieldSet } from '@/components/ui/field';
import { Input } from '@/components/ui/input';
import { Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Spinner } from '@/components/ui/spinner';
import { Textarea } from '@/components/ui/textarea';
import { type Project, getProject, updateProjectSettings } from '@/lib/api/projects';
import { can } from '@/lib/permissions';
import { projectErrors } from '@/lib/project-errors';
import { keys } from '@/lib/query';
import { routes } from '@/lib/routes';
import {
  A11Y_SEVERITIES, GATE_MODES, MAX_MASKS, SELENIUM_LANGUAGES, type ProjectSettingsValues, projectSettings, projectSettingsSchema, projectSettingsValues,
} from '@/lib/settings';
import { useMenuProject, useProjects } from '@/lib/use-project';
import { cn } from '@/lib/utils';
import { DeleteProject } from './delete-project';
import { ChoiceField } from './fields';

// Project settings: the target application, its login, and the per project
// switches. The project is `?project=`, else the last one opened.
export function ProjectTab() {
  const me = useMe();
  const router = useRouter();
  const fromAddress = useSearchParams().get('project');
  const menuProject = useMenuProject();
  const projects = useProjects();
  const projectId = fromAddress ?? menuProject?.id ?? null;
  const project = useQuery({ queryKey: keys.project(projectId ?? ''), queryFn: () => getProject(projectId!), enabled: projectId !== null });

  const items = (projects.data ?? []).map(({ id, name }) => ({ value: id, label: name }));
  return (
    <div className="flex flex-col gap-6">
      <p className="text-muted-foreground">The target application and the automation login of one project.</p>
      {items.length > 0 && (
        <Field className="sm:max-w-80">
          <FieldLabel htmlFor="project-settings-project">Project</FieldLabel>
          <Select items={items} value={projectId} onValueChange={(next: string | null) => next && router.replace(routes.settings('project', { project: next }))}>
            <SelectTrigger id="project-settings-project" className="w-full"><SelectValue placeholder="Choose a project" /></SelectTrigger>
            <SelectContent>
              <SelectGroup>{items.map((item) => <SelectItem key={item.value} value={item.value}>{item.label}</SelectItem>)}</SelectGroup>
            </SelectContent>
          </Select>
        </Field>
      )}

      {projectId === null && (
        <Empty className="border">
          <EmptyHeader>
            <EmptyMedia variant="icon"><FolderIcon /></EmptyMedia>
            <EmptyTitle><h2>Choose a project first</h2></EmptyTitle>
            <EmptyDescription>Project settings belong to one project. Pick it above, or open one from the project list.</EmptyDescription>
          </EmptyHeader>
          <EmptyContent><Link href={routes.projects()} className={cn(buttonVariants({ variant: 'outline' }))}>Go to Projects</Link></EmptyContent>
        </Empty>
      )}
      {projectId !== null && project.error && <LoadError what="The project" error={project.error} onRetry={() => void project.refetch()} />}
      {projectId !== null && !project.error && !project.data && <PageLoading />}
      {/* A new form per project, so one project's values never stay in another's form. */}
      {project.data && <ProjectForm key={project.data.id} project={project.data} />}
      {project.data && can(me, 'Projects.delete') && <DeleteProject key={`delete-${project.data.id}`} project={project.data} />}
    </div>
  );
}

function Switch({ control, name, id, label, help, disabled }: {
  control: Control<ProjectSettingsValues>; name: FieldPath<ProjectSettingsValues>; id: string; label: string; help: ReactNode; disabled: boolean;
}) {
  return (
    <Controller
      control={control}
      name={name}
      render={({ field }) => (
        <Field orientation="horizontal">
          <Checkbox
            id={id} checked={field.value === true} onCheckedChange={(isOn) => field.onChange(isOn === true)} disabled={disabled}
            aria-describedby={`${id}-help`} className="mt-0.5"
          />
          <div className="flex flex-col gap-1">
            <FieldLabel htmlFor={id}>{label}</FieldLabel>
            <FieldDescription id={`${id}-help`}>{help}</FieldDescription>
          </div>
        </Field>
      )}
    />
  );
}

function ProjectForm({ project }: { project: Project }) {
  const me = useMe();
  const canEdit = can(me, 'Projects.edit');
  const client = useQueryClient();
  const { control, register, handleSubmit, reset, setError, formState: { errors } } = useForm<ProjectSettingsValues>({
    resolver: zodResolver(projectSettingsSchema),
    defaultValues: projectSettingsValues(project),
  });

  const save = useMutation({
    mutationFn: (values: ProjectSettingsValues) => updateProjectSettings(project.id, projectSettings(values)),
    meta: { ownsErrors: true },
    onSuccess: (updated) => {
      client.setQueryData(keys.project(project.id), updated);
      void client.invalidateQueries({ queryKey: keys.projects });
      reset(projectSettingsValues(updated));
      toast.success(`Settings of ${updated.name} saved`);
    },
    onError: (error) => {
      projectErrors(error).forEach(({ field, message }, index) => {
        setError(field === 'target_url' ? 'targetUrl' : 'root', { message }, { shouldFocus: index === 0 });
      });
    },
  });

  const disabled = !canEdit || save.isPending;
  // Spec 0029: while each test case picks its language, the project language is not used.
  const perTestCase = useWatch({ control, name: 'seleniumPerTestCase' });
  const described = (id: string, hasError: boolean, help = false) =>
    [help && `${id}-help`, hasError && `${id}-error`].filter(Boolean).join(' ') || undefined;

  return (
    <form onSubmit={handleSubmit((values) => save.mutate(values))} noValidate className="flex flex-col gap-6">
      {!canEdit && <p className="text-sm text-muted-foreground">Your role can read these settings. Changing them needs the permission Projects.edit.</p>}
      {errors.root && <Alert variant="destructive"><AlertTitle>{errors.root.message}</AlertTitle></Alert>}
      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle><h2>Target application</h2></CardTitle>
            <CardDescription>Runs of {project.name} open this site and sign in with this login.</CardDescription>
          </CardHeader>
          <CardContent>
            <FieldGroup>
              <Field data-invalid={errors.targetUrl ? true : undefined}>
                <FieldLabel htmlFor="project-settings-url">Target application base URL</FieldLabel>
                <Input
                  id="project-settings-url" type="url" placeholder="https://example.com" disabled={disabled} aria-required
                  aria-invalid={!!errors.targetUrl} aria-describedby={described('project-settings-url', !!errors.targetUrl)} {...register('targetUrl')}
                />
                <FieldError id="project-settings-url-error" errors={[errors.targetUrl]} />
              </Field>
              <Field>
                <FieldLabel htmlFor="project-settings-username">Username</FieldLabel>
                <Input id="project-settings-username" autoComplete="off" disabled={disabled} {...register('username')} />
              </Field>
              <Field>
                <FieldLabel htmlFor="project-settings-password">Password</FieldLabel>
                <Input
                  id="project-settings-password" type="password" autoComplete="new-password" disabled={disabled}
                  placeholder={project.target_username ? 'Saved. Type to replace it' : 'Not set'}
                  aria-describedby="project-settings-password-help" {...register('password')}
                />
                <FieldDescription id="project-settings-password-help">Leave it empty to keep the saved password. It is kept in the vault and never shown.</FieldDescription>
              </Field>
              <Switch
                control={control} name="isSafe" id="project-settings-safe-test-environment" disabled={disabled}
                label="This is a safe test environment"
                help="Only for a staging or disposable site where automated test submissions are safe."
              />
              <Switch
                control={control} name="siteReader" id="project-settings-site-reader" disabled={disabled || !project.site_reader_available}
                label="Read public pages with TinyFish"
                help={<>
                  Sends page addresses from this project to TinyFish, an outside service. Sign in details are never sent.
                  {!project.site_reader_available && ' Not available: no TinyFish key is set on the server.'}
                </>}
              />
              <Switch
                control={control} name="selfHealing" id="project-settings-self-healing" disabled={disabled}
                label="Self healing"
                help="On by default. When every stored locator of an element fails in a run, self healing finds the element on the page, fixes the object repository when it is confident, and reruns the test case once. Unsure matches wait in the Object Repository as suggestions."
              />
            </FieldGroup>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle><h2>Selenium scripts</h2></CardTitle>
            <CardDescription>The language a Selenium script is written and run in.</CardDescription>
          </CardHeader>
          <CardContent>
            <FieldGroup>
              <ChoiceField
                control={control} name="seleniumLanguage" id="project-settings-selenium-language" label="Selenium language"
                options={SELENIUM_LANGUAGES} disabled={disabled || perTestCase}
                description={perTestCase
                  ? 'Each test case chooses its language. Turn the switch below off to use one language for the project.'
                  : 'Every Selenium script of this project is written in this language.'}
              />
              <Switch
                control={control} name="seleniumPerTestCase" id="project-settings-selenium-per-test-case" disabled={disabled}
                label="Choose the language per test case"
                help="Off by default. When on, choosing Selenium on a test case shows a Language list next to it. Scripts already written keep their language."
              />
            </FieldGroup>
          </CardContent>
        </Card>

        <Card>
          <CardHeader><CardTitle><h2>Bug reports</h2></CardTitle></CardHeader>
          <CardContent>
            <FieldGroup>
              <Switch
                control={control} name="bugAutoSubmit" id="project-settings-bug-auto-submit" disabled={disabled}
                label="Submit bug reports to Jira without review"
                help="Off by default: drafts wait in Bug Reports for someone to review. When on, a product bug is filed in Jira as soon as its triage confidence reaches the threshold."
              />
              <Field data-invalid={errors.bugConfidence ? true : undefined}>
                <FieldLabel htmlFor="project-settings-bug-confidence">Minimum triage confidence (%)</FieldLabel>
                <Input
                  id="project-settings-bug-confidence" type="number" min={0} max={100} step={1} disabled={disabled}
                  aria-invalid={!!errors.bugConfidence} aria-describedby={described('project-settings-bug-confidence', !!errors.bugConfidence)}
                  {...register('bugConfidence', { valueAsNumber: true })}
                />
                <FieldError id="project-settings-bug-confidence-error" errors={[errors.bugConfidence]} />
              </Field>
            </FieldGroup>
          </CardContent>
        </Card>

        <Card>
          <CardContent>
            <FieldSet>
              <FieldLegend><h2>Accessibility checks</h2></FieldLegend>
              <FieldGroup>
                <Switch
                  control={control} name="a11yEnabled" id="project-settings-a11y-enabled" disabled={disabled}
                  label="Scan pages for accessibility problems during test runs"
                  help="On by default. Each page a test visits is checked against WCAG 2.2 AA. The release gate never changes a test's pass or fail result, and an automated scan does not certify WCAG conformance."
                />
                <ChoiceField control={control} name="a11yGate" id="project-settings-a11y-gate-mode" label="Release gate" options={GATE_MODES.a11y} disabled={disabled} />
                <ChoiceField control={control} name="a11ySeverity" id="project-settings-a11y-block-severity" label="Gate threshold" options={A11Y_SEVERITIES} disabled={disabled} />
              </FieldGroup>
            </FieldSet>
          </CardContent>
        </Card>

        <Card>
          <CardContent>
            <FieldSet>
              <FieldLegend><h2>Visual regression</h2></FieldLegend>
              <FieldGroup>
                <Switch
                  control={control} name="visualEnabled" id="project-settings-visual-enabled" disabled={disabled}
                  label="Screenshot pages after test runs and compare them with approved baselines"
                  help="Off by default, because each visited page is opened once more after the test. A page's first screenshot becomes its baseline. Changes wait for a person to approve or reject them, and the gate never changes a test's pass or fail result."
                />
                <ChoiceField control={control} name="visualGate" id="project-settings-visual-gate-mode" label="Visual release gate" options={GATE_MODES.visual} disabled={disabled} />
                <Field data-invalid={errors.visualThreshold ? true : undefined}>
                  <FieldLabel htmlFor="project-settings-visual-threshold">Change threshold (% of pixels)</FieldLabel>
                  <Input
                    id="project-settings-visual-threshold" type="number" min={0} max={100} step={0.01} disabled={disabled}
                    aria-invalid={!!errors.visualThreshold} aria-describedby={described('project-settings-visual-threshold', !!errors.visualThreshold, true)}
                    {...register('visualThreshold', { valueAsNumber: true })}
                  />
                  <FieldDescription id="project-settings-visual-threshold-help">A page counts as changed when more than this share of its pixels differ. Default 0.1.</FieldDescription>
                  <FieldError id="project-settings-visual-threshold-error" errors={[errors.visualThreshold]} />
                </Field>
                <Field data-invalid={errors.masks ? true : undefined}>
                  <FieldLabel htmlFor="project-settings-visual-masks">Mask selectors</FieldLabel>
                  <Textarea
                    id="project-settings-visual-masks" rows={3} placeholder={'.clock\n[data-testid="avatar"]'} disabled={disabled}
                    className="font-mono" aria-invalid={!!errors.masks} aria-describedby={described('project-settings-visual-masks', !!errors.masks, true)}
                    {...register('masks')}
                  />
                  <FieldDescription id="project-settings-visual-masks-help">
                    One CSS selector per line, at most {MAX_MASKS}. Matching elements are blanked out in every screenshot. Use this for dates, counters, ads, and any sensitive data on the page.
                  </FieldDescription>
                  <FieldError id="project-settings-visual-masks-error" errors={[errors.masks]} />
                </Field>
              </FieldGroup>
            </FieldSet>
          </CardContent>
        </Card>
      </div>
      {canEdit && (
        <div className="flex justify-end">
          <Button type="submit" disabled={save.isPending}>{save.isPending && <Spinner data-icon="inline-start" />}Save project settings</Button>
        </div>
      )}
    </form>
  );
}
