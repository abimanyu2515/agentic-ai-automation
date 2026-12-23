'use client';

import { useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useIsMutating, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { useCan } from '@/components/shell/providers';
import { Button, buttonVariants } from '@/components/ui/button';
import { Label } from '@/components/ui/label';
import { Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Spinner } from '@/components/ui/spinner';
import { withActivity } from '@/lib/activity';
import { getProject } from '@/lib/api/projects';
import { type TestCase, generateScript, generateTestDataForTestCase, listTestCases, runWithHealing } from '@/lib/api/test-cases';
import { keys } from '@/lib/query';
import { routes } from '@/lib/routes';
import { SELENIUM_LANGUAGES } from '@/lib/settings';
import { TEST_DATA_ROWS, checkTestCaseData } from '@/lib/test-data';
import { cn } from '@/lib/utils';
import { testCaseArea } from './generate-test-cases';

const FRAMEWORKS = [
  { value: 'playwright', label: 'Playwright' },
  { value: 'selenium', label: 'Selenium' },
  { value: 'cucumber', label: 'Cucumber' },
  { value: 'imported', label: 'Existing framework' },
];

const LANGUAGES = SELENIUM_LANGUAGES.map(([value, label]) => ({ value, label }));

export const scriptMutationKey = (projectId: string, testCaseId: string) => ['generate-script', projectId, testCaseId];

interface Props {
  projectId: string;
  requirementId: string;
  testCase: TestCase;
}

/** Write, open, or run the script of one test case. Jobs go on when you leave the page (AC-16). */
export function ScriptActions({ projectId, requirementId, testCase }: Props) {
  const router = useRouter();
  const client = useQueryClient();
  const canWrite = useCan('Playwright.create');
  const canOpen = useCan('Playwright.view');
  const canRun = useCan('Executions.create');
  const project = useQuery({ queryKey: keys.project(projectId), queryFn: () => getProject(projectId) });
  const projectFramework = FRAMEWORKS.some(({ value }) => value === project.data?.framework) ? project.data!.framework : 'playwright';
  const [framework, setFramework] = useState<string | null>(null);
  const chosen = framework ?? projectFramework;
  // Spec 0029: the Language list shows only for Selenium, and only when the project lets each test case choose.
  const perTestCase = project.data?.selenium_language_per_test_case === true;
  const [language, setLanguage] = useState<string | null>(null);
  const chosenLanguage = language ?? project.data?.selenium_language ?? 'python';
  const showLanguage = chosen === 'selenium' && perTestCase;
  const { id, title, playwright_script: script } = testCase;

  const mutationKey = scriptMutationKey(projectId, id);
  const isWriting = useIsMutating({ mutationKey }) > 0;
  const write = useMutation({
    mutationKey,
    mutationFn: () =>
      withActivity({ projectId, area: testCaseArea(requirementId), task: `Writing the script of ${title}` }, (activityId) =>
        generateScript(projectId, id, chosen, activityId, showLanguage ? chosenLanguage : undefined)),
    onSuccess: () => toast.success(`Script written for ${title}`),
    onSettled: () => client.invalidateQueries({ queryKey: keys.testCases(projectId) }),
  });
  const run = useMutation({
    mutationFn: () => runWithHealing(projectId, id),
    onSuccess: ({ execution_id }) => router.push(routes.execution(projectId, execution_id)),
  });

  if (testCase.evaluation_status !== 'approved') {
    return <p className="text-muted-foreground">Approve the test case to write its script.</p>;
  }

  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-2">
        {!script && canWrite && (
          <>
            <Label htmlFor={`framework-${id}`} className="sr-only">Framework</Label>
            <Select items={FRAMEWORKS} value={chosen} onValueChange={(value) => setFramework(value as string)}>
              <SelectTrigger id={`framework-${id}`} size="sm" className="w-44" disabled={isWriting}><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectGroup>
                  {FRAMEWORKS.map(({ value, label }) => <SelectItem key={value} value={value}>{label}</SelectItem>)}
                </SelectGroup>
              </SelectContent>
            </Select>
            {showLanguage && (
              <>
                <Label htmlFor={`language-${id}`} className="sr-only">Language</Label>
                <Select items={LANGUAGES} value={chosenLanguage} onValueChange={(value) => setLanguage(value as string)}>
                  <SelectTrigger id={`language-${id}`} size="sm" className="w-44" disabled={isWriting} aria-label="Language"><SelectValue /></SelectTrigger>
                  <SelectContent>
                    <SelectGroup>
                      {LANGUAGES.map(({ value, label }) => <SelectItem key={value} value={value}>{label}</SelectItem>)}
                    </SelectGroup>
                  </SelectContent>
                </Select>
              </>
            )}
            <Button size="sm" disabled={isWriting} onClick={() => write.mutate()}>
              {isWriting && <Spinner data-icon="inline-start" />}{isWriting ? 'Writing the script' : 'Generate Script'}
            </Button>
          </>
        )}
        {!script && !canWrite && <span className="text-muted-foreground">No script yet.</span>}
        {script && canRun && (
          <Button
            size="sm" disabled={run.isPending} onClick={() => run.mutate()}
            title="Runs the stored script on the backend: log analysis, self healing, one rerun, and a bug draft. Workspace and batch runs skip self healing."
          >
            {run.isPending && <Spinner data-icon="inline-start" />}Run with self healing
          </Button>
        )}
        {canOpen && (
          <Link href={routes.workspace(projectId, { test_case_id: id })} className={cn(buttonVariants({ variant: 'outline', size: 'sm' }))}>
            {script ? 'Edit in workspace' : 'Open in workspace'}
          </Link>
        )}
      </div>
      {isWriting && <p className="text-xs text-muted-foreground">The agents run the steps on the site. This can take several minutes.</p>}
    </div>
  );
}

export const testDataMutationKey = (projectId: string, testCaseId: string) => ['generate-test-data', projectId, testCaseId];

/** 20 data sets for one test case, saved on it. */
export function GenerateTestData({ projectId, requirementId, testCase }: Props) {
  const client = useQueryClient();
  const mutationKey = testDataMutationKey(projectId, testCase.id);
  const isGenerating = useIsMutating({ mutationKey }) > 0;
  const generate = useMutation({
    mutationKey,
    mutationFn: async () => {
      const answer = await withActivity(
        { projectId, area: testCaseArea(requirementId), task: `Generating test data for ${testCase.title}` },
        (activityId) => generateTestDataForTestCase(projectId, requirementId, testCase.id, activityId),
      );
      checkTestCaseData(answer, testCase.id);
      const fresh = await client.fetchQuery({ queryKey: keys.testCases(projectId), queryFn: () => listTestCases(projectId), staleTime: 0 });
      if (fresh.find(({ id }) => id === testCase.id)?.test_data_sets.length !== TEST_DATA_ROWS) {
        throw new Error('The new data sets were not saved on the test case.');
      }
    },
    onSuccess: () => toast.success(`${TEST_DATA_ROWS} data sets generated for ${testCase.title}`),
  });

  return (
    <Button variant="outline" size="sm" disabled={isGenerating} onClick={() => generate.mutate()}>
      {isGenerating && <Spinner data-icon="inline-start" />}{isGenerating ? 'Generating test data' : 'Generate test data'}
    </Button>
  );
}
