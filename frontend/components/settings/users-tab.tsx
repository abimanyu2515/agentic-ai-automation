'use client';

import { useState } from 'react';
import { zodResolver } from '@hookform/resolvers/zod';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { CheckIcon, KeyRoundIcon, LinkIcon, XIcon } from 'lucide-react';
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
  AlertDialog, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle,
} from '@/components/ui/alert-dialog';
import {
  type AdminUser, type PendingUser, approveUser, assignProjectUser, listPendingUsers, listRoles, listUsers, rejectUser,
  resetUserPassword, setUserActive,
} from '@/lib/api/settings';
import { can } from '@/lib/permissions';
import { keys } from '@/lib/query';
import { DEFAULT_APPROVAL_ROLE, USER_ROLES } from '@/lib/settings';
import { useMenuProject, useProjects } from '@/lib/use-project';
import { ChoiceField } from './fields';

type Open = { kind: 'password' | 'project'; user: AdminUser } | null;
type Decide = { kind: 'approve' | 'reject'; user: PendingUser } | null;

export function UsersTab() {
  const me = useMe();
  const canEdit = can(me, 'Users.edit');
  const canDecide = can(me, 'Users.approve');
  const users = useQuery({ queryKey: keys.users, queryFn: listUsers });
  const [open, setOpen] = useState<Open>(null);

  return (
    <div className="flex flex-col gap-6">
      <p className="text-muted-foreground">
        People ask for an account on the sign up page. Approve them with a role, turn users off, reset their password, and give them a role in a project.
      </p>
      {canDecide && <PendingRequests />}
      <Card>
        <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-3">
          <CardTitle><h2>Users</h2></CardTitle>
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

/** Sign up requests (spec 0027): approve with a role, or reject, which deletes the account. */
function PendingRequests() {
  const pending = useQuery({ queryKey: keys.pendingUsers, queryFn: listPendingUsers });
  const [decide, setDecide] = useState<Decide>(null);
  const count = pending.data?.length ?? 0;

  return (
    <Card>
      <CardHeader className="flex flex-row flex-wrap items-center gap-3">
        <CardTitle><h2>Sign up requests</h2></CardTitle>
        {count > 0 && <Badge variant="warning">{count} waiting</Badge>}
      </CardHeader>
      <CardContent>
        {pending.error && <LoadError what="The sign up requests" error={pending.error} onRetry={() => void pending.refetch()} />}
        {!pending.error && !pending.data && <PageLoading />}
        {pending.data?.length === 0 && <p className="text-muted-foreground">No one is waiting.</p>}
        {!!pending.data?.length && (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Name</TableHead>
                <TableHead>Email</TableHead>
                <TableHead>Signed up with</TableHead>
                <TableHead>Asked</TableHead>
                <TableHead className="text-right">Decision</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {pending.data.map((request) => (
                <TableRow key={request.id}>
                  <TableCell className="font-medium">{request.full_name || '—'}</TableCell>
                  <TableCell className="break-all">
                    {request.email}{' '}
                    {request.email_verified
                      ? <Badge variant="success">Confirmed</Badge>
                      : <Badge variant="secondary">Not confirmed yet</Badge>}
                  </TableCell>
                  <TableCell>{request.providers.map(providerName).join(', ') || '—'}</TableCell>
                  <TableCell>{new Date(request.created_at).toLocaleString()}</TableCell>
                  <TableCell>
                    <div className="flex justify-end gap-2">
                      <Button size="sm" onClick={() => setDecide({ kind: 'approve', user: request })} aria-label={`Approve ${request.email}`}>
                        <CheckIcon data-icon="inline-start" />Approve
                      </Button>
                      <Button variant="outline" size="sm" onClick={() => setDecide({ kind: 'reject', user: request })} aria-label={`Reject ${request.email}`}>
                        <XIcon data-icon="inline-start" />Reject
                      </Button>
                    </div>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </CardContent>
      <Dialog open={decide?.kind === 'approve'} onOpenChange={(isOpen) => !isOpen && setDecide(null)}>
        {decide?.kind === 'approve' && <ApproveDialog request={decide.user} onDone={() => setDecide(null)} />}
      </Dialog>
      {decide?.kind === 'reject' && <RejectDialog request={decide.user} onDone={() => setDecide(null)} />}
    </Card>
  );
}

const providerName = (provider: string) =>
  ({ email: 'Email', google: 'Google', github: 'GitHub' } as Record<string, string>)[provider] ?? provider;

const approveSchema = z.object({ role: z.enum(USER_ROLES) });

function ApproveDialog({ request, onDone }: { request: PendingUser; onDone: () => void }) {
  const me = useMe();
  const client = useQueryClient();
  // Only a Superadmin may make another one; FastAPI checks it too.
  const roles = USER_ROLES.filter((role) => role !== 'Superadmin' || me.role === 'Superadmin');
  const { control, handleSubmit } = useForm<z.infer<typeof approveSchema>>({
    resolver: zodResolver(approveSchema), defaultValues: { role: DEFAULT_APPROVAL_ROLE },
  });
  const approve = useMutation({
    mutationFn: ({ role }: z.infer<typeof approveSchema>) => approveUser(request.id, role),
    onSuccess: (_answer, { role }) => {
      toast.success(`${request.email} approved as ${role}. They get an email.`);
      onDone();
    },
    onSettled: () => void client.invalidateQueries({ queryKey: keys.users }),
  });
  return (
    <DialogContent>
      <DialogHeader>
        <DialogTitle>Approve {request.full_name || request.email}</DialogTitle>
        <DialogDescription>
          {request.email} can sign in after this, with the role you choose.
          {!request.email_verified && ' They have not confirmed their email address yet, so they must do that first.'}
        </DialogDescription>
      </DialogHeader>
      <form onSubmit={handleSubmit((values) => approve.mutate(values))} noValidate className="contents">
        <ChoiceField
          control={control} name="role" id="approve-role" label="Global role"
          options={roles.map((role) => [role, role] as const)}
          description="Stakeholder can only view. Give a role in a project afterwards with Map to project."
        />
        <DialogFooter>
          <DialogClose render={<Button type="button" variant="outline" />}>Cancel</DialogClose>
          <Button type="submit" disabled={approve.isPending}>{approve.isPending && <Spinner data-icon="inline-start" />}Approve</Button>
        </DialogFooter>
      </form>
    </DialogContent>
  );
}

function RejectDialog({ request, onDone }: { request: PendingUser; onDone: () => void }) {
  const client = useQueryClient();
  const reject = useMutation({
    mutationFn: () => rejectUser(request.id),
    onSuccess: () => {
      toast.success(`Request of ${request.email} rejected. They get an email.`);
      onDone();
    },
    onSettled: () => void client.invalidateQueries({ queryKey: keys.pendingUsers }),
  });
  return (
    <AlertDialog open onOpenChange={(isOpen) => !isOpen && !reject.isPending && onDone()}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>Reject {request.email}?</AlertDialogTitle>
          <AlertDialogDescription>Their account and details are deleted. They can ask again later.</AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel disabled={reject.isPending}>Cancel</AlertDialogCancel>
          <Button variant="destructive" disabled={reject.isPending} onClick={() => reject.mutate()}>
            {reject.isPending && <Spinner data-icon="inline-start" />}Reject
          </Button>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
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
