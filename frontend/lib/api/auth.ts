import { authClient } from '@/lib/auth/client';
import { api } from './client';

export interface User {
  id: string;
  email: string;
  full_name: string;
  role: string;
}

export interface Me extends User {
  /** Every "Module.action" of the user's role. */
  permissions: string[];
  /** Whether the chat assistant is on (spec 0005). Every role learns it here. */
  chat_enabled?: boolean;
}

export const getMe = () => api<Me>('/api/v1/auth/me');

/** An auth step that Better Auth refused, with its code (such as PENDING_APPROVAL). */
export class AuthError extends Error {
  constructor(message: string, public readonly code?: string) {
    super(message);
    this.name = 'AuthError';
  }
}

type Result<T> = { data: T | null; error: { message?: string; code?: string } | null };

function unwrap<T>({ data, error }: Result<T>): T {
  if (error) throw new AuthError(error.message || 'The request failed', error.code);
  return data as T;
}

/** Sign in with email and password (spec 0027). Resolves to the user's id. */
export async function login(email: string, password: string): Promise<string> {
  const data = unwrap(await authClient.signIn.email({ email, password }));
  return data.user.id;
}

/** Start Google or GitHub sign in. The browser leaves the page. */
export async function loginWith(provider: 'google' | 'github', next: string) {
  unwrap(await authClient.signIn.social({ provider, callbackURL: next, errorCallbackURL: '/login' }));
}

export async function signUp(name: string, email: string, password: string) {
  unwrap(await authClient.signUp.email({ name, email, password, callbackURL: '/verify-email' }));
}

export async function resendVerification(email: string) {
  unwrap(await authClient.sendVerificationEmail({ email, callbackURL: '/verify-email' }));
}

export async function requestPasswordReset(email: string) {
  unwrap(await authClient.requestPasswordReset({ email, redirectTo: '/reset-password' }));
}

export async function resetPassword(token: string, newPassword: string) {
  unwrap(await authClient.resetPassword({ token, newPassword }));
}

export async function logout() {
  unwrap(await authClient.signOut());
}

/** Refused with the reason when the user may not do `permission` ("Module.action") in the project. */
export function authorize(projectId: string, permission: string) {
  const [module, action] = permission.split('.');
  return api<{ project_id: string }>(
    `/api/v1/auth/authorize?${new URLSearchParams({ module, action, project_id: projectId })}`,
  );
}
