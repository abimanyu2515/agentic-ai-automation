'use client';

import { zodResolver } from '@hookform/resolvers/zod';
import { useForm } from 'react-hook-form';
import { z } from 'zod';
import { Alert, AlertTitle } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { Field, FieldError, FieldGroup, FieldLabel } from '@/components/ui/field';
import { Input } from '@/components/ui/input';
import { Spinner } from '@/components/ui/spinner';
import { type User, login } from '@/lib/api/auth';

const schema = z.object({
  email: z.string().trim().min(1, 'Enter your email'),
  password: z.string().min(1, 'Enter your password'),
});

/** Used by the login page and by the sign in dialog. `onDone` gets the user who signed in. */
export function LoginForm({ onDone }: { onDone: (user: User) => void }) {
  const { register, handleSubmit, setError, formState: { errors, isSubmitting } } = useForm({
    resolver: zodResolver(schema),
    defaultValues: { email: '', password: '' },
  });

  const submit = handleSubmit(async ({ email, password }) => {
    try {
      onDone((await login(email, password)).user);
    } catch (reason) {
      setError('root', { message: reason instanceof Error ? reason.message : String(reason) });
    }
  });

  return (
    // POST, so a click before the scripts load never puts the password in the address.
    <form method="post" onSubmit={submit} noValidate>
      <FieldGroup>
        {errors.root && <Alert variant="destructive"><AlertTitle>{errors.root.message}</AlertTitle></Alert>}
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
          <FieldLabel htmlFor="login-password">Password</FieldLabel>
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
  );
}
