import type { Metadata } from 'next';
import { LoginPage } from '@/components/login-page';
import { safeNext } from '@/lib/routes';

export const metadata: Metadata = { title: 'Sign in' };

export default async function Login({ searchParams }: { searchParams: Promise<{ next?: string | string[] }> }) {
  const { next } = await searchParams;
  return <LoginPage next={safeNext(typeof next === 'string' ? next : null)} />;
}
