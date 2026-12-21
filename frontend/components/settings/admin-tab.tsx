'use client';

import { useRouter } from 'next/navigation';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { HardDriveIcon, RefreshCwIcon, TriangleAlertIcon } from 'lucide-react';
import { toast } from 'sonner';
import { Confirm } from '@/components/confirm';
import { LoadError, PageLoading } from '@/components/page';
import { useMe } from '@/components/shell/providers';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Spinner } from '@/components/ui/spinner';
import { getStorageStatus, resetDemoData } from '@/lib/api/settings';
import { can } from '@/lib/permissions';
import { keys } from '@/lib/query';
import { STORAGE_PLACE, lastCleanup, storageSummary } from '@/lib/settings';
import { LAST_PROJECT, writeStored } from '@/lib/stored';
import { cn } from '@/lib/utils';

// Opens with Settings.edit or the Admin role (see SETTINGS_TABS). Each card
// checks its own need, and FastAPI checks every request.
export function AdminTab() {
  const me = useMe();
  return (
    <div className="flex flex-col gap-6">
      <p className="text-muted-foreground">Upkeep of the whole workspace.</p>
      {can(me, 'Admin') && <StorageCard />}
      {can(me, 'Settings.edit') && <DangerZone />}
    </div>
  );
}

const meterTone = { ok: 'bg-success', warn: 'bg-warning', full: 'bg-destructive' } as const;

// Spec 0026, AC-19: Admin and Superadmin only.
function StorageCard() {
  const status = useQuery({ queryKey: keys.storageStatus, queryFn: getStorageStatus });
  const data = status.data;
  const summary = data && storageSummary(data);

  return (
    <Card>
      <CardHeader className="flex flex-row flex-wrap items-start justify-between gap-3">
        <div className="flex flex-col gap-1">
          <CardTitle><h2 className="flex items-center gap-2"><HardDriveIcon aria-hidden className="size-5 text-muted-foreground" />Storage</h2></CardTitle>
          <CardDescription>
            Run files (screenshots, videos, traces, reports, and visual and accessibility images) are deleted after 7 days, or earlier
            when space runs out. Approved visual baselines in use are kept.
          </CardDescription>
        </div>
        <Button variant="outline" onClick={() => void status.refetch()} disabled={status.isFetching}>
          {status.isFetching ? <Spinner data-icon="inline-start" /> : <RefreshCwIcon data-icon="inline-start" />}Refresh
        </Button>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        {status.error && <LoadError what="The storage details" error={status.error} onRetry={() => void status.refetch()} />}
        {!status.error && !data && <PageLoading />}
        {data && summary && (
          <>
            <div className="flex flex-col gap-2">
              <div
                role="meter" aria-label="Storage used" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(summary.percent)}
                className="relative h-2.5 overflow-hidden rounded-full bg-muted"
              >
                <div className={cn('absolute inset-y-0 left-0', meterTone[summary.tone])} style={{ width: `${summary.percent}%` }} />
              </div>
              <p className="text-sm text-muted-foreground">
                {summary.used} used ({summary.label}). Above 90% the oldest files are deleted early.
              </p>
            </div>
            <dl className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
              <Fact term="Files" value={STORAGE_PLACE[data.provider] ?? data.provider} />
              <Fact term="Database" value={STORAGE_PLACE[data.database] ?? data.database} />
              <Fact term="Waiting to upload" value={String(data.pending)} />
              <Fact term="Failing to upload" value={String(data.failed)} alert={data.failed > 0} />
            </dl>
            <div className="flex flex-col gap-1">
              <p className="text-xs font-medium tracking-wide text-muted-foreground uppercase">Last cleanup</p>
              <p className={cn('text-sm', data.last_cleanup_error && 'text-destructive')}>{lastCleanup(data)}</p>
            </div>
          </>
        )}
      </CardContent>
    </Card>
  );
}

function Fact({ term, value, alert }: { term: string; value: string; alert?: boolean }) {
  return (
    <div className="flex flex-col gap-1">
      <dt className="text-xs font-medium tracking-wide text-muted-foreground uppercase">{term}</dt>
      <dd className={cn('font-mono text-xl font-semibold', alert && 'text-destructive')}>{value}</dd>
    </div>
  );
}

function DangerZone() {
  const router = useRouter();
  const client = useQueryClient();
  const reset = useMutation({
    mutationFn: resetDemoData,
    onSuccess: () => {
      toast.success('Demo data reset');
      // The last project may be gone. The start page picks where to go.
      writeStored(LAST_PROJECT, null);
      // Every cached project record may be gone. The signed in user is the same.
      client.removeQueries({ predicate: ({ queryKey }) => queryKey[0] !== 'me' });
      router.push('/');
    },
  });

  return (
    <Card edge="destructive">
      <CardHeader>
        <CardTitle><h2 className="flex items-center gap-2"><TriangleAlertIcon aria-hidden className="size-5 text-destructive" />Danger zone</h2></CardTitle>
        <CardDescription>
          Resetting demo data deletes the sample projects (BANK, BANKsdcx, Vehicle Insurance, and the others) and cleans up executions,
          reports, and screenshots that no project uses. Users, roles, settings, audit logs, and approved visual baselines stay.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <Confirm
          title="Reset demo data?"
          description="The demo projects are deleted, with their executions, reports, and screenshots. This cannot be undone."
          action="Reset demo data"
          isPending={reset.isPending}
          onConfirm={() => reset.mutate()}
          trigger={<Button variant="destructive" disabled={reset.isPending}>{reset.isPending && <Spinner data-icon="inline-start" />}Reset demo data</Button>}
        />
      </CardContent>
    </Card>
  );
}
