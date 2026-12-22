import { expect, test } from 'vitest';
import { type QualityReport, qualityText } from '../lib/quality';

// Spec 0027: the quality badge of generated output.
const refined: QualityReport = {
  initial_score: 71.6,
  final_score: 96.2,
  target_score: 95,
  best_iteration: 2,
  rounds: [
    { iteration: 0, score: 71.6, criteria: {}, gaps: ['Vague result'], accepted: true },
    { iteration: 1, score: 85, criteria: {}, gaps: [], accepted: true },
    { iteration: 2, score: 96.2, criteria: {}, gaps: [], accepted: true },
  ],
  stopped_reason: 'target_reached',
  remaining_gaps: [],
};

test('a refined item shows its initial and final score and the rounds on hover', () => {
  const words = qualityText(refined);
  expect(words?.text).toBe('Quality 72 → 96');
  expect(words?.variant).toBe('success');
  expect(words?.details).toEqual(['Initial 72 → final 96 · 2 refinement rounds', 'Target 95 · target reached']);
});

test('an item below the target is a warning and lists what is left', () => {
  const words = qualityText({
    ...refined, final_score: 80, best_iteration: 0, rounds: refined.rounds.slice(0, 2),
    stopped_reason: 'no_improvement', remaining_gaps: ['Name the error message'],
  });
  expect(words?.text).toBe('Quality 80');
  expect(words?.variant).toBe('warning');
  expect(words?.details).toEqual([
    'Score 80 · kept as generated', 'Target 95 · no further improvement', 'Gap: Name the error message',
  ]);
});

test('an item that was never checked shows nothing', () => {
  expect(qualityText(null)).toBeNull();
  expect(qualityText(undefined)).toBeNull();
});
