'use client';

import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { LoadError, PageLoading } from '@/components/page';
import { useMe } from '@/components/shell/providers';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Checkbox } from '@/components/ui/checkbox';
import { Field, FieldLabel } from '@/components/ui/field';
import { Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Spinner } from '@/components/ui/spinner';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { type PermissionMatrix, type Role, getPermissionMatrix, listRoles, saveRolePermissions } from '@/lib/api/settings';
import { can } from '@/lib/permissions';
import { keys } from '@/lib/query';
import { ACTIONS, matrixModules, permissionIdsOf, permissionOf } from '@/lib/settings';

export function RbacTab() {
  const roles = useQuery({ queryKey: keys.roles, queryFn: listRoles });
  const matrix = useQuery({ queryKey: keys.permissionMatrix, queryFn: getPermissionMatrix });
  const [chosen, choose] = useState<string | null>(null);

  const error = roles.error ?? matrix.error;
  if (error) return <LoadError what="The access rights" error={error} onRetry={() => { void roles.refetch(); void matrix.refetch(); }} />;
  if (!roles.data || !matrix.data) return <PageLoading />;
  const role = roles.data.find(({ id }) => id === chosen) ?? roles.data[0];
  if (!role) return <p className="text-muted-foreground">There are no roles yet.</p>;

  return (
    <div className="flex flex-col gap-6">
      <p className="text-muted-foreground">What each role may do in each module. FastAPI checks these on every request.</p>
      <Field className="sm:max-w-80">
        <FieldLabel htmlFor="rbac-role-select">Role</FieldLabel>
        <Select
          items={roles.data.map(({ id, name }) => ({ value: id, label: name }))}
          value={role.id} onValueChange={(next: string | null) => next && choose(next)}
        >
          <SelectTrigger id="rbac-role-select" className="w-full"><SelectValue /></SelectTrigger>
          <SelectContent>
            <SelectGroup>{roles.data.map(({ id, name }) => <SelectItem key={id} value={id}>{name}</SelectItem>)}</SelectGroup>
          </SelectContent>
        </Select>
      </Field>
      {/* A new grid per role, so unsaved ticks of one role never carry over to another. */}
      <Grid key={role.id} role={role} matrix={matrix.data} />
    </div>
  );
}

function Grid({ role, matrix }: { role: Role; matrix: PermissionMatrix }) {
  const me = useMe();
  const canEdit = can(me, 'Permissions.edit');
  const client = useQueryClient();
  const [checked, setChecked] = useState(() => permissionIdsOf(matrix, role.id));
  const modules = matrixModules(matrix.permissions);

  const save = useMutation({
    mutationFn: () => saveRolePermissions(role.id, [...checked]),
    onSuccess: () => {
      toast.success(`Permissions of ${role.name} saved`);
      void client.invalidateQueries({ queryKey: keys.permissionMatrix });
      // The signed in user's own role may have changed, and with it the menu.
      void client.invalidateQueries({ queryKey: keys.me });
    },
  });

  const toggle = (permissionId: string, isOn: boolean) => setChecked((current) => {
    const next = new Set(current);
    if (isOn) next.add(permissionId);
    else next.delete(permissionId);
    return next;
  });

  return (
    <Card>
      <CardHeader>
        <CardTitle><h2>Permissions of {role.name}</h2></CardTitle>
        <CardDescription>
          {role.name === 'Superadmin' ? 'Superadmin passes every check, whatever is ticked here. ' : ''}
          {canEdit ? 'Saving replaces every permission of the role.' : 'Your role can read these, not change them.'}
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead scope="col">Module</TableHead>
              {ACTIONS.map((action) => <TableHead key={action} scope="col" className="text-center capitalize">{action}</TableHead>)}
            </TableRow>
          </TableHeader>
          <TableBody>
            {modules.map((module) => (
              <TableRow key={module}>
                <TableHead scope="row" className="font-medium">{module}</TableHead>
                {ACTIONS.map((action) => {
                  const permission = permissionOf(matrix.permissions, module, action);
                  return (
                    <TableCell key={action} className="text-center">
                      {permission ? (
                        <Checkbox
                          aria-label={`${module} ${action}`} checked={checked.has(permission.id)} disabled={!canEdit || save.isPending}
                          onCheckedChange={(isOn) => toggle(permission.id, isOn === true)} className="mx-auto"
                        />
                      ) : (
                        <>
                          <span aria-hidden className="text-muted-foreground">–</span>
                          <span className="sr-only">No such permission</span>
                        </>
                      )}
                    </TableCell>
                  );
                })}
              </TableRow>
            ))}
          </TableBody>
        </Table>
        {canEdit && (
          <div className="flex justify-end">
            <Button onClick={() => save.mutate()} disabled={save.isPending}>
              {save.isPending && <Spinner data-icon="inline-start" />}Save permissions
            </Button>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
