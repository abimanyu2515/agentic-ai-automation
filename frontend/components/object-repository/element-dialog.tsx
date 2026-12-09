'use client';

import { zodResolver } from '@hookform/resolvers/zod';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { ArrowDownIcon, ArrowUpIcon, PlusIcon, XIcon } from 'lucide-react';
import { Controller, useFieldArray, useForm, useWatch } from 'react-hook-form';
import { toast } from 'sonner';
import { z } from 'zod';
import { Confirm } from '@/components/confirm';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel, FieldLegend, FieldSet } from '@/components/ui/field';
import { Input } from '@/components/ui/input';
import { Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Spinner } from '@/components/ui/spinner';
import { Textarea } from '@/components/ui/textarea';
import { ApiError } from '@/lib/api/client';
import {
  type HealDecision, type ObjectElement, type ObjectPage, createObjectElement, decideHeal, updateObjectElement,
} from '@/lib/api/object-repository';
import {
  ELEMENT_TYPES, HEAL_DECISION, MAX_LOCATORS, STRATEGIES, cleanLocator, elementDraft, hasExact, hasName, healDecisions, newElement,
  playwrightCall, plural, saveError,
} from '@/lib/object-repository';
import { keys } from '@/lib/query';
import { HealSection } from './elements';

const schema = z.object({
  name: z.string().trim().min(1, 'An element needs a name.'),
  element_type: z.string(),
  description: z.string(),
  locators: z.array(z.object({
    strategy: z.string(),
    value: z.string().trim().min(1, 'Enter what this locator looks for.'),
    options: z.object({ name: z.string().optional(), exact: z.boolean().optional() }),
  })).min(1).max(MAX_LOCATORS),
});
type Values = z.infer<typeof schema>;

interface Props {
  projectId: string;
  page: ObjectPage;
  /** Null adds a new element to the page. */
  element: ObjectElement | null;
  canEdit: boolean;
  onClose: () => void;
}

