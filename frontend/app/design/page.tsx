import type { Metadata } from 'next';
import { CircleAlertIcon, InboxIcon, PlayIcon, PlusIcon, Trash2Icon, WorkflowIcon } from 'lucide-react';
import { CasesChart, CoverageChart, RunsChart } from '@/components/design/charts';
import { SampleDialog } from '@/components/design/sample-dialog';
import { runs } from '@/components/design/sample-data';
import { SampleForm } from '@/components/design/sample-form';
import { ThemeToggle } from '@/components/theme-toggle';
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from '@/components/ui/empty';
import { Skeleton } from '@/components/ui/skeleton';
import { Spinner } from '@/components/ui/spinner';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';

export const metadata: Metadata = { title: 'Design tokens' };

// The sample page of spec 0014, task 4. All values on it are made up.

const contents = [
  { group: 'Data', links: [['metrics', 'Metrics'], ['charts', 'Charts'], ['table', 'Table']] },
  { group: 'Controls', links: [['buttons', 'Buttons and badges'], ['form', 'Form'], ['dialog', 'Dialog']] },
  { group: 'Foundations', links: [['states', 'States'], ['colors', 'Colors'], ['type', 'Type']] },
];

const metrics = [
  { label: 'Test cases', value: '248', change: '+12', good: true, edge: 'primary' },
  { label: 'Runs today', value: '84', change: '+9', good: true, edge: 'teal' },
  { label: 'Pass rate', value: '92%', change: '+3%', good: true, edge: 'success' },
  { label: 'Open bugs', value: '7', change: '+2', good: false, edge: 'destructive' },
] as const;

const statusLook = {
  passed: { label: 'Passed', badge: 'success', edge: 'success' },
  failed: { label: 'Failed', badge: 'destructive', edge: 'destructive' },
  running: { label: 'Running', badge: 'warning', edge: 'warning' },
  queued: { label: 'Queued', badge: 'secondary', edge: 'primary' },
} as const;

const colors = [
  ['Page', 'bg-background'], ['Sidebar', 'bg-sidebar'], ['Card', 'bg-card'], ['Muted', 'bg-muted'], ['Field', 'bg-field'], ['Border', 'bg-border'],
  ['Main color', 'bg-primary'], ['Success', 'bg-success'], ['Warning', 'bg-warning'], ['Failure', 'bg-destructive'], ['Field border', 'bg-input'], ['Muted text', 'bg-muted-foreground'],
  ['Chart 1', 'bg-chart-1'], ['Chart 2', 'bg-chart-2'], ['Chart 3', 'bg-chart-3'], ['Chart 4', 'bg-chart-4'], ['Chart 5', 'bg-chart-5'],
];

