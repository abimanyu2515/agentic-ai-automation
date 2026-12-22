import type { Metadata } from 'next';
import { AuthLayout } from '@/components/login-page';
import { ResetPasswordForm } from '@/components/password-reset-forms';

export const metadata: Metadata = { title: 'Choose a new password' };

export default async function ResetPassword({ searchParams }: { searchParams: Promise<{ token?: string | string[]; error?: string | string[] }> }) {
  const { token, error } = await searchParams;
  // Better Auth sends `?error=INVALID_TOKEN` instead of a token when the link is old or used.
  const valid = typeof token === 'string' && token && !error ? token : null;
  return (
    <AuthLayout title="Choose a new password">
      <ResetPasswordForm token={valid} />
    </AuthLayout>
  );
}
