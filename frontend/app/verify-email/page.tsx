import type { Metadata } from 'next';
import Link from 'next/link';
import { AuthLayout } from '@/components/login-page';
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';

export const metadata: Metadata = { title: 'Email confirmation' };

// Better Auth's email link lands here, with `?error=` when the link was old or used (spec 0027).
export default async function VerifyEmail({ searchParams }: { searchParams: Promise<{ error?: string | string[] }> }) {
  const { error } = await searchParams;
  return (
    <AuthLayout title="Email confirmation">
      {error ? (
        <Alert variant="destructive">
          <AlertTitle>This link does not work</AlertTitle>
          <AlertDescription>
            It may be old or already used. <Link href="/login" className="underline">Sign in</Link> to get a new one.
          </AlertDescription>
        </Alert>
      ) : (
        <Alert>
          <AlertTitle>Your email address is confirmed</AlertTitle>
          <AlertDescription>
            An administrator still has to approve your account. You get an email when you can{' '}
            <Link href="/login" className="underline">sign in</Link>.
          </AlertDescription>
        </Alert>
      )}
    </AuthLayout>
  );
}
