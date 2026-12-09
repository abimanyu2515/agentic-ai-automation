'use client';

import { Bar, BarChart, CartesianGrid, LabelList, Line, LineChart, PolarAngleAxis, RadialBar, RadialBarChart, XAxis, YAxis } from 'recharts';
import {
  type ChartConfig,
  ChartContainer,
  ChartLegend,
  ChartLegendContent,
  ChartTooltip,
  ChartTooltipContent,
} from '@/components/ui/chart';
import { casesPerRequirement, coverage, runsPerDay } from './sample-data';

const runKinds = {
  workspace: { label: 'Workspace', color: 'var(--chart-1)' },
  backend: { label: 'Backend', color: 'var(--chart-2)' },
  healing: { label: 'Self healing', color: 'var(--chart-3)' },
} satisfies ChartConfig;

export function RunsChart() {
  return (
    <ChartContainer config={runKinds} className="aspect-auto h-72 w-full">
      <LineChart accessibilityLayer data={runsPerDay} margin={{ left: 0, right: 16, top: 8 }}>
        <CartesianGrid vertical={false} strokeDasharray="4 4" />
        <XAxis dataKey="day" tickLine={false} axisLine={false} tickMargin={10} minTickGap={32} />
        <YAxis tickLine={false} axisLine={false} width={32} />
        <ChartTooltip content={<ChartTooltipContent indicator="line" />} />
        <ChartLegend itemSorter={null} content={<ChartLegendContent />} />
        {Object.keys(runKinds).map((kind) => (
          <Line
            key={kind}
            dataKey={kind}
            type="monotone"
            stroke={`var(--color-${kind})`}
            strokeWidth={2}
            strokeDasharray={kind === 'backend' ? '6 4' : undefined}
            dot={false}
            activeDot={{ r: 4 }}
            isAnimationActive={false}
          />
        ))}
      </LineChart>
    </ChartContainer>
  );
}

export function CasesChart() {
  return (
    <ChartContainer config={{ cases: { label: 'Test cases', color: 'var(--chart-1)' } }} className="aspect-auto h-60 w-full">
      <BarChart accessibilityLayer data={casesPerRequirement} layout="vertical" margin={{ right: 32 }}>
        <CartesianGrid horizontal={false} strokeDasharray="4 4" />
        <XAxis type="number" hide />
        <YAxis type="category" dataKey="requirement" tickLine={false} axisLine={false} width={72} />
        <ChartTooltip content={<ChartTooltipContent hideLabel />} />
        <Bar dataKey="cases" fill="var(--color-cases)" radius={[0, 4, 4, 0]} barSize={20} isAnimationActive={false}>
          <LabelList dataKey="cases" position="right" className="fill-foreground" />
        </Bar>
      </BarChart>
    </ChartContainer>
  );
}

export function CoverageChart() {
  // The first ring of the list is the outer one.
  const rings = coverage.map((item, index) => ({ ...item, fill: `var(--chart-${index + 1})` }));
  return (
    <div className="flex flex-col gap-4">
      <ChartContainer config={{ percent: { label: 'Percent' } }} className="mx-auto aspect-square h-40" aria-hidden>
        <RadialBarChart accessibilityLayer={false} data={[...rings].reverse()} startAngle={90} endAngle={-270} innerRadius="40%" outerRadius="105%" barSize={12}>
          <PolarAngleAxis type="number" domain={[0, 100]} tick={false} axisLine={false} />
          <RadialBar dataKey="percent" background cornerRadius={4} isAnimationActive={false} />
        </RadialBarChart>
      </ChartContainer>
      <ul className="flex flex-col gap-2">
        {rings.map((item) => (
          <li key={item.key} className="flex items-center gap-2">
            <span aria-hidden className="size-2.5 rounded-full" style={{ background: item.fill }} />
            <span className="text-muted-foreground">{item.label}</span>
            <span className="ml-auto font-semibold tabular-nums">{item.percent}%</span>
          </li>
        ))}
      </ul>
    </div>
  );
}
