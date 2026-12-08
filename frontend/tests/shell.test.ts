import { afterEach, beforeEach, expect, test, vi } from 'vitest';
import { withActivity } from '../lib/activity';
import { ApiError, api, onTrouble } from '../lib/api/client';
import { can, pageNeeds } from '../lib/permissions';
import { projectErrors } from '../lib/project-errors';
import { fromOldHash, oldViewOf } from '../lib/routes';

const server = vi.fn();
beforeEach(() => vi.stubGlobal('fetch', server));
afterEach(() => {
  vi.unstubAllGlobals();
  server.mockReset();
});

test('a role sees what its permissions name, and the Superadmin sees everything', () => {
  const tester = { role: 'Tester', permissions: ['Requirements.view'] };
  expect(can(tester, 'Requirements.view')).toBe(true);
  expect(can(tester, 'Requirements.create')).toBe(false);
  expect(can(tester, 'Admin')).toBe(false);
  expect(can(tester, null)).toBe(true);
  const admin = { role: 'Admin', permissions: [] };
  expect([can(admin, 'Admin'), can(admin, 'Superadmin')]).toEqual([true, false]);
  const superadmin = { role: 'Superadmin', permissions: [] };
  expect([can(superadmin, 'Admin'), can(superadmin, 'Superadmin'), can(superadmin, 'Settings.view')]).toEqual([true, true, true]);
});

test('an address names its permission', () => {
  expect(pageNeeds('/projects/p1/requirements')).toBe('Requirements.view');
  expect(pageNeeds('/projects/p1/scenarios/review')).toBe('Scenarios.edit');
  expect(pageNeeds('/projects/p1/workspace/runs/r1')).toBe('Executions.view');
  expect(pageNeeds('/dashboard')).toBe('Admin');
  expect(pageNeeds('/settings/general')).toBe('Settings.view');
  expect(pageNeeds('/projects')).toBeNull();
});

test('an old link finds its new page, in the last project', () => {
  expect(fromOldHash('#/requirements', 'p1')).toBe('/projects/p1/requirements');
  expect(fromOldHash('#/testcase-approval', 'p1')).toBe('/projects/p1/test-cases/review');
  expect(fromOldHash('#/requirements', null)).toBe('/projects');
  expect(fromOldHash('#/execution/e1', null)).toBe('/execution/e1');
  for (const hash of ['', '#', '#/nothing', '#/constructor']) expect(fromOldHash(hash, 'p1')).toBeNull();
});

test('a page that has not moved yet knows its old view, and an unknown one has none', () => {
  expect(oldViewOf('test-cases/review', true)).toBe('testcase-approval');
  // Every page without a project has moved (task 11).
  expect(oldViewOf('settings/general', false)).toBeNull();
  expect(oldViewOf('token-utilization', false)).toBeNull();
  expect(oldViewOf('nothing', true)).toBeNull();
  expect(oldViewOf('nothing', false)).toBeNull();
});

test('the errors of a new project land on their fields', () => {
  const refused = (detail: unknown) => new ApiError(422, 'Enter another address', detail);
  expect(projectErrors(refused({ code: 'x', invalid_fields: { target_url: 'duplicate_url' } }))).toEqual([
    { field: 'target_url', message: 'A project with this target URL already exists for your account.' },
  ]);
  expect(projectErrors(refused({ code: 'x', missing_fields: ['description'] }))).toEqual([
    { field: 'description', message: 'Enter another address' },
  ]);
  expect(projectErrors(refused(undefined))).toEqual([{ field: 'root', message: 'Enter another address' }]);
});

test('only an error that a stopped backend explains is reported as trouble', async () => {
  const trouble = vi.fn();
  const stop = onTrouble(trouble);
  server.mockImplementation(async () => Response.json({ detail: 'no' }, { status: 403 }));
  await expect(api('/x')).rejects.toThrow('no');
  expect(trouble).not.toHaveBeenCalled();
  server.mockImplementation(async () => new Response('Internal Server Error', { status: 500 }));
  await expect(api('/x')).rejects.toMatchObject({ status: 500 });
  expect(trouble).toHaveBeenCalledTimes(1);
  stop();
});

test('work that starts while other work of the area runs shares its activity', async () => {
  server.mockImplementation(async () => Response.json({ steps: [] }));
  const ids: string[] = [];
  const work = (task: string, area = 'requirements') =>
    withActivity({ projectId: 'p1', area, task }, async (id) => {
      ids.push(id);
      await new Promise((resolve) => setTimeout(resolve, 1));
      return task;
    });
  expect(await Promise.all([work('a'), work('b'), work('c', 'scenarios')])).toEqual(['a', 'b', 'c']);
  expect(ids[0]).toBe(ids[1]);
  expect(ids[2]).not.toBe(ids[0]);
  await vi.waitFor(async () => {
    await work('d');
    expect(ids.at(-1)).not.toBe(ids[0]);
  });
});
