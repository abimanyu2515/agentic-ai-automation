import { redirect } from 'next/navigation';
import { ProjectList } from '@/components/project-list';
import { routes } from '@/lib/routes';

interface PageProps {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}

// Links from the old UI name the project in the query (spec 0014, *Start page
// rules*, rule 1). The other rules come with the shell in task 5.
export default async function StartPage({ searchParams }: PageProps) {
  const { project_id: projectId, ...query } = await searchParams;
  if (typeof projectId === 'string' && projectId) redirect(routes.workspace(projectId, query));
  return <ProjectList />;
}
