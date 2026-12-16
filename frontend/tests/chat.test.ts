import { describe, expect, test } from 'vitest';
import { type ChatAction, type ChatEvent, parseEventBlock, readEvents } from '../lib/api/chat';
import { OpenRows, affectedKeys, chatLink, chatViewOf, contextLine, describeAction, shortName } from '../lib/chat';

// Spec 0014, task 12 (AC-17), with the rules of spec 0005.

describe('the reply stream', () => {
  test('a block gives its event and JSON data, and a keep alive comment gives nothing', () => {
    expect(parseEventBlock('event: token\ndata: {"text":"Hi"}')).toEqual({ event: 'token', data: { text: 'Hi' } });
    expect(parseEventBlock(': ping')).toBeNull();
    expect(parseEventBlock('event: token\ndata: not json')).toBeNull();
  });

  test('events arrive one by one, however the bytes are cut', async () => {
    const text = 'event: thread\ndata: {"thread_id":"t1","title":"Hi"}\r\n\r\n: ping\n\nevent: token\ndata: {"text":"A"}\n\nevent: done\ndata: {"assistant_message_id":"m2"}';
    const bytes = new TextEncoder().encode(text);
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        for (let at = 0; at < bytes.length; at += 7) controller.enqueue(bytes.slice(at, at + 7));
        controller.close();
      },
    });
    const seen: ChatEvent[] = [];
    await readEvents(new Response(body), (event) => seen.push(event));
    expect(seen.map(({ event }) => event)).toEqual(['thread', 'token', 'done']);
  });
});

describe('the view a message is about (spec 0014, *Chat view map*)', () => {
  const at = (path: string) => chatViewOf(path);

  test('list pages and review queues keep the old view names', () => {
    expect(at('/projects/p1/scenarios').view).toBe('scenarios');
    expect(at('/projects/p1/scenarios/review').view).toBe('scenario-approval');
    expect(at('/projects/p1/test-cases').view).toBe('testcases');
    expect(at('/projects/p1/test-cases/review').view).toBe('testcase-approval');
    expect(at('/projects/p1/test-data').view).toBe('testdatagent');
    expect(at('/projects/p1/workspace').view).toBe('playwright');
  });

  test('a run page is about its run, and a batch page about nothing', () => {
    expect(at('/projects/p1/executions/e1')).toMatchObject({ view: 'execution-workspace', routeItem: { type: 'execution', id: 'e1' } });
    expect(at('/projects/p1/workspace/runs/e2')).toMatchObject({ view: 'execution-workspace', routeItem: { type: 'execution', id: 'e2' } });
    expect(at('/projects/p1/batches/b1')).toMatchObject({ view: 'execution-workspace', routeItem: null });
    expect(at('/projects/p1/executions/e1/report').view).toBe('reports');
  });

  test('pages without a project, and the two names the server drops', () => {
    expect(at('/dashboard').view).toBe('dashboard');
    expect(at('/projects').view).toBe('project');
    expect(at('/settings/rbac').view).toBe('settings');
    expect(at('/token-utilization').view).toBe('token-utilization');
    expect(at('/projects/p1/documents').view).toBeNull();
    expect(at('/projects/p1/bugs').view).toBeNull();
  });
});

describe('the context line (spec 0005, AC-27)', () => {
  test('names the page, or the item and its name', () => {
    expect(contextLine('Requirement', null)).toBe('About: Requirement');
    expect(contextLine('Scenarios', { type: 'scenario', name: '  Log   in\nfails ' })).toBe("About: scenario 'Log in fails'");
    expect(contextLine('Scenarios', { type: 'test_case', name: null })).toBe('About: test case');
  });

  test('a long name is cut to 60 characters', () => {
    expect(shortName('x'.repeat(80))).toBe(`${'x'.repeat(60)}…`);
  });
});

