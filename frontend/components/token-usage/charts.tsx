'use client';

import { Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, XAxis, YAxis } from 'recharts';
import { type ChartConfig, ChartContainer, ChartTooltip } from '@/components/ui/chart';
import type { BreakdownRow } from '@/lib/api/token-usage';
import { type TimelineSeries, formatCost, formatCount, formatTokens, prettyAgent } from '@/lib/token-usage';

// The Token utilization charts (spec 0014, task 11). The tables below them
// hold the same numbers, and their rows filter by keyboard, so the charts are
// a second view, not the only one.

interface TooltipRow {
  name: string;
  value: number;
  color: string;
}

/** What Recharts hands a tooltip, one entry per series under the pointer. */
type Payload = { dataKey?: unknown; value?: unknown; payload?: Record<string, unknown> }[];

/** A tooltip with one line per series and, for stacked bars, their total. */
function UsageTooltip({ active, payload, label, format, rows, footer }: {
  active?: boolean;
  payload?: Payload;
  label?: unknown;
  format: (value: number) => string;
  rows: (payload: Payload) => TooltipRow[];
  footer?: (shown: TooltipRow[], payload: Payload) => string | null;
}) {
  if (!active || !payload?.length) return null;
  const shown = rows(payload);
  const extra = footer?.(shown, payload);
  return (
    <div className="grid min-w-40 gap-1.5 rounded-lg border bg-popover px-2.5 py-1.5 text-xs text-popover-foreground shadow-xl">
      {label !== undefined && <div className="font-medium">{String(label)}</div>}
      {shown.map((row) => (
        <div key={row.name} className="flex items-center gap-2">
          <span aria-hidden className="size-2.5 shrink-0 rounded-xs" style={{ background: row.color }} />
          <span className="text-muted-foreground">{row.name}</span>
          <span className="ml-auto pl-3 font-mono font-medium tabular-nums">{format(row.value)}</span>
        </div>
      ))}
      {extra && <div className="border-t pt-1 font-medium">{extra}</div>}
    </div>
  );
}

export function Legend({ items }: { items: { label: string; color: string }[] }) {
  return (
    <ul className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
      {items.map((item) => (
        <li key={item.label} className="flex items-center gap-2">
          <span aria-hidden className="size-2.5 rounded-xs" style={{ background: item.color }} />
          <span className="text-muted-foreground">{item.label}</span>
        </li>
      ))}
    </ul>
  );
}

function Empty({ text }: { text: string }) {
  return <p className="flex h-full items-center justify-center text-sm text-muted-foreground">{text}</p>;
}

/** Cost or calls over time: one line for the total, stacked bars when split. */
export function TimelineChart({ rows, series, isSplit, format }: {
  rows: Record<string, string | number>[]; series: TimelineSeries[]; isSplit: boolean; format: (value: number) => string;
}) {
  if (!rows.length) return <div className="h-72"><Empty text="No LLM calls in this period." /></div>;
  const config = Object.fromEntries(series.map((entry) => [entry.id, { label: entry.label, color: entry.color }])) satisfies ChartConfig;
  const nameOf = (id: unknown) => series.find((entry) => entry.id === id);
  const tooltip = (
    <ChartTooltip
      cursor={isSplit ? { fill: 'var(--muted)', opacity: 0.4 } : true}
      content={(
        <UsageTooltip
          format={format}
          rows={(payload) => payload
            .filter((item) => !isSplit || Number(item.value) > 0)
            .map((item) => ({ name: nameOf(item.dataKey)?.label ?? '', value: Number(item.value) || 0, color: nameOf(item.dataKey)?.color ?? '' }))}
          footer={(shown) => (isSplit && shown.length > 1 ? `Total: ${format(shown.reduce((sum, row) => sum + row.value, 0))}` : null)}
        />
      )}
    />
  );
  const axes = (
    <>
      <CartesianGrid vertical={false} strokeDasharray="4 4" />
      <XAxis dataKey="label" tickLine={false} axisLine={false} tickMargin={8} minTickGap={16} />
      <YAxis tickLine={false} axisLine={false} width={64} tickFormatter={(value: number) => format(value)} />
    </>
  );
  return (
    <ChartContainer config={config} className="aspect-auto h-72 w-full">
      {isSplit ? (
        <BarChart accessibilityLayer data={rows} margin={{ left: 0, right: 8, top: 8 }}>
          {axes}
          {tooltip}
          {series.map((entry) => (
            <Bar key={entry.id} dataKey={entry.id} stackId="usage" fill={`var(--color-${entry.id})`} maxBarSize={48} isAnimationActive={false} />
          ))}
        </BarChart>
      ) : (
        <AreaChart accessibilityLayer data={rows} margin={{ left: 0, right: 8, top: 8 }}>
          {axes}
          {tooltip}
          <Area
            dataKey="s0" type="monotone" stroke="var(--color-s0)" strokeWidth={2} fill="var(--color-s0)" fillOpacity={0.15}
            dot={rows.length <= 40} isAnimationActive={false}
          />
        </AreaChart>
      )}
    </ChartContainer>
  );
}

