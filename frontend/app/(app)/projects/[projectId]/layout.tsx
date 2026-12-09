import { ProjectGate } from '@/components/shell/project-gate';

interface LayoutProps {
  children: React.ReactNode;
  params: Promise<{ projectId: string }>;
}

export default async function ProjectLayout({ children, params }: LayoutProps) {
  const { projectId } = await params;
  return <ProjectGate key={projectId} projectId={projectId}>{children}</ProjectGate>;
}
