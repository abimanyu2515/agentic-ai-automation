// The quality check of generated output before review (spec 0028). Filled by the backend.

export type StopReason = 'target_reached' | 'no_improvement' | 'max_iterations' | 'time_budget' | 'error' | 'score_only';

export interface QualityRound {
  iteration: number;
  score: number;
  criteria: Record<string, number>;
  gaps: string[];
  accepted: boolean;
}

export interface QualityReport {
  initial_score: number;
  final_score: number;
  target_score: number;
  best_iteration: number;
  rounds: QualityRound[];
  stopped_reason: StopReason;
  remaining_gaps: string[];
  refined_at?: string | null;
}

export interface QualityText {
  /** The badge, such as "Quality 96". */
  text: string;
  /** success at the target, warning below it. */
  variant: 'success' | 'warning';
  /** Shown on hover and read by screen readers. */
  details: string[];
}

const STOPPED: Record<StopReason, string> = {
  target_reached: 'target reached',
  no_improvement: 'no further improvement',
  max_iterations: 'retry limit reached',
  time_budget: 'time limit reached',
  error: 'stopped by an error',
  score_only: 'scored only',
};

const plural = (count: number, word: string) => `${count} ${word}${count === 1 ? '' : 's'}`;

/** The words of a quality badge, or null when the item was never checked. */
export function qualityText(report: QualityReport | null | undefined): QualityText | null {
  if (!report) return null;
  const final = Math.round(report.final_score);
  const initial = Math.round(report.initial_score);
  const refinements = Math.max(report.rounds.length - 1, 0);
  const details = [
    report.best_iteration > 0
      ? `Initial ${initial} → final ${final} · ${plural(refinements, 'refinement round')}`
      : `Score ${final} · kept as generated`,
    `Target ${Math.round(report.target_score)} · ${STOPPED[report.stopped_reason] ?? report.stopped_reason}`,
    ...report.remaining_gaps.map((gap) => `Gap: ${gap}`),
  ];
  return {
    text: report.best_iteration > 0 ? `Quality ${initial} → ${final}` : `Quality ${final}`,
    variant: report.final_score >= report.target_score ? 'success' : 'warning',
    details,
  };
}
