'use client';

import Link from 'next/link';
import { PageHeader } from '@/components/page';
import { NoAccess } from '@/components/shell/no-access';
import { useMe } from '@/components/shell/providers';
import { can } from '@/lib/permissions';
import { routes } from '@/lib/routes';
import { SETTINGS_TABS, canOpenTab, settingsTab } from '@/lib/settings';
import { cn } from '@/lib/utils';
import { AdminTab } from './admin-tab';
import { AuditTab } from './audit-tab';
import { ExternalToolsTab } from './external-tools-tab';
import { GeneralTab } from './general-tab';
import { ProjectTab } from './project-tab';
import { RbacTab } from './rbac-tab';
import { UsersTab } from './users-tab';

const TABS: Record<string, () => React.ReactNode> = {
  general: GeneralTab,
  'external-tools': ExternalToolsTab,
  project: ProjectTab,
  rbac: RbacTab,
  users: UsersTab,
  audit: AuditTab,
  admin: AdminTab,
};

// Master Settings (spec 0014, task 11). Each tab is an address, `/settings/<tab>`.
// The shell has checked Settings.view. A tab needs the permissions of the routes it reads.
export function SettingsPage({ tab }: { tab: string }) {
  const me = useMe();
  const current = settingsTab(tab)!;
  const shown = SETTINGS_TABS.filter((entry) => canOpenTab(me, entry));
  const Tab = TABS[current.id];

  return (
    <div className="flex flex-col gap-6">
      <PageHeader title="Master Settings" description="Platform settings, external tools, project settings, access rights, users, and audit logs." />
      <nav aria-label="Settings sections" className="-mb-2 overflow-x-auto border-b">
        <ul className="flex min-w-max gap-1">
          {shown.map((entry) => {
            const isCurrent = entry.id === current.id;
            return (
              <li key={entry.id}>
                <Link
                  href={routes.settings(entry.id)}
                  aria-current={isCurrent ? 'page' : undefined}
                  className={cn(
                    '-mb-px inline-flex h-10 items-center border-b-2 px-3 text-sm font-medium outline-none focus-visible:ring-3 focus-visible:ring-ring/50',
                    isCurrent ? 'border-primary text-primary' : 'border-transparent text-muted-foreground hover:text-foreground',
                  )}
                >
                  {entry.label}
                </Link>
              </li>
            );
          })}
        </ul>
      </nav>
      {canOpenTab(me, current)
        ? <Tab />
        : <NoAccess reason={`This section needs the permission ${current.needs.filter((need) => !can(me, need)).join(' and ')}.`} />}
    </div>
  );
}
