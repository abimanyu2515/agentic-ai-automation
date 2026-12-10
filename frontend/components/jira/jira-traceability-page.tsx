'use client';

import Link from 'next/link';
import { useQuery } from '@tanstack/react-query';
import { ExternalLinkIcon, FileTextIcon, GitBranchIcon } from 'lucide-react';
import { LoadError, PageHeader, PageLoading } from '@/components/page';
import { RequirementPicker } from '@/components/requirements/requirement-picker';
import { Badge } from '@/components/ui/badge';
import { buttonVariants } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Empty, EmptyContent, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from '@/components/ui/empty';
import { type Scenario, listScenarios } from '@/lib/api/scenarios';
import { jiraStatus, safeLink } from '@/lib/jira-traceability';
import { keys } from '@/lib/query';
import { routes } from '@/lib/routes';
import { useRequirementChoice } from '@/lib/use-requirement';
import { cn } from '@/lib/utils';

// Jira traceability (spec 0014, task 9): the Jira issue and status of every
// scenario of one requirement. Read only. Syncing happens on Scenarios.
export function JiraTraceabilityPage({ projectId }: { projectId: string }) {
  const { isPending, error, retry, choices, requirement, choose } = useRequirementChoice(projectId);
  const scenarios = useQuery({ queryKey: keys.scenarios(projectId), queryFn: () => listScenarios(projectId) });
  const shown = scenarios.data?.filter(({ requirement_id }) => requirement_id === requirement?.id) ?? [];

  return (
    <div className="dash-neon flex flex-col gap-6">
      <PageHeader title="Jira Traceability & Status" description="Which Jira issue each scenario of a requirement is linked to, and its last sync status." />

      {error && <LoadError what="The requirements" error={error} onRetry={retry} />}
      {!error && isPending && <PageLoading />}
      {!error && !isPending && !requirement && (
        <Empty className="border">
          <EmptyHeader>
            <EmptyMedia variant="icon"><FileTextIcon /></EmptyMedia>
            <EmptyTitle><h2>No requirements in this release</h2></EmptyTitle>
            <EmptyDescription>Choose a requirement to view its Jira traceability and status.</EmptyDescription>
          </EmptyHeader>
          <EmptyContent><Link href={routes.requirements(projectId)} className={cn(buttonVariants())}>Open requirements</Link></EmptyContent>
        </Empty>
      )}
      {requirement && (
        <>
          <RequirementPicker requirements={choices} chosen={requirement} onChoose={choose} placeholder="Choose a requirement" />
          {scenarios.isPending && <PageLoading />}
          {!scenarios.data && scenarios.error && (
            <LoadError what="The scenarios" error={scenarios.error} onRetry={() => void scenarios.refetch()} />
          )}
          {scenarios.data && !shown.length && (
            <Empty className="border">
              <EmptyHeader>
                <EmptyMedia variant="icon"><GitBranchIcon /></EmptyMedia>
                <EmptyTitle><h2>No scenarios found</h2></EmptyTitle>
                <EmptyDescription>This requirement has no scenarios to show Jira traceability for.</EmptyDescription>
              </EmptyHeader>
            </Empty>
          )}
          {shown.length > 0 && (
            <ul aria-label="Scenarios and their Jira issues" className="grid gap-4 [grid-template-columns:repeat(auto-fill,minmax(280px,1fr))]">
              {shown.map((scenario) => <TraceCard key={scenario.id} scenario={scenario} />)}
            </ul>
          )}
        </>
      )}
    </div>
  );
}

function TraceCard({ scenario }: { scenario: Scenario }) {
  const status = jiraStatus(scenario);
  const href = safeLink(scenario.jira_issue_url);
  const key = scenario.jira_issue_key;
  return (
    <li>
      <Card size="sm" className="h-full">
        <CardHeader>
          <CardTitle className="truncate text-base" title={scenario.scenario_name}>
            <h2 className="truncate"><span className="text-muted-foreground">Scenario: </span>{scenario.scenario_name}</h2>
          </CardTitle>
        </CardHeader>
        <CardContent>
          <dl className="flex flex-col gap-2 text-sm">
            <div className="flex items-center gap-2">
              <dt className="text-muted-foreground">Jira:</dt>
              <dd>
                {key && href && (
                  <a href={href} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 font-mono text-primary hover:underline">
                    {key}<ExternalLinkIcon aria-hidden className="size-3" /><span className="sr-only">(opens in a new tab)</span>
                  </a>
                )}
                {key && !href && <span className="font-mono">{key}</span>}
                {!key && <span className="text-muted-foreground">Not Linkable</span>}
              </dd>
            </div>
            <div className="flex items-center gap-2">
              <dt className="text-muted-foreground">Jira Status:</dt>
              <dd><Badge variant={status.variant}>{status.label}</Badge></dd>
            </div>
          </dl>
        </CardContent>
      </Card>
    </li>
  );
}
