'use client';

import Link from 'next/link';
import { useQuery } from '@tanstack/react-query';
import { ClipboardListIcon, FileTextIcon } from 'lucide-react';
import { AgentActivity } from '@/components/agent-activity';
import { LoadError, PageHeader, PageLoading } from '@/components/page';
import { RequirementPicker } from '@/components/requirements/requirement-picker';
import { useCan } from '@/components/shell/providers';
import { buttonVariants } from '@/components/ui/button';
import { Empty, EmptyContent, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from '@/components/ui/empty';
import { listScenarios } from '@/lib/api/scenarios';
import { listTestCases } from '@/lib/api/test-cases';
import { keys } from '@/lib/query';
import { routes } from '@/lib/routes';
import { generationState, isAwaitingReview, ofApprovedScenarios } from '@/lib/test-cases';
import { requirementItem, useChatItem } from '@/lib/chat-context';
import { useRequirementChoice } from '@/lib/use-requirement';
import { cn } from '@/lib/utils';
import { GenerateTestCases, testCaseArea } from './generate-test-cases';
import { PromoteSelected } from './golden-cases';
import { GoldenDatasetPanel, GoldenProblem, useGolden } from './golden-dataset';
import { RunSelected, ScriptCheck } from './script-tools';
import { TestCaseList } from './test-case-list';

export function TestCasesPage({ projectId }: { projectId: string }) {
  const canCreate = useCan('TestCases.create');
  const canReview = useCan('TestCases.edit');
  const { isPending, error, retry, choices, requirement, choose } = useRequirementChoice(projectId);
  // With no row open, a chat message is about this requirement.
  useChatItem(requirementItem(requirement));
  const scenarios = useQuery({ queryKey: keys.scenarios(projectId), queryFn: () => listScenarios(projectId) });
  const testCases = useQuery({ queryKey: keys.testCases(projectId), queryFn: () => listTestCases(projectId) });

  const all = testCases.data ?? [];
  const ofRequirement = scenarios.data?.filter(({ requirement_id }) => requirement_id === requirement?.id) ?? [];
  const shown = ofApprovedScenarios(all, ofRequirement);
  const approved = shown.filter(({ evaluation_status: status }) => status === 'approved');
  const waiting = scenarios.data ? ofApprovedScenarios(all, scenarios.data).filter(isAwaitingReview).length : 0;
  const failed = [scenarios, testCases].find(({ data, error: failure }) => !data && failure);
  const golden = useGolden(projectId);

  return (
    <div className="flex flex-col gap-6">
      <PageHeader title="Test cases" description="Steps and expected results, written from approved scenarios and scored by the agents.">
        {canCreate && (
          <Link href={routes.testData(projectId, { requirement: requirement?.id })} className={cn(buttonVariants({ variant: 'outline' }))}>
            TestDataAgent
          </Link>
        )}
        {canReview && (
          <Link href={routes.testCaseReview(projectId)} className={cn(buttonVariants({ variant: 'outline' }))}>Review queue ({waiting})</Link>
        )}
      </PageHeader>

      <GoldenDatasetPanel projectId={projectId} />
      {error && <LoadError what="The requirements" error={error} onRetry={retry} />}
      {!error && isPending && <PageLoading />}
      {!error && !isPending && !requirement && (
        <Empty className="border">
          <EmptyHeader>
            <EmptyMedia variant="icon"><FileTextIcon /></EmptyMedia>
            <EmptyTitle><h2>No requirements in this release</h2></EmptyTitle>
            <EmptyDescription>Test cases are written from the approved scenarios of a requirement.</EmptyDescription>
          </EmptyHeader>
          <EmptyContent><Link href={routes.requirements(projectId)} className={cn(buttonVariants())}>Open requirements</Link></EmptyContent>
        </Empty>
      )}
      {requirement && (
        <>
          <div className="flex flex-wrap items-start justify-between gap-4">
            <RequirementPicker requirements={choices} chosen={requirement} onChoose={choose} placeholder="Choose a requirement" />
            {canCreate && scenarios.data && testCases.data && (
              <GenerateTestCases
                key={requirement.id} projectId={projectId} requirement={requirement} state={generationState(ofRequirement, shown)}
              />
            )}
          </div>
          <AgentActivity projectId={projectId} area={testCaseArea(requirement.id)} />
          {!failed && (scenarios.isPending || testCases.isPending) && <PageLoading />}
          {failed && (
            <LoadError
              what="The test cases" error={failed.error!}
              onRetry={() => { void scenarios.refetch(); void testCases.refetch(); }}
            />
          )}
          {scenarios.data && testCases.data && (
            <>
              {golden.problem && <GoldenProblem problem={golden.problem} />}
              <TestCaseList
                key={requirement.id}
                projectId={projectId}
                testCases={shown}
                scenarios={scenarios.data}
                requirements={choices}
                golden={golden.comparison}
                actions={(selectedIds) => (
                  <>
                    <PromoteSelected projectId={projectId} selectedIds={selectedIds} />
                    <RunSelected projectId={projectId} requirementId={requirement.id} selectedIds={selectedIds} />
                  </>
                )}
                empty={(
                  <Empty className="border">
                    <EmptyHeader>
                      <EmptyMedia variant="icon"><ClipboardListIcon /></EmptyMedia>
                      <EmptyTitle><h2>No test cases</h2></EmptyTitle>
                      <EmptyDescription>
                        {ofRequirement.some(({ approved: isApproved }) => isApproved)
                          ? 'Generate them from the approved scenarios above.'
                          : 'Approve a scenario of this requirement first.'}
                      </EmptyDescription>
                    </EmptyHeader>
                    {!ofRequirement.some(({ approved: isApproved }) => isApproved) && (
                      <EmptyContent>
                        <Link href={routes.scenarios(projectId, { requirement: requirement.id })} className={cn(buttonVariants())}>
                          Open scenarios
                        </Link>
                      </EmptyContent>
                    )}
                  </Empty>
                )}
              />
              {approved.length > 0 && (
                <ScriptCheck projectId={projectId} requirementId={requirement.id} approved={approved} testCases={all} />
              )}
            </>
          )}
        </>
      )}
    </div>
  );
}
