'use client';

import { SparklesIcon } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip';
import { type AIProvenance, type AiLabelOptions, aiLabelText } from '@/lib/ai-provenance';

interface Props extends AiLabelOptions {
  provenance: AIProvenance | null | undefined;
}

/**
 * Marks AI written content (spec 0017, AC-5). An outlined badge, because it names a
 * category, not a status. The details open on hover and on keyboard focus.
 */
export function AiLabel({ provenance, ...options }: Props) {
  const words = aiLabelText(provenance, options);
  if (!words) return null;
  return (
    <Tooltip>
      <TooltipTrigger
        render={<button type="button" className="max-w-full rounded-4xl outline-none focus-visible:ring-2 focus-visible:ring-ring" />}
        aria-label={`${words.text}. ${words.details.join('. ')}`}
      >
        {/* Wraps in a narrow table cell instead of widening it. */}
        <Badge variant="outline" className="h-auto min-h-6 text-left whitespace-normal">
          <SparklesIcon data-icon="inline-start" />{words.text}
        </Badge>
      </TooltipTrigger>
      <TooltipContent className="flex-col items-start gap-1">
        {words.details.map((line) => <span key={line}>{line}</span>)}
      </TooltipContent>
    </Tooltip>
  );
}
