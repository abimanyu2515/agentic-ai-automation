'use client';

import { type ReactNode, useEffect, useState } from 'react';
import { usePathname } from 'next/navigation';
import { AgentRail } from '@/components/agent-activity';
import { ChatPanel } from '@/components/chat/chat-panel';
import { LoadError, PageLoading } from '@/components/page';
import { can, pageNeeds } from '@/lib/permissions';
import { SIDEBAR_COLLAPSED, readStored, useStored, writeStored } from '@/lib/stored';
import { useMenuProject } from '@/lib/use-project';
import { BackendBanner } from './backend-banner';
import { NoAccess } from './no-access';
import { MeProvider, useMe, useMeQuery } from './providers';
import { SessionKeeper } from './session-keeper';
import { Sidebar } from './sidebar';
import { SignupNotifications } from './signup-notifications';
import { TopBar } from './top-bar';

const toggleSidebar = () => writeStored(SIDEBAR_COLLAPSED, readStored(SIDEBAR_COLLAPSED) === '1' ? '0' : '1');

/** The frame of every signed in page. Pages stay mounted when the login or a server fails. */
export function Shell({ children }: { children: ReactNode }) {
  const me = useMeQuery();
  return (
    <>
      <SessionKeeper />
      {me.data ? (
        <MeProvider value={me.data}><Frame>{children}</Frame></MeProvider>
      ) : (
        <>
          <BackendBanner />
          <main className="mx-auto max-w-3xl p-8">
            {me.error ? <LoadError what="Your account" error={me.error} onRetry={() => void me.refetch()} /> : <PageLoading />}
          </main>
        </>
      )}
    </>
  );
}

function Frame({ children }: { children: ReactNode }) {
  const me = useMe();
  const project = useMenuProject();
  const pathname = usePathname();
  const isCollapsed = useStored(SIDEBAR_COLLAPSED)[0] === '1';
  const isDecider = me.role === 'Admin' || me.role === 'Superadmin';
  const [rail, setRail] = useState<HTMLElement | null>(null);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (!(event.ctrlKey || event.metaKey) || event.altKey || event.shiftKey || event.key.toLowerCase() !== 'b') return;
      const target = event.target;
      if (target instanceof HTMLElement && (target.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName))) return;
      event.preventDefault();
      toggleSidebar();
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, []);

  // A page of a project asks FastAPI, which knows the role in that project. See ProjectGate.
  const need = pathname.startsWith('/projects/') ? null : pageNeeds(pathname);
  const reason = need === 'Admin' ? 'Only administrators see all projects together.' : `Your role does not have the permission ${need}.`;

  return (
    <div className="flex min-h-screen">
      <a
        href="#main"
        className="sr-only rounded-lg bg-primary text-sm text-primary-foreground focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-50 focus:px-4 focus:py-2"
      >
        Skip to the content
      </a>
      <Sidebar project={project} isCollapsed={isCollapsed} />
      <div className="flex min-w-0 flex-1 flex-col">
        {/* Above an open dialog, and the header moves below it. */}
        <div className="peer sticky top-0 z-60"><BackendBanner /></div>
        <header className="sticky top-0 z-30 peer-has-[p]:top-9">
          <TopBar project={project} isCollapsed={isCollapsed} onToggleSidebar={toggleSidebar} />
        </header>
        <div className="flex flex-1 flex-col xl:flex-row">
          <main id="main" tabIndex={-1} className="flex min-w-0 flex-1 flex-col p-6 outline-none">
            <AgentRail value={rail}>{can(me, need) ? children : <NoAccess reason={reason} />}</AgentRail>
          </main>
          {/* Filled by the agent activity panel of a page. Above the page on a narrow screen. */}
          <aside
            ref={setRail}
            aria-label="Agent activity"
            className="order-first shrink-0 px-6 pt-6 empty:hidden xl:order-none xl:w-[26rem] xl:py-6 xl:pl-0"
          />
        </div>
      </div>
      {/* Outside the pages, so moving between them keeps the conversation (AC-17). */}
      {me.chat_enabled === true && <ChatPanel />}
      {isDecider && <SignupNotifications />}
    </div>
  );
}
