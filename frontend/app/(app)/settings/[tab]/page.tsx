import type { Metadata } from 'next';
import { notFound } from 'next/navigation';
import { SettingsPage } from '@/components/settings/settings-page';
import { settingsTab } from '@/lib/settings';

export const metadata: Metadata = { title: 'Master Settings' };

// Settings.view: the shell checks it from the address (spec 0014, *Permission map*).
export default async function Settings({ params }: { params: Promise<{ tab: string }> }) {
  const { tab } = await params;
  if (!settingsTab(tab)) notFound();
  return <SettingsPage tab={tab} />;
}
