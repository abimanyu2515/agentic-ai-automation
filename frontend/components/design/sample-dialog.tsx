'use client';

import { Button } from '@/components/ui/button';
import {
  Dialog, DialogClose, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger,
} from '@/components/ui/dialog';
import { Field, FieldLabel } from '@/components/ui/field';
import { Textarea } from '@/components/ui/textarea';

/** Shows the dialog style only. Both buttons close it. */
export function SampleDialog() {
  return (
    <Dialog>
      <DialogTrigger render={<Button variant="outline" />}>Open the dialog</DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Reject 3 test cases?</DialogTitle>
          <DialogDescription>They leave the review queue. You can still find them under Test cases.</DialogDescription>
        </DialogHeader>
        <Field>
          <FieldLabel htmlFor="sample-reason">Reason</FieldLabel>
          <Textarea id="sample-reason" />
        </Field>
        <DialogFooter>
          <DialogClose render={<Button variant="outline" />}>Cancel</DialogClose>
          <DialogClose render={<Button variant="destructive" />}>Reject test cases</DialogClose>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
