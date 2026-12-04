'use client';

import { type FormEvent, useState } from 'react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { login } from '@/lib/api/auth';

/** Plain on purpose. Task 5 of spec 0014 gives it the design and the form library. */
export function LoginForm({ next }: { next: string }) {
  const [error, setError] = useState<string | null>(null);
  const [isSending, setIsSending] = useState(false);

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setIsSending(true);
    setError(null);
    try {
      await login(String(form.get('email')), String(form.get('password')));
      // A full load, so nothing of an earlier user stays in memory.
      window.location.assign(next);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
      setIsSending(false);
    }
  };

  return (
    <main className="flex min-h-screen items-center justify-center bg-background px-4 text-foreground">
      {/* POST, so a click before the scripts load never puts the password in the address. */}
      <form method="post" onSubmit={submit} className="w-full max-w-sm space-y-4 rounded-lg border border-border bg-card p-6">
        <h1 className="text-xl font-bold">Sign in</h1>
        <div className="space-y-1">
          <label htmlFor="email" className="text-sm">Email</label>
          <Input id="email" name="email" type="email" autoComplete="username" required autoFocus />
        </div>
        <div className="space-y-1">
          <label htmlFor="password" className="text-sm">Password</label>
          <Input id="password" name="password" type="password" autoComplete="current-password" required />
        </div>
        {error && <p role="alert" className="text-sm text-red-500">{error}</p>}
        <Button type="submit" disabled={isSending} className="w-full">
          {isSending ? 'Signing in...' : 'Sign in'}
        </Button>
      </form>
    </main>
  );
}
