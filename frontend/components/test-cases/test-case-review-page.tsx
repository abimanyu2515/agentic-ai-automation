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
import { listTestCases } from '@/lib/api/test-cases';
import { keys } from '@/lib/query';
import { routes } from '@/lib/routes';
import { isAwaitingReview, ofApprovedScenarios } from '@/lib/test-cases';
import { cn } from '@/lib/utils';
import { TestCaseList } from './test-case-list';

/** Every test case of an approved scenario that waits for a decision (AC-13). The release does not matter here. */
export function TestCaseReviewPage({ projectId }: { projectId: string }) {
  const router = useRouter();
  const filterId = useSearchParams().get('requirement');
  const requirements = useQuery({ queryKey: keys.requirements(projectId), queryFn: () => listRequirements(projectId) });
  const scenarios = useQuery({ queryKey: keys.scenarios(projectId), queryFn: () => listScenarios(projectId) });
  const testCases = useQuery({ queryKey: keys.testCases(projectId), queryFn: () => listTestCases(projectId) });

  const chosen = requirements.data?.find(({ id }) => id === filterId) ?? null;
  useChatItem(requirementItem(chosen));
  const ofChosen = scenarios.data?.filter(({ requirement_id }) => !chosen || requirement_id === chosen.id) ?? [];
  const waiting = scenarios.data ? ofApprovedScenarios(testCases.data ?? [], scenarios.data).filter(isAwaitingReview) : [];
  const shown = ofApprovedScenarios(waiting, ofChosen);
  const filterBy = (requirement?: string) => router.replace(routes.testCaseReview(projectId, { requirement }), { scroll: false });
  const queries = [requirements, scenarios, testCases];
  const failed = queries.find(({ data, error }) => !data && error);

  return (
    <div className="flex flex-col gap-6">
      <PageHeader title="Test case review" description="Test cases of every requirement that wait for a decision. Scripts are written for approved ones.">
        <Link href={routes.testCases(projectId)} className={cn(buttonVariants({ variant: 'outline' }))}>All test cases</Link>
      </PageHeader>

      {failed && <LoadError what="The review queue" error={failed.error!} onRetry={() => queries.forEach((query) => void query.refetch())} />}
      {!failed && queries.some(({ isPending }) => isPending) && <PageLoading />}
      {requirements.data && scenarios.data && testCases.data && (
        <>
          <div className="flex flex-wrap items-center gap-2">
            <RequirementPicker
              requirements={requirements.data} chosen={chosen} onChoose={({ id }) => filterBy(id)} placeholder="All requirements"
            />
            {chosen && <Button variant="ghost" onClick={() => filterBy()}>Show all requirements</Button>}
          </div>
          <TestCaseList
            key={chosen?.id ?? 'all'}
            projectId={projectId}
            testCases={shown}
            scenarios={scenarios.data}
            requirements={requirements.data}
            isQueue
            empty={(
              <Empty className="border">
                <EmptyHeader>
                  <EmptyMedia variant="icon"><ListChecksIcon /></EmptyMedia>
                  <EmptyTitle><h2>Nothing waits for a decision</h2></EmptyTitle>
                  <EmptyDescription>
                    {waiting.length ? `${waiting.length} more in other requirements.` : 'New test cases appear here once the agents score them.'}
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
