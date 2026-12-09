'use client';

import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ChevronDownIcon, ChevronRightIcon } from 'lucide-react';
import { toast } from 'sonner';
import { LoadError, PageLoading } from '@/components/page';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Field, FieldError, FieldLabel } from '@/components/ui/field';
import { Input } from '@/components/ui/input';
import { Spinner } from '@/components/ui/spinner';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import {
  type Budget, type Price, type UsageSettings, getPricing, getUsageSettings, saveUsageSettings,
} from '@/lib/api/token-usage';
import { keys } from '@/lib/query';
import { BUDGET_STATES, PRICE_SOURCES, budgetProblem, formatCost, priceOverrides } from '@/lib/token-usage';
import { cn } from '@/lib/utils';

/** Saves a change to the budget or prices on top of the current settings, as the old view did. */
function useSaveSettings(onSaved: () => void) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (change: (current: UsageSettings) => UsageSettings) => saveUsageSettings(change(await getUsageSettings())),
    onSuccess: (saved) => {
      client.setQueryData(keys.tokenUsageView('settings'), saved);
      void client.invalidateQueries({ queryKey: keys.tokenUsage });
      onSaved();
    },
  });
}

const stateTone = { ok: 'text-success', warning: 'text-warning', exceeded: 'text-destructive', none: 'text-muted-foreground' } as const;
const meterTone = { ok: 'bg-success', warning: 'bg-warning', exceeded: 'bg-destructive', none: 'bg-muted-foreground' } as const;

export function BudgetCard({ budget, isProject, canEdit }: { budget: Budget; isProject: boolean; canEdit: boolean }) {
  const [isEditing, setEditing] = useState(false);
  const [amount, setAmount] = useState(String(budget.monthly_budget_usd || 0));
  const [threshold, setThreshold] = useState(String(budget.alert_threshold_pct ?? 80));
  const [problem, setProblem] = useState<string | null>(null);
  const save = useSaveSettings(() => {
    toast.success('Budget saved');
    setEditing(false);
  });

  const hasBudget = budget.monthly_budget_usd > 0;
  const used = Math.min(budget.used_pct || 0, 100);
  const projected = Math.min(budget.projected_pct || 0, 100);
  const submit = (event: React.FormEvent) => {
    event.preventDefault();
    const value = Number(amount);
    const alertAt = Number(threshold);
    const reason = amount.trim() === '' || threshold.trim() === '' ? budgetProblem(Number.NaN, alertAt) : budgetProblem(value, alertAt);
    setProblem(reason);
    if (!reason) save.mutate((current) => ({ ...current, monthly_budget_usd: value, alert_threshold_pct: alertAt }));
  };

  return (
    <Card className="h-full">
      <CardHeader className="flex flex-row items-start justify-between gap-3">
        <div className="flex flex-col gap-1">
          <CardTitle><h2>Monthly budget</h2></CardTitle>
          <CardDescription className={cn('font-medium', stateTone[budget.state])}>{BUDGET_STATES[budget.state] ?? budget.state}</CardDescription>
        </div>
        {canEdit && (
          <Button variant="outline" size="sm" aria-expanded={isEditing} aria-controls="budget-form" onClick={() => setEditing(!isEditing)}>
            {isEditing ? 'Close' : 'Edit'}
          </Button>
        )}
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <dl className="grid grid-cols-2 gap-4">
          <div className="flex flex-col gap-1">
            <dt className="text-xs font-medium tracking-wide text-muted-foreground uppercase">Month to date</dt>
            <dd className="font-mono text-xl font-semibold">{formatCost(budget.month_to_date_usd)}</dd>
          </div>
          <div className="flex flex-col gap-1">
            <dt className="text-xs font-medium tracking-wide text-muted-foreground uppercase">Projected month end</dt>
            <dd className="font-mono text-xl font-semibold">{formatCost(budget.projected_month_end_usd)}</dd>
          </div>
        </dl>
        {hasBudget ? (
          <div className="flex flex-col gap-2">
            <div
              role="meter" aria-label="Budget used" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(used)}
              className="relative h-2.5 overflow-hidden rounded-full bg-muted"
            >
              <div className="absolute inset-y-0 left-0 bg-muted-foreground/40" style={{ width: `${projected}%` }} />
              <div className={cn('absolute inset-y-0 left-0', meterTone[budget.state])} style={{ width: `${used}%` }} />
              <div className="absolute inset-y-0 w-0.5 bg-foreground" style={{ left: `${Math.min(budget.alert_threshold_pct, 100)}%` }} />
            </div>
            <p className="text-sm text-muted-foreground">
              {(budget.used_pct || 0).toFixed(1)}% of {formatCost(budget.monthly_budget_usd)} used, alert at {budget.alert_threshold_pct}%.
              Spend of {isProject ? 'this project' : 'all your projects'}.
            </p>
          </div>
        ) : (
          <p className="text-sm text-muted-foreground">Set a monthly budget to follow spend against it, and get a warning before you run over.</p>
        )}
        {isEditing && (
          <form id="budget-form" onSubmit={submit} noValidate className="flex flex-col gap-3 border-t pt-4">
            <div className="grid grid-cols-2 gap-3">
              <Field>
                <FieldLabel htmlFor="budget-amount">Monthly budget (USD)</FieldLabel>
                <Input id="budget-amount" type="number" min={0} step={0.01} value={amount} onChange={(event) => setAmount(event.target.value)} />
              </Field>
              <Field>
                <FieldLabel htmlFor="budget-threshold">Alert at (% of budget)</FieldLabel>
                <Input id="budget-threshold" type="number" min={0} max={100} step={1} value={threshold} onChange={(event) => setThreshold(event.target.value)} />
              </Field>
            </div>
            {problem && <FieldError>{problem}</FieldError>}
            <div className="flex justify-end">
              <Button type="submit" size="sm" disabled={save.isPending}>{save.isPending && <Spinner data-icon="inline-start" />}Save budget</Button>
            </div>
          </form>
        )}
      </CardContent>
    </Card>
  );
}

