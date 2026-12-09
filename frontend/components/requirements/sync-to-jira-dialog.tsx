'use client';

import { useMutation, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog';
import { type Requirement, syncToJira } from '@/lib/api/requirements';
import { keys } from '@/lib/query';

interface Props {
  projectId: string;
  requirement: Requirement;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

export function SyncToJiraDialog({ projectId, requirement, open, onOpenChange }: Props) {
  const client = useQueryClient();
  const sync = useMutation({
    mutationFn: () => syncToJira(projectId, requirement.id),
    onSuccess: () => {
      // FastAPI answers the same way when Jira is not set up, so this does not promise more.
      toast.info(`Jira sync of ${requirement.title} finished`);
      void client.invalidateQueries({ queryKey: keys.requirements(projectId) });
      void client.invalidateQueries({ queryKey: keys.scenarios(projectId) });
    },
  });

  return (
    <AlertDialog open={open} onOpenChange={onOpenChange}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>Sync to Jira?</AlertDialogTitle>
          <AlertDialogDescription>
            Each approved scenario of {requirement.title} gets a Jira story. One that has a story already keeps it.
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>Cancel</AlertDialogCancel>
          <AlertDialogAction
            disabled={sync.isPending}
            onClick={() => {
              onOpenChange(false);
              sync.mutate();
            }}
          >
            Sync to Jira
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
