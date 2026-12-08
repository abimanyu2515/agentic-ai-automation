'use client';

import { Fragment, type ReactNode, useState } from 'react';
import { ArrowDownIcon, ArrowUpIcon, ChevronDownIcon, ChevronRightIcon } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import type { Project } from '@/lib/api/projects';
import type { BreakdownRow, CallsPage, Facets } from '@/lib/api/token-usage';
import {
  FILTER_KEYS, type FilterKey, GROUPS, type Group, STATUS_LABELS, type Sort, type SortKey, colorOf, formatCost, formatCount, formatMs,
  formatTokens, labelFor, nextSort, pageInfo, prettyAgent, sortRows,
} from '@/lib/token-usage';
import { cn } from '@/lib/utils';

type Projects = Pick<Project, 'id' | 'name'>[];

function SortHeader({ label, isNumber, direction, onSort }: {
  label: string; isNumber?: boolean; direction: 'asc' | 'desc' | null; onSort: () => void;
}) {
  const Arrow = direction === 'asc' ? ArrowUpIcon : ArrowDownIcon;
  return (
    <TableHead aria-sort={direction === 'asc' ? 'ascending' : direction === 'desc' ? 'descending' : 'none'} className={cn(isNumber && 'text-right')}>
      <button type="button" onClick={onSort} className="inline-flex items-center gap-1 rounded-sm font-medium outline-none hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50">
        {label}
        {direction && <Arrow aria-hidden className="size-3.5" />}
      </button>
    </TableHead>
  );
}

function Swatch({ color }: { color: string }) {
  return <span aria-hidden className="mr-2 inline-block size-2.5 shrink-0 rounded-xs align-middle" style={{ background: color }} />;
}

interface Column {
  key: SortKey | 'models';
  label: string;
  isNumber?: boolean;
}

