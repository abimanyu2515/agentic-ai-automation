'use client';

import { GaugeIcon } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip';
import { type QualityReport, qualityText } from '@/lib/quality';

interface Props {
  report: QualityReport | null | undefined;
  /** Names what was checked, such as "Script quality". */
  label?: string;
}

/**
 * The score an item reached in the quality check before review (spec 0027), with
 * its initial score, rounds, and remaining gaps on hover and keyboard focus.
 * Nothing shows for an item that was never checked.
 */
export function QualityBadge({ report, label }: Props) {
  const words = qualityText(report);
  if (!words) return null;
  const text = label ? words.text.replace(/^Quality/, label) : words.text;
  return (
    <Tooltip>
      <TooltipTrigger
        render={<button type="button" className="max-w-full rounded-4xl outline-none focus-visible:ring-2 focus-visible:ring-ring" />}
        aria-label={`${text}. ${words.details.join('. ')}`}
      >
        <Badge variant={words.variant} className="h-auto min-h-6 text-left whitespace-normal">
          <GaugeIcon data-icon="inline-start" />{text}
        </Badge>
      </TooltipTrigger>
      <TooltipContent className="flex-col items-start gap-1">
        {words.details.map((line) => <span key={line}>{line}</span>)}
      </TooltipContent>
    </Tooltip>
  );
}
