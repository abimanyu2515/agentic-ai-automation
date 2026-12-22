'use client';

import { useId, useState } from 'react';
import { MessageSquareXIcon } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Field, FieldDescription, FieldLabel } from '@/components/ui/field';
import { Textarea } from '@/components/ui/textarea';

const MAX_FEEDBACK = 1000;

interface Props {
  /** The item's name, for screen readers. */
  title: string;
  disabled?: boolean;
  onReject: (feedback: string) => void;
}

/**
 * Reject with the reviewer's reason (spec 0028). The reason is kept per project and
 * shown to the generators of later scenarios, test cases, and scripts.
 */
export function RejectWithFeedback({ title, disabled = false, onReject }: Props) {
  const [isOpen, setIsOpen] = useState(false);
  const [feedback, setFeedback] = useState('');
  const id = useId();

  if (!isOpen) {
    return (
      <Button variant="outline" size="sm" disabled={disabled} onClick={() => setIsOpen(true)}>
        <MessageSquareXIcon data-icon="inline-start" />Reject with feedback
      </Button>
    );
  }
  return (
    <Field className="max-w-xl">
      <FieldLabel htmlFor={id}>What should change?</FieldLabel>
      <Textarea
        id={id} value={feedback} maxLength={MAX_FEEDBACK} autoFocus
        onChange={(event) => setFeedback(event.target.value)}
        placeholder="For example: the expected result must name the error message"
      />
      <FieldDescription>Later generations in this project learn from it.</FieldDescription>
      <div className="flex gap-2">
        <Button
          variant="destructive" size="sm" disabled={disabled || !feedback.trim()} aria-label={`Reject ${title} with feedback`}
          onClick={() => { onReject(feedback.trim()); setIsOpen(false); setFeedback(''); }}
        >
          Reject
        </Button>
        <Button variant="ghost" size="sm" onClick={() => { setIsOpen(false); setFeedback(''); }}>Cancel</Button>
      </div>
    </Field>
  );
}
