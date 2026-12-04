import { useParams, usePathname } from 'next/navigation';
import { useQuery } from '@tanstack/react-query';
import { type Project, type Release, type TestCycle, listCycles, listProjects, listReleases } from '@/lib/api/projects';
import { keys } from '@/lib/query';
import { routes } from '@/lib/routes';
import { LAST_PROJECT, useStored } from '@/lib/stored';

export const useProjects = () => useQuery({ queryKey: keys.projects, queryFn: listProjects });

/**
 * The project the menu and the top bar work with: the one in the address. Pages
 * without one, such as the settings, keep the last project. The dashboard of all
 * projects has none.
 */
export function useMenuProject(): Project | null {
  const { projectId } = useParams<{ projectId?: string }>();
  const isAllProjects = usePathname() === routes.allProjectsDashboard();
  const [last] = useStored(LAST_PROJECT);
  const { data: projects } = useProjects();
  const id = projectId ?? (isAllProjects ? null : last);
  return projects?.find((project) => project.id === id) ?? null;
}

export interface ReleaseChoice {
  isLoading: boolean;
  error: Error | null;
  releases: Release[];
  release: Release | null;
  chooseRelease: (id: string) => void;
  cycles: TestCycle[];
  cycle: TestCycle | null;
  chooseCycle: (id: string) => void;
}

/** The chosen release and cycle of a project, remembered per project. The first one counts until you choose. */
export function useReleaseChoice(projectId: string): ReleaseChoice {
  const [releaseId, chooseRelease] = useStored(`release:${projectId}`);
  const [cycleId, chooseCycle] = useStored(`cycle:${projectId}`);

  const releases = useQuery({ queryKey: keys.releases(projectId), queryFn: () => listReleases(projectId) });
  const release = releases.data?.find(({ id }) => id === releaseId) ?? releases.data?.[0] ?? null;
  const cycles = useQuery({
    queryKey: keys.cycles(projectId, release?.id ?? null),
    queryFn: () => listCycles(release!.id),
    enabled: release !== null,
  });

  return {
    isLoading: releases.isPending,
    error: releases.data ? null : releases.error,
    releases: releases.data ?? [],
    release,
    chooseRelease,
    cycles: cycles.data ?? [],
    cycle: cycles.data?.find(({ id }) => id === cycleId) ?? cycles.data?.[0] ?? null,
    chooseCycle,
  };
}