const agentConfig = { cost_usd: { label: 'Cost', color: 'var(--chart-1)' } } satisfies ChartConfig;

/** Cost per agent, the 12 most expensive. A click on a bar filters by that agent. */
export function AgentChart({ rows, selected, onPick }: { rows: BreakdownRow[]; selected: string; onPick: (agent: string) => void }) {
  const shown = rows.slice(0, 12).map((row) => ({ ...row, name: prettyAgent(row.key) }));
  if (!shown.length) return <div className="h-64"><Empty text="No LLM calls in this period." /></div>;
  return (
    <ChartContainer config={agentConfig} className="aspect-auto w-full" style={{ height: Math.max(160, shown.length * 32 + 40) }}>
      <BarChart accessibilityLayer data={shown} layout="vertical" margin={{ left: 8, right: 16 }}>
        <CartesianGrid horizontal={false} strokeDasharray="4 4" />
        <XAxis type="number" tickLine={false} axisLine={false} tickFormatter={(value: number) => formatCost(value)} />
        <YAxis type="category" dataKey="name" tickLine={false} axisLine={false} width={140} />
        <ChartTooltip
          cursor={{ fill: 'var(--muted)', opacity: 0.4 }}
          content={(
            <UsageTooltip
              format={formatCost}
              rows={(payload) => [{ name: 'Cost', value: Number(payload[0].value) || 0, color: 'var(--chart-1)' }]}
              footer={(_shown, payload) => {
                const row = payload[0].payload as unknown as BreakdownRow;
                return `${row.cost_share_pct}% of spend · ${formatTokens(row.total_tokens)} tokens · ${formatCount(row.calls)} calls · ${row.stage ?? ''}`;
              }}
            />
          )}
        />
        <Bar
          dataKey="cost_usd" radius={[0, 4, 4, 0]} maxBarSize={22} isAnimationActive={false} className="cursor-pointer"
          onClick={(entry) => onPick(String((entry as unknown as { key: string }).key))}
        >
          {shown.map((row) => (
            <Cell key={row.key} fill="var(--color-cost_usd)" fillOpacity={selected && row.key !== selected ? 0.35 : 1} />
          ))}
        </Bar>
      </BarChart>
    </ChartContainer>
  );
}

const modelConfig = {
  prompt_tokens: { label: 'Input tokens', color: 'var(--chart-1)' },
  completion_tokens: { label: 'Output tokens', color: 'var(--chart-2)' },
} satisfies ChartConfig;

/** Input and output tokens per model, the 10 largest. A click on a bar filters by that model. */
export function ModelChart({ rows, onPick }: { rows: BreakdownRow[]; onPick: (model: string) => void }) {
  const shown = rows.slice(0, 10);
  if (!shown.length) return <div className="h-64"><Empty text="No LLM calls in this period." /></div>;
  const pick = (entry: unknown) => onPick(String((entry as { key: string }).key));
  return (
    <ChartContainer config={modelConfig} className="aspect-auto w-full" style={{ height: Math.max(160, shown.length * 32 + 40) }}>
      <BarChart accessibilityLayer data={shown} layout="vertical" margin={{ left: 8, right: 16 }}>
        <CartesianGrid horizontal={false} strokeDasharray="4 4" />
        <XAxis type="number" tickLine={false} axisLine={false} tickFormatter={(value: number) => formatTokens(value)} />
        <YAxis type="category" dataKey="key" tickLine={false} axisLine={false} width={140} />
        <ChartTooltip
          cursor={{ fill: 'var(--muted)', opacity: 0.4 }}
          content={(
            <UsageTooltip
              format={formatTokens}
              rows={(payload) => payload.map((item) => ({
                name: item.dataKey === 'prompt_tokens' ? 'Input' : 'Output',
                value: Number(item.value) || 0,
                color: item.dataKey === 'prompt_tokens' ? 'var(--chart-1)' : 'var(--chart-2)',
              }))}
              footer={(_shown, payload) => {
                const row = payload[0].payload as unknown as BreakdownRow;
                return `Cost: ${formatCost(row.cost_usd)} · ${formatCount(row.calls)} calls`;
              }}
            />
          )}
        />
        <Bar dataKey="prompt_tokens" stackId="tokens" fill="var(--color-prompt_tokens)" maxBarSize={22} isAnimationActive={false} className="cursor-pointer" onClick={pick} />
        <Bar
          dataKey="completion_tokens" stackId="tokens" fill="var(--color-completion_tokens)" radius={[0, 4, 4, 0]} maxBarSize={22}
          isAnimationActive={false} className="cursor-pointer" onClick={pick}
        />
      </BarChart>
    </ChartContainer>
  );
}
