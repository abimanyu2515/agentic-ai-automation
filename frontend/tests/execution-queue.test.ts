import * as fs from 'fs';
import * as os from 'os';
import * as path from 'path';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';

const ID = '11111111-1111-4111-8111-111111111111';
const originalCwd = process.cwd();
let root: string;

/** The module as a new process, or a reload in `next dev`, sees it. */
async function load({ newProcess = true } = {}) {
  vi.resetModules();
  if (newProcess) delete (globalThis as any).__executionQueue;
  return (await import('../lib/playwright/execution-queue')).executionQueue;
}

beforeEach(() => {
  root = fs.mkdtempSync(path.join(os.tmpdir(), 'queue-'));
  process.chdir(root);
});
afterEach(() => {
  process.chdir(originalCwd);
  fs.rmSync(root, { recursive: true, force: true });
});

test('runs take turns, and a failed one does not block the next', async () => {
  const queue = await load();
  const [first, second] = [queue.createExecution('a'), queue.createExecution('b')];
  const events: string[] = [];
  const run = (id: string, name: string, fails: boolean) =>
    queue.runInTurn(id, async () => {
      queue.startExecution(id);
      events.push(`${name} starts`);
      await new Promise((resolve) => setTimeout(resolve, 20));
      events.push(`${name} ends`);
      if (fails) throw new Error('broken');
    });
  const failed = run(first, 'first', true);
  const passed = run(second, 'second', false);
  expect(queue.getQueue()).toEqual([first, second]);

  await expect(failed).rejects.toThrow('broken');
  await passed;
  expect(events).toEqual(['first starts', 'first ends', 'second starts', 'second ends']);
  expect(queue.getCurrentExecution()).toBeNull();
  expect(queue.getQueue()).toEqual([]);
});

test('a run stopped while it waits never starts', async () => {
  const queue = await load();
  const id = queue.createExecution('a');
  queue.stopExecution(id);
  expect(queue.getQueue()).toEqual([]);
  const run = vi.fn();
  await queue.runInTurn(id, run);
  expect(run).not.toHaveBeenCalled();
});

test('a reload keeps the queue, and a restart reads the saved runs once', async () => {
  const queue = await load();
  const id = queue.createExecution('a', { projectId: 'p' });
  expect(await load({ newProcess: false })).toBe(queue);

  const restarted = await load();
  expect(restarted).not.toBe(queue);
  expect(restarted.getExecution(id)?.metadata.projectId).toBe('p');
  fs.rmSync(path.join(root, 'public'), { recursive: true });
  expect(restarted.getAllExecutions()).toHaveLength(1);
  expect(restarted.getExecution(ID)).toBeUndefined();
  expect(restarted.getExecution('../..')).toBeUndefined();
});
