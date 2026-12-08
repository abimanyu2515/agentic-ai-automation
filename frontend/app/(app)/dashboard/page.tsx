import type { Metadata } from 'next';
import { AllProjectsDashboard } from '@/components/dashboard/dashboard-page';

export const metadata: Metadata = { title: 'Dashboard' };

// Superadmin and Admin only: the shell checks the role from the address (spec 0014, *Permission map*).
export default function Dashboard() {
  return <AllProjectsDashboard />;
}
