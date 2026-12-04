// The colored left edge of metric cards and table rows. Whole class names, so Tailwind finds them.
export const edgeColor = {
  primary: 'border-l-chart-1',
  teal: 'border-l-chart-2',
  success: 'border-l-success',
  warning: 'border-l-warning',
  destructive: 'border-l-destructive',
} as const;

export type Edge = keyof typeof edgeColor;