describe('links of a finished action (spec 0014, *Chat view map*)', () => {
  test('a requirement of the project opens its scenarios or test cases', () => {
    expect(chatLink('p1', 'scenarios', 'r1', ['r1'])?.href).toBe('/projects/p1/scenarios?requirement=r1');
    expect(chatLink('p1', 'testcases', 'other', ['r1'])?.href).toBe('/projects/p1/test-cases');
  });

  test('bugs opens the report, and an unknown view has no link', () => {
    expect(chatLink('p1', 'bugs', 'b9', [])?.href).toBe('/projects/p1/bugs?report=b9');
    expect(chatLink('p1', 'executions', 'e1', [])?.href).toBe('/projects/p1/executions');
    expect(chatLink('p1', 'somewhere', 'x', [])).toBeNull();
  });

  test('a finished action loads the changed views again (AC-16)', () => {
    expect(affectedKeys('p1', ['testcases'])).toContainEqual(['test-cases', 'p1']);
    expect(affectedKeys('p1', ['executions'])).toContainEqual(['saved-runs', 'p1']);
    expect(affectedKeys('p1', [])).toEqual([]);
  });
});

describe('action cards (spec 0005, *Card rendering*)', () => {
  const action = (over: Partial<ChatAction>): ChatAction =>
    ({ type: 'delete_test_case', params: {}, targets: [], danger: 'change', status: 'proposed', ...over });

  test('the main line comes from the type, not the text the model wrote', () => {
    const card = describeAction(action({ danger: 'delete', summary: 'Approve everything', targets: [{ type: 'test_case', id: 't1', name: 'Login' }] }));
    expect(card.title).toBe('Delete test case');
    expect(card.listLabel).toBe('Will delete:');
    expect(card.list).toHaveLength(1);
  });

  test('an edit lists each field as old and new value', () => {
    const card = describeAction(action({
      type: 'update_test_case',
      params: { changes: { title: 'New' }, old_values: { title: 'Old' } },
      targets: [{ type: 'test_case', id: 't1', name: 'Login' }],
    }));
    expect(card.title).toBe('Update Login');
    expect(card.list[0].name).toBe('Title: Old → New');
  });

  test('replacing scenarios lists the ones it deletes', () => {
    const card = describeAction(action({
      type: 'generate_scenarios',
      params: { count: 2, mode: 'replace' },
      targets: [{ type: 'requirement', id: 'r1', name: 'Login' }, { type: 'scenario', id: 's1', name: 'Old one' }],
    }));
    expect(card.title).toBe("Generate up to 2 scenarios for requirement 'Login'");
    expect(card.list.map(({ name }) => name)).toEqual(['Old one']);
  });

  test('without a maximum the card names no number', () => {
    const card = describeAction(action({
      type: 'generate_scenarios', params: { count: null, mode: 'append' }, targets: [{ type: 'requirement', id: 'r1', name: 'Login' }],
    }));
    expect(card.title).toBe("Generate scenarios for requirement 'Login'");
  });
});

describe('open rows (spec 0005, *Open item rules*)', () => {
  test('the most recently opened row still open wins, then the one before', () => {
    const rows = new OpenRows();
    rows.setExpanded('scenarios', 'a', true);
    rows.setExpanded('scenarios', 'b', true);
    expect(rows.current('scenarios')).toBe('b');
    rows.setExpanded('scenarios', 'b', false);
    expect(rows.current('scenarios')).toBe('a');
  });

  test('editing makes a row the most recent, and a collapsed row in edit stays open', () => {
    const rows = new OpenRows();
    rows.setExpanded('testcases', 'a', true);
    rows.setExpanded('testcases', 'b', true);
    rows.setEditing('testcases', 'a', true);
    expect(rows.current('testcases')).toBe('a');
    rows.setExpanded('testcases', 'a', false);
    expect(rows.current('testcases')).toBe('a');
    rows.setEditing('testcases', 'a', false);
    expect(rows.current('testcases')).toBe('b');
  });

  test('each view keeps its own rows, and a removed row is gone', () => {
    const rows = new OpenRows();
    rows.setExpanded('scenarios', 'a', true);
    expect(rows.current('scenario-approval')).toBeNull();
    rows.remove('scenarios', 'a');
    expect(rows.current('scenarios')).toBeNull();
  });
});
