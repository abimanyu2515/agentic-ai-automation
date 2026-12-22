import type { Metadata } from 'next';
import Link from 'next/link';
import { AuthLayout } from '@/components/login-page';
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';

export const metadata: Metadata = { title: 'Waiting for approval' };

export default function Pending() {
  return (
    <AuthLayout title="Waiting for approval">
      <Alert>
        <AlertTitle>Your request was sent</AlertTitle>
        <AlertDescription>
          An administrator has to approve your account. You get an email when you can{' '}
          <Link href="/login" className="underline">sign in</Link>.
        </AlertDescription>
      </Alert>
    </AuthLayout>
  );
}
