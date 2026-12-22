import type { Metadata } from 'next';
import Link from 'next/link';
import { AuthLayout } from '@/components/login-page';
import { SignupForm } from '@/components/signup-form';
import { enabledSocialProviders } from '@/lib/auth/providers';

export const metadata: Metadata = { title: 'Ask for an account' };

export default function Signup() {
  return (
    <AuthLayout
      title="Ask for an account"
      description={<>An administrator approves every account. Have one already? <Link href="/login" className="underline underline-offset-4">Sign in</Link>.</>}
    >
      <SignupForm providers={enabledSocialProviders()} />
    </AuthLayout>
  );
}
