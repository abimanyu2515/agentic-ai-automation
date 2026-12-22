'use client';

import { useEffect, useRef, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { LoginForm } from '@/components/login-form';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import type { Me } from '@/lib/api/auth';
import { onSession, refreshLogin } from '@/lib/api/client';
import { keys } from '@/lib/query';
import { announceSession, onSessionNews } from '@/lib/session-channel';

const REFRESH_MS = 10 * 60 * 1000;

/**
 * Keeps the Better Auth session in use, so it is extended for images, video, and
 * streams too (spec 0027: a session lasts 7 days and is extended once a day while
 * in use). When the login ended, it asks for it in a dialog over the page, so what
 * the user typed stays (spec 0014, AC-6).
 */
export function SessionKeeper() {
  const client = useQueryClient();
  const [isSignedOut, setIsSignedOut] = useState(false);
  const userId = useRef<string | null>(null);

  /** The cookie may belong to another user now. Nothing of this one may stay on the page. */
  const accept = (id: string) => {
    if (userId.current && userId.current !== id) {
      window.location.reload();
      return;
    }
    userId.current = id;
    setIsSignedOut((wasSignedOut) => {
      if (wasSignedOut) queueMicrotask(() => void client.invalidateQueries());
      return false;
    });
  };
  const acceptRef = useRef(accept);
  acceptRef.current = accept;

  useEffect(() => {
    const me = client.getQueryData<Me>(keys.me);
    if (me) userId.current = me.id;
    const stops = [
      client.getQueryCache().subscribe((event) => {
        if (event.type !== 'updated' || event.action.type !== 'success' || event.query.queryKey[0] !== keys.me[0]) return;
        acceptRef.current((event.query.state.data as Me).id);
      }),
      onSession((state) => {
        if (state === 'signed-out') setIsSignedOut(true);
        // Refreshed, but by whom? The answer of /auth/me says, and closes the dialog.
        else void client.invalidateQueries({ queryKey: keys.me });
      }),
      onSessionNews((news) => (news.type === 'signed-out' ? setIsSignedOut(true) : acceptRef.current(news.userId))),
    ];
    return () => stops.forEach((stop) => stop());
  }, [client]);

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

  return (
    // It stays until someone signs in.
    <Dialog open={isSignedOut} onOpenChange={() => {}}>
      <DialogContent showCloseButton={false}>
        <DialogHeader>
          <DialogTitle>Sign in again</DialogTitle>
          <DialogDescription>Your login ended. What you typed on this page stays when you sign in as the same user.</DialogDescription>
        </DialogHeader>
        <LoginForm
          onDone={(userId) => {
            announceSession({ type: 'signed-in', userId });
            accept(userId);
          }}
        />
      </DialogContent>
    </Dialog>
  );
}
