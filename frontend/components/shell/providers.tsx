'use client';

import { type ReactNode, createContext, useContext, useState } from 'react';
import { QueryClientProvider, useQuery } from '@tanstack/react-query';
import { useTheme } from 'next-themes';
import { Toaster } from 'sonner';
import { type Me, getMe } from '@/lib/api/auth';
import { type Need, can } from '@/lib/permissions';
import { createQueryClient, keys } from '@/lib/query';

export function Providers({ children }: { children: ReactNode }) {
  const [client] = useState(createQueryClient);
  const { resolvedTheme } = useTheme();
  return (
    <QueryClientProvider client={client}>
      {children}
      <Toaster theme={resolvedTheme === 'light' ? 'light' : 'dark'} position="bottom-right" closeButton offset={{ bottom: 96 }} />
    </QueryClientProvider>
  );
}

export const useMeQuery = () => useQuery({ queryKey: keys.me, queryFn: getMe });

const MeContext = createContext<Me | null>(null);
export const MeProvider = MeContext.Provider;

/** The signed in user. The shell renders its pages only when it is known. */
export function useMe(): Me {
  const me = useContext(MeContext);
  if (!me) throw new Error('useMe is used outside the shell');
  return me;
}

export function useCan(need: Need): boolean {
  return can(useMe(), need);
}
