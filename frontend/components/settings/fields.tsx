'use client';

import type { ReactNode } from 'react';
import { type Control, Controller, type FieldPath, type FieldValues } from 'react-hook-form';
import { Field, FieldDescription, FieldError, FieldLabel } from '@/components/ui/field';
import { Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';

/** A labelled select bound to a form field. `options` are value and label pairs. */
export function ChoiceField<T extends FieldValues>({ control, name, id, label, options, description, disabled, placeholder }: {
  control: Control<T>;
  name: FieldPath<T>;
  id: string;
  label: string;
  options: readonly (readonly [string, string])[];
  description?: ReactNode;
  disabled?: boolean;
  /** Shown while nothing is chosen. */
  placeholder?: string;
}) {
  const items = options.map(([value, text]) => ({ value, label: text }));
  return (
    <Controller
      control={control}
      name={name}
      render={({ field, fieldState }) => (
        <Field data-invalid={fieldState.invalid || undefined}>
          <FieldLabel htmlFor={id}>{label}</FieldLabel>
          <Select items={items} value={field.value || null} onValueChange={field.onChange} disabled={disabled}>
            <SelectTrigger
              id={id} ref={field.ref} onBlur={field.onBlur} className="w-full" aria-invalid={fieldState.invalid}
              aria-describedby={[description && `${id}-help`, fieldState.error && `${id}-error`].filter(Boolean).join(' ') || undefined}
            >
              <SelectValue placeholder={placeholder} />
            </SelectTrigger>
            <SelectContent>
              <SelectGroup>{items.map((item) => <SelectItem key={item.value} value={item.value}>{item.label}</SelectItem>)}</SelectGroup>
            </SelectContent>
          </Select>
          {description && <FieldDescription id={`${id}-help`}>{description}</FieldDescription>}
          <FieldError id={`${id}-error`} errors={[fieldState.error]} />
        </Field>
      )}
    />
  );
}
