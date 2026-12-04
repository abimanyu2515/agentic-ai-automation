import { WorkflowIcon } from 'lucide-react';

export function Brand() {
  return (
    <span className="flex items-center gap-3">
      <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-primary text-primary-foreground">
        <WorkflowIcon aria-hidden className="size-5" />
      </span>
      <span className="text-sm font-semibold tracking-tight text-foreground">Agentic AI Automation</span>
    </span>
  );
}
