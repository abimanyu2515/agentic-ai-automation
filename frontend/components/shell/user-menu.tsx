'use client';

import { useMutation } from '@tanstack/react-query';
import { LogOutIcon } from 'lucide-react';
import { Avatar, AvatarFallback } from '@/components/ui/avatar';
import { Button } from '@/components/ui/button';
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuGroup, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { logout } from '@/lib/api/auth';
import { routes } from '@/lib/routes';
import { announceSession } from '@/lib/session-channel';
import { useMe } from './providers';

export function UserMenu() {
  const me = useMe();
  const initials = me.full_name.trim().split(/\s+/).map((word) => word.charAt(0)).slice(0, 2).join('').toUpperCase();
  const leave = useMutation({
    mutationFn: logout,
    onSuccess: () => {
      announceSession({ type: 'signed-out' });
      // A full load, so nothing of this user stays in memory.
      window.location.assign(routes.login());
    },
  });

  return (
    <DropdownMenu>
      <DropdownMenuTrigger render={<Button variant="ghost" className="h-10 px-1.5" />} aria-label={`Account of ${me.full_name}`}>
        <Avatar><AvatarFallback>{initials}</AvatarFallback></Avatar>
        <span className="hidden flex-col items-start leading-tight xl:flex">
          <span>{me.full_name}</span>
          <span className="text-xs text-muted-foreground">{me.role}</span>
        </span>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-56">
        <DropdownMenuGroup>
          <DropdownMenuLabel className="flex flex-col gap-0.5">
            <span className="text-sm text-foreground">{me.full_name}</span>
            <span>{me.role}</span>
            <span className="truncate">{me.email}</span>
          </DropdownMenuLabel>
        </DropdownMenuGroup>
        <DropdownMenuSeparator />
        <DropdownMenuGroup>
          <DropdownMenuItem onClick={() => leave.mutate()} disabled={leave.isPending}><LogOutIcon />Logout</DropdownMenuItem>
        </DropdownMenuGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
