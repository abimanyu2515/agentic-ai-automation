'use client';

import { useState } from 'react';
import { zodResolver } from '@hookform/resolvers/zod';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { PlugIcon, Trash2Icon } from 'lucide-react';
import { useForm } from 'react-hook-form';
import { toast } from 'sonner';
import { z } from 'zod';
import { Confirm } from '@/components/confirm';
import { LoadError, PageLoading } from '@/components/page';
import { useMe } from '@/components/shell/providers';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from '@/components/ui/empty';
import { Field, FieldError, FieldGroup, FieldLabel } from '@/components/ui/field';
import { Input } from '@/components/ui/input';
import { Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Spinner } from '@/components/ui/spinner';
import { Textarea } from '@/components/ui/textarea';
import { type ExternalTool, deleteExternalTool, listExternalTools, saveExternalTool } from '@/lib/api/settings';
import { can } from '@/lib/permissions';
import { keys } from '@/lib/query';
import { EXTERNAL_TOOLS, externalToolSchema } from '@/lib/settings';

type ToolType = (typeof EXTERNAL_TOOLS)[number]['type'];
const NONE = '__none__';

export function ExternalToolsTab() {
  const me = useMe();
  const canEdit = can(me, 'Settings.edit');
  const tools = useQuery({ queryKey: keys.externalTools, queryFn: listExternalTools });
  const [type, setType] = useState<ToolType | null>(null);
  const items = [{ value: NONE, label: 'Choose a tool' }, ...EXTERNAL_TOOLS.map((tool) => ({ value: tool.type, label: tool.label }))];

  return (
    <div className="flex flex-col gap-6">
      <p className="text-muted-foreground">Connect outside tools and services with their API key and address. FastAPI saves them to the .env file.</p>

      {canEdit && (
        <Card>
          <CardHeader>
            <CardTitle><h2>Add a tool</h2></CardTitle>
            <CardDescription>Choose a tool to fill in its usual name and address.</CardDescription>
          </CardHeader>
          <CardContent className="flex flex-col gap-6">
            <Field>
              <FieldLabel htmlFor="external-tool-select">Tool</FieldLabel>
              <Select items={items} value={type ?? NONE} onValueChange={(next: string | null) => setType(!next || next === NONE ? null : (next as ToolType))}>
                <SelectTrigger id="external-tool-select" className="w-full sm:w-80"><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectGroup>{items.map((item) => <SelectItem key={item.value} value={item.value}>{item.label}</SelectItem>)}</SelectGroup>
                </SelectContent>
              </Select>
            </Field>
            {/* A new form per tool, so each one starts from its own preset. */}
            {type && <ToolForm key={type} type={type} onDone={() => setType(null)} />}
          </CardContent>
        </Card>
      )}

      <Card>
        <CardHeader><CardTitle><h2>Configured tools</h2></CardTitle></CardHeader>
        <CardContent>
          {tools.error && <LoadError what="The tools" error={tools.error} onRetry={() => void tools.refetch()} />}
          {!tools.error && !tools.data && <PageLoading />}
          {tools.data?.length === 0 && (
            <Empty className="border">
              <EmptyHeader>
                <EmptyMedia variant="icon"><PlugIcon /></EmptyMedia>
                <EmptyTitle><h3>No tools yet</h3></EmptyTitle>
                <EmptyDescription>{canEdit ? 'Choose a tool above to add the first one.' : 'Nobody has added a tool yet.'}</EmptyDescription>
              </EmptyHeader>
            </Empty>
          )}
          {!!tools.data?.length && (
            <ul className="flex flex-col gap-3">
              {tools.data.map((tool) => <ToolRow key={tool.id} tool={tool} canEdit={canEdit} />)}
            </ul>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

function ToolRow({ tool, canEdit }: { tool: ExternalTool; canEdit: boolean }) {
  const client = useQueryClient();
  const remove = useMutation({
    mutationFn: () => deleteExternalTool(tool.id),
    onSuccess: () => {
      toast.success(`${tool.tool_name} deleted`);
      void client.invalidateQueries({ queryKey: keys.externalTools });
    },
  });
  return (
    <li className="flex flex-wrap items-center justify-between gap-3 rounded-lg border p-4">
      <div className="flex min-w-0 flex-col gap-1">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-semibold">{tool.tool_name}</span>
          <Badge variant="outline">{tool.tool_type}</Badge>
        </div>
        <span className="font-mono text-sm break-all text-muted-foreground">{tool.api_url}</span>
        {tool.description && <span className="text-sm text-muted-foreground">{tool.description}</span>}
      </div>
      {canEdit && (
        <Confirm
          title={`Delete ${tool.tool_name}?`}
          description="Its key and address are removed from the .env file."
          action="Delete"
          isPending={remove.isPending}
          onConfirm={() => remove.mutate()}
          trigger={<Button variant="outline" size="sm" aria-label={`Delete ${tool.tool_name}`}><Trash2Icon data-icon="inline-start" />Delete</Button>}
        />
      )}
    </li>
  );
}

function ToolForm({ type, onDone }: { type: ToolType; onDone: () => void }) {
  const preset = EXTERNAL_TOOLS.find((tool) => tool.type === type)!;
  const client = useQueryClient();
  const { register, handleSubmit, formState: { errors } } = useForm<z.infer<typeof externalToolSchema>>({
    resolver: zodResolver(externalToolSchema),
    defaultValues: { tool_name: preset.name, api_key: '', api_url: preset.url, description: '' },
  });
  const save = useMutation({
    mutationFn: saveExternalTool,
    onSuccess: (tool) => {
      toast.success(`${tool.tool_name} saved`);
      void client.invalidateQueries({ queryKey: keys.externalTools });
      onDone();
    },
  });

  const error = (id: string, name: keyof typeof errors) => ({
    'aria-invalid': !!errors[name],
    'aria-describedby': errors[name] ? `${id}-error` : undefined,
  });
  return (
    <form onSubmit={handleSubmit((values) => save.mutate({ ...values, tool_type: type }))} noValidate className="flex flex-col gap-6">
      <FieldGroup className="grid gap-4 md:grid-cols-2">
        <Field data-invalid={errors.tool_name ? true : undefined}>
          <FieldLabel htmlFor="tool-name">Tool name</FieldLabel>
          <Input id="tool-name" placeholder="My Adio instance" aria-required {...error('tool-name', 'tool_name')} {...register('tool_name')} />
          <FieldError id="tool-name-error" errors={[errors.tool_name]} />
        </Field>
        <Field data-invalid={errors.api_url ? true : undefined}>
          <FieldLabel htmlFor="tool-api-url">API URL</FieldLabel>
          <Input id="tool-api-url" placeholder="https://api.example.com" aria-required {...error('tool-api-url', 'api_url')} {...register('api_url')} />
          <FieldError id="tool-api-url-error" errors={[errors.api_url]} />
        </Field>
        <Field data-invalid={errors.api_key ? true : undefined}>
          <FieldLabel htmlFor="tool-api-key">API key</FieldLabel>
          <Input id="tool-api-key" type="password" autoComplete="new-password" aria-required {...error('tool-api-key', 'api_key')} {...register('api_key')} />
          <FieldError id="tool-api-key-error" errors={[errors.api_key]} />
        </Field>
        <Field className="md:col-span-2">
          <FieldLabel htmlFor="tool-description">Description (optional)</FieldLabel>
          <Textarea id="tool-description" placeholder="What this tool is used for" {...register('description')} />
        </Field>
      </FieldGroup>
      <div className="flex justify-end gap-2">
        <Button type="button" variant="outline" onClick={onDone}>Cancel</Button>
        <Button type="submit" disabled={save.isPending}>{save.isPending && <Spinner data-icon="inline-start" />}Save tool</Button>
      </div>
    </form>
  );
}
