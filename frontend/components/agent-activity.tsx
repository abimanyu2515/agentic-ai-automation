'use client';

import { createContext, useContext, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { ChevronDownIcon } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Card } from '@/components/ui/card';
import { type Activity, useActivity } from '@/lib/activity';

const states = {
  running: { text: 'Running', variant: 'default' },
  done: { text: 'Finished', variant: 'success' },
  failed: { text: 'Stopped with an error', variant: 'destructive' },
} as const;

/** The right column of the shell. An open panel shows there, a closed one stays in the page. */
export const AgentRail = createContext<HTMLElement | null>(null);

const AiMark = () => <span aria-hidden className="text-primary">✦</span>;

/** The live steps of the agents in one area of a project. Nothing until something ran. */
export function AgentActivity({ projectId, area }: { projectId: string; area: string }) {
  const activity = useActivity(projectId, area);
  return activity && <ActivityPanel key={activity.id} activity={activity} />;
}

/** The steps of one activity, also from a run stream that sends them itself. */
export function ActivityPanel({ activity: { state, tasks, steps } }: { activity: Activity }) {
  const [chosen, setChosen] = useState<{ state: Activity['state']; isOpen: boolean } | null>(null);
  // A choice holds for the state it was made in, so a panel always folds when the work finishes.
  // One that stopped with an error stays open to show where.
  const isOpen = chosen?.state === state ? chosen.isOpen : state !== 'done';
  const rail = useContext(AgentRail);
  // Opening and closing moves the panel, so the new header takes the focus back.
  const shouldFocus = useRef(false);
  const { text, variant } = states[state];

  const panel = (
    <Card className={`gap-0 py-0 text-sm ${isOpen ? 'xl:sticky xl:top-20' : 'ml-auto w-fit max-w-full'}`}>
      <details open={isOpen} className="group">
        <summary
          ref={(node) => {
            if (!node || !shouldFocus.current) return;
            shouldFocus.current = false;
            node.focus();
          }}
          onClick={(event) => {
            event.preventDefault();
            shouldFocus.current = true;
            setChosen({ state, isOpen: !isOpen });
          }}
          className="flex cursor-pointer list-none flex-wrap items-center gap-2 rounded-xl px-4 py-3 outline-none focus-visible:ring-2 focus-visible:ring-ring [&::-webkit-details-marker]:hidden"
        >
          <span className="font-medium">{state === 'running' ? 'Agents Activity' : 'Agents Activity'}</span>
          <Badge role="status" variant={variant}>{text}</Badge>
          <span className="ml-auto text-muted-foreground">{steps.length} {steps.length === 1 ? 'step' : 'steps'}</span>
          <ChevronDownIcon aria-hidden className="size-4 text-muted-foreground transition-transform group-open:rotate-180" />
        </summary>
        <div className="flex flex-col gap-2 border-t px-4 py-3">
          {tasks.length > 0 && <p>{tasks.join(', ')}</p>}
          <p className="text-muted-foreground"><AiMark /> marks a step reasoned by AI</p>
          {!steps.length && (
            <p className="text-muted-foreground">
              {state === 'running' ? 'Waiting for the first agent to report...' : 'No agent reported a step.'}
            </p>
          )}
          <ol
            reversed aria-live="polite" aria-label="Agent steps, newest first" tabIndex={0}
            className="flex max-h-64 flex-col gap-3 overflow-y-auto xl:max-h-[calc(100vh-18rem)] outline-none empty:hidden focus-visible:ring-2 focus-visible:ring-ring"
          >
            {steps.toReversed().map((step) => (
              <li key={step.seq} className={`flex flex-col gap-0.5 border-l-2 pl-3 ${step.ai ? 'border-primary' : 'border-border'}`}>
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

  return rail && isOpen ? createPortal(panel, rail) : panel;
}
