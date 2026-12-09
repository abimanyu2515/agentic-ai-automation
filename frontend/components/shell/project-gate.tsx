'use client';

import { type ReactNode, useEffect } from 'react';
import { usePathname } from 'next/navigation';
import { useQuery } from '@tanstack/react-query';
import { LoadError, PageLoading } from '@/components/page';
import { authorize } from '@/lib/api/auth';
import { ApiError } from '@/lib/api/client';
import { getProject } from '@/lib/api/projects';
import { can, pageNeeds } from '@/lib/permissions';
import { keys } from '@/lib/query';
import { LAST_PROJECT, writeStored } from '@/lib/stored';
import { NoAccess } from './no-access';
import { NotFoundPage } from './not-found-page';
import { useMe } from './providers';

const hasStatus = (error: Error | null, ...statuses: number[]) => error instanceof ApiError && statuses.includes(error.status);

/** Opens the pages of one project, when it exists and the user may see this page of it (AC-12). */
export function ProjectGate({ projectId, children }: { projectId: string; children: ReactNode }) {
  const me = useMe();
  const need = pageNeeds(usePathname());
  // FastAPI has no permission for a page that is for a role.
  const isRolePage = need === 'Superadmin' || need === 'Admin';
  const permission = isRolePage ? null : need;

  const project = useQuery({ queryKey: keys.project(projectId), queryFn: () => getProject(projectId) });
  const access = useQuery({
    queryKey: keys.access(projectId, permission),
    queryFn: () => authorize(projectId, permission!),
    enabled: permission !== null,
    staleTime: 60_000,
  });
  const isOpen = Boolean(project.data) && (permission === null || Boolean(access.data));

  useEffect(() => {
    if (isOpen) writeStored(LAST_PROJECT, projectId);
  }, [isOpen, projectId]);

  // An address with a broken ID is a 422.
  if (!project.data && hasStatus(project.error, 404, 422)) {
    return <NotFoundPage title="Project not found" text="It may have been deleted, or the link is wrong." />;
  }
  if (isRolePage && !can(me, need)) return <NoAccess reason={`This page is for the role ${need}.`} />;
  if (isOpen) return children;
  if (hasStatus(access.error, 403)) return <NoAccess reason={access.error!.message} />;
  const error = project.error ?? access.error;
  if (error) {
    return <LoadError what="The project" error={error} onRetry={() => { void project.refetch(); if (permission) void access.refetch(); }} />;
  }
  return <PageLoading />;
}
