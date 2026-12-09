'use client';

import { useQuery } from '@tanstack/react-query';
import { ExternalLinkIcon, FileXIcon } from 'lucide-react';
import { LoadError, PageLoading } from '@/components/page';
import { buttonVariants } from '@/components/ui/button';
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from '@/components/ui/empty';
import { ApiError, refreshLogin } from '@/lib/api/client';
import { files } from '@/lib/api/executions';
import { routes } from '@/lib/routes';
import { cn } from '@/lib/utils';
import { RunHeader } from './run-page';

// Scripts stay off (AC-9). `allow-same-origin` lets the screenshots send the login
// cookie, and is safe only while `allow-scripts` is missing.
const SANDBOX = 'allow-same-origin allow-popups allow-popups-to-escape-sandbox allow-downloads';

/** True when the address answers, false for a 404. Refreshes the login once on a 401. */
async function answers(url: string): Promise<boolean> {
  let response = await fetch(url);
  if (response.status === 401 && (await refreshLogin())) response = await fetch(url);
  if (response.ok) return true;
  if (response.status === 404) return false;
  throw new ApiError(response.status, `The report could not be loaded (${response.status})`);
}

/** The first address of the list that has a report, or null. */
async function firstReport(urls: string[]): Promise<string | null> {
  for (const url of urls) if (await answers(url)) return url;
  return null;
}

/** A run's report: FastAPI's, else the workspace engine's own file (spec 0014, *Which report opens*). */
export function ReportPage({ projectId, executionId, batchId }: { projectId: string } & (
  { executionId: string; batchId?: never } | { batchId: string; executionId?: never }
)) {
  const urls = batchId
    ? [files.batchHtml(projectId, batchId)]
    : [files.runHtml(projectId, executionId!), files.engineReport(executionId!)];
  const report = useQuery({ queryKey: ['report', projectId, ...urls], queryFn: () => firstReport(urls), staleTime: 0 });
  const back = batchId ? routes.batch(projectId, batchId) : routes.execution(projectId, executionId!);
  const id = (batchId ?? executionId!).slice(0, 8);

  return (
    <div className="flex flex-col gap-4">
      <RunHeader title={<>Report of {batchId ? 'batch' : 'run'} <span className="font-mono">{id}</span></>} back={back} kind="Scripts in the report are turned off.">
        {report.data && (
          <a href={report.data} target="_blank" rel="noopener noreferrer" className={cn(buttonVariants({ variant: 'outline' }))}>
            <ExternalLinkIcon data-icon="inline-start" />Open in a new tab
          </a>
        )}
      </RunHeader>
      {report.isPending && <PageLoading />}
      {report.error && <LoadError what="The report" error={report.error} onRetry={() => void report.refetch()} />}
      {report.data === null && (
        <Empty className="border">
          <EmptyHeader>
            <EmptyMedia variant="icon"><FileXIcon /></EmptyMedia>
            <EmptyTitle><h2>No report for this {batchId ? 'batch' : 'run'}</h2></EmptyTitle>
            <EmptyDescription>Neither the backend nor the workspace saved a report for it.</EmptyDescription>
          </EmptyHeader>
        </Empty>
      )}
      {report.data && (
        <iframe
          src={report.data} sandbox={SANDBOX} title={`Report of ${batchId ? 'batch' : 'run'} ${id}`}
          className="h-[calc(100vh-14rem)] min-h-96 w-full rounded-xl border bg-white"
        />
      )}
    </div>
  );
}
