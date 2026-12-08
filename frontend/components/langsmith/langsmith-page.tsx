'use client';

import { useQuery } from '@tanstack/react-query';
import { ActivityIcon } from 'lucide-react';
import { LoadError, PageHeader, PageLoading } from '@/components/page';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from '@/components/ui/empty';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { getTraces } from '@/lib/api/settings';
import { keys } from '@/lib/query';
import { formatCost, formatCount, formatTokens, prettyAgent } from '@/lib/token-usage';

// LangSmith (spec 0014, task 11): the LLM in use, and the project's recorded
// token usage per agent. Superadmin only, as in the old UI.
export function LangSmithPage({ projectId }: { projectId: string }) {
  const traces = useQuery({ queryKey: keys.traces(projectId), queryFn: () => getTraces(projectId) });
  const data = traces.data;

  return (
    <div className="flex flex-col gap-6">
      <PageHeader title="LangSmith Traces" description="Latency, cost, and calls of the LLM agents in this project." />

      {traces.error && <LoadError what="The traces" error={traces.error} onRetry={() => void traces.refetch()} />}
      {!traces.error && !data && <PageLoading />}
      {data && (
        <>
          <div className="grid gap-4 sm:grid-cols-2">
            <Card size="sm" edge="primary">
              <CardContent className="flex flex-col gap-1">
                <span className="text-xs font-medium tracking-wide text-muted-foreground uppercase">Model target</span>
                <span className="font-mono text-xl font-semibold break-all">{data.provider} / {data.model}</span>
              </CardContent>
            </Card>
            <Card size="sm" edge="success">
              <CardContent className="flex flex-col gap-1">
                <span className="text-xs font-medium tracking-wide text-muted-foreground uppercase">Estimated token cost</span>
                <span className="font-mono text-2xl font-semibold">{formatCost(data.estimated_cost_usd)}</span>
                <span className="text-sm text-muted-foreground">Total tokens used: {formatTokens(data.total_tokens)}</span>
              </CardContent>
            </Card>
          </div>

          {data.traces.length === 0 ? (
            <Empty className="border">
              <EmptyHeader>
                <EmptyMedia variant="icon"><ActivityIcon /></EmptyMedia>
                <EmptyTitle><h2>No LangSmith logs</h2></EmptyTitle>
                <EmptyDescription>Generate scenarios or test cases with the LLM, and their calls show here.</EmptyDescription>
              </EmptyHeader>
            </Empty>
          ) : (
            <Card>
              <CardHeader><CardTitle><h2>Calls per agent</h2></CardTitle></CardHeader>
              <CardContent>
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>Agent</TableHead>
                      <TableHead className="text-right">Calls</TableHead>
                      <TableHead className="text-right">Total latency</TableHead>
                      <TableHead className="text-right">Tokens</TableHead>
                      <TableHead className="text-right">Cost (USD)</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {data.traces.map((trace) => (
                      <TableRow key={trace.agent}>
                        <TableCell className="font-medium">{prettyAgent(trace.agent)}</TableCell>
                        <TableCell className="text-right font-mono tabular-nums">{formatCount(trace.calls)}</TableCell>
                        <TableCell className="text-right font-mono tabular-nums">{trace.latency_sec} s</TableCell>
                        <TableCell className="text-right font-mono tabular-nums">{formatTokens(trace.tokens)}</TableCell>
                        <TableCell className="text-right font-mono tabular-nums">{formatCost(trace.cost)}</TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </CardContent>
            </Card>
          )}
        </>
      )}
    </div>
  );
}
