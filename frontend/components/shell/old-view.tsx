import { ArrowUpRightIcon, HourglassIcon } from 'lucide-react';
import { buttonVariants } from '@/components/ui/button';
import { Empty, EmptyContent, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from '@/components/ui/empty';
import { cn } from '@/lib/utils';

/** Stands in for a view that is still in the old UI. Removed at the cutover (spec 0014, task 14). */
export function OldView({ address, isInProject }: { address: string; isInProject: boolean }) {
  return (
    <Empty>
      <EmptyHeader>
        <EmptyMedia variant="icon"><HourglassIcon /></EmptyMedia>
        <EmptyTitle><h1>This page has not moved yet</h1></EmptyTitle>
        <EmptyDescription>
          It still works in the old app, with the same data. Sign in there if it asks{isInProject ? ', and choose this project' : ''}.
        </EmptyDescription>
      </EmptyHeader>
      <EmptyContent>
        <a href={address} target="_blank" rel="noreferrer" className={cn(buttonVariants())}>
          Open it in the old app<ArrowUpRightIcon aria-hidden />
        </a>
      </EmptyContent>
    </Empty>
  );
}
