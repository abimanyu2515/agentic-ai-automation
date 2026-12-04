'use client';

import { useState } from 'react';
import { useRouter } from 'next/navigation';
import { PlusIcon } from 'lucide-react';
import { CreateProjectDialog } from '@/components/projects/create-project-dialog';
import { Button } from '@/components/ui/button';
import {
  Combobox, ComboboxContent, ComboboxEmpty, ComboboxInput, ComboboxItem, ComboboxList, ComboboxTrigger,
} from '@/components/ui/combobox';
import type { Project } from '@/lib/api/projects';
import { matchesProject } from '@/lib/projects';
import { routes } from '@/lib/routes';
import { useProjects } from '@/lib/use-project';
import { useCan } from './providers';

export function ProjectPicker({ project }: { project: Project | null }) {
  const router = useRouter();
  const { data: projects = [] } = useProjects();
  const canCreate = useCan('Projects.create');
  const [isOpen, setIsOpen] = useState(false);
  const [isCreating, setIsCreating] = useState(false);

  return (
    <>
      <Combobox
        items={projects}
        value={project}
        open={isOpen}
        onOpenChange={setIsOpen}
        onValueChange={(chosen: Project | null) => chosen && router.push(routes.dashboard(chosen.id))}
        itemToStringLabel={(item: Project) => item.name}
        isItemEqualToValue={(item: Project, value: Project) => item.id === value.id}
        filter={matchesProject}
      >
        <ComboboxTrigger
          render={<Button variant="outline" className="max-w-56 min-w-0 shrink justify-between" />}
          aria-label={project ? `Project: ${project.name}` : 'Select a project'}
        >
          <span className="truncate">{project?.name ?? 'Select project'}</span>
        </ComboboxTrigger>
        <ComboboxContent className="w-72">
          <ComboboxInput showTrigger={false} placeholder="Search projects" aria-label="Search projects" />
          <ComboboxEmpty>No project matches</ComboboxEmpty>
          <ComboboxList>
            {(item: Project) => (
              <ComboboxItem key={item.id} value={item}><span className="truncate">{item.name}</span></ComboboxItem>
            )}
          </ComboboxList>
          {canCreate && (
            <div className="border-t p-1">
              <Button
                variant="ghost" size="sm" className="w-full justify-start"
                onClick={() => { setIsOpen(false); setIsCreating(true); }}
              >
                <PlusIcon data-icon="inline-start" />Create new project
              </Button>
            </div>
          )}
        </ComboboxContent>
      </Combobox>
      <CreateProjectDialog open={isCreating} onOpenChange={setIsCreating} />
    </>
  );
}
