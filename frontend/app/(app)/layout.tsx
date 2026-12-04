import { Providers } from '@/components/shell/providers';
import { Shell } from '@/components/shell/shell';

export default function AppLayout({ children }: { children: React.ReactNode }) {
  return <Providers><Shell>{children}</Shell></Providers>;
}
