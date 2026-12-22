// Server side only (spec 0027). Auth emails through Resend. FastAPI sends the
// approve and reject emails with the same RESEND_API_KEY and EMAIL_FROM.
import { Resend } from 'resend';

let client: Resend | null = null;

function resend(): Resend | null {
  const key = process.env.RESEND_API_KEY;
  if (!key || !process.env.EMAIL_FROM) return null;
  client ??= new Resend(key);
  return client;
}

/** Never awaited by Better Auth's callbacks, so a slow send can't reveal whether an account exists. */
export async function sendEmail(to: string | string[], subject: string, text: string, link?: string): Promise<void> {
  const sender = resend();
  if (!sender) {
    // Local development without Resend: the link goes to this server's own console.
    if (process.env.NODE_ENV !== 'production' && link) console.warn(`[auth] Email not configured. ${subject}: ${link}`);
    else console.warn(`[auth] Email not configured, not sent: ${subject}`);
    return;
  }
  const { error } = await sender.emails.send({ from: process.env.EMAIL_FROM!, to, subject, text });
  // The error name only: never the address, the link, or the key.
  if (error) console.error(`[auth] Email not sent (${subject}): ${error.name}`);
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
