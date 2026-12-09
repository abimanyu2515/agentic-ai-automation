'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import {
  ActivityIcon, BookOpenIcon, BugIcon, ChartNoAxesColumnIcon, ClipboardListIcon, CoinsIcon, FileTextIcon, FolderIcon,
  GitBranchIcon, LayoutDashboardIcon, ListChecksIcon, type LucideIcon, MonitorPlayIcon, PlayIcon, SettingsIcon, TargetIcon,
} from 'lucide-react';
import { Brand } from '@/components/brand';
import type { Project } from '@/lib/api/projects';
import { type Need, can, pageNeeds } from '@/lib/permissions';
import { routes } from '@/lib/routes';
import { cn } from '@/lib/utils';
import { useMe } from './providers';

interface Item {
  label: string;
  icon: LucideIcon;
  href: string;
  need: Need | null;
  isInProject?: boolean;
}

/** The menu of the old UI: the same items, names, and order. */
function menuOf(project: Project | null, isAdmin: boolean): Item[] {
  const item = (label: string, icon: LucideIcon, href: string, need = pageNeeds(href)): Item => ({ label, icon, href, need });
  const inProject = (label: string, icon: LucideIcon, address: (projectId: string) => string): Item[] =>
    project ? [{ ...item(label, icon, address(project.id)), isInProject: true }] : [];

  return [
    item(
      'QA Testing Dashboard', LayoutDashboardIcon,
      project ? routes.dashboard(project.id) : isAdmin ? routes.allProjectsDashboard() : routes.projects(),
      'Dashboard.view',
    ),
    item('Project', FolderIcon, routes.projects()),
    ...inProject('Requirement', FileTextIcon, routes.requirements),
    ...inProject('Scenarios', ClipboardListIcon, routes.scenarios),
    ...inProject('Test Cases', ListChecksIcon, routes.testCases),
    ...inProject('Object Repository', TargetIcon, routes.objectRepository),
    ...inProject('Knowledge Base', BookOpenIcon, routes.documents),
    ...inProject('Jira Traceability & Status', GitBranchIcon, routes.jiraTraceability),
    ...inProject('Test Automation', MonitorPlayIcon, routes.workspace),
    ...inProject('Execution Workspace', PlayIcon, routes.executions),
    ...inProject('Bug Reports', BugIcon, routes.bugs),
    ...inProject('Reports', ChartNoAxesColumnIcon, routes.reports),
    item('LangSmith', ActivityIcon, project ? routes.langsmith(project.id) : routes.projects(), 'Superadmin'),
    item('Token Utilization', CoinsIcon, routes.tokenUtilization()),
    item('Master Settings', SettingsIcon, routes.settings()),
  ];
}

export function Sidebar({ project, isCollapsed }: { project: Project | null; isCollapsed: boolean }) {
  const me = useMe();
  const pathname = usePathname();
  const items = menuOf(project, can(me, 'Admin')).filter(({ need }) => can(me, need));
  const isActive = ({ label, href }: Item) => {
    // `/settings/users` belongs to the item `/settings/general`.
    if (label === 'Master Settings') return pathname.startsWith('/settings');
    // Without a project some items lead to the project list.
    if (href === routes.projects()) return label === 'Project' && pathname === href;
    return pathname === href || pathname.startsWith(`${href}/`);
  };

  return (
    <aside
      id="sidebar"
      className={cn(
        'sticky top-0 h-screen w-64 shrink-0 flex-col gap-2 border-r border-sidebar-border bg-sidebar text-sidebar-foreground',
        isCollapsed ? 'hidden' : 'flex',
      )}
    >
      <div className="flex h-16 shrink-0 items-center px-5"><Brand /></div>
      <nav aria-label="Main" className="flex flex-1 flex-col gap-1 overflow-y-auto px-3 pb-4">
        {items.map((item) => (
          <Link
            key={item.label}
            href={item.href}
            aria-current={isActive(item) ? 'page' : undefined}
            className={cn(
              'flex shrink-0 items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium outline-none hover:bg-sidebar-accent focus-visible:ring-2 focus-visible:ring-sidebar-ring focus-visible:ring-inset aria-[current]:bg-sidebar-accent aria-[current]:text-sidebar-accent-foreground',
              item.isInProject && 'ml-4',
              item.label === 'Master Settings' && 'mt-auto',
            )}
          >
            <item.icon aria-hidden className="size-4 shrink-0" />
            {item.label}
          </Link>
        ))}
      </nav>
    </aside>
  );
}
