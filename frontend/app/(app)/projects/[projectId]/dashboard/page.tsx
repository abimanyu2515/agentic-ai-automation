import type { Metadata } from 'next';
import { ProjectDashboard } from '@/components/dashboard/dashboard-page';

export const metadata: Metadata = { title: 'Dashboard' };

export default async function Dashboard({ params }: { params: Promise<{ projectId: string }> }) {
  return <ProjectDashboard projectId={(await params).projectId} />;
}
