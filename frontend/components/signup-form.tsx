'use client';

import { zodResolver } from '@hookform/resolvers/zod';
import { useState } from 'react';
import { useForm } from 'react-hook-form';
import { z } from 'zod';
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { Field, FieldError, FieldGroup, FieldLabel, FieldSeparator } from '@/components/ui/field';
import { Input } from '@/components/ui/input';
import { Spinner } from '@/components/ui/spinner';
import { loginWith, signUp } from '@/lib/api/auth';
import type { SocialProvider } from '@/lib/auth/providers';

const schema = z
  .object({
    name: z.string().trim().min(1, 'Enter your name').max(200, 'Use at most 200 characters'),
    email: z.string().trim().min(1, 'Enter your email').email('Enter a valid email address'),
    password: z.string().min(8, 'Use at least 8 characters').max(128, 'Use at most 128 characters'),
    confirm: z.string(),
  })
  .refine((values) => values.password === values.confirm, { path: ['confirm'], message: 'The passwords do not match' });

type Values = z.infer<typeof schema>;

const PROVIDER_NAMES: Record<SocialProvider, string> = { google: 'Google', github: 'GitHub' };

/** Sign up (spec 0027). The account waits for an administrator before it can sign in. */
export function SignupForm({ providers }: { providers: SocialProvider[] }) {
  const [sentTo, setSentTo] = useState<string | null>(null);
  const { register, handleSubmit, setError, formState: { errors, isSubmitting } } = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { name: '', email: '', password: '', confirm: '' },
  });

  const submit = handleSubmit(async ({ name, email, password }) => {
    try {
      await signUp(name, email, password);
      setSentTo(email);
    } catch (reason) {
      setError('root', { message: reason instanceof Error ? reason.message : String(reason) });
    }
  });

  if (sentTo) {
    return (
      <Alert>
        <AlertTitle>Check your email</AlertTitle>
        <AlertDescription>
          We sent a link to {sentTo}. Open it to confirm your address. Then an administrator approves your account,
          and you get an email when you can sign in.
        </AlertDescription>
      </Alert>
    );
  }

  const field = (name: keyof Values, label: string, type: string, autoComplete: string) => (
    <Field data-invalid={errors[name] ? true : undefined}>
      <FieldLabel htmlFor={`signup-${name}`}>{label}</FieldLabel>
      <Input
        id={`signup-${name}`} type={type} autoComplete={autoComplete} autoFocus={name === 'name'}
        aria-invalid={!!errors[name]} aria-describedby={errors[name] && `signup-${name}-error`}
        {...register(name)}
      />
      <FieldError id={`signup-${name}-error`} errors={[errors[name]]} />
    </Field>
  );

  return (
    <FieldGroup>
      <form method="post" onSubmit={submit} noValidate>
        <FieldGroup>
          {errors.root && <Alert variant="destructive"><AlertTitle>{errors.root.message}</AlertTitle></Alert>}
          {field('name', 'Name', 'text', 'name')}
          {field('email', 'Email', 'email', 'email')}
          {field('password', 'Password', 'password', 'new-password')}
          {field('confirm', 'Confirm password', 'password', 'new-password')}
          <Button type="submit" size="lg" disabled={isSubmitting}>
            {isSubmitting && <Spinner data-icon="inline-start" />}
            {isSubmitting ? 'Sending' : 'Ask for an account'}
          </Button>
        </FieldGroup>
      </form>
      {providers.length > 0 && (
        <>
          <FieldSeparator>or</FieldSeparator>
          <div className="flex flex-col gap-2">
            {providers.map((provider) => (
              <Button
                key={provider} type="button" variant="outline" size="lg"
                onClick={() => loginWith(provider, '/').catch((reason) => setError('root', { message: String(reason?.message ?? reason) }))}
              >
                Continue with {PROVIDER_NAMES[provider]}
              </Button>
            ))}
          </div>
        </>
      )}
    </FieldGroup>
  );
}
