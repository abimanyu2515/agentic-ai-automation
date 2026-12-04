'use client';

import { type FormEvent, useState } from 'react';
import { Button } from '@/components/ui/button';
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from '@/components/ui/field';
import { Input } from '@/components/ui/input';
import { Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Textarea } from '@/components/ui/textarea';

const frameworks = [
  { value: 'playwright', label: 'Playwright' },
  { value: 'selenium', label: 'Selenium' },
  { value: 'cypress', label: 'Cypress' },
];

/** Shows the field styles only. It saves nothing. */
export function SampleForm() {
  const [url, setUrl] = useState('shop.example.com');
  const [isChecked, setIsChecked] = useState(true);
  const isInvalid = isChecked && !/^https?:\/\/\S+$/.test(url);

  const submit = (event: FormEvent) => {
    event.preventDefault();
    setIsChecked(true);
  };

  return (
    <form onSubmit={submit} noValidate>
      <FieldGroup>
        <Field>
          <FieldLabel htmlFor="sample-name">Project name</FieldLabel>
          <Input id="sample-name" placeholder="Online shop" />
        </Field>
        <Field data-invalid={isInvalid || undefined}>
          <FieldLabel htmlFor="sample-url">Target URL</FieldLabel>
          <Input
            id="sample-url"
            type="url"
            value={url}
            onChange={(event) => { setUrl(event.target.value); setIsChecked(false); }}
            aria-invalid={isInvalid}
            aria-describedby={isInvalid ? 'sample-url-error' : undefined}
          />
          {isInvalid && <FieldError id="sample-url-error">Start the address with http:// or https://</FieldError>}
        </Field>
        <Field>
          <FieldLabel htmlFor="sample-framework">Framework</FieldLabel>
          <Select items={frameworks} defaultValue="playwright">
            <SelectTrigger id="sample-framework" className="w-full"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectGroup>
                {frameworks.map((item) => <SelectItem key={item.value} value={item.value}>{item.label}</SelectItem>)}
              </SelectGroup>
            </SelectContent>
          </Select>
        </Field>
        <Field>
          <FieldLabel htmlFor="sample-notes">Notes</FieldLabel>
          <Textarea id="sample-notes" aria-describedby="sample-notes-help" />
          <FieldDescription id="sample-notes-help">Anything the agents should know about this application.</FieldDescription>
        </Field>
        <Field data-disabled>
          <FieldLabel htmlFor="sample-id">Project ID</FieldLabel>
          <Input id="sample-id" disabled value="Set when you save" readOnly />
        </Field>
        <Field orientation="horizontal">
          <Button type="submit">Check the form</Button>
        </Field>
      </FieldGroup>
    </form>
  );
}
