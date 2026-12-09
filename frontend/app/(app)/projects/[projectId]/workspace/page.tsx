import { Workspace } from '@/components/workspace/workspace';

interface PageProps {
  params: Promise<{ projectId: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}

const first = (value: string | string[] | undefined) => (Array.isArray(value) ? value[0] : value) || null;

export default async function WorkspacePage({ params, searchParams }: PageProps) {
  const { projectId } = await params;
  const query = await searchParams;
  const testCaseId = first(query.test_case_id);
  const batchIds = first(query.test_case_ids);
  // `auto_run` is ignored since the cutover (spec nextjs-frontend): a link never starts a run.

  return (
    <Workspace
      key={`${projectId} ${testCaseId} ${batchIds}`}
      projectId={projectId}
      initialTestCaseId={testCaseId}
      batchIds={batchIds}
      testCycleId={first(query.test_cycle_id)}
    />
  );
}
