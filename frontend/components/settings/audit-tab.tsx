'use client';

import { useQuery } from '@tanstack/react-query';
import { RefreshCwIcon } from 'lucide-react';
import { LoadError, PageLoading } from '@/components/page';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Spinner } from '@/components/ui/spinner';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { listAuditLogs } from '@/lib/api/settings';
import { keys } from '@/lib/query';
import { auditChanges, auditProject, auditTone } from '@/lib/settings';
import { useProjects } from '@/lib/use-project';

export function AuditTab() {
  const logs = useQuery({ queryKey: keys.auditLogs, queryFn: listAuditLogs });
  const projects = useProjects();

  return (
    <div className="flex flex-col gap-6">
      <p className="text-muted-foreground">Who changed what, and when: sign ins, created and changed records, and permission changes.</p>
      <Card>
        <CardHeader className="flex flex-row flex-wrap items-start justify-between gap-3">
          <div className="flex flex-col gap-1">
            <CardTitle><h2>Operation logs</h2></CardTitle>
            <CardDescription>The latest 100 entries, newest first.</CardDescription>
          </div>
          <Button variant="outline" onClick={() => void logs.refetch()} disabled={logs.isFetching}>
            {logs.isFetching ? <Spinner data-icon="inline-start" /> : <RefreshCwIcon data-icon="inline-start" />}Refresh
          </Button>
        </CardHeader>
        <CardContent>
          {logs.error && <LoadError what="The audit logs" error={logs.error} onRetry={() => void logs.refetch()} />}
          {!logs.error && !logs.data && <PageLoading />}
          {logs.data?.length === 0 && <p className="text-muted-foreground">Nothing recorded yet.</p>}
          {!!logs.data?.length && (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Time</TableHead>
                  <TableHead>User</TableHead>
                  <TableHead>Project</TableHead>
                  <TableHead>Module</TableHead>
                  <TableHead>Action</TableHead>
                  <TableHead>Changes</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {logs.data.map((log) => (
                  <TableRow key={log.id}>
                    <TableCell className="font-mono text-xs whitespace-nowrap">{new Date(log.timestamp).toLocaleString()}</TableCell>
                    <TableCell className="break-all">{log.user_email}</TableCell>
                    <TableCell>{auditProject(log.project_id, projects.data ?? [])}</TableCell>
                    <TableCell><Badge variant="outline">{log.module}</Badge></TableCell>
                    <TableCell><Badge variant={auditTone(log.action)}>{log.action}</Badge></TableCell>
                    <TableCell className="max-w-96 font-mono text-xs break-all whitespace-normal">{auditChanges(log.field_changes)}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
