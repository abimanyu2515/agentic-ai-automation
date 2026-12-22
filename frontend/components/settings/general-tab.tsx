'use client';

import type { ReactNode } from 'react';
import { zodResolver } from '@hookform/resolvers/zod';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { type FieldErrors, type UseFormRegister, useForm } from 'react-hook-form';
import { toast } from 'sonner';
import { useMe } from '@/components/shell/providers';
import { LoadError, PageLoading } from '@/components/page';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from '@/components/ui/field';
import { Input } from '@/components/ui/input';
import { Spinner } from '@/components/ui/spinner';
import { type LlmRole, type Settings, getSettings, saveSettings } from '@/lib/api/settings';
import { can } from '@/lib/permissions';
import { keys } from '@/lib/query';
import {
  BROWSERS, FEEDBACK_IN_PROMPTS, type GeneralValues, HEADLESS, HUMAN_REVIEW, LLM_PROVIDERS, LLM_ROLE_LABELS, RAG_ENABLED, RAG_PROVIDERS,
  REFINEMENT_ENABLED, TRUE_FALSE, WORKFLOW_MODES,
  generalSchema, generalValues, settingsUpdate,
} from '@/lib/settings';
import { ChoiceField } from './fields';

export function GeneralTab() {
  const settings = useQuery({ queryKey: keys.settings, queryFn: getSettings });
  if (settings.error) return <LoadError what="The settings" error={settings.error} onRetry={() => void settings.refetch()} />;
  if (!settings.data) return <PageLoading />;
  return <GeneralForm settings={settings.data} />;
}

function TextField({ register, errors, name, id, label, type = 'text', step, placeholder, description, autoComplete }: {
  register: UseFormRegister<GeneralValues>;
  errors: FieldErrors<GeneralValues>;
  name: keyof GeneralValues;
  id: string;
  label: string;
  type?: 'text' | 'password' | 'number';
  step?: string;
  placeholder?: string;
  description?: ReactNode;
  autoComplete?: string;
}) {
  const error = errors[name];
  const describedBy = [description && `${id}-help`, error && `${id}-error`].filter(Boolean).join(' ') || undefined;
  return (
    <Field data-invalid={error ? true : undefined}>
      <FieldLabel htmlFor={id}>{label}</FieldLabel>
      <Input
        id={id} type={type} step={step} placeholder={placeholder} autoComplete={autoComplete}
        aria-invalid={!!error} aria-describedby={describedBy}
        {...register(name, type === 'number' ? { valueAsNumber: true } : {})}
      />
      {description && <FieldDescription id={`${id}-help`}>{description}</FieldDescription>}
      <FieldError id={`${id}-error`} errors={[error]} />
    </Field>
  );
}

function Section({ title, description, children }: { title: string; description?: string; children: ReactNode }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle><h2>{title}</h2></CardTitle>
        {description && <CardDescription>{description}</CardDescription>}
      </CardHeader>
      <CardContent><FieldGroup>{children}</FieldGroup></CardContent>
    </Card>
  );
}

function LlmRoles({ roles }: { roles: Record<string, LlmRole> | null }) {
  if (!roles) return <p className="text-sm text-muted-foreground">Role settings are not available.</p>;
  return (
    <div className="flex flex-col gap-4" aria-live="polite">
      {Object.entries(roles).map(([role, config]) => (
        <div key={role} className="flex flex-col gap-1">
          <h3 className="text-sm font-semibold">{LLM_ROLE_LABELS[role] ?? role}</h3>
          <dl className="grid grid-cols-[max-content_1fr] gap-x-3 gap-y-1 text-sm">
            <dt className="text-muted-foreground">Provider</dt><dd>{config.provider}</dd>
            <dt className="text-muted-foreground">Models</dt><dd className="font-mono break-all">{config.models.join(', ')}</dd>
            <dt className="text-muted-foreground">Max concurrent</dt><dd className="font-mono">{config.max_concurrent}</dd>
            <dt className="text-muted-foreground">Min interval</dt><dd className="font-mono">{config.min_interval_seconds}s</dd>
            <dt className="text-muted-foreground">Cooldown after 429</dt><dd className="font-mono">{config.cooldown_seconds}s</dd>
            <dt className="text-muted-foreground">Max wait</dt><dd className="font-mono">{config.max_wait_seconds}s</dd>
          </dl>
        </div>
      ))}
    </div>
  );
}

