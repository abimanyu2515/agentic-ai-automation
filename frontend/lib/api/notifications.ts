// Live sign up requests for Admins and Superadmins (spec 0027). Same reconnect
// rules as a run stream: a new connection checks the login again.
import { openEventStream } from './stream';

export interface SignupNotification {
  id: string;
  name: string | null;
  email: string;
  createdAt: string;
}

function isSignupNotification(value: unknown): value is SignupNotification {
  if (!value || typeof value !== 'object') return false;
  const candidate = value as Record<string, unknown>;
  return (
    typeof candidate.id === 'string'
    && (candidate.name === null || typeof candidate.name === 'string')
    && typeof candidate.email === 'string'
    && typeof candidate.createdAt === 'string'
  );
}

/** Tells the caller about each new sign up request while this page is open. */
export function subscribeSignupNotifications(
  onNotification: (notification: SignupNotification) => void,
): { close: () => void } {
  return openEventStream<SignupNotification>(
    '/api/notifications/stream',
    () => false,
    {
      onMessage: (message) => {
        if (isSignupNotification(message)) onNotification(message);
      },
      onState: () => {},
    },
  );
}
