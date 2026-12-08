'use client';

import { useState } from 'react';
import { zodResolver } from '@hookform/resolvers/zod';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { KeyRoundIcon, LinkIcon, PlusIcon } from 'lucide-react';
import { useForm } from 'react-hook-form';
import { toast } from 'sonner';
import { z } from 'zod';
import { LoadError, PageLoading } from '@/components/page';
import { useMe } from '@/components/shell/providers';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Checkbox } from '@/components/ui/checkbox';
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Field, FieldError, FieldGroup, FieldLabel } from '@/components/ui/field';
import { Input } from '@/components/ui/input';
import { Spinner } from '@/components/ui/spinner';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import {
  type AdminUser, assignProjectUser, createUser, listRoles, listUsers, resetUserPassword, setUserActive,
} from '@/lib/api/settings';
import { can } from '@/lib/permissions';
import { keys } from '@/lib/query';
import { USER_ROLES, newUserSchema } from '@/lib/settings';
import { useMenuProject, useProjects } from '@/lib/use-project';
import { ChoiceField } from './fields';

type Open = { kind: 'password' | 'project'; user: AdminUser } | null;

export function UsersTab() {
  const me = useMe();
  const canCreate = can(me, 'Users.create');
  const canEdit = can(me, 'Users.edit');
  const users = useQuery({ queryKey: keys.users, queryFn: listUsers });
  const [isCreating, setCreating] = useState(false);
  const [open, setOpen] = useState<Open>(null);

  return (
    <div className="flex flex-col gap-6">
      <p className="text-muted-foreground">Create users, turn them off, reset their password, and give them a role in a project.</p>
      <Card>
        <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-3">
          <CardTitle><h2>Users</h2></CardTitle>
          {canCreate && <Button onClick={() => setCreating(true)}><PlusIcon data-icon="inline-start" />Create user</Button>}
        </CardHeader>
        <CardContent>
          {users.error && <LoadError what="The users" error={users.error} onRetry={() => void users.refetch()} />}
          {!users.error && !users.data && <PageLoading />}
          {users.data?.length === 0 && <p className="text-muted-foreground">No users yet.</p>}
          {!!users.data?.length && (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Name</TableHead>
                  <TableHead>Email</TableHead>
                  <TableHead>Global role</TableHead>
                  <TableHead>Status</TableHead>
                  {canEdit && <TableHead className="text-right">Actions</TableHead>}
                </TableRow>
              </TableHeader>
              <TableBody>
                {users.data.map((user) => (
                  <UserRow key={user.id} user={user} canEdit={canEdit} onOpen={(kind) => setOpen({ kind, user })} />
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>

      <CreateUserDialog open={isCreating} onOpenChange={setCreating} />
      <Dialog open={open?.kind === 'password'} onOpenChange={(isOpen) => !isOpen && setOpen(null)}>
        {open?.kind === 'password' && <PasswordDialog user={open.user} onDone={() => setOpen(null)} />}
      </Dialog>
      <Dialog open={open?.kind === 'project'} onOpenChange={(isOpen) => !isOpen && setOpen(null)}>
        {open?.kind === 'project' && <AssignDialog user={open.user} onDone={() => setOpen(null)} />}
      </Dialog>
    </div>
  );
}

function UserRow({ user, canEdit, onOpen }: { user: AdminUser; canEdit: boolean; onOpen: (kind: 'password' | 'project') => void }) {
  const client = useQueryClient();
  const status = useMutation({
    mutationFn: (isActive: boolean) => setUserActive(user.id, isActive),
    onSuccess: (_answer, isActive) => toast.success(`${user.full_name} ${isActive ? 'turned on' : 'turned off'}`),
    onSettled: () => void client.invalidateQueries({ queryKey: keys.users }),
  });
  const id = `user-active-${user.id}`;
  return (
    <TableRow edge={user.is_active ? 'success' : undefined}>
      <TableCell className="font-medium">{user.full_name}</TableCell>
      <TableCell className="break-all">{user.email}</TableCell>
      <TableCell><Badge variant="outline">{user.role}</Badge></TableCell>
      <TableCell>
        {canEdit ? (
          <div className="flex items-center gap-2">
            <Checkbox
              id={id} checked={status.isPending ? status.variables : user.is_active} disabled={status.isPending}
              onCheckedChange={(isOn) => status.mutate(isOn === true)}
            />
            <label htmlFor={id} className="text-sm">
              {user.is_active ? 'Active' : 'Turned off'}<span className="sr-only">, {user.full_name}</span>
            </label>
          </div>
        ) : (
          <Badge variant={user.is_active ? 'success' : 'secondary'}>{user.is_active ? 'Active' : 'Turned off'}</Badge>
        )}
      </TableCell>
      {canEdit && (
        <TableCell>
          <div className="flex justify-end gap-2">
            <Button variant="outline" size="sm" onClick={() => onOpen('project')} aria-label={`Give ${user.full_name} a role in a project`}>
              <LinkIcon data-icon="inline-start" />Map to project
            </Button>
            <Button variant="outline" size="sm" onClick={() => onOpen('password')} aria-label={`Reset the password of ${user.full_name}`}>
              <KeyRoundIcon data-icon="inline-start" />Reset password
            </Button>
          </div>
        </TableCell>
      )}
    </TableRow>
  );
}

function CreateUserDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Create user</DialogTitle>
          <DialogDescription>The user signs in with this email and password. Give them a role in a project afterwards.</DialogDescription>
        </DialogHeader>
        {open && <CreateUserForm onDone={() => onOpenChange(false)} />}
      </DialogContent>
    </Dialog>
  );
}

function CreateUserForm({ onDone }: { onDone: () => void }) {
  const client = useQueryClient();
  const { control, register, handleSubmit, setError, formState: { errors } } = useForm<z.infer<typeof newUserSchema>>({
    resolver: zodResolver(newUserSchema),
    defaultValues: { full_name: '', email: '', password: '', role: 'Project Manager' },
  });
  const create = useMutation({
    mutationFn: createUser,
    meta: { ownsErrors: true },
    onSuccess: (_answer, user) => {
      toast.success(`User ${user.email} created`);
      void client.invalidateQueries({ queryKey: keys.users });
      onDone();
    },
    onError: (error) => setError('root', { message: error.message }),
  });
  const aria = (id: string, name: keyof typeof errors) => ({ 'aria-invalid': !!errors[name], 'aria-describedby': errors[name] ? `${id}-error` : undefined });

  return (
    <form onSubmit={handleSubmit((values) => create.mutate(values))} noValidate className="contents">
      <FieldGroup>
        {errors.root && <p role="alert" className="text-sm text-destructive">{errors.root.message}</p>}
        <Field data-invalid={errors.full_name ? true : undefined}>
          <FieldLabel htmlFor="new-user-fullname">Full name</FieldLabel>
          <Input id="new-user-fullname" aria-required {...aria('new-user-fullname', 'full_name')} {...register('full_name')} />
          <FieldError id="new-user-fullname-error" errors={[errors.full_name]} />
        </Field>
        <Field data-invalid={errors.email ? true : undefined}>
          <FieldLabel htmlFor="new-user-email">Email</FieldLabel>
          <Input id="new-user-email" type="email" autoComplete="off" aria-required {...aria('new-user-email', 'email')} {...register('email')} />
          <FieldError id="new-user-email-error" errors={[errors.email]} />
        </Field>
        <Field data-invalid={errors.password ? true : undefined}>
          <FieldLabel htmlFor="new-user-password">Initial password</FieldLabel>
          <Input id="new-user-password" type="password" autoComplete="new-password" aria-required {...aria('new-user-password', 'password')} {...register('password')} />
          <FieldError id="new-user-password-error" errors={[errors.password]} />
        </Field>
        <ChoiceField control={control} name="role" id="new-user-role" label="Global role" options={USER_ROLES.map((role) => [role, role] as const)} />
      </FieldGroup>
      <DialogFooter>
        <DialogClose render={<Button type="button" variant="outline" />}>Cancel</DialogClose>
        <Button type="submit" disabled={create.isPending}>{create.isPending && <Spinner data-icon="inline-start" />}Create user</Button>
      </DialogFooter>
    </form>
  );
}

const passwordSchema = z.object({ password: z.string().min(1, 'Type the new password.') });

function PasswordDialog({ user, onDone }: { user: AdminUser; onDone: () => void }) {
  const { register, handleSubmit, formState: { errors } } = useForm<z.infer<typeof passwordSchema>>({
    resolver: zodResolver(passwordSchema), defaultValues: { password: '' },
  });
  const reset = useMutation({
    mutationFn: ({ password }: z.infer<typeof passwordSchema>) => resetUserPassword(user.id, password),
    onSuccess: () => {
      toast.success(`Password of ${user.full_name} reset`);
      onDone();
    },
  });
  return (
    <DialogContent>
      <DialogHeader>
        <DialogTitle>Reset password</DialogTitle>
        <DialogDescription>A new password for {user.full_name} ({user.email}). Tell them yourself: nothing is sent.</DialogDescription>
      </DialogHeader>
      <form onSubmit={handleSubmit((values) => reset.mutate(values))} noValidate className="contents">
        <Field data-invalid={errors.password ? true : undefined}>
          <FieldLabel htmlFor="reset-password">New password</FieldLabel>
          <Input
            id="reset-password" type="password" autoComplete="new-password" aria-required
            aria-invalid={!!errors.password} aria-describedby={errors.password ? 'reset-password-error' : undefined} {...register('password')}
          />
          <FieldError id="reset-password-error" errors={[errors.password]} />
        </Field>
        <DialogFooter>
          <DialogClose render={<Button type="button" variant="outline" />}>Cancel</DialogClose>
          <Button type="submit" disabled={reset.isPending}>{reset.isPending && <Spinner data-icon="inline-start" />}Reset password</Button>
        </DialogFooter>
      </form>
    </DialogContent>
  );
}

const assignSchema = z.object({
  projectId: z.string().min(1, 'Choose a project.'),
  roleId: z.string().min(1, 'Choose a role.'),
});

function AssignDialog({ user, onDone }: { user: AdminUser; onDone: () => void }) {
  const me = useMe();
  const canReadRoles = can(me, 'Roles.view');
  const projects = useProjects();
  const menuProject = useMenuProject();
  const roles = useQuery({ queryKey: keys.roles, queryFn: listRoles, enabled: canReadRoles });
  const { control, handleSubmit } = useForm<z.infer<typeof assignSchema>>({
    resolver: zodResolver(assignSchema),
    defaultValues: { projectId: menuProject?.id ?? '', roleId: '' },
  });
  const assign = useMutation({
    mutationFn: ({ projectId, roleId }: z.infer<typeof assignSchema>) => assignProjectUser(projectId, user.id, roleId),
    onSuccess: (_answer, { projectId }) => {
      const name = projects.data?.find(({ id }) => id === projectId)?.name ?? 'the project';
      toast.success(`${user.full_name} now has a role in ${name}`);
      onDone();
    },
  });

  return (
    <DialogContent>
      <DialogHeader>
        <DialogTitle>Map to project</DialogTitle>
        <DialogDescription>Give {user.full_name} ({user.email}) a role in one project. It replaces their role there, if they had one.</DialogDescription>
      </DialogHeader>
      {!canReadRoles ? (
        <p className="text-sm text-muted-foreground">Choosing a role needs the permission Roles.view.</p>
      ) : roles.error ? (
        <LoadError what="The roles" error={roles.error} onRetry={() => void roles.refetch()} />
      ) : !roles.data || !projects.data ? (
        <PageLoading />
      ) : (
        <form onSubmit={handleSubmit((values) => assign.mutate(values))} noValidate className="contents">
          <FieldGroup>
            <ChoiceField
              control={control} name="projectId" id="assign-project" label="Project" placeholder="Choose a project"
              options={projects.data.map(({ id, name }) => [id, name] as const)}
            />
            <ChoiceField
              control={control} name="roleId" id="assign-role-id" label="Role in the project" placeholder="Choose a role"
              options={roles.data.map(({ id, name }) => [id, name] as const)}
              description="Their global role stays as it is."
            />
          </FieldGroup>
          <DialogFooter>
            <DialogClose render={<Button type="button" variant="outline" />}>Cancel</DialogClose>
            <Button type="submit" disabled={assign.isPending}>{assign.isPending && <Spinner data-icon="inline-start" />}Assign role</Button>
          </DialogFooter>
        </form>
      )}
    </DialogContent>
  );
}
