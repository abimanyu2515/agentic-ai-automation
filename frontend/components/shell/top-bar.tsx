'use client';

import { useState } from 'react';
import { useRouter } from 'next/navigation';
import { FolderXIcon, PanelLeftIcon, PlusIcon } from 'lucide-react';
import { CreateRequirementDialog } from '@/components/requirements/create-requirement-dialog';
import { ThemeToggle } from '@/components/theme-toggle';
import { Button } from '@/components/ui/button';
import type { Project } from '@/lib/api/projects';
import { routes } from '@/lib/routes';
import { LAST_PROJECT, writeStored } from '@/lib/stored';
import { ProjectPicker } from './project-picker';
import { useCan } from './providers';
import { ReleasePicker } from './release-picker';
import { UserMenu } from './user-menu';

interface Props {
  project: Project | null;
  isCollapsed: boolean;
  onToggleSidebar: () => void;
}

export function TopBar({ project, isCollapsed, onToggleSidebar }: Props) {
  const router = useRouter();
  const isAdmin = useCan('Admin');
  const canCreate = useCan('Requirements.create');
  const [isCreating, setIsCreating] = useState(false);
  const sidebarLabel = `${isCollapsed ? 'Open' : 'Close'} sidebar (Ctrl+B)`;
  const exitLabel = isAdmin ? 'Back to All Projects' : 'Exit Project';

  const exit = () => {
    writeStored(LAST_PROJECT, null);
    router.push(isAdmin ? routes.allProjectsDashboard() : routes.projects());
  };

  return (
    <div className="flex h-16 items-center gap-2 border-b bg-background px-4">
      <Button
        variant="ghost" size="icon" onClick={onToggleSidebar}
        aria-label={sidebarLabel} title={sidebarLabel} aria-controls="sidebar" aria-expanded={!isCollapsed}
      >
        <PanelLeftIcon />
      </Button>
      <ProjectPicker project={project} />
      {project && <ReleasePicker key={project.id} projectId={project.id} />}
      <div className="ml-auto flex shrink-0 items-center gap-2">
        {project && (
          <Button variant="ghost" onClick={exit} aria-label={exitLabel} title={exitLabel}>
            <FolderXIcon /><span className="hidden 2xl:inline">{exitLabel}</span>
          </Button>
        )}
        <ThemeToggle />
        {project && canCreate && (
          <Button onClick={() => setIsCreating(true)} aria-label="Create Requirement" title="Create Requirement">
            <PlusIcon /><span className="hidden xl:inline">Create Requirement</span>
          </Button>
        )}
        <UserMenu />
      </div>
      {project && <CreateRequirementDialog projectId={project.id} open={isCreating} onOpenChange={setIsCreating} />}
    </div>
  );
}
