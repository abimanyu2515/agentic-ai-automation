'use client';

import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { requirementItem, useChatItem } from '@/lib/chat-context';
import { useQuery } from '@tanstack/react-query';
import { ListChecksIcon } from 'lucide-react';
import { LoadError, PageHeader, PageLoading } from '@/components/page';
import { RequirementPicker } from '@/components/requirements/requirement-picker';
import { Button, buttonVariants } from '@/components/ui/button';
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from '@/components/ui/empty';
import { listRequirements } from '@/lib/api/requirements';
import { listScenarios } from '@/lib/api/scenarios';
import { keys } from '@/lib/query';
import { routes } from '@/lib/routes';
import { isWaiting } from '@/lib/scenarios';
import { cn } from '@/lib/utils';
import { ScenarioList } from './scenario-list';

/** Every scenario of the project that waits for a decision (AC-13). The release does not matter here. */
export function ScenarioReviewPage({ projectId }: { projectId: string }) {
  const router = useRouter();
  const filterId = useSearchParams().get('requirement');
  const requirements = useQuery({ queryKey: keys.requirements(projectId), queryFn: () => listRequirements(projectId) });
  const scenarios = useQuery({ queryKey: keys.scenarios(projectId), queryFn: () => listScenarios(projectId) });

  const chosen = requirements.data?.find(({ id }) => id === filterId) ?? null;
  useChatItem(requirementItem(chosen));
  const waiting = scenarios.data?.filter(isWaiting) ?? [];
  const shown = chosen ? waiting.filter(({ requirement_id }) => requirement_id === chosen.id) : waiting;
  const filterBy = (requirement?: string) => router.replace(routes.scenarioReview(projectId, { requirement }), { scroll: false });
  const failed = [requirements, scenarios].find(({ data, error }) => !data && error);

  return (
    <div className="flex flex-col gap-6">
      <PageHeader title="Scenario review" description="Scenarios of every requirement that wait for a decision. Test cases are written from approved ones.">
        <Link href={routes.scenarios(projectId)} className={cn(buttonVariants({ variant: 'outline' }))}>All scenarios</Link>
      </PageHeader>

      {failed && (
        <LoadError
          what="The review queue" error={failed.error!}
          onRetry={() => { void requirements.refetch(); void scenarios.refetch(); }}
        />
      )}
      {!failed && (requirements.isPending || scenarios.isPending) && <PageLoading />}
      {requirements.data && scenarios.data && (
        <>
          <div className="flex flex-wrap items-center gap-2">
            <RequirementPicker
              requirements={requirements.data} chosen={chosen} onChoose={({ id }) => filterBy(id)} placeholder="All requirements"
            />
            {chosen && <Button variant="ghost" onClick={() => filterBy()}>Show all requirements</Button>}
          </div>
          <ScenarioList
            key={chosen?.id ?? 'all'}
            projectId={projectId}
            scenarios={shown}
            requirements={requirements.data}
            isQueue
            empty={(
              <Empty className="border">
                <EmptyHeader>
                  <EmptyMedia variant="icon"><ListChecksIcon /></EmptyMedia>
                  <EmptyTitle><h2>Nothing waits for a decision</h2></EmptyTitle>
                  <EmptyDescription>
                    {waiting.length ? `${waiting.length} more in other requirements.` : 'New scenarios appear here as soon as the agents draft them.'}
                  </EmptyDescription>
                </EmptyHeader>
              </Empty>
            )}
          />
        </>
      )}
    </div>
  );
}
