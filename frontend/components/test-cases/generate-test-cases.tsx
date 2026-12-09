'use client';

import { useIsMutating, useMutation, useQueryClient } from '@tanstack/react-query';
import { SparklesIcon } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Spinner } from '@/components/ui/spinner';
import { withActivity } from '@/lib/activity';
import type { Requirement } from '@/lib/api/requirements';
import { generateTestCases } from '@/lib/api/test-cases';
import { keys } from '@/lib/query';
import type { Generation } from '@/lib/test-cases';

/** The agent activity of the test cases of one requirement. */
export const testCaseArea = (requirementId: string) => `test-cases/${requirementId}`;

const BLOCKED: Record<Exclude<Generation, 'ready'>, string> = {
  'no-approved-scenario': 'Approve a scenario of this requirement first.',
  'all-covered': 'Every approved scenario has a test case to keep: an approved one, or one back in review with a script.',
};

/** Goes on when you leave the page (AC-16), one at a time per requirement. */
export function GenerateTestCases({ projectId, requirement, state }: { projectId: string; requirement: Requirement; state: Generation }) {
  const client = useQueryClient();
  const mutationKey = ['generate-test-cases', projectId, requirement.id];
  const isGenerating = useIsMutating({ mutationKey }) > 0;
  const generate = useMutation({
    mutationKey,
    mutationFn: () =>
      withActivity(
        { projectId, area: testCaseArea(requirement.id), task: 'Writing and scoring test cases' },
        (id) => generateTestCases(projectId, requirement.id, id),
      ),
    onSuccess: ({ length }) => {
      if (length) toast.success(`${length} ${length === 1 ? 'test case' : 'test cases'} written for ${requirement.title}`);
      else toast.error(`The agents wrote no test cases for ${requirement.title}`);
    },
    onSettled: () => client.invalidateQueries({ queryKey: keys.testCases(projectId) }),
  });

  return (
    <div className="flex flex-col items-end gap-1">
      <Button disabled={isGenerating || state !== 'ready'} onClick={() => generate.mutate()} aria-describedby="generate-test-cases-note">
        {isGenerating ? <Spinner data-icon="inline-start" /> : <SparklesIcon data-icon="inline-start" />}
        {isGenerating ? 'Writing test cases' : 'Generate & Evaluate Test Cases'}
      </Button>
      <p id="generate-test-cases-note" className="text-xs text-muted-foreground">
        {isGenerating ? 'Large requirements may take up to 20 minutes. You can leave this page.' : state === 'ready' ? '' : BLOCKED[state]}
      </p>
    </div>
  );
}
