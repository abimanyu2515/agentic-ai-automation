'use client';

import { zodResolver } from '@hookform/resolvers/zod';
import Link from 'next/link';
import { useState } from 'react';
import { useForm } from 'react-hook-form';
import { z } from 'zod';
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { Field, FieldError, FieldGroup, FieldLabel } from '@/components/ui/field';
import { Input } from '@/components/ui/input';
import { Spinner } from '@/components/ui/spinner';
import { requestPasswordReset, resetPassword } from '@/lib/api/auth';

const emailSchema = z.object({ email: z.string().trim().min(1, 'Enter your email').email('Enter a valid email address') });

/** Asks for a reset link (spec 0027). The answer never says whether the account exists. */
export function ForgotPasswordForm() {
  const [sent, setSent] = useState(false);
  const { register, handleSubmit, setError, formState: { errors, isSubmitting } } = useForm({
    resolver: zodResolver(emailSchema),
    defaultValues: { email: '' },
  });
  const submit = handleSubmit(async ({ email }) => {
    try {
      await requestPasswordReset(email);
      setSent(true);
    } catch (reason) {
      setError('root', { message: reason instanceof Error ? reason.message : String(reason) });
    }
  });

  if (sent) {
    return (
      <Alert>
        <AlertTitle>Check your email</AlertTitle>
        <AlertDescription>If an account uses that address, it gets a link to choose a new password.</AlertDescription>
      </Alert>
    );
  }
  return (
    <form method="post" onSubmit={submit} noValidate>
      <FieldGroup>
        {errors.root && <Alert variant="destructive"><AlertTitle>{errors.root.message}</AlertTitle></Alert>}
        <Field data-invalid={errors.email ? true : undefined}>
          <FieldLabel htmlFor="forgot-email">Email</FieldLabel>
          <Input id="forgot-email" type="email" autoComplete="email" autoFocus aria-invalid={!!errors.email} {...register('email')} />
          <FieldError errors={[errors.email]} />
        </Field>
        <Button type="submit" size="lg" disabled={isSubmitting}>
          {isSubmitting && <Spinner data-icon="inline-start" />}
          Send the link
        </Button>
      </FieldGroup>
    </form>
  );
}

const passwordSchema = z
  .object({
    password: z.string().min(8, 'Use at least 8 characters').max(128, 'Use at most 128 characters'),
    confirm: z.string(),
  })
  .refine((values) => values.password === values.confirm, { path: ['confirm'], message: 'The passwords do not match' });

/** Sets the new password with the token from the email link. */
export function ResetPasswordForm({ token }: { token: string | null }) {
  const [done, setDone] = useState(false);
  const { register, handleSubmit, setError, formState: { errors, isSubmitting } } = useForm({
    resolver: zodResolver(passwordSchema),
    defaultValues: { password: '', confirm: '' },
  });
  const submit = handleSubmit(async ({ password }) => {
    try {
      await resetPassword(token ?? '', password);
      setDone(true);
    } catch (reason) {
      setError('root', { message: reason instanceof Error ? reason.message : String(reason) });
    }
  });

  if (!token) {
    return (
      <Alert variant="destructive">
        <AlertTitle>This link does not work</AlertTitle>
        <AlertDescription>It may be old or already used. <Link href="/forgot-password" className="underline">Ask for a new one</Link>.</AlertDescription>
      </Alert>
    );
  }
  if (done) {
    return (
      <Alert>
        <AlertTitle>Your password was changed</AlertTitle>
        <AlertDescription><Link href="/login" className="underline">Sign in</Link> with the new password.</AlertDescription>
      </Alert>
    );
  }
  return (
    <form method="post" onSubmit={submit} noValidate>
      <FieldGroup>
        {errors.root && <Alert variant="destructive"><AlertTitle>{errors.root.message}</AlertTitle></Alert>}
        <Field data-invalid={errors.password ? true : undefined}>
          <FieldLabel htmlFor="reset-password">New password</FieldLabel>
          <Input id="reset-password" type="password" autoComplete="new-password" autoFocus aria-invalid={!!errors.password} {...register('password')} />
          <FieldError errors={[errors.password]} />
        </Field>
        <Field data-invalid={errors.confirm ? true : undefined}>
          <FieldLabel htmlFor="reset-confirm">Confirm password</FieldLabel>
          <Input id="reset-confirm" type="password" autoComplete="new-password" aria-invalid={!!errors.confirm} {...register('confirm')} />
          <FieldError errors={[errors.confirm]} />
        </Field>
        <Button type="submit" size="lg" disabled={isSubmitting}>
          {isSubmitting && <Spinner data-icon="inline-start" />}
          Change password
        </Button>
      </FieldGroup>
    </form>
  );
}
