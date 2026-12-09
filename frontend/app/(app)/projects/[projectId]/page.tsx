import { redirect } from 'next/navigation';
import { routes } from '@/lib/routes';

export default async function ProjectStart({ params }: { params: Promise<{ projectId: string }> }) {
  redirect(routes.dashboard((await params).projectId));
}
