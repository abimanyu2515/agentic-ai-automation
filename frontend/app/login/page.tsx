import type { Metadata } from 'next';
import { LoginPage } from '@/components/login-page';
import { enabledSocialProviders } from '@/lib/auth/providers';
import { safeNext } from '@/lib/routes';

export const metadata: Metadata = { title: 'Sign in' };

const one = (value: string | string[] | undefined) => (typeof value === 'string' ? value : undefined);

export default async function Login({ searchParams }: { searchParams: Promise<{ next?: string | string[]; error?: string | string[] }> }) {
  const { next, error } = await searchParams;
  // `error` comes back from Google or GitHub sign in, such as PENDING_APPROVAL (spec 0027).
  return <LoginPage next={safeNext(one(next) ?? null)} providers={enabledSocialProviders()} error={one(error)} />;
}
