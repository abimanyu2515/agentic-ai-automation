'use client';

import { ReviewNotes } from '@/components/review-notes';
import { useCan } from '@/components/shell/providers';
import { addScenarioNote, listScenarioNotes } from '@/lib/api/scenarios';
import { keys } from '@/lib/query';

export function ScenarioNotes({ projectId, scenarioId }: { projectId: string; scenarioId: string }) {
  return (
    <ReviewNotes
      queryKey={keys.scenarioNotes(projectId, scenarioId)}
      list={() => listScenarioNotes(scenarioId)}
      add={(note) => addScenarioNote(scenarioId, note)}
      canAdd={useCan('Scenarios.edit')}
    />
  );
}
