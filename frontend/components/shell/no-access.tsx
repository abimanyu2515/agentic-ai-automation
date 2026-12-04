import Link from 'next/link';
import { LockIcon } from 'lucide-react';
import { buttonVariants } from '@/components/ui/button';
import { Empty, EmptyContent, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from '@/components/ui/empty';
import { routes } from '@/lib/routes';
import { cn } from '@/lib/utils';

export function NoAccess({ reason }: { reason: string }) {
  return (
    <Empty>
      <EmptyHeader>
        <EmptyMedia variant="icon"><LockIcon /></EmptyMedia>
        <EmptyTitle><h1>No access</h1></EmptyTitle>
        <EmptyDescription>{reason}</EmptyDescription>
      </EmptyHeader>
      <EmptyContent><Link href={routes.projects()} className={cn(buttonVariants({ variant: 'outline' }))}>Go to Projects</Link></EmptyContent>
    </Empty>
  );
}
