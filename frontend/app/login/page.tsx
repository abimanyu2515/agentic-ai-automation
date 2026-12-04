import { LoginForm } from '@/components/login-form';
import { safeNext } from '@/lib/routes';

export default async function LoginPage({ searchParams }: { searchParams: Promise<{ next?: string | string[] }> }) {
  const { next } = await searchParams;
  return <LoginForm next={safeNext(typeof next === 'string' ? next : null)} />;
}
