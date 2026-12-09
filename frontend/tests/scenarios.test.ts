import { expect, test } from 'vitest';
import { ApiError } from '../lib/api/client';
import { matchesRequirement, requirementLabel } from '../lib/requirements';
import { isPositive, isWaiting } from '../lib/scenarios';
import { saveEach } from '../lib/use-decisions';

test('only a scenario that is neither approved nor rejected waits for review', () => {
  expect(isWaiting({ approved: false, rejected: false })).toBe(true);
  expect(isWaiting({ approved: true, rejected: false })).toBe(false);
  expect(isWaiting({ approved: false, rejected: true })).toBe(false);
});

test('the type of a scenario is the stored one', () => {
  expect(['happy_path', 'positive', 'negative', 'edge_case', 'boundary'].map((path_type) => isPositive({ path_type })))
    .toEqual([true, true, false, false, false]);
});

test('a requirement is named and found by its ID, title, and description', () => {
  const requirement = { title: 'login.pdf', requirement_id: 'REQ-001', requirement_title: 'Login', description: 'Users sign in' };
  expect(requirementLabel(requirement)).toBe('REQ-001: Login');
  expect(requirementLabel({ ...requirement, requirement_title: null })).toBe('login.pdf');
  for (const search of ['req-001', 'LOGIN', ' sign in ', '']) expect(matchesRequirement(requirement, search)).toBe(true);
  expect(matchesRequirement(requirement, 'payment')).toBe(false);
});

test('one item that cannot be saved does not stop the others', async () => {
  const saved: string[] = [];
  const failed = await saveEach(['a', 'b', 'c'], async (id) => {
    if (id === 'b') throw new ApiError(500, 'Broken');
    saved.push(id);
  });
  expect(saved).toEqual(['a', 'c']);
  expect([...failed]).toEqual([['b', 'Broken']]);
});

test('without a login or a server the rest is not tried', async () => {
  for (const status of [401, 0]) {
    const tried: string[] = [];
    const failed = await saveEach(['a', 'b', 'c'], async (id) => {
      tried.push(id);
      if (id !== 'a') throw new ApiError(status, 'Gone');
    });
    expect(tried).toEqual(['a', 'b']);
    expect([...failed.keys()]).toEqual(['b', 'c']);
  }
});
