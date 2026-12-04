import { notFound } from 'next/navigation';
import { OldView } from '@/components/shell/old-view';
import { oldViewOf } from '@/lib/routes';
import { oldAppUrl } from '@/lib/server/backend';

// Pages of a project that are still in the old UI.
export default async function OldPage({ params }: { params: Promise<{ path: string[] }> }) {
  const view = oldViewOf((await params).path.join('/'), true);
  if (!view) notFound();
  return <OldView address={oldAppUrl(view)} isInProject />;
}
