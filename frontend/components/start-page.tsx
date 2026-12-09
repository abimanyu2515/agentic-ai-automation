'use client';

import { useEffect } from 'react';
import { useRouter } from 'next/navigation';
import { PageLoading } from '@/components/page';
import { useMe } from '@/components/shell/providers';
import { authorize } from '@/lib/api/auth';
import { can } from '@/lib/permissions';
import { fromOldHash, routes } from '@/lib/routes';
import { LAST_PROJECT, readStored } from '@/lib/stored';

/** Rules 2 and 3 of *Start page rules* (spec 0014). The server never sees the hash. */
export function StartPage() {
  const router = useRouter();
  const me = useMe();
  const isAdmin = can(me, 'Admin');

  useEffect(() => {
    let isOver = false;
    const find = async () => {
      const last = readStored(LAST_PROJECT);
      const fromHash = fromOldHash(window.location.hash, last);
      if (fromHash) return fromHash;
      if (isAdmin) return routes.allProjectsDashboard();
      if (!last) return routes.projects();
      return authorize(last, 'Dashboard.view').then(() => routes.dashboard(last), () => routes.projects());
    };
    void find().then((address) => {
      if (!isOver) router.replace(address);
    });
    return () => {
      isOver = true;
    };
  }, [isAdmin, router]);

  return <PageLoading />;
}
