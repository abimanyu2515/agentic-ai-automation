import Link from 'next/link';
import { SearchXIcon } from 'lucide-react';
import { buttonVariants } from '@/components/ui/button';
import { Empty, EmptyContent, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from '@/components/ui/empty';
import { routes } from '@/lib/routes';
import { cn } from '@/lib/utils';

export function NotFoundPage({ title, text }: { title: string; text: string }) {
  return (
    <Empty>
      <EmptyHeader>
        <EmptyMedia variant="icon"><SearchXIcon /></EmptyMedia>
        <EmptyTitle><h1>{title}</h1></EmptyTitle>
        <EmptyDescription>{text}</EmptyDescription>
      </EmptyHeader>
      <EmptyContent><Link href={routes.projects()} className={cn(buttonVariants({ variant: 'outline' }))}>Go to Projects</Link></EmptyContent>
    </Empty>
  );
}
