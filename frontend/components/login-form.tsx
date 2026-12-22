'use client';

import { zodResolver } from '@hookform/resolvers/zod';
import Link from 'next/link';
import { useState } from 'react';
import { useForm } from 'react-hook-form';
import { z } from 'zod';
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { Field, FieldError, FieldGroup, FieldLabel, FieldSeparator } from '@/components/ui/field';
import { Input } from '@/components/ui/input';
import { Spinner } from '@/components/ui/spinner';
import { AuthError, login, loginWith, resendVerification } from '@/lib/api/auth';
import { AUTH_ERRORS } from '@/lib/auth/client';
import type { SocialProvider } from '@/lib/auth/providers';

const schema = z.object({
  email: z.string().trim().min(1, 'Enter your email'),
  password: z.string().min(1, 'Enter your password'),
});

const PROVIDER_NAMES: Record<SocialProvider, string> = { google: 'Google', github: 'GitHub' };

/** The text for a code Better Auth sent back, from a form or an OAuth redirect (`?error=`). */
export function authErrorText(code: string | undefined, fallback?: string): { title: string; text?: string } {
  switch (code) {
    case AUTH_ERRORS.PENDING_APPROVAL:
      return { title: 'Waiting for approval', text: 'An administrator has to approve your account before you can sign in. You get an email when they do.' };
    case AUTH_ERRORS.ACCOUNT_DEACTIVATED:
      return { title: 'Your account is deactivated', text: 'Ask an administrator to turn it on again.' };
    case AUTH_ERRORS.EMAIL_NOT_VERIFIED:
      return { title: 'Confirm your email first', text: 'We sent you a new link. Open it, then sign in again.' };
    case 'INVALID_EMAIL_OR_PASSWORD':
      return { title: 'Invalid email or password' };
    default:
      return { title: fallback || 'Sign in failed. Try again.' };
  }
}

/**
 * Used by the login page and by the sign in dialog. `onDone` gets the id of the
 * user who signed in. `providers` adds the Google and GitHub buttons (the page only).
 */
export function LoginForm({
  onDone, providers = [], next = '/', initialError,
}: {
  onDone: (userId: string) => void;
  providers?: SocialProvider[];
  next?: string;
  initialError?: string;
}) {
  const [problem, setProblem] = useState<{ code?: string; message?: string } | null>(initialError ? { code: initialError } : null);
  const [resent, setResent] = useState(false);
  const { register, handleSubmit, getValues, formState: { errors, isSubmitting } } = useForm({
    resolver: zodResolver(schema),
    defaultValues: { email: '', password: '' },
  });

  const submit = handleSubmit(async ({ email, password }) => {
    setProblem(null);
    setResent(false);
    try {
      onDone(await login(email, password));
    } catch (reason) {
      const code = reason instanceof AuthError ? reason.code : undefined;
      setProblem({ code, message: reason instanceof Error ? reason.message : String(reason) });
    }
  });

  const social = async (provider: SocialProvider) => {
    try {
      await loginWith(provider, next);
    } catch (reason) {
      setProblem({ message: reason instanceof Error ? reason.message : String(reason) });
    }
  };

  const shown = problem ? authErrorText(problem.code, problem.message) : null;

  return (
    <FieldGroup>
      {shown && (
        <Alert variant={problem?.code === AUTH_ERRORS.PENDING_APPROVAL ? 'default' : 'destructive'}>
          <AlertTitle>{shown.title}</AlertTitle>
          {shown.text && <AlertDescription>{shown.text}</AlertDescription>}
          {problem?.code === AUTH_ERRORS.EMAIL_NOT_VERIFIED && (
            <AlertDescription>
              <Button
                type="button" variant="link" className="h-auto p-0" disabled={resent}
                onClick={async () => {
                  await resendVerification(getValues('email')).catch(() => {});
                  setResent(true);
                }}
              >
                {resent ? 'Sent again' : 'Send the link again'}
              </Button>
            </AlertDescription>
          )}
        </Alert>
      )}

      {/* POST, so a click before the scripts load never puts the password in the address. */}
      <form method="post" onSubmit={submit} noValidate>
        <FieldGroup>
          <Field data-invalid={errors.email ? true : undefined}>
            <FieldLabel htmlFor="login-email">Email</FieldLabel>
            <Input
              id="login-email" type="email" autoComplete="username" autoFocus
              aria-invalid={!!errors.email} aria-describedby={errors.email && 'login-email-error'}
              {...register('email')}
            />
            <FieldError id="login-email-error" errors={[errors.email]} />
          </Field>
          <Field data-invalid={errors.password ? true : undefined}>
            <div className="flex items-center justify-between">
              <FieldLabel htmlFor="login-password">Password</FieldLabel>
              <Link href="/forgot-password" className="text-sm text-muted-foreground underline-offset-4 hover:underline">
                Forgot your password?
              </Link>
            </div>
            <Input
              id="login-password" type="password" autoComplete="current-password"
              aria-invalid={!!errors.password} aria-describedby={errors.password && 'login-password-error'}
              {...register('password')}
            />
            <FieldError id="login-password-error" errors={[errors.password]} />
          </Field>
          <Button type="submit" size="lg" disabled={isSubmitting}>
            {isSubmitting && <Spinner data-icon="inline-start" />}
            {isSubmitting ? 'Signing in' : 'Sign in'}
          </Button>
        </FieldGroup>
      </form>

      {providers.length > 0 && (
        <>
          <FieldSeparator>or</FieldSeparator>
          <div className="flex flex-col gap-2">
            {providers.map((provider) => (
              <Button key={provider} type="button" variant="outline" size="lg" onClick={() => social(provider)}>
                Continue with {PROVIDER_NAMES[provider]}
              </Button>
            ))}
          </div>
        </>
      )}
    </FieldGroup>
  );
}