/** Add or edit an element. The heal decisions of an existing element are here too (spec 0011, AC-12). */
export function ElementDialog({ projectId, page, element, canEdit, onClose }: Props) {
  const client = useQueryClient();
  const draft = element ? elementDraft(element) : newElement();
  const { control, register, handleSubmit, setError, formState: { errors } } = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { ...draft, description: draft.description ?? '' },
  });
  const { fields, append, remove, move } = useFieldArray({ control, name: 'locators' });
  const name = useWatch({ control, name: 'name' });
  const locators = useWatch({ control, name: 'locators' });

  const refresh = () => {
    void client.invalidateQueries({ queryKey: keys.objectElements(projectId, page.id) });
    void client.invalidateQueries({ queryKey: keys.objectPages(projectId) });
  };
  const save = useMutation({
    meta: { ownsErrors: true },
    mutationFn: async (values: Values) => {
      const input = {
        name: values.name.trim(), element_type: values.element_type, description: values.description.trim() || null,
        locators: values.locators.map(cleanLocator),
      };
      if (!element) {
        await createObjectElement(projectId, page.id, input);
        return `Added ${input.name}`;
      }
      const { scripts_rewritten: count } = await updateObjectElement(projectId, element.id, input);
      return count ? `Saved. ${plural(count, 'test case script')} now use the new key.` : `Saved ${input.name}`;
    },
    onSuccess: (message) => {
      toast.success(message);
      refresh();
      onClose();
    },
    onError: (error) => setError('root', { message: error instanceof ApiError ? saveError(error) : error.message }),
  });

  const nameError = errors.name ? 'objrepo-el-name-error' : 'objrepo-el-name-hint';
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>{element ? 'Edit element' : 'Add element'}</DialogTitle>
          <DialogDescription>
            Key <code className="font-mono">{page.name}.{name?.trim() || '…'}</code>
          </DialogDescription>
        </DialogHeader>
        <form id="objrepo-element-form" noValidate onSubmit={handleSubmit((values) => save.mutate(values))} className="flex flex-col gap-4">
          <FieldGroup>
            <div className="grid gap-4 md:grid-cols-2">
              <Field data-invalid={errors.name ? true : undefined}>
                <FieldLabel htmlFor="objrepo-el-name">Name</FieldLabel>
                <Input id="objrepo-el-name" autoFocus autoComplete="off" aria-required aria-invalid={!!errors.name} aria-describedby={nameError} {...register('name')} />
                <FieldDescription id="objrepo-el-name-hint">
                  {element ? 'Renaming rewrites every script that uses this key.' : 'Lowercase with underscores.'}
                </FieldDescription>
                <FieldError id="objrepo-el-name-error" errors={[errors.name]} />
              </Field>
              <Controller
                control={control} name="element_type"
                render={({ field }) => (
                  <Field>
                    <FieldLabel htmlFor="objrepo-el-type">Type</FieldLabel>
                    <Select items={ELEMENT_TYPES.map((value) => ({ value, label: value }))} value={field.value} onValueChange={field.onChange}>
                      <SelectTrigger id="objrepo-el-type" ref={field.ref} onBlur={field.onBlur} className="w-full"><SelectValue /></SelectTrigger>
                      <SelectContent>
                        <SelectGroup>{ELEMENT_TYPES.map((value) => <SelectItem key={value} value={value}>{value}</SelectItem>)}</SelectGroup>
                      </SelectContent>
                    </Select>
                  </Field>
                )}
              />
            </div>
            <Field>
              <FieldLabel htmlFor="objrepo-el-description">Description (optional)</FieldLabel>
              <Textarea id="objrepo-el-description" className="min-h-14" {...register('description')} />
            </Field>
            <FieldSet>
              <FieldLegend>Locators tried in order, {fields.length} of {MAX_LOCATORS}</FieldLegend>
              <ol className="flex flex-col gap-3">
                {fields.map((field, index) => {
                  const label = index === 0 ? 'Main locator' : `Option ${index}`;
                  const locator = locators?.[index] ?? field;
                  const valueError = errors.locators?.[index]?.value;
                  return (
                    <li key={field.id} role="group" aria-label={label} className="flex flex-col gap-2 rounded-lg border p-3">
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-sm font-medium">{label}</span>
                        <div className="flex gap-1">
                          <Button type="button" variant="ghost" size="icon-sm" aria-label={`Move ${label} up`} title="Try earlier" disabled={index === 0} onClick={() => move(index, index - 1)}><ArrowUpIcon /></Button>
                          <Button type="button" variant="ghost" size="icon-sm" aria-label={`Move ${label} down`} title="Try later" disabled={index === fields.length - 1} onClick={() => move(index, index + 1)}><ArrowDownIcon /></Button>
                          <Button type="button" variant="ghost" size="icon-sm" aria-label={`Remove ${label}`} title="Remove" disabled={fields.length === 1} onClick={() => remove(index)}><XIcon /></Button>
                        </div>
                      </div>
                      <div className="grid gap-2 md:grid-cols-[9rem_1fr_1fr]">
                        <Controller
                          control={control} name={`locators.${index}.strategy`}
                          render={({ field: strategy }) => (
                            <Select items={STRATEGIES.map((value) => ({ value, label: value }))} value={strategy.value} onValueChange={strategy.onChange}>
                              <SelectTrigger ref={strategy.ref} onBlur={strategy.onBlur} aria-label={`${label} strategy`} className="w-full"><SelectValue /></SelectTrigger>
                              <SelectContent>
                                <SelectGroup>{STRATEGIES.map((value) => <SelectItem key={value} value={value}>{value}</SelectItem>)}</SelectGroup>
                              </SelectContent>
                            </Select>
                          )}
                        />
                        <Input
                          aria-label={`${label} value`} autoComplete="off" placeholder={locator.strategy === 'role' ? 'button' : 'value'}
                          aria-invalid={!!valueError} aria-describedby={valueError ? `objrepo-loc-${index}-error` : undefined}
                          className={hasName(locator.strategy) ? undefined : 'md:col-span-2'}
                          {...register(`locators.${index}.value`)}
                        />
                        {hasName(locator.strategy) && (
                          <Input aria-label={`${label} accessible name`} autoComplete="off" placeholder="accessible name" {...register(`locators.${index}.options.name`)} />
                        )}
                      </div>
                      <FieldError id={`objrepo-loc-${index}-error`} errors={[valueError]} />
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <code aria-label="Playwright call" className="font-mono text-xs break-all text-muted-foreground">{playwrightCall(locator)}</code>
                        {hasExact(locator.strategy) && (
                          <Controller
                            control={control} name={`locators.${index}.options.exact`}
                            render={({ field: exact }) => (
                              <label className="flex items-center gap-2 text-sm">
                                <Checkbox checked={!!exact.value} onCheckedChange={(checked) => exact.onChange(checked === true)} />
                                Exact match
                              </label>
                            )}
                          />
                        )}
                      </div>
                    </li>
                  );
                })}
              </ol>
              <Button
                type="button" variant="outline" size="sm" className="self-start" disabled={fields.length >= MAX_LOCATORS}
                onClick={() => append({ strategy: 'css', value: '', options: {} })}
              >
                <PlusIcon data-icon="inline-start" />Add locator option
              </Button>
            </FieldSet>
          </FieldGroup>
          {errors.root && <p role="alert" className="text-sm text-destructive">{errors.root.message}</p>}
        </form>
        {element && (
          <HealSection heal={element.latest_heal}>
            {canEdit && element.latest_heal && <HealDecisions projectId={projectId} page={page} element={element} onGone={onClose} />}
          </HealSection>
        )}
        <DialogFooter>
          <DialogClose render={<Button type="button" variant="outline" />}>Cancel</DialogClose>
          <Button type="submit" form="objrepo-element-form" disabled={save.isPending}>
            {save.isPending && <Spinner data-icon="inline-start" />}{element ? 'Save changes' : 'Add element'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function HealDecisions({ projectId, page, element, onGone }: { projectId: string; page: ObjectPage; element: ObjectElement; onGone: () => void }) {
  const client = useQueryClient();
  const heal = element.latest_heal!;
  const decide = useMutation({
    meta: { ownsErrors: true },
    mutationFn: (decision: HealDecision) => decideHeal(projectId, heal.id, decision),
    onSuccess: async (_answer, decision) => {
      toast.success(`${HEAL_DECISION[decision].done} ${element.key}`);
      void client.invalidateQueries({ queryKey: ['object-heals', projectId] });
      void client.invalidateQueries({ queryKey: keys.objectPages(projectId) });
      const elementsKey = keys.objectElements(projectId, page.id);
      await client.invalidateQueries({ queryKey: elementsKey });
      // The dialog opens again with the new locators, or closes when the element is gone.
      const fresh = client.getQueryData<{ elements: ObjectElement[] }>(elementsKey);
      if (fresh && !fresh.elements.some(({ id }) => id === element.id)) onGone();
    },
  });
  const decisions = healDecisions(heal);
  if (!decisions.length) return null;
  const pending = decide.isPending ? decide.variables : null;
  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap gap-2">
        {decisions.map((decision) => {
          const button = (
            <Button
              key={decision} type="button" size="sm" variant={decision === 'accept' ? 'default' : 'outline'}
              disabled={decide.isPending} aria-busy={pending === decision}
              onClick={decision === 'revert' ? undefined : () => decide.mutate(decision)}
            >
              {pending === decision && <Spinner data-icon="inline-start" />}{pending === decision ? HEAL_DECISION[decision].busy : HEAL_DECISION[decision].label}
            </Button>
          );
          if (decision !== 'revert') return button;
          return (
            <Confirm
              key={decision} title={`Put back the old locators for ${element.key}?`}
              description="The locators self healing replaced come back, and this heal is marked reverted."
              action="Revert" isPending={decide.isPending} onConfirm={() => decide.mutate('revert')} trigger={button}
            />
          );
        })}
      </div>
      {decide.error && (
        <p role="alert" className="text-sm text-destructive">Could not {decide.variables} this heal: {decide.error.message}</p>
      )}
    </div>
  );
}
