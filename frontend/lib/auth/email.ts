// Server side only (spec 0027). Auth emails go to FastAPI's SMTP settings.
// Sign in links and sign up decisions therefore use the same mail server as
// the healing digest, and this file never holds an email provider key.
import { WORKSPACE_SECRET_HEADER, backendUrl, workspaceSecretHeaders } from '@/lib/server/backend';

const TIMEOUT_MS = 15_000;
const SECRET_HEADER = WORKSPACE_SECRET_HEADER;

function fallback(subject: string, link: string | undefined, reason: string): void {
  // Local development without SMTP: the link goes to this server's own console.
  // Never log recipients, keys, or links in production.
  if (process.env.NODE_ENV !== 'production' && link) {
    console.warn(`[auth] Email not sent (${reason}). ${subject}: ${link}`);
  } else {
    console.warn(`[auth] Email not sent (${reason}): ${subject}`);
  }
}

/** Never awaited by Better Auth's callbacks, so a slow send can't reveal whether an account exists. */
export async function sendEmail(to: string | string[], subject: string, text: string, link?: string): Promise<void> {
  if (!workspaceSecretHeaders()[SECRET_HEADER]) {
    fallback(subject, link, 'workspace secret is not set');
    return;
  }
  const recipients = Array.isArray(to) ? to : [to];
  let response: Response;
  try {
    response = await fetch(`${backendUrl()}/api/v1/internal/email`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...workspaceSecretHeaders() },
      body: JSON.stringify({ to: recipients, subject, text }),
      cache: 'no-store',
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
  } catch (error) {
    const name = error instanceof Error ? error.name : 'Error';
    fallback(subject, link, `backend unreachable (${name})`);
    return;
  }
  if (response.ok) return;
  if (response.status === 503) {
    fallback(subject, link, 'SMTP is not configured');
    return;
  }
  // The status and subject only: never the address, the link, or the message.
  console.error(`[auth] Email not sent (${subject}): HTTP ${response.status}`);
}

const greeting = (name: string | null | undefined) => `Hello${name ? ` ${name}` : ''},`;

export const emails = {
  verify: (name: string, url: string) => [
    'Confirm your email address',
    `${greeting(name)}\n\nConfirm your email address with this link:\n${url}\n\n` +
      'After that, an administrator still has to approve your account before you can sign in.\n',
  ] as const,
  reset: (name: string, url: string) => [
    'Reset your password',
    `${greeting(name)}\n\nSomeone asked to reset your password. Choose a new one here:\n${url}\n\n` +
      'If it was not you, ignore this email. Your password stays as it is.\n',
  ] as const,
  newRequest: (applicant: { name: string; email: string }, url: string) => [
    'New sign up request',
    `${applicant.name} (${applicant.email}) asked for an account.\n\nApprove or reject the request here:\n${url}\n`,
  ] as const,
};
