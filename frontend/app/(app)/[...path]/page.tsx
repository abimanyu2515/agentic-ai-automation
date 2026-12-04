import { notFound } from 'next/navigation';
import { OldView } from '@/components/shell/old-view';
import { oldViewOf } from '@/lib/routes';
import { oldAppUrl } from '@/lib/server/backend';

// Pages without a project that are still in the old UI.
export default async function OldPage({ params }: { params: Promise<{ path: string[] }> }) {
  const view = oldViewOf((await params).path.join('/'), false);
  if (!view) notFound();
  return <OldView address={oldAppUrl(view)} isInProject={false} />;
}
