import { SessionKeeper } from '@/components/session-keeper';

export default function AppLayout({ children }: { children: React.ReactNode }) {
  return (
    <>
      <SessionKeeper />
      {children}
    </>
  );
}
