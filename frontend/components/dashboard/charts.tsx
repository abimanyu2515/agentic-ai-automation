'use client';

import { Bar, BarChart, CartesianGrid, Cell, LabelList, Pie, PieChart, XAxis, YAxis } from 'recharts';
import {
  type ChartConfig, ChartContainer, ChartLegend, ChartLegendContent, ChartTooltip, ChartTooltipContent,
} from '@/components/ui/chart';

// The dashboard charts (spec 0014, task 10). Colors follow design.md: passed and
// failed use the status colors, other series take the chart slots in order.

export interface Slice {
  key: string;
  label: string;
  value: number;
  color: string;
}

/**
 * A ring of parts of a whole, with a legend that names each part and its count,
 * so color is never the only sign. The ring itself is hidden from screen readers.
 */
export function PartsChart({ slices, empty }: { slices: Slice[]; empty: string }) {
  const total = slices.reduce((sum, slice) => sum + slice.value, 0);
  const config = Object.fromEntries(slices.map((slice) => [slice.key, { label: slice.label, color: slice.color }])) satisfies ChartConfig;
  return (
    <div className="flex flex-col items-center gap-4 sm:flex-row sm:justify-center">
      {total > 0 ? (
        <ChartContainer config={config} className="aspect-square h-44" aria-hidden>
          <PieChart accessibilityLayer={false}>
            <ChartTooltip content={<ChartTooltipContent nameKey="key" hideLabel />} />
            <Pie
              data={slices.filter((slice) => slice.value > 0)} dataKey="value" nameKey="key"
              innerRadius="58%" outerRadius="100%" strokeWidth={2} stroke="var(--card)" isAnimationActive={false}
              // The ring is hidden from screen readers (the legend says it all), so it takes no tab stop either.
              rootTabIndex={-1}
            >
              {slices.filter((slice) => slice.value > 0).map((slice) => <Cell key={slice.key} fill={slice.color} />)}
            </Pie>
          </PieChart>
        </ChartContainer>
      ) : (
        <p className="flex h-44 items-center text-center text-sm text-muted-foreground">{empty}</p>
      )}
      <ul className="flex min-w-36 flex-col gap-2 text-sm">
        {slices.map((slice) => (
          <li key={slice.key} className="flex items-center gap-2">
            <span aria-hidden className="size-2.5 shrink-0 rounded-full" style={{ background: slice.color }} />
            <span className="text-muted-foreground">{slice.label}</span>
            <span className="ml-auto pl-4 font-mono font-semibold tabular-nums">{slice.value}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

const trendConfig = {
  passed: { label: 'Passed', color: 'var(--success)' },
  failed: { label: 'Failed', color: 'var(--destructive)' },
} satisfies ChartConfig;

/** Passed and failed runs per day, the last seven days with runs. */
export function TrendChart({ rows }: { rows: { day: string; passed: number; failed: number }[] }) {
  if (!rows.length) return <p className="flex h-60 items-center justify-center text-sm text-muted-foreground">No runs in the last seven days.</p>;
  return (
    <ChartContainer config={trendConfig} className="aspect-auto h-60 w-full">
      <BarChart accessibilityLayer data={rows} margin={{ left: 0, right: 8, top: 8 }}>
        <CartesianGrid vertical={false} strokeDasharray="4 4" />
        <XAxis dataKey="day" tickLine={false} axisLine={false} tickMargin={8} />
        <YAxis tickLine={false} axisLine={false} width={32} allowDecimals={false} />
        <ChartTooltip content={<ChartTooltipContent />} />
        <ChartLegend content={<ChartLegendContent />} />
        <Bar dataKey="passed" fill="var(--color-passed)" radius={[4, 4, 0, 0]} isAnimationActive={false} />
        <Bar dataKey="failed" fill="var(--color-failed)" radius={[4, 4, 0, 0]} isAnimationActive={false} />
      </BarChart>
    </ChartContainer>
  );
}

/** Requirements per business domain. */
export function DomainChart({ rows }: { rows: { domain: string; count: number }[] }) {
  if (!rows.length) return <p className="flex h-44 items-center justify-center text-sm text-muted-foreground">No requirements yet.</p>;
  return (
    <ChartContainer
      config={{ count: { label: 'Requirements', color: 'var(--chart-2)' } }}
      className="aspect-auto w-full" style={{ height: Math.max(176, rows.length * 36) }}
    >
      <BarChart accessibilityLayer data={rows} layout="vertical" margin={{ right: 32 }}>
        <CartesianGrid horizontal={false} strokeDasharray="4 4" />
        <XAxis type="number" hide allowDecimals={false} />
        <YAxis type="category" dataKey="domain" tickLine={false} axisLine={false} width={96} />
        <ChartTooltip content={<ChartTooltipContent hideLabel />} />
        <Bar dataKey="count" fill="var(--color-count)" radius={[0, 4, 4, 0]} barSize={20} isAnimationActive={false}>
          <LabelList dataKey="count" position="right" className="fill-foreground" />
        </Bar>
      </BarChart>
    </ChartContainer>
  );
}
