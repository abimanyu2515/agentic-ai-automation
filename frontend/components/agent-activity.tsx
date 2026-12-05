'use client';

import { useState } from 'react';
import { ChevronDownIcon } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Card } from '@/components/ui/card';
import { type Activity, useActivity } from '@/lib/activity';

const states = {
  running: { text: 'Running', variant: 'default' },
  done: { text: 'Finished', variant: 'success' },
  failed: { text: 'Stopped with an error', variant: 'destructive' },
} as const;

const AiMark = () => <span aria-hidden className="text-primary">✦</span>;

/** The live steps of the agents in one area of a project. Nothing until something ran. */
export function AgentActivity({ projectId, area }: { projectId: string; area: string }) {
  const activity = useActivity(projectId, area);
  return activity && <ActivityPanel key={activity.id} activity={activity} />;
}

/** The steps of one activity, also from a run stream that sends them itself. */
export function ActivityPanel({ activity: { state, tasks, steps } }: { activity: Activity }) {
  // Closes when the work is done, and stays open on a failure, until you choose.
  const [chosen, setChosen] = useState<boolean | null>(null);
  const isOpen = chosen ?? state !== 'done';
  const { text, variant } = states[state];

  return (
    <Card className="gap-0 py-0">
      <details open={isOpen} className="group">
        <summary
          onClick={(event) => {
            event.preventDefault();
            setChosen(!isOpen);
          }}
          className="flex cursor-pointer list-none items-center gap-3 rounded-xl px-5 py-4 outline-none focus-visible:ring-2 focus-visible:ring-ring [&::-webkit-details-marker]:hidden"
        >
          <span className="font-medium">{state === 'running' ? 'What the agents are doing' : 'What the agents did'}</span>
          <Badge role="status" variant={variant}>{text}</Badge>
          <span className="text-muted-foreground">{steps.length} {steps.length === 1 ? 'step' : 'steps'}</span>
          <ChevronDownIcon aria-hidden className="ml-auto size-4 text-muted-foreground transition-transform group-open:rotate-180" />
        </summary>
        <div className="flex flex-col gap-3 border-t px-5 py-4">
          {tasks.length > 0 && <p>{tasks.join(', ')}</p>}
          <p className="text-muted-foreground"><AiMark /> marks a step reasoned by AI</p>
          {!steps.length && (
            <p className="text-muted-foreground">
              {state === 'running' ? 'Waiting for the first agent to report...' : 'No agent reported a step.'}
            </p>
          )}
          <ol
            reversed aria-live="polite" aria-label="Agent steps, newest first" tabIndex={0}
            className="flex max-h-80 flex-col divide-y overflow-y-auto outline-none empty:hidden focus-visible:ring-2 focus-visible:ring-ring"
          >
            {steps.toReversed().map((step) => (
              <li key={step.seq} className="flex flex-col gap-1 py-2">
                <span className="flex items-center gap-2">
                  <span className="font-medium">{step.agent}</span>
                  {step.ai && <><AiMark /><span className="sr-only">(reasoned by AI)</span></>}
                  <time dateTime={step.at} className="ml-auto font-mono text-xs text-muted-foreground">
                    {new Date(step.at).toLocaleTimeString()}
                  </time>
                </span>
                <span className="break-words text-muted-foreground">{step.message}</span>
              </li>
            ))}
          </ol>
        </div>
      </details>
    </Card>
  );
}
