'use client';

import { useState } from 'react';
import { CreateReleaseDialog } from '@/components/projects/create-release-dialog';
import { Select, SelectContent, SelectGroup, SelectItem, SelectSeparator, SelectTrigger, SelectValue } from '@/components/ui/select';
import { useReleaseChoice } from '@/lib/use-project';
import { useCan } from './providers';

const CREATE = '__create__';

interface PickerProps {
  label: string;
  empty: string;
  create: string;
  items: { id: string; name: string }[];
  chosen: string | null;
  onChoose: (id: string) => void;
  onCreate: () => void;
}

function Picker({ label, empty, create, items, chosen, onChoose, onCreate }: PickerProps) {
  const canCreate = useCan('Executions.create');
  const options = items.map(({ id, name }) => ({ value: id, label: name }));
  return (
    <Select
      items={options}
      value={chosen}
      onValueChange={(value: string | null) => {
        if (value === CREATE) onCreate();
        else if (value) onChoose(value);
      }}
      disabled={!items.length && !canCreate}
    >
      <SelectTrigger aria-label={label} className="max-w-36 min-w-0"><SelectValue placeholder={empty} className="truncate" /></SelectTrigger>
      <SelectContent alignItemWithTrigger={false} align="start">
        {options.length > 0 && (
          <SelectGroup>
            {options.map((item) => <SelectItem key={item.value} value={item.value}>{item.label}</SelectItem>)}
          </SelectGroup>
        )}
        {canCreate && options.length > 0 && <SelectSeparator />}
        {canCreate && <SelectGroup><SelectItem value={CREATE}>{create}</SelectItem></SelectGroup>}
      </SelectContent>
    </Select>
  );
}

/** The release and test cycle of the project. Lists and new items follow the choice. */
export function ReleasePicker({ projectId }: { projectId: string }) {
  const { isLoading, releases, release, chooseRelease, cycles, cycle, chooseCycle } = useReleaseChoice(projectId);
  const [creating, setCreating] = useState<'release' | 'cycle' | null>(null);
  if (isLoading) return null;

  return (
    <>
      <Picker
        label="Release" empty="Select release" create="Create release"
        items={releases} chosen={release?.id ?? null} onChoose={chooseRelease} onCreate={() => setCreating('release')}
      />
      {release && (
        <Picker
          label="Test cycle" empty="Select cycle" create="Create cycle"
          items={cycles} chosen={cycle?.id ?? null} onChoose={chooseCycle} onCreate={() => setCreating('cycle')}
        />
      )}
      <CreateReleaseDialog
        kind="release" open={creating === 'release'} onOpenChange={(open) => setCreating(open ? 'release' : null)}
        projectId={projectId} releaseId={null} onCreated={chooseRelease}
      />
      <CreateReleaseDialog
        kind="cycle" open={creating === 'cycle'} onOpenChange={(open) => setCreating(open ? 'cycle' : null)}
        projectId={projectId} releaseId={release?.id ?? null} onCreated={chooseCycle}
      />
    </>
  );
}
