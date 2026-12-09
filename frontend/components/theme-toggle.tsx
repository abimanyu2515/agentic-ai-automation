'use client';

import { useRef } from 'react';
import { MoonIcon, SparklesIcon, SunIcon } from 'lucide-react';
import { useTheme } from 'next-themes';
import { flushSync } from 'react-dom';
import { Button } from '@/components/ui/button';
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuGroup, DropdownMenuLabel, DropdownMenuRadioGroup, DropdownMenuRadioItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';

/** The themes, in menu order. Their names are the classes on <html> (layout.tsx, globals.css). */
export const THEMES = [
  { value: 'light', label: 'Light', Icon: SunIcon },
  { value: 'dark', label: 'Dark', Icon: MoonIcon },
  { value: 'midnight', label: 'Midnight', Icon: SparklesIcon },
] as const;

/** Picks light, dark, or midnight. next-themes remembers the choice. */
export function ThemeToggle() {
  const { theme, setTheme } = useTheme();
  const trigger = useRef<HTMLButtonElement>(null);

  const choose = (next: string) => {
    if (next === theme) return;
    const change = () => setTheme(next);
    const button = trigger.current;
    if (!button || !document.startViewTransition || window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      change();
      return;
    }

    // The new theme grows in a circle from the theme button.
    const rect = button.getBoundingClientRect();
    const x = rect.left + rect.width / 2;
    const y = rect.top + rect.height / 2;
    const radius = Math.hypot(Math.max(x, window.innerWidth - x), Math.max(y, window.innerHeight - y));
    const transition = document.startViewTransition(() => flushSync(change));
    transition.ready.then(
      () =>
        document.documentElement.animate(
          { clipPath: [`circle(0px at ${x}px ${y}px)`, `circle(${radius}px at ${x}px ${y}px)`] },
          { duration: 400, easing: 'ease-out', pseudoElement: '::view-transition-new(root)' },
        ),
      () => {}, // Skipped by the browser, for example after a second click. The theme still changed.
    );
  };

  // All icons are in the page and CSS picks one, because the server does not know the theme.
  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        render={<Button ref={trigger} variant="ghost" size="icon" />}
        aria-label="Choose theme" title="Choose theme"
      >
        <SunIcon className="dark:hidden" />
        <MoonIcon className="hidden dark:block midnight:hidden" />
        <SparklesIcon className="hidden midnight:block" />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-40">
        <DropdownMenuGroup>
          <DropdownMenuLabel>Theme</DropdownMenuLabel>
          <DropdownMenuRadioGroup value={theme} onValueChange={(value: string) => choose(value)}>
            {THEMES.map(({ value, label, Icon }) => (
              <DropdownMenuRadioItem key={value} value={value}>
                <Icon />{label}
              </DropdownMenuRadioItem>
            ))}
          </DropdownMenuRadioGroup>
        </DropdownMenuGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