export default function DesignPage() {
  return (
    <div className="min-h-screen lg:grid lg:grid-cols-[16rem_minmax(0,1fr)]">
      <aside className="hidden border-r border-sidebar-border bg-sidebar text-sidebar-foreground lg:block">
        <div className="sticky top-0 flex flex-col gap-6 p-4">
          <div className="flex items-center gap-3 px-2 pt-1">
            <span className="flex size-9 items-center justify-center rounded-lg bg-sidebar-primary text-sidebar-primary-foreground">
              <WorkflowIcon aria-hidden className="size-5" />
            </span>
            <span className="text-sm font-semibold text-foreground">Agentic AI Automation</span>
          </div>
          <nav aria-label="On this page" className="flex flex-col gap-6">
            {contents.map(({ group, links }) => (
              <div key={group} className="flex flex-col gap-1">
                <p className="px-3 pb-1 text-xs font-semibold tracking-widest text-muted-foreground uppercase">{group}</p>
                {links.map(([id, label]) => (
                  <a
                    key={id}
                    href={`#${id}`}
                    aria-current={id === 'metrics' ? 'true' : undefined}
                    className="rounded-lg px-3 py-2 text-sm font-medium outline-none hover:bg-sidebar-accent focus-visible:ring-2 focus-visible:ring-sidebar-ring aria-[current]:bg-sidebar-accent aria-[current]:text-sidebar-accent-foreground"
                  >
                    {label}
                  </a>
                ))}
              </div>
            ))}
          </nav>
        </div>
      </aside>

      <main className="mx-auto flex w-full max-w-7xl flex-col gap-8 p-6 lg:p-8">
        <header className="flex items-start justify-between gap-4">
          <div className="flex flex-col gap-1">
            <h1 className="text-3xl font-semibold tracking-tight">Design tokens</h1>
            <p className="text-muted-foreground">The proposed look of every page, in both themes. All values here are sample data.</p>
          </div>
          <ThemeToggle />
        </header>

        <section id="metrics" aria-label="Metrics" className="grid scroll-mt-8 grid-cols-2 gap-4 xl:grid-cols-4">
          {metrics.map(({ label, value, change, good, edge }) => (
            <Card key={label} size="sm" edge={edge}>
              <CardContent className="flex flex-col gap-1">
                <p className="text-muted-foreground">{label}</p>
                <p className="flex items-center gap-2.5">
                  <span className="text-2xl font-semibold tracking-tight">{value}</span>
                  <Badge variant={good ? 'success' : 'destructive'}>{change}<span className="sr-only"> since yesterday</span></Badge>
                </p>
              </CardContent>
            </Card>
          ))}
        </section>

        <section id="charts" aria-label="Charts" className="grid scroll-mt-8 gap-4 xl:grid-cols-2">
          <Card className="xl:col-span-2">
            <CardHeader>
              <CardTitle><h2>Runs per day</h2></CardTitle>
              <CardDescription>The last 14 days, by how the run was started</CardDescription>
            </CardHeader>
            <CardContent><RunsChart /></CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle><h2>Test cases by requirement</h2></CardTitle>
              <CardDescription>One measure uses one color</CardDescription>
            </CardHeader>
            <CardContent><CasesChart /></CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle><h2>Automation coverage</h2></CardTitle>
              <CardDescription>Share of the project that is ready to run</CardDescription>
            </CardHeader>
            <CardContent><CoverageChart /></CardContent>
          </Card>
        </section>

        <Card id="table" className="scroll-mt-8">
          <CardHeader>
            <CardTitle><h2>Latest runs</h2></CardTitle>
            <CardDescription>Filled badges show a status. Outlined badges show a category</CardDescription>
          </CardHeader>
          <CardContent>
            <Table>
              <TableHeader>
                <TableRow>
                  {['Time', 'Test case', 'Requirement', 'Kind', 'Status', 'Duration'].map((name) => <TableHead key={name} scope="col">{name}</TableHead>)}
                </TableRow>
              </TableHeader>
              <TableBody>
                {runs.map((run) => {
                  const look = statusLook[run.status];
                  return (
                    <TableRow key={run.name} edge={look.edge}>
                      <TableCell className="font-mono text-muted-foreground">{run.time}</TableCell>
                      <TableCell className="font-medium">{run.name}</TableCell>
                      <TableCell className="text-muted-foreground">{run.requirement}</TableCell>
                      <TableCell><Badge variant="outline">{run.kind}</Badge></TableCell>
                      <TableCell><Badge variant={look.badge}>{look.label}</Badge></TableCell>
                      <TableCell className="font-mono text-muted-foreground">{run.duration || 'Not started'}</TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          </CardContent>
        </Card>

        <div className="grid items-start gap-4 xl:grid-cols-2">
          <div className="flex flex-col gap-4">
            <Card id="form" className="scroll-mt-8">
              <CardHeader>
                <CardTitle><h2>Form</h2></CardTitle>
                <CardDescription>Normal, invalid, and disabled fields</CardDescription>
              </CardHeader>
              <CardContent><SampleForm /></CardContent>
            </Card>

            <Card id="dialog" className="scroll-mt-8">
              <CardHeader>
                <CardTitle><h2>Dialog</h2></CardTitle>
                <CardDescription>Replaces the browser’s own alert and confirm boxes</CardDescription>
              </CardHeader>
              <CardContent><SampleDialog /></CardContent>
            </Card>
          </div>

          <div className="flex flex-col gap-4">
            <Card id="buttons" className="scroll-mt-8">
              <CardHeader>
                <CardTitle><h2>Buttons and badges</h2></CardTitle>
                <CardDescription>One main button per area, the rest quieter</CardDescription>
              </CardHeader>
              <CardContent className="flex flex-col gap-4">
                <div className="flex flex-wrap items-center gap-3">
                  <Button><PlusIcon data-icon="inline-start" />Create requirement</Button>
                  <Button variant="secondary"><PlayIcon data-icon="inline-start" />Run</Button>
                  <Button variant="outline">Export</Button>
                  <Button variant="ghost">Cancel</Button>
                  <Button variant="link">View report</Button>
                </div>
                <div className="flex flex-wrap items-center gap-3">
                  <Button variant="destructive"><Trash2Icon data-icon="inline-start" />Delete</Button>
                  <Button disabled><Spinner data-icon="inline-start" />Generating</Button>
                  <Button size="sm">Small</Button>
                  <Button size="lg">Large</Button>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <Badge>Active</Badge>
                  <Badge variant="success">Passed</Badge>
                  <Badge variant="warning">Running</Badge>
                  <Badge variant="destructive">Failed</Badge>
                  <Badge variant="secondary">Queued</Badge>
                  <Badge variant="outline">Regression</Badge>
                </div>
              </CardContent>
            </Card>

            <Card id="states" className="scroll-mt-8">
              <CardHeader>
                <CardTitle><h2>States</h2></CardTitle>
                <CardDescription>Loading, failed, and empty</CardDescription>
              </CardHeader>
              <CardContent className="flex flex-col gap-4">
                <div aria-hidden className="flex flex-col gap-2">
                  <Skeleton className="h-4 w-3/5" />
                  <Skeleton className="h-4 w-4/5" />
                </div>
                <Alert variant="destructive">
                  <CircleAlertIcon />
                  <AlertTitle>The runs could not be loaded</AlertTitle>
                  <AlertDescription>The backend did not answer. Start it, then try again.</AlertDescription>
                </Alert>
                <Empty className="border">
                  <EmptyHeader>
                    <EmptyMedia variant="icon"><InboxIcon /></EmptyMedia>
                    <EmptyTitle>Nothing to review</EmptyTitle>
                    <EmptyDescription>New scenarios appear here after you generate them.</EmptyDescription>
                  </EmptyHeader>
                </Empty>
              </CardContent>
            </Card>
          </div>
        </div>

        <Card id="colors" className="scroll-mt-8">
          <CardHeader>
            <CardTitle><h2>Colors</h2></CardTitle>
            <CardDescription>Failure red is never used for a chart series</CardDescription>
          </CardHeader>
          <CardContent>
            <ul className="grid grid-cols-3 gap-4 md:grid-cols-6">
              {colors.map(([name, fill]) => (
                <li key={name} className="flex flex-col gap-1.5">
                  <span aria-hidden className={`h-12 rounded-lg border ${fill}`} />
                  <span className="text-xs text-muted-foreground">{name}</span>
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>

        <Card id="type" className="scroll-mt-8">
          <CardHeader>
            <CardTitle><h2>Type</h2></CardTitle>
            <CardDescription>Geist for text, Geist Mono for times, IDs, and code</CardDescription>
          </CardHeader>
          <CardContent className="flex flex-col gap-3">
            <p className="text-3xl font-semibold tracking-tight">Page title</p>
            <p className="text-lg font-semibold tracking-tight">Card title</p>
            <p className="text-base">Longer text, such as a chat answer or a report summary.</p>
            <p className="text-sm">Text in tables, forms, and buttons.</p>
            <p className="text-sm text-muted-foreground">Descriptions and less important text.</p>
            <p className="font-mono text-sm">09:42:17  await page.getByRole(&apos;button&apos;)</p>
          </CardContent>
        </Card>
      </main>
    </div>
  );
}
