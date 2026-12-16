'use client';

import { useState } from 'react';
import { useIsMutating, useMutation, useQueryClient } from '@tanstack/react-query';
import { SparklesIcon } from 'lucide-react';
import { toast } from 'sonner';
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Spinner } from '@/components/ui/spinner';
import { withActivity } from '@/lib/activity';
import type { Requirement } from '@/lib/api/requirements';
import { generateScenarios } from '@/lib/api/scenarios';
import { keys } from '@/lib/query';

/** The agent activity of one requirement. */
export const scenarioArea = (requirementId: string) => `scenarios/${requirementId}`;

/** Goes on when you leave the page, one at a time per requirement. `existing`: how many scenarios it has. */
export function GenerateScenarios({ projectId, requirement, existing }: { projectId: string; requirement: Requirement; existing: number }) {
  const client = useQueryClient();
  const [text, setText] = useState('');
  const [isAsking, setIsAsking] = useState(false);
  // Empty lets the requirement decide how many it needs.
  const [isUnreadable, setIsUnreadable] = useState(false);
  const count = text.trim() ? Number(text) : undefined;
  const isValid = !isUnreadable && (count === undefined || (Number.isInteger(count) && count >= 1 && count <= 50));

  const mutationKey = ['generate-scenarios', projectId, requirement.id];
  const isGenerating = useIsMutating({ mutationKey }) > 0;
  const generate = useMutation({
    mutationKey,
    mutationFn: (mode: 'append' | 'replace') =>
      withActivity(
        { projectId, area: scenarioArea(requirement.id), task: count ? `Generating up to ${count} ${count === 1 ? 'scenario' : 'scenarios'}` : 'Generating scenarios' },
        (id) => generateScenarios(projectId, requirement.id, { count, mode }, id),
      ),
    onSuccess: ({ length }, mode) => {
      if (length) toast.success(`${length} ${length === 1 ? 'scenario' : 'scenarios'} generated for ${requirement.title}`);
      else if (existing && mode === 'append') toast.info(`The existing scenarios already cover ${requirement.title}`);
      else toast.error(`The agents found no scenarios for ${requirement.title}`);
    },
    onSettled: () => client.invalidateQueries({ queryKey: keys.scenarios(projectId) }),
  });
  const start = (mode: 'append' | 'replace') => {
    setIsAsking(false);
    generate.mutate(mode);
  };

  return (
    <form
      noValidate
      className="flex items-center gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        if (existing) setIsAsking(true);
        else start('append');
      }}
    >
      <Label htmlFor="scenario-count">Maximum</Label>
      <Input
        id="scenario-count" type="number" min={1} max={50} className="w-20" placeholder="Auto"
        title="Empty: as many as the requirement needs. Or a maximum from 1 to 50"
        value={text}
        onChange={(event) => {
          setText(event.target.value);
          setIsUnreadable(event.target.validity.badInput);
        }}
        aria-invalid={!isValid}
      />
      <Button type="submit" disabled={isGenerating || !isValid}>
        {isGenerating ? <Spinner data-icon="inline-start" /> : <SparklesIcon data-icon="inline-start" />}
        {isGenerating ? 'Generating' : 'Generate Scenarios'}
      </Button>
      <AlertDialog open={isAsking} onOpenChange={setIsAsking}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Add to the scenarios, or replace them?</AlertDialogTitle>
            <AlertDialogDescription>
              {requirement.title} has {existing} {existing === 1 ? 'scenario' : 'scenarios'}. Replace deletes
              {existing === 1 ? ' it' : ' them'}, approved or not, and the test cases written from {existing === 1 ? 'it' : 'them'}.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction variant="destructive" onClick={() => start('replace')}>Replace</AlertDialogAction>
            <AlertDialogAction onClick={() => start('append')}>Add</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </form>
  );
}