/** Usage grouped by agent, model, role, provider, project, or operation. A name filters the page by it. */
export function BreakdownTable({ rows, field, facets, projects, onPick }: {
  rows: BreakdownRow[]; field: Group; facets: Facets; projects: Projects; onPick: (field: FilterKey, value: string) => void;
}) {
  const [sort, setSort] = useState<Sort>({ key: 'cost_usd', dir: 'desc' });
  const groupLabel = GROUPS.find(([id]) => id === field)?.[1] ?? 'Group';
  const columns: Column[] = [
    { key: 'key', label: groupLabel },
    ...(field === 'agent' ? [{ key: 'stage' as const, label: 'Stage' }] : []),
    ...(field !== 'model' ? [{ key: 'models' as const, label: 'Models' }] : []),
    { key: 'calls', label: 'Calls', isNumber: true },
    { key: 'prompt_tokens', label: 'Input', isNumber: true },
    { key: 'completion_tokens', label: 'Output', isNumber: true },
    { key: 'total_tokens', label: 'Total tokens', isNumber: true },
    { key: 'cost_usd', label: 'Cost', isNumber: true },
    { key: 'cost_share_pct', label: '% of spend', isNumber: true },
    { key: 'avg_tokens_per_call', label: 'Tokens per call', isNumber: true },
    { key: 'avg_latency_ms', label: 'Avg latency', isNumber: true },
    { key: 'errors', label: 'Errors', isNumber: true },
  ];
  const canPick = (FILTER_KEYS as readonly string[]).includes(field);

  const cell = (row: BreakdownRow, key: Column['key']): ReactNode => {
    switch (key) {
      case 'key': {
        const name = <><Swatch color={colorOf(field, row.key, facets)} />{labelFor(field, row.key, projects)}</>;
        return canPick ? (
          <button
            type="button" onClick={() => onPick(field as FilterKey, row.key)}
            className="rounded-sm text-left font-medium text-primary underline-offset-4 outline-none hover:underline focus-visible:ring-3 focus-visible:ring-ring/50"
          >
            {name}<span className="sr-only">: filter by this {groupLabel.toLowerCase()}</span>
          </button>
        ) : <span className="font-medium">{name}</span>;
      }
      case 'stage': return <Badge variant="outline">{row.stage}</Badge>;
      case 'models': return <span className="font-mono text-xs">{row.models.map((model) => <span key={model} className="block">{model}</span>)}</span>;
      case 'calls': return formatCount(row.calls);
      case 'prompt_tokens': return formatTokens(row.prompt_tokens);
      case 'completion_tokens': return formatTokens(row.completion_tokens);
      case 'total_tokens': return formatTokens(row.total_tokens);
      case 'cost_usd': return (
        <>
          {formatCost(row.cost_usd)}
          {row.unpriced_calls > 0 && <span title="Some calls used a model with no price"> *<span className="sr-only">, some calls used a model with no price</span></span>}
        </>
      );
      case 'cost_share_pct': return (
        <span className="inline-flex items-center gap-2">
          <span aria-hidden className="h-1.5 w-12 overflow-hidden rounded-full bg-muted">
            <span className="block h-full bg-chart-1" style={{ width: `${Math.min(row.cost_share_pct, 100)}%` }} />
          </span>
          {row.cost_share_pct.toFixed(1)}%
        </span>
      );
      case 'avg_tokens_per_call': return formatTokens(Math.round(row.avg_tokens_per_call));
      case 'avg_latency_ms': return formatMs(row.avg_latency_ms);
      case 'errors': return row.errors ? <span className="font-semibold text-destructive">{formatCount(row.errors)}</span> : '0';
      default: return null;
    }
  };

  return (
    <Table>
      <TableHeader>
        <TableRow>
          {columns.map((column) => (column.key === 'models'
            ? <TableHead key={column.key}>{column.label}</TableHead>
            : (
              <SortHeader
                key={column.key} label={column.label} isNumber={column.isNumber}
                direction={sort.key === column.key ? sort.dir : null} onSort={() => setSort(nextSort(sort, column.key as SortKey))}
              />
            )))}
        </TableRow>
      </TableHeader>
      <TableBody>
        {rows.length === 0 ? (
          <TableRow>
            <TableCell colSpan={columns.length} className="py-8 text-center whitespace-normal text-muted-foreground">
              No LLM calls match these filters yet. Generate scenarios, test cases, test data, or scripts, and they show here.
            </TableCell>
          </TableRow>
        ) : sortRows(rows, sort).map((row) => (
          <TableRow key={row.key}>
            {columns.map((column) => (
              <TableCell key={column.key} className={cn(column.isNumber && 'text-right font-mono tabular-nums')}>{cell(row, column.key)}</TableCell>
            ))}
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

const statusVariant = (status: string) => (status === 'success' ? 'success' : status === 'rate_limited' ? 'warning' : 'destructive');

function Detail({ label, children }: { label: string; children: ReactNode }) {
  return <><dt className="text-muted-foreground">{label}</dt><dd className="min-w-0 break-all">{children}</dd></>;
}

/** Every LLM attempt, retries and failures included. Sorted and paged by FastAPI. */
export function CallsTable({ page, sort, facets, projects, onSort, onPage }: {
  page: CallsPage; sort: string; facets: Facets; projects: Projects; onSort: (key: string) => void; onPage: (page: number) => void;
}) {
  const [open, setOpen] = useState<string | null>(null);
  const header = (key: string, label: string, isNumber = false) => (
    <SortHeader label={label} isNumber={isNumber} direction={sort === key ? 'asc' : sort === `-${key}` ? 'desc' : null} onSort={() => onSort(key)} />
  );
  const { text, pages } = pageInfo(page.page, page.page_size, page.total);

  return (
    <div className="flex flex-col gap-3">
      <Table>
        <TableHeader>
          <TableRow>
            {header('created_at', 'Time')}
            {header('agent', 'Agent')}
            {header('model', 'Model')}
            <TableHead className="text-right">Input</TableHead>
            <TableHead className="text-right">Output</TableHead>
            {header('cost_usd', 'Cost', true)}
            {header('latency_ms', 'Latency', true)}
            <TableHead>Status</TableHead>
            <TableHead>Operation</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {page.items.length === 0 && (
            <TableRow><TableCell colSpan={9} className="py-8 text-center text-muted-foreground">No calls in this period.</TableCell></TableRow>
          )}
          {page.items.map((call) => {
            const isOpen = open === call.id;
            const Chevron = isOpen ? ChevronDownIcon : ChevronRightIcon;
            return (
              <Fragment key={call.id}>
                <TableRow>
                  <TableCell>
                    <button
                      type="button" aria-expanded={isOpen} aria-controls={`call-${call.id}`} onClick={() => setOpen(isOpen ? null : call.id)}
                      className="inline-flex items-center gap-1 rounded-sm font-mono text-xs outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
                    >
                      <Chevron aria-hidden className="size-3.5" />
                      {new Date(call.created_at).toLocaleString()}
                      <span className="sr-only">, details</span>
                    </button>
                  </TableCell>
                  <TableCell><Swatch color={colorOf('agent', call.agent, facets)} />{prettyAgent(call.agent)}</TableCell>
                  <TableCell className="font-mono text-xs">{call.model}</TableCell>
                  <TableCell className="text-right font-mono tabular-nums">{formatTokens(call.prompt_tokens)}</TableCell>
                  <TableCell className="text-right font-mono tabular-nums">{formatTokens(call.completion_tokens)}</TableCell>
                  <TableCell className="text-right font-mono tabular-nums">
                    {call.priced || call.status !== 'success' ? formatCost(call.cost_usd) : <span className="text-muted-foreground">unpriced</span>}
                  </TableCell>
                  <TableCell className="text-right font-mono tabular-nums">{formatMs(call.latency_ms)}</TableCell>
                  <TableCell>
                    <span className="inline-flex items-center gap-2">
                      <Badge variant={statusVariant(call.status)}>{STATUS_LABELS[call.status] ?? call.status}</Badge>
                      {call.attempt > 1 && <span className="text-xs text-muted-foreground">retry {call.attempt - 1}</span>}
                    </span>
                  </TableCell>
                  <TableCell>{call.operation || '–'}</TableCell>
                </TableRow>
                {isOpen && (
                  <TableRow id={`call-${call.id}`} className="bg-muted/30 hover:bg-muted/30">
                    <TableCell colSpan={9} className="whitespace-normal">
                      <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1 text-sm md:grid-cols-[max-content_1fr_max-content_1fr]">
                        <Detail label="Operation">{call.operation || '–'}</Detail>
                        <Detail label="Project">{call.project_id ? labelFor('project_id', call.project_id, projects) : '–'}</Detail>
                        <Detail label="Run"><code className="font-mono text-xs">{call.run_id || '–'}</code></Detail>
                        <Detail label="Requirement"><code className="font-mono text-xs">{call.requirement_id || '–'}</code></Detail>
                        <Detail label="Test case"><code className="font-mono text-xs">{call.test_case_id || '–'}</code></Detail>
                        <Detail label="Provider">{call.provider}, role {call.role || '–'}</Detail>
                        <Detail label="Attempt">{call.attempt}</Detail>
                        <Detail label="Cost split">
                          {formatCost(call.input_cost_usd)} input + {formatCost(call.output_cost_usd)} output ({call.price_source})
                        </Detail>
                        {call.error_type && <Detail label="Error">{call.error_type}</Detail>}
                      </dl>
                    </TableCell>
                  </TableRow>
                )}
              </Fragment>
            );
          })}
        </TableBody>
      </Table>
      {page.total > 0 && (
        <nav aria-label="Call log pages" className="flex flex-wrap items-center justify-end gap-3 text-sm">
          <span className="text-muted-foreground">{text}</span>
          <Button variant="outline" size="sm" disabled={page.page <= 1} onClick={() => onPage(page.page - 1)}>Previous</Button>
          <span className="text-muted-foreground">Page {page.page} of {pages}</span>
          <Button variant="outline" size="sm" disabled={page.page >= pages} onClick={() => onPage(page.page + 1)}>Next</Button>
        </nav>
      )}
    </div>
  );
}
