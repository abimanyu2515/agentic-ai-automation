import { describe, expect, it } from 'vitest';
import { offerRun, takeRunOffer } from '@/lib/auto-run';
import { formatDuration, isControllable, runStatusLook } from '@/lib/run-status';

describe('the auto run offer (spec 0014, Auto run)', () => {
  it('is used once, for the same project and test cases in any order', () => {
    offerRun('p1', ['b', 'a']);
    expect(takeRunOffer('p1', [' a', 'b '])).toBe(true);
    expect(takeRunOffer('p1', ['a', 'b'])).toBe(false);
  });

  it('never matches another project or another set of test cases', () => {
    offerRun('p1', ['a', 'b']);
    expect(takeRunOffer('p2', ['a', 'b'])).toBe(false);
    expect(takeRunOffer('p1', ['a'])).toBe(false);
    expect(takeRunOffer('p1', ['a', 'b', 'c'])).toBe(false);
    expect(takeRunOffer('p1', ['a', 'b'])).toBe(true);
  });

  it('is never there without an offer, so a link alone cannot ask to run', () => {
    expect(takeRunOffer('p3', ['a'])).toBe(false);
  });
});

describe('run status looks', () => {
  it('shows a pass only for a completed run', () => {
    expect(runStatusLook('completed')).toMatchObject({ label: 'Passed', badge: 'success', edge: 'success' });
    expect(runStatusLook('failed')).toMatchObject({ label: 'Failed', badge: 'destructive' });
    expect(runStatusLook('weird')).toMatchObject({ label: 'weird', badge: 'outline', edge: null });
    expect(runStatusLook(undefined).label).toBe('Queued');
  });

  it('lets only an active run be controlled', () => {
    expect(['queued', 'running', 'paused'].every(isControllable)).toBe(true);
    expect(['completed', 'failed', 'stopped', undefined].some(isControllable)).toBe(false);
  });

  it('formats durations', () => {
    expect(formatDuration(undefined)).toBe('-');
    expect(formatDuration(4.25)).toBe('4.3s');
    expect(formatDuration(64.2)).toBe('1m 4.2s');
  });
});