export function PricingSection({ canEdit }: { canEdit: boolean }) {
  const [isOpen, setOpen] = useState(false);
  const Chevron = isOpen ? ChevronDownIcon : ChevronRightIcon;
  return (
    <Card>
      <CardHeader>
        <CardTitle>
          <h2>
            <button
              type="button" aria-expanded={isOpen} aria-controls="model-pricing" onClick={() => setOpen(!isOpen)}
              className="inline-flex items-center gap-2 rounded-sm outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
            >
              <Chevron aria-hidden className="size-4" />Model pricing
            </button>
          </h2>
        </CardTitle>
        <CardDescription>USD per 1M tokens. A change applies to new calls.</CardDescription>
      </CardHeader>
      {isOpen && <CardContent id="model-pricing"><PricingTable canEdit={canEdit} /></CardContent>}
    </Card>
  );
}

function PricingTable({ canEdit }: { canEdit: boolean }) {
  const pricing = useQuery({ queryKey: keys.tokenUsageView('pricing'), queryFn: getPricing });
  const [edits, setEdits] = useState<Record<string, Partial<Record<keyof Price, string>>>>({});
  const [problem, setProblem] = useState<string | null>(null);
  const save = useSaveSettings(() => {
    toast.success('Prices saved');
    setEdits({});
  });

  if (pricing.error) return <LoadError what="The prices" error={pricing.error} onRetry={() => void pricing.refetch()} />;
  if (!pricing.data) return <PageLoading />;
  if (!pricing.data.length) return <p className="text-muted-foreground">No models are set up yet.</p>;
  const rows = pricing.data;

  const valueOf = (model: string, kind: keyof Price) => edits[model]?.[kind] ?? String(rows.find((row) => row.model === model)?.[kind] ?? 0);
  const edit = (model: string, kind: keyof Price, value: string) => setEdits((current) => ({ ...current, [model]: { ...current[model], [kind]: value } }));
  const savePrices = () => {
    const typed = Object.fromEntries(rows.map(({ model }) => [model, {
      input_per_1m: Number(valueOf(model, 'input_per_1m')),
      output_per_1m: Number(valueOf(model, 'output_per_1m')),
    }]));
    // Checked before sending: a price below 0, or not a number, stops the save.
    const isValid = priceOverrides({}, rows, typed) !== null;
    setProblem(isValid ? null : 'Every price must be a number of 0 or more.');
    if (!isValid) return;
    save.mutate((current) => ({ ...current, pricing_overrides: priceOverrides(current.pricing_overrides ?? {}, rows, typed)! }));
  };
  const resetPrice = (model: string) => save.mutate((current) => {
    const overrides = { ...current.pricing_overrides };
    delete overrides[model];
    return { ...current, pricing_overrides: overrides };
  });

  return (
    <div className="flex flex-col gap-4">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Model</TableHead>
            <TableHead>Provider</TableHead>
            <TableHead>Roles</TableHead>
            <TableHead>Source</TableHead>
            <TableHead className="text-right">Input $ per 1M</TableHead>
            <TableHead className="text-right">Output $ per 1M</TableHead>
            {canEdit && <TableHead><span className="sr-only">Actions</span></TableHead>}
          </TableRow>
        </TableHeader>
        <TableBody>
          {rows.map((row) => (
            <TableRow key={row.model}>
              <TableCell>
                <span className="font-semibold">{row.model}</span>
                <span className="block font-mono text-xs text-muted-foreground">{row.model_string}</span>
              </TableCell>
              <TableCell>{row.provider}</TableCell>
              <TableCell>{row.roles.join(', ') || '–'}</TableCell>
              <TableCell><Badge variant="outline">{PRICE_SOURCES[row.source] ?? row.source}</Badge></TableCell>
              {(['input_per_1m', 'output_per_1m'] as const).map((kind) => (
                <TableCell key={kind} className="text-right">
                  {canEdit ? (
                    <Input
                      type="number" min={0} step={0.0001} className="ml-auto w-28 text-right font-mono"
                      aria-label={`${kind === 'input_per_1m' ? 'Input' : 'Output'} price of ${row.model}, USD per 1M tokens`}
                      value={valueOf(row.model, kind)} onChange={(event) => edit(row.model, kind, event.target.value)}
                    />
                  ) : <span className="font-mono tabular-nums">{row[kind]}</span>}
                </TableCell>
              ))}
              {canEdit && (
                <TableCell className="text-right">
                  {row.source === 'override' && (
                    <Button variant="outline" size="sm" disabled={save.isPending} onClick={() => resetPrice(row.model)} aria-label={`Use the default price of ${row.model}`}>
                      Use default
                    </Button>
                  )}
                </TableCell>
              )}
            </TableRow>
          ))}
        </TableBody>
      </Table>
      {canEdit && (
        <div className="flex flex-wrap items-center justify-end gap-3">
          {problem && <FieldError>{problem}</FieldError>}
          <span className="text-sm text-muted-foreground">A price you change is saved as a custom price. Past calls keep the cost they were recorded with.</span>
          <Button onClick={savePrices} disabled={save.isPending}>{save.isPending && <Spinner data-icon="inline-start" />}Save prices</Button>
        </div>
      )}
    </div>
  );
}
