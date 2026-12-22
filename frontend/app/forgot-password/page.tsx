import type { Metadata } from 'next';
import Link from 'next/link';
import { AuthLayout } from '@/components/login-page';
import { ForgotPasswordForm } from '@/components/password-reset-forms';

export const metadata: Metadata = { title: 'Forgot your password' };

export default function ForgotPassword() {
  return (
    <AuthLayout
      title="Forgot your password"
      description={<>We email you a link to choose a new one. <Link href="/login" className="underline underline-offset-4">Back to sign in</Link>.</>}
    >
      <ForgotPasswordForm />
    </AuthLayout>
  );
}
