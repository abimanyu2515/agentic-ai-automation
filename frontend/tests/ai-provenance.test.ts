import { expect, test } from 'vitest';
import { aiLabelText } from '../lib/ai-provenance';

// Spec 0017, AC-3 to AC-5.
const written = { model: 'gpt-4o', role: 'generation', prompts: ['a1b2c3d4', 'e5f6a7b8'], generated_at: '2026-12-01T10:00:00Z' };

test('AI content shows the model, its role, the prompt versions, and the time', () => {
  const words = aiLabelText(written);
  expect(words?.text).toBe('AI');
  expect(words?.details.slice(0, 3)).toEqual(['Written by AI', 'Model: gpt-4o (generation)', 'Prompt: a1b2c3d4, e5f6a7b8']);
  expect(words?.details[3]).toMatch(/^Written: /);
});

test('a hand edit names the editor in the badge', () => {
  const words = aiLabelText({ ...written, edited_by: 'Sam Lee', edited_at: '2026-12-02T09:00:00Z' }, { label: 'AI script' });
  expect(words?.text).toBe('AI script · edited by Sam Lee');
  expect(words?.details.at(-1)).toMatch(/^Edited by Sam Lee on /);
});

test('content without provenance is not AI, unless only agents write it', () => {
  expect(aiLabelText(undefined)).toBeNull();
  expect(aiLabelText(null, { label: 'AI draft' })).toBeNull();
  expect(aiLabelText(undefined, { unknownIsAI: true })?.text).toBe('AI · model not recorded');
});

test('an unrecorded model says so', () => {
  expect(aiLabelText({ model: 'unrecorded' })?.details).toEqual(['Written by AI', 'Model: not recorded']);
});
