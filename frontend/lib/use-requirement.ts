import { useEffect, useRef } from 'react';
import { usePathname, useRouter, useSearchParams } from 'next/navigation';
import { useQuery } from '@tanstack/react-query';
import { type Requirement, listRequirements } from '@/lib/api/requirements';
import { keys } from '@/lib/query';
import { useReleaseChoice } from '@/lib/use-project';

/**
 * The requirement a page works with, from `?requirement=`. Without one it is the
 * first of the chosen release. A link to a requirement of another release works
 * until you choose a release.
 */
export function useRequirementChoice(projectId: string) {
  const router = useRouter();
  const pathname = usePathname();
  const chosenId = useSearchParams().get('requirement');
  const { release, isLoading } = useReleaseChoice(projectId);
  const requirements = useQuery({ queryKey: keys.requirements(projectId), queryFn: () => listRequirements(projectId) });

  const releaseId = release?.id ?? null;
  const lastReleaseId = useRef(releaseId);
  useEffect(() => {
    if (lastReleaseId.current && lastReleaseId.current !== releaseId) router.replace(pathname);
    lastReleaseId.current = releaseId;
  }, [releaseId, pathname, router]);

  const all = requirements.data ?? [];
  const ofRelease = release ? all.filter(({ release_id }) => release_id === release.id) : all;
  const chosen = all.find(({ id }) => id === chosenId) ?? null;

  return {
    isPending: requirements.isPending || isLoading,
    error: requirements.data ? null : requirements.error,
    retry: () => void requirements.refetch(),
    choices: chosen && !ofRelease.includes(chosen) ? [chosen, ...ofRelease] : ofRelease,
    requirement: chosen ?? ofRelease[0] ?? null,
    choose: ({ id }: Requirement) => router.push(`${pathname}?${new URLSearchParams({ requirement: id })}`, { scroll: false }),
  };
}
