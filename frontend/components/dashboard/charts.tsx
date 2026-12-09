'use client';

import { Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, LabelList, XAxis, YAxis } from 'recharts';
import { type ChartConfig, ChartContainer, ChartTooltip, ChartTooltipContent } from '@/components/ui/chart';
import { cn } from '@/lib/utils';

// The dashboard charts (spec 0014, task 10), in the look of design/des_3.png.
// Colors follow design.md: passed and failed use the status colors, other
// series take the chart slots in order. Every chart has a text twin (a legend,
// a label or a list), so color is never the only sign.

export interface Slice {
  key: string;
  label: string;
  value: number;
  color: string;
}

const CHART_SLOTS = ['var(--chart-1)', 'var(--chart-2)', 'var(--chart-3)', 'var(--chart-4)', 'var(--chart-5)'];

/**
 * A round gauge with the share in its middle. `tone="inverse"` is for the
 * colored hero card, where the ring is white on the gradient.
 */
export function RingGauge({ percent, display, label, color = 'var(--chart-2)', tone = 'default', size = 'md' }: {
  percent: number;
  /** The text in the middle, when it should read exactly as FastAPI sent it. */
  display?: string;
  label: string;
  color?: string;
  tone?: 'default' | 'inverse';
  size?: 'sm' | 'md';
}) {
  const value = Math.max(0, Math.min(100, percent));
  const radius = 42;
  const length = 2 * Math.PI * radius;
  const isInverse = tone === 'inverse';
  return (
    <div className={cn('relative shrink-0', size === 'sm' ? 'size-24' : 'size-36')}>
      <svg viewBox="0 0 100 100" className="size-full -rotate-90" aria-hidden>
        <circle cx="50" cy="50" r={radius} fill="none" strokeWidth="10" className={isInverse ? 'stroke-white/25' : 'stroke-muted'} />
        {value > 0 && (
          <circle
            cx="50" cy="50" r={radius} fill="none" strokeWidth="10" strokeLinecap="round"
            stroke={isInverse ? '#ffffff' : color} strokeDasharray={`${(value / 100) * length} ${length}`}
          />
        )}
      </svg>
      <div className="absolute inset-0 flex flex-col items-center justify-center text-center">
        <span className={cn('font-heading font-bold tabular-nums', size === 'sm' ? 'text-lg' : 'text-2xl')}>{display ?? `${value}%`}</span>
        <span className={cn('text-[0.7rem] leading-tight', isInverse ? 'text-white' : 'text-muted-foreground')}>{label}</span>
      </div>
    </div>
  );
}

/** Labelled progress bars, one per part, like the region list of the design. */
export function ProgressRows({ slices, empty }: { slices: Slice[]; empty: string }) {
  const total = slices.reduce((sum, slice) => sum + slice.value, 0);
  if (!total) return <p className="text-sm text-muted-foreground">{empty}</p>;
  return (
    <ul className="flex flex-col gap-4">
      {slices.map((slice) => {
        const share = Math.round((slice.value / total) * 100);
        return (
          <li key={slice.key} className="flex flex-col gap-1.5">
            <div className="flex items-baseline justify-between gap-2 text-sm">
              <span className="font-medium">{slice.label}</span>
              <span className="font-mono text-xs text-muted-foreground tabular-nums">{slice.value} · {share}%</span>
            </div>
            <div aria-hidden className="h-2 overflow-hidden rounded-full bg-muted">
              <div className="h-full rounded-full" style={{ width: `${share}%`, background: slice.color }} />
            </div>
          </li>
        );
      })}
    </ul>
  );
}

const trendConfig = {
  passed: { label: 'Passed', color: 'var(--success)' },
  failed: { label: 'Failed', color: 'var(--destructive)' },
} satisfies ChartConfig;

/** Passed and failed runs per day, the last seven days with runs, as smooth lines. */
export function TrendChart({ rows }: { rows: { day: string; passed: number; failed: number }[] }) {
  if (!rows.length) return <p className="flex h-64 items-center justify-center text-sm text-muted-foreground">No runs in the last seven days.</p>;
  return (
    <div className="flex flex-col gap-3">
      <ul className="flex gap-4 text-xs text-muted-foreground">
        {Object.entries(trendConfig).map(([key, { label, color }]) => (
          <li key={key} className="flex items-center gap-1.5">
            <span aria-hidden className="h-1 w-4 rounded-full" style={{ background: color }} />
            {label}
          </li>
        ))}
      </ul>
      <ChartContainer config={trendConfig} className="aspect-auto h-60 w-full">
        <AreaChart accessibilityLayer data={rows} margin={{ left: 0, right: 12, top: 12 }}>
          <defs>
            {Object.keys(trendConfig).map((key) => (
              <linearGradient key={key} id={`trend-${key}`} x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor={`var(--color-${key})`} stopOpacity={0.22} />
                <stop offset="100%" stopColor={`var(--color-${key})`} stopOpacity={0} />
              </linearGradient>
            ))}
          </defs>
          <CartesianGrid vertical={false} strokeDasharray="4 4" />
          <XAxis dataKey="day" tickLine={false} axisLine={false} tickMargin={10} />
          <YAxis tickLine={false} axisLine={false} width={32} allowDecimals={false} />
          <ChartTooltip content={<ChartTooltipContent />} />
          {Object.keys(trendConfig).map((key) => (
            <Area
              key={key} dataKey={key} type="monotone" stroke={`var(--color-${key})`} strokeWidth={3} fill={`url(#trend-${key})`}
              dot={false} activeDot={{ r: 5, strokeWidth: 2, stroke: 'var(--card)' }} isAnimationActive={false}
            />
          ))}
        </AreaChart>
      </ChartContainer>
    </div>
  );
}

/** Requirements per business domain, as rounded upright bars in the chart colors. */
export function DomainChart({ rows }: { rows: { domain: string; count: number }[] }) {
  if (!rows.length) return <p className="flex h-64 items-center justify-center text-sm text-muted-foreground">No requirements yet.</p>;
  return (
    <ChartContainer config={{ count: { label: 'Requirements', color: 'var(--chart-1)' } }} className="aspect-auto h-64 w-full">
      <BarChart accessibilityLayer data={rows} margin={{ top: 24, left: 0, right: 0 }}>
        <CartesianGrid vertical={false} strokeDasharray="4 4" />
        <XAxis dataKey="domain" tickLine={false} axisLine={false} tickMargin={8} interval={0} />
        <YAxis hide allowDecimals={false} />
        <ChartTooltip cursor={false} content={<ChartTooltipContent hideLabel />} />
        <Bar dataKey="count" radius={8} maxBarSize={36} isAnimationActive={false}>
          {rows.map((row, index) => <Cell key={row.domain} fill={CHART_SLOTS[index % CHART_SLOTS.length]} />)}
          <LabelList dataKey="count" position="top" className="fill-foreground" fontSize={12} />
        </Bar>
      </BarChart>
    </ChartContainer>
  );
}
