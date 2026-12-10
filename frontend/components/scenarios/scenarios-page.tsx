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
import { keys } from '@/lib/query';
import { routes } from '@/lib/routes';
import { isWaiting } from '@/lib/scenarios';
import { requirementItem, useChatItem } from '@/lib/chat-context';
import { useRequirementChoice } from '@/lib/use-requirement';
import { cn } from '@/lib/utils';
import { GenerateScenarios, scenarioArea } from './generate-scenarios';
import { ScenarioList } from './scenario-list';

export function ScenariosPage({ projectId }: { projectId: string }) {
  const canCreate = useCan('Scenarios.create');
  const canReview = useCan('Scenarios.edit');
  const { isPending, error, retry, choices, requirement, choose } = useRequirementChoice(projectId);
  // With no row open, a chat message is about this requirement.
  useChatItem(requirementItem(requirement));
  const scenarios = useQuery({ queryKey: keys.scenarios(projectId), queryFn: () => listScenarios(projectId) });
  const shown = scenarios.data?.filter(({ requirement_id }) => requirement_id === requirement?.id) ?? [];
  const waiting = scenarios.data?.filter(isWaiting).length ?? 0;

  return (
    <div className="flex flex-col gap-6">
      <PageHeader title="Scenarios" description="What to test for each requirement, drafted by the agents and approved by you.">
        {canReview && (
          <Link href={routes.scenarioReview(projectId)} className={cn(buttonVariants({ variant: 'outline' }))}>Review queue ({waiting})</Link>
        )}
      </PageHeader>

      {error && <LoadError what="The requirements" error={error} onRetry={retry} />}
      {!error && isPending && <PageLoading />}
      {!error && !isPending && !requirement && (
        <Empty className="border">
          <EmptyHeader>
            <EmptyMedia variant="icon"><FileTextIcon /></EmptyMedia>
            <EmptyTitle><h2>No requirements in this release</h2></EmptyTitle>
            <EmptyDescription>Scenarios are drafted from a requirement.</EmptyDescription>
          </EmptyHeader>
          <EmptyContent><Link href={routes.requirements(projectId)} className={cn(buttonVariants())}>Open requirements</Link></EmptyContent>
        </Empty>
      )}
      {requirement && (
        <>
          <div className="flex flex-wrap items-center justify-between gap-4">
            <RequirementPicker requirements={choices} chosen={requirement} onChoose={choose} placeholder="Choose a requirement" />
            <div className="ml-auto flex flex-wrap items-start justify-end gap-4">
              {canCreate && scenarios.data && (
                <GenerateScenarios key={requirement.id} projectId={projectId} requirement={requirement} existing={shown.length} />
              )}
              <AgentActivity projectId={projectId} area={scenarioArea(requirement.id)} />
            </div>
          </div>
          {scenarios.isPending && <PageLoading />}
          {!scenarios.data && scenarios.error && (
            <LoadError what="The scenarios" error={scenarios.error} onRetry={() => void scenarios.refetch()} />
          )}
          {scenarios.data && (
            <ScenarioList
              key={requirement.id}
              projectId={projectId}
              scenarios={shown}
              requirements={choices}
              empty={(
                <Empty className="border">
                  <EmptyHeader>
                    <EmptyMedia variant="icon"><ClipboardListIcon /></EmptyMedia>
                    <EmptyTitle><h2>No scenarios</h2></EmptyTitle>
                    <EmptyDescription>
                      {canCreate ? 'Choose a count and generate the first ones above.' : 'Nobody has generated one for this requirement yet.'}
                    </EmptyDescription>
                  </EmptyHeader>
                </Empty>
              )}
            />
          )}
        </>
      )}
    </div>
  );
}