function GeneralForm({ settings }: { settings: Settings }) {
  const me = useMe();
  const canEdit = can(me, 'Settings.edit');
  const client = useQueryClient();
  const { control, register, handleSubmit, reset, formState: { errors } } = useForm<GeneralValues>({
    resolver: zodResolver(generalSchema),
    defaultValues: generalValues(settings),
  });

  const save = useMutation({
    mutationFn: saveSettings,
    onSuccess: ({ settings: saved }) => {
      client.setQueryData(keys.settings, saved);
      reset(generalValues(saved));
      toast.success('Settings saved');
    },
  });

  const field = { register, errors };
  return (
    <form onSubmit={handleSubmit((values) => save.mutate(settingsUpdate(values)))} noValidate className="flex flex-col gap-6">
      <p className="text-muted-foreground">
        The settings of the whole platform. Saving writes them to <code className="font-mono">override.yaml</code>.
        {!canEdit && ' Your role can read them, not change them.'}
      </p>
      <fieldset disabled={!canEdit || save.isPending} className="grid gap-6 lg:grid-cols-2">
        <legend className="sr-only">General settings</legend>
        <div className="flex flex-col gap-6">
          <Section title="Large language model">
            <ChoiceField control={control} name="llmProvider" id="settings-llm-provider" label="LLM provider" options={LLM_PROVIDERS} disabled={!canEdit} />
            <TextField {...field} name="llmModel" id="settings-llm-model" label="Model name" />
            <TextField {...field} name="llmTemperature" id="settings-llm-temp" label="Temperature (0.0 to 1.0)" type="number" step="0.1" />
            <TextField
              {...field} name="llmKey" id="settings-llm-key" label="API key (optional)" type="password" autoComplete="new-password"
              description="FastAPI never sends the key back, so this field starts empty. Keys in .env take priority."
            />
            <TextField
              {...field} name="llmBase" id="settings-llm-base" label="API base URL (optional override)"
              placeholder="NVIDIA NIM default, or http://localhost:11434 for Ollama"
            />
          </Section>
          <Section title="LLM roles (read only)" description="Set in .env with GENERATION_LLM_* and ANALYSIS_LLM_*. Unset values fall back to the settings above.">
            <LlmRoles roles={settings.llm_roles} />
          </Section>
          <Section title="Workflow and review">
            <ChoiceField control={control} name="workflowMode" id="settings-wf-mode" label="Workflow mode" options={WORKFLOW_MODES} disabled={!canEdit} />
            <ChoiceField control={control} name="humanReview" id="settings-wf-review" label="Human review" options={HUMAN_REVIEW} disabled={!canEdit} />
            <TextField {...field} name="evaluationThreshold" id="settings-wf-eval-threshold" label="Evaluation quality threshold" type="number" step="0.05" />
          </Section>
        </div>
        <div className="flex flex-col gap-6">
          <Section title="Evaluation">
            <TextField {...field} name="duplicateThreshold" id="settings-eval-dup" label="Duplicate word overlap (Jaccard) threshold" type="number" step="0.05" />
            <TextField {...field} name="rejectionFloor" id="settings-eval-rej" label="Relevance rejection floor" type="number" step="0.05" />
          </Section>
          <Section
            title="Quality refinement"
            description="Before review, generated output is scored from 0 to 100 and refined until it reaches the target, stops improving, or hits the retry limit. People still approve every item."
          >
            <ChoiceField control={control} name="refineEnabled" id="settings-refine-enabled" label="Refinement" options={REFINEMENT_ENABLED} disabled={!canEdit} />
            <TextField {...field} name="refineTarget" id="settings-refine-target" label="Target score (1 to 100)" type="number" step="1" />
            <TextField
              {...field} name="refineIterations" id="settings-refine-iterations" label="Retry limit (refinement rounds per item)" type="number" step="1"
              description="0 scores the output without refining it."
            />
            <TextField
              {...field} name="refineMinGain" id="settings-refine-gain" label="Minimum gain per round (points)" type="number" step="0.5"
              description="A round that adds less ends the loop and keeps the best version."
            />
            <TextField {...field} name="refineBudget" id="settings-refine-budget" label="Time budget per generation (seconds)" type="number" step="10" />
            <ChoiceField control={control} name="refineScenarios" id="settings-refine-scenarios" label="Refine scenarios" options={TRUE_FALSE} disabled={!canEdit} />
            <ChoiceField control={control} name="refineTestCases" id="settings-refine-test-cases" label="Refine test cases" options={TRUE_FALSE} disabled={!canEdit} />
            <ChoiceField control={control} name="refineBugReports" id="settings-refine-bugs" label="Refine bug report drafts" options={TRUE_FALSE} disabled={!canEdit} />
            <ChoiceField control={control} name="refineScripts" id="settings-refine-scripts" label="Refine scripts" options={TRUE_FALSE} disabled={!canEdit} />
            <ChoiceField control={control} name="feedbackInPrompts" id="settings-feedback-prompts" label="Reviewer feedback" options={FEEDBACK_IN_PROMPTS} disabled={!canEdit} />
            <TextField {...field} name="feedbackExamples" id="settings-feedback-examples" label="Feedback examples per prompt" type="number" step="1" />
            <TextField {...field} name="feedbackRetention" id="settings-feedback-retention" label="Feedback kept per project and kind" type="number" step="10" />
          </Section>
          <Section title="Test browser">
            <ChoiceField control={control} name="browserType" id="settings-browser-type" label="Browser" options={BROWSERS} disabled={!canEdit} />
            <ChoiceField control={control} name="headless" id="settings-browser-headless" label="Headless execution" options={HEADLESS} disabled={!canEdit} />
          </Section>
          <Section title="Knowledge base (RAG)">
            <ChoiceField control={control} name="ragEnabled" id="settings-rag-enabled" label="RAG engine" options={RAG_ENABLED} disabled={!canEdit} />
            <ChoiceField control={control} name="ragProvider" id="settings-rag-provider" label="Vector DB or RAG provider" options={RAG_PROVIDERS} disabled={!canEdit} />
            <TextField {...field} name="ragBase" id="settings-rag-api-base" label="RAGFlow API base URL" placeholder="http://localhost:9380" />
            <TextField
              {...field} name="ragKey" id="settings-rag-api-key" label="RAGFlow API key" type="password" autoComplete="new-password"
              placeholder={settings.rag.ragflow_api_key_set ? 'Key is set' : 'Not set'}
              description="Leave it empty to keep the current key. A new key applies until the server restarts. Set RAGFLOW_API_KEY in .env to keep it. Each project gets its own dataset."
            />
          </Section>
          <Section title="Jira">
            <TextField {...field} name="jiraBaseUrl" id="settings-jira-base-url" label="Jira base URL" placeholder="https://your-domain.atlassian.net" />
            <TextField {...field} name="jiraEmail" id="settings-jira-email" label="Jira account email" placeholder="user@company.com" />
            <TextField {...field} name="jiraToken" id="settings-jira-api-token" label="Jira API token" type="password" autoComplete="new-password" />
            <TextField {...field} name="jiraProjectKey" id="settings-jira-project-key" label="Default Jira project key" placeholder="QA" />
            <TextField {...field} name="jiraIssueType" id="settings-jira-default-issue-type" label="Default issue type" placeholder="Story" />
            <TextField
              {...field} name="jiraStatuses" id="settings-jira-resolved-statuses" label="Resolved bug statuses" placeholder="Done, Closed, Resolved"
              description="Separate them with commas."
            />
            <ChoiceField control={control} name="jiraVerifySsl" id="settings-jira-verify-ssl" label="Verify SSL certificates" options={TRUE_FALSE} disabled={!canEdit} />
          </Section>
        </div>
      </fieldset>
      {canEdit && (
        <div className="flex justify-end">
          <Button type="submit" disabled={save.isPending}>{save.isPending && <Spinner data-icon="inline-start" />}Save settings</Button>
        </div>
      )}
    </form>
  );
}
