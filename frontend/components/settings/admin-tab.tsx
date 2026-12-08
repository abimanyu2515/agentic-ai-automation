'use client';

import { useRouter } from 'next/navigation';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { TriangleAlertIcon } from 'lucide-react';
import { toast } from 'sonner';
import { Confirm } from '@/components/confirm';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Spinner } from '@/components/ui/spinner';
import { resetDemoData } from '@/lib/api/settings';
import { LAST_PROJECT, writeStored } from '@/lib/stored';

// Only shown with Settings.edit (see SETTINGS_TABS).
export function AdminTab() {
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
    <div className="flex flex-col gap-6">
      <p className="text-muted-foreground">Upkeep of the whole workspace.</p>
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
    </div>
  );
}
