'use client';

import { useEffect } from 'react';
import { useRouter } from 'next/navigation';
import { useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { subscribeSignupNotifications } from '@/lib/api/notifications';
import { keys } from '@/lib/query';

/** Mounted in the shell for an Admin or Superadmin, while the app is open. */
export function SignupNotifications() {
  const router = useRouter();
  const client = useQueryClient();

  useEffect(() => {
    const stream = subscribeSignupNotifications((request) => {
      toast('New sign up request', {
        description: `${request.name || 'Someone'} (${request.email}) is waiting for approval.`,
        action: { label: 'Review', onClick: () => router.push('/settings/users') },
      });
      void client.invalidateQueries({ queryKey: keys.pendingUsers });
      void client.invalidateQueries({ queryKey: keys.users });
    });
    return () => stream.close();
  }, [client, router]);

  return null;
}
