'use client';

import { Button } from '@/components/ui/button';
import {
  Combobox, ComboboxContent, ComboboxEmpty, ComboboxInput, ComboboxItem, ComboboxList, ComboboxTrigger,
} from '@/components/ui/combobox';
import type { Requirement } from '@/lib/api/requirements';
import { matchesRequirement, requirementLabel } from '@/lib/requirements';

interface Props {
  requirements: Requirement[];
  chosen: Requirement | null;
  onChoose: (requirement: Requirement) => void;
  /** Shown while none is chosen. */
  placeholder: string;
}

/** Find a requirement by its title, ID, or description. */
export function RequirementPicker({ requirements, chosen, onChoose, placeholder }: Props) {
  const label = chosen ? requirementLabel(chosen) : placeholder;
  return (
    <Combobox
      items={requirements}
      value={chosen}
      onValueChange={(requirement: Requirement | null) => requirement && onChoose(requirement)}
      itemToStringLabel={requirementLabel}
      isItemEqualToValue={(item: Requirement, value: Requirement) => item.id === value.id}
      filter={matchesRequirement}
    >
      <ComboboxTrigger
        render={<Button variant="outline" className="w-96 max-w-full min-w-0 justify-between" />}
        aria-label={`Requirement: ${label}`}
      >
        <span className="truncate">{label}</span>
      </ComboboxTrigger>
      <ComboboxContent>
        <ComboboxInput showTrigger={false} placeholder="Search title, ID, or description" aria-label="Search requirements" />
        <ComboboxEmpty>No requirement matches</ComboboxEmpty>
        <ComboboxList>
          {(item: Requirement) => (
            <ComboboxItem key={item.id} value={item}><span className="truncate">{requirementLabel(item)}</span></ComboboxItem>
          )}
        </ComboboxList>
      </ComboboxContent>
    </Combobox>
  );
}
