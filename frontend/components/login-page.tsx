'use client';

import { BugIcon, ClipboardCheckIcon, FileTextIcon, PlayIcon } from 'lucide-react';
import { Brand } from '@/components/brand';
import { LoginForm } from '@/components/login-form';
import { ThemeToggle } from '@/components/theme-toggle';
import type { User } from '@/lib/api/auth';
import { announceSession } from '@/lib/session-channel';

const steps = [
  { icon: FileTextIcon, title: 'Bring in requirements', text: 'Type them, upload a file, or import a Jira story.' },
  { icon: ClipboardCheckIcon, title: 'Review what the agents draft', text: 'You approve scenarios and test cases before they are automated.' },
  { icon: PlayIcon, title: 'Run the scripts', text: 'Watch the browser live, with screenshots and video kept.' },
  { icon: BugIcon, title: 'Act on failures', text: 'Triage, heal broken locators, and send bugs to Jira.' },
];

export function LoginPage({ next }: { next: string }) {
  const enter = (user: User) => {
    announceSession({ type: 'signed-in', userId: user.id });
    // An old link such as `/#/executions` keeps its hash through the redirect to this page.
    const hash = next.includes('#') ? '' : window.location.hash;
    // A full load, so nothing of an earlier user stays in memory.
    window.location.assign(next + hash);
  };

  return (
    <main className="grid min-h-screen lg:grid-cols-2">
      <section aria-label="About" className="hidden flex-col justify-between gap-12 border-r border-sidebar-border bg-sidebar p-12 lg:flex">
        <Brand />
        <div className="flex max-w-md flex-col gap-8">
          <p className="text-3xl font-semibold tracking-tight text-balance">From a requirement to a tested release</p>
          <ol className="flex flex-col gap-6">
            {steps.map(({ icon: Icon, title, text }) => (
              <li key={title} className="flex gap-4">
                <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-sidebar-accent text-sidebar-accent-foreground">
                  <Icon aria-hidden className="size-4" />
                </span>
                <span className="flex flex-col gap-0.5 text-sm">
                  <span className="font-medium">{title}</span>
                  <span className="text-muted-foreground">{text}</span>
                </span>
              </li>
            ))}
          </ol>
        </div>
        <p className="text-sm text-muted-foreground">Runs on this machine, for signed in users only.</p>
      </section>

      <section aria-label="Sign in" className="relative flex items-center justify-center p-6">
        <div className="absolute top-6 right-6"><ThemeToggle /></div>
        <div className="flex w-full max-w-sm flex-col gap-8">
          <div className="lg:hidden"><Brand /></div>
          <div className="flex flex-col gap-1">
            <h1 className="text-2xl font-semibold tracking-tight">Sign in</h1>
            <p className="text-sm text-muted-foreground">Use the account your administrator gave you.</p>
          </div>
          <LoginForm onDone={enter} />
        </div>
      </section>
    </main>
  );
}
