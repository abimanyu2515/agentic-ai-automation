import { redirect } from 'next/navigation';
import { StartPage } from '@/components/start-page';
import { routes } from '@/lib/routes';

interface PageProps {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}

// Links from the old UI name the project in the query (spec 0014, *Start page rules*, rule 1).
export default async function Start({ searchParams }: PageProps) {
  const { project_id: projectId, ...query } = await searchParams;
  if (typeof projectId === 'string' && projectId) redirect(routes.workspace(projectId, query));
  return <StartPage />;
}
