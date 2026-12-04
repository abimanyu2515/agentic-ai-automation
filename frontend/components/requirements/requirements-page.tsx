'use client';

import { useState } from 'react';
import Link from 'next/link';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { EllipsisIcon, FileTextIcon, ListTodoIcon, RefreshCwIcon } from 'lucide-react';
import { toast } from 'sonner';
import { AgentActivity } from '@/components/agent-activity';
import { LoadError, PageHeader, PageLoading } from '@/components/page';
import { useCan } from '@/components/shell/providers';
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog';
import { Badge } from '@/components/ui/badge';
import { Button, buttonVariants } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { DropdownMenu, DropdownMenuContent, DropdownMenuGroup, DropdownMenuItem, DropdownMenuTrigger } from '@/components/ui/dropdown-menu';
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from '@/components/ui/empty';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { withActivity } from '@/lib/activity';
import { type Requirement, generateBacklog, listRequirements, syncToJira } from '@/lib/api/requirements';
import { keys } from '@/lib/query';
import { routes } from '@/lib/routes';
import { useReleaseChoice } from '@/lib/use-project';
import { cn } from '@/lib/utils';
import { ImportCard } from './import-card';

export function RequirementsPage({ projectId }: { projectId: string }) {
  const canCreate = useCan('Requirements.create');
  const { release, isLoading, error: releaseError } = useReleaseChoice(projectId);
  const requirements = useQuery({ queryKey: keys.requirements(projectId), queryFn: () => listRequirements(projectId) });

  const all = requirements.data ?? [];
  // A project without releases shows everything.
  const shown = release ? all.filter((requirement) => requirement.release_id === release.id) : all;
  const elsewhere = all.length - shown.length;

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Requirements"
        description={release ? `What the application should do in ${release.name}.` : 'What the application should do.'}
      />
      {canCreate && <ImportCard projectId={projectId} releaseId={release?.id ?? null} isWaiting={isLoading || Boolean(releaseError)} />}
      <AgentActivity projectId={projectId} area="requirements" />

      {(requirements.isPending || isLoading) && <PageLoading />}
      {!requirements.data && requirements.error && (
        <LoadError what="The requirements" error={requirements.error} onRetry={() => void requirements.refetch()} />
      )}
      {requirements.data && !isLoading && (
        <section aria-label="Requirements" className="flex flex-col gap-3">
          {shown.length ? (
            <RequirementsTable projectId={projectId} requirements={shown} />
          ) : (
            <Empty className="border">
              <EmptyHeader>
                <EmptyMedia variant="icon"><FileTextIcon /></EmptyMedia>
                <EmptyTitle><h2>No requirements</h2></EmptyTitle>
                <EmptyDescription>
                  {canCreate ? 'Import a file or a Jira story above, or create one by hand.' : 'Nobody has added one yet.'}
                </EmptyDescription>
              </EmptyHeader>
            </Empty>
          )}
          {elsewhere > 0 && (
            <p className="text-muted-foreground">
              {elsewhere} more {elsewhere === 1 ? 'requirement is' : 'requirements are'} not in this release.
            </p>
          )}
        </section>
      )}
    </div>
  );
}

function RequirementsTable({ projectId, requirements }: { projectId: string; requirements: Requirement[] }) {
  const canDraft = useCan('Scenarios.create');
  return (
    <Card className="overflow-hidden py-0">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Title</TableHead>
            <TableHead>Description</TableHead>
            <TableHead className="whitespace-normal">Business Domain</TableHead>
            <TableHead className="whitespace-normal">Created Date</TableHead>
            <TableHead><span className="sr-only">Actions</span></TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {requirements.map((requirement) => (
            <TableRow key={requirement.id}>
              <TableCell className="min-w-36 font-medium whitespace-normal">
                <Link href={routes.scenarios(projectId, { requirement: requirement.id })} className="text-primary underline-offset-4 hover:underline">
                  {requirement.title}
                </Link>
              </TableCell>
              <TableCell className="min-w-40 whitespace-normal text-muted-foreground">
                <span className="line-clamp-2" title={requirement.description}>{requirement.description}</span>
              </TableCell>
              <TableCell><Badge variant="outline">{requirement.business_domain}</Badge></TableCell>
              <TableCell>{new Date(requirement.uploaded_at).toLocaleDateString()}</TableCell>
              <TableCell>
                <div className="flex justify-end gap-2">
                  {canDraft && (
                    <Link
                      href={routes.scenarios(projectId, { requirement: requirement.id })}
                      aria-label={`Draft Scenarios for ${requirement.title}`}
                      className={cn(buttonVariants({ variant: 'outline', size: 'sm' }))}
                    >
                      Draft Scenarios
                    </Link>
                  )}
                  <RowMenu projectId={projectId} requirement={requirement} />
                </div>
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </Card>
  );
}

function RowMenu({ projectId, requirement }: { projectId: string; requirement: Requirement }) {
  const client = useQueryClient();
  const canCreate = useCan('Requirements.create');
  const canEdit = useCan('Requirements.edit');
  const [isAsking, setIsAsking] = useState(false);

  const backlog = useMutation({
    mutationFn: () =>
      withActivity({ projectId, area: 'requirements', task: `Generating the backlog of ${requirement.title}` },
        (id) => generateBacklog(projectId, requirement.id, id)),
    onSuccess: (items) => toast.success(`Backlog ready for ${items.length} ${items.length === 1 ? 'scenario' : 'scenarios'}`),
  });
  const sync = useMutation({
    mutationFn: () => syncToJira(projectId, requirement.id),
    onSuccess: () => {
      // FastAPI answers the same way when Jira is not set up, so this does not promise more.
      toast.info(`Jira sync of ${requirement.title} finished`);
      void client.invalidateQueries({ queryKey: keys.requirements(projectId) });
    },
  });
  if (!canCreate && !canEdit) return null;

  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger render={<Button variant="ghost" size="icon-sm" aria-label={`More actions for ${requirement.title}`} />}>
          <EllipsisIcon />
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="w-auto">
          <DropdownMenuGroup>
            {canCreate && (
              <DropdownMenuItem disabled={backlog.isPending} onClick={() => backlog.mutate()}><ListTodoIcon />Generate backlog</DropdownMenuItem>
            )}
            {canEdit && (
              <DropdownMenuItem disabled={sync.isPending} onClick={() => setIsAsking(true)}><RefreshCwIcon />Sync to Jira</DropdownMenuItem>
            )}
          </DropdownMenuGroup>
        </DropdownMenuContent>
      </DropdownMenu>
      <AlertDialog open={isAsking} onOpenChange={setIsAsking}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Sync to Jira?</AlertDialogTitle>
            <AlertDialogDescription>
              Each approved scenario of {requirement.title} gets a Jira story. One that has a story already keeps it.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              onClick={() => {
                setIsAsking(false);
                sync.mutate();
              }}
            >
              Sync to Jira
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  );
}
