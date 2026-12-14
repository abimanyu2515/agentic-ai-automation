'use client';

import { useState } from 'react';
import { useRouter } from 'next/navigation';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { TriangleAlertIcon } from 'lucide-react';
import { toast } from 'sonner';
import {
  AlertDialog, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle,
  AlertDialogTrigger,
} from '@/components/ui/alert-dialog';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Field, FieldLabel } from '@/components/ui/field';
import { Input } from '@/components/ui/input';
import { Spinner } from '@/components/ui/spinner';
import { type Project, deleteProject } from '@/lib/api/projects';
import { keys } from '@/lib/query';
import { routes } from '@/lib/routes';
import { confirmsDelete } from '@/lib/settings';
import { LAST_PROJECT, readStored, writeStored } from '@/lib/stored';

// Only shown with Projects.delete. The name is typed first, because the app has no way to bring a project back.
export function DeleteProject({ project }: { project: Project }) {
  const router = useRouter();
  const client = useQueryClient();
  const [open, setOpen] = useState(false);
  const [typed, setTyped] = useState('');
  const isConfirmed = confirmsDelete(typed, project.name);

  const remove = useMutation({
    mutationFn: () => deleteProject(project.id),
    onSuccess: () => {
      toast.success(`${project.name} deleted`);
      setOpen(false);
      if (readStored(LAST_PROJECT) === project.id) writeStored(LAST_PROJECT, null);
      client.setQueryData<Project[]>(keys.projects, (all) => all?.filter(({ id }) => id !== project.id));
      router.replace(routes.settings('project'));
      // Lists and totals change. The records of the deleted project would only answer 404, so they are not asked for again.
      void client.invalidateQueries({ predicate: ({ queryKey }) => queryKey[0] !== 'me' && !queryKey.includes(project.id) });
    },
  });

  return (
    <Card edge="destructive">
      <CardHeader>
        <CardTitle><h2 className="flex items-center gap-2"><TriangleAlertIcon aria-hidden className="size-5 text-destructive" />Delete project</h2></CardTitle>
        <CardDescription>
          Removes {project.name} for everyone, with its requirements, scenarios, test cases, runs, documents, and saved login. Audit logs and token usage stay.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <AlertDialog
          open={open}
          onOpenChange={(next) => {
            if (remove.isPending) return;
            setTyped('');
            setOpen(next);
          }}
        >
          <AlertDialogTrigger render={<Button variant="destructive">Delete project</Button>} />
          <AlertDialogContent>
            <form
              className="contents"
              onSubmit={(event) => {
                event.preventDefault();
                if (isConfirmed && !remove.isPending) remove.mutate();
              }}
            >
              <AlertDialogHeader>
                <AlertDialogTitle>Delete {project.name}?</AlertDialogTitle>
                <AlertDialogDescription>Everyone loses access to the project and everything in it. This cannot be undone.</AlertDialogDescription>
              </AlertDialogHeader>
              <Field>
                <FieldLabel htmlFor="delete-project-name">Type the project name to confirm</FieldLabel>
                <Input
                  id="delete-project-name" value={typed} onChange={(event) => setTyped(event.target.value)} placeholder={project.name}
                  autoComplete="off" disabled={remove.isPending}
                />
              </Field>
              <AlertDialogFooter>
                <AlertDialogCancel disabled={remove.isPending}>Cancel</AlertDialogCancel>
                <Button type="submit" variant="destructive" disabled={!isConfirmed || remove.isPending}>
                  {remove.isPending && <Spinner data-icon="inline-start" />}Delete project
                </Button>
              </AlertDialogFooter>
            </form>
          </AlertDialogContent>
        </AlertDialog>
      </CardContent>
    </Card>
  );
}
