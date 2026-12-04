'use client';

import { useEffect, useState } from 'react';
import { onSession, refreshLogin } from '@/lib/api/client';
import { routes } from '@/lib/routes';

const REFRESH_MS = 10 * 60 * 1000;

/**
 * Keeps the login fresh for images, video, and streams, which cannot refresh it
 * themselves (the token lasts 15 minutes), and says so when the login ended.
 * The sign in dialog of spec 0014, task 5 replaces the notice.
 */
export function SessionKeeper() {
  const [isSignedOut, setIsSignedOut] = useState(false);

  useEffect(() => onSession((state) => setIsSignedOut(state === 'signed-out')), []);

  useEffect(() => {
    const refreshIfVisible = () => {
      if (document.visibilityState === 'visible') void refreshLogin();
    };
    const timer = setInterval(refreshIfVisible, REFRESH_MS);
    document.addEventListener('visibilitychange', refreshIfVisible);
    return () => {
      clearInterval(timer);
      document.removeEventListener('visibilitychange', refreshIfVisible);
    };
  }, []);

  if (!isSignedOut) return null;
  return (
    <div role="alert" className="sticky top-0 z-40 border-b border-border bg-card p-3 text-center text-sm text-foreground">
      Your login ended. <a href={routes.login()} target="_blank" className="font-medium underline">Sign in in a new tab</a>,
      then come back. What you typed here stays.
    </div>
  );
}
