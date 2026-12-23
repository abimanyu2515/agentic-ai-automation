// Server side only. Tells Admins and Superadmins who have the app open that a
// new account is waiting for approval. The events are process local, like the
// execution queue, so the Next.js bundles share one set of listeners.
import { randomUUID } from 'node:crypto';

export interface SignupNotification {
  id: string;
  name: string | null;
  email: string;
  createdAt: string;
}

type Listener = (notification: SignupNotification) => void;
type Shared = typeof globalThis & { __signupNotifications?: Set<Listener> };

const listeners = ((globalThis as Shared).__signupNotifications ??= new Set<Listener>());

function isoDate(value: string | Date | null | undefined): string {
  if (value instanceof Date && !Number.isNaN(value.getTime())) return value.toISOString();
  if (typeof value === 'string') {
    const parsed = new Date(value);
    if (!Number.isNaN(parsed.getTime())) return parsed.toISOString();
  }
  return new Date().toISOString();
}

/** Only the applicant's name, email, and time leave this function. No tokens or roles. */
export function publishSignupNotification(input: {
  name?: string | null;
  email: string;
  createdAt?: string | Date | null;
}): SignupNotification {
  const notification: SignupNotification = {
    id: randomUUID(),
    name: input.name ?? null,
    email: input.email,
    createdAt: isoDate(input.createdAt),
  };
  for (const listener of [...listeners]) {
    try {
      listener(notification);
    } catch (error) {
      console.error('[Signup notifications] A listener failed:', error instanceof Error ? error.name : 'Error');
    }
  }
  return notification;
}

export function subscribeSignupNotifications(listener: Listener): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}
