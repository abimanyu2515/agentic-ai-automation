import { expect, test } from 'vitest';
import type { Heal, ObjectElement, ObjectPage } from '../lib/api/object-repository';
import { formatBytes, indexStatus, isIndexing } from '../lib/documents';
import { jiraStatus, safeLink } from '../lib/jira-traceability';
import {
  cleanLocator, firstAttention, formatRelative, healDecisions, matchesElement, matchesPage, newestFirst, pageForHeal, pageStatus,
  playwrightCall, saveError, scoreLevel, scoreText,
} from '../lib/object-repository';

// Object repository, Documents, and Jira traceability (spec 0014, task 9, AC-11).

const page = (id: string, name: string, counts: Partial<ObjectPage['counts']> = {}): ObjectPage => ({
  id, project_id: 'p', name, url_pattern: `/${name}`, last_scanned_at: null, created_at: '', updated_at: '',
  counts: { healthy: 0, needs_review: 0, broken: 0, missing: 0, ...counts }, score: null,
});

const heal = (key: string, created_at: string, element_id = 'e1'): Heal => ({
  id: `h-${key}`, element_id, key, status: 'suggested', method: 'llm', confidence: 0.8, old_locators: [], new_locators: [],
  reason: '', evidence_source: '', execution_id: null, test_case_id: null, created_at, decided_by: null, decided_at: null,
});

test('locators read as the Playwright call scripts use', () => {
  expect(playwrightCall({ strategy: 'role', value: 'button', options: { name: "Sign 'in'", exact: true } }))
    .toBe("getByRole('button', { name: 'Sign \\'in\\'', exact: true })");
  expect(playwrightCall({ strategy: 'label', value: 'Email', options: {} })).toBe("getByLabel('Email')");
  expect(playwrightCall({ strategy: 'placeholder', value: 'Search', options: { exact: true } })).toBe("getByPlaceholder('Search')");
  expect(playwrightCall({ strategy: 'test_id', value: 'cart', options: {} })).toBe("getByTestId('cart')");
  expect(playwrightCall({ strategy: 'xpath', value: '//a', options: {} })).toBe("locator('xpath=//a')");
  expect(playwrightCall({ strategy: 'css', value: '#go', options: { name: 'ignored' } })).toBe("locator('#go')");
});

test('a saved locator keeps only the options its strategy uses', () => {
  expect(cleanLocator({ strategy: 'css', value: ' #go ', options: { name: 'Go', exact: true } })).toEqual({ strategy: 'css', value: '#go', options: {} });
  expect(cleanLocator({ strategy: 'role', value: 'link', options: { name: ' Home ', exact: false } }))
    .toEqual({ strategy: 'role', value: 'link', options: { name: 'Home' } });
});

test('detection scores: 90 and up high, 70 and up medium, else low, none before a run', () => {
  expect(scoreLevel({ percent: 90, successes: 9, lookups: 10 })).toBe('high');
  expect(scoreLevel({ percent: 70, successes: 7, lookups: 10 })).toBe('medium');
  expect(scoreLevel({ percent: 69.9, successes: 7, lookups: 10 })).toBe('low');
  expect(scoreLevel({ percent: null, successes: 0, lookups: 0 })).toBe('none');
  expect(scoreLevel(null)).toBe('none');
  expect(scoreText({ percent: 87.5, successes: 7, lookups: 8 })).toEqual({ label: '87.5% detected', title: '7 of 8 lookups in test runs found the element' });
  expect(scoreText(null).label).toBe('Not run yet');
});

test('page status: broken first, then review, then missing only when nothing is healthy', () => {
  expect(pageStatus(page('a', 'a', { broken: 1, needs_review: 2 })).label).toBe('1 broken');
  expect(pageStatus(page('a', 'a', { needs_review: 2 })).label).toBe('2 to review');
  expect(pageStatus(page('a', 'a', { missing: 2 })).label).toBe('Missing');
  expect(pageStatus(page('a', 'a', { missing: 2, healthy: 1 })).label).toBe('All healthy');
  expect(pageStatus({ counts: null }).label).toBe('All healthy');
});

test('heal decisions: accept or reject a suggestion, revert an applied or accepted heal', () => {
  expect(healDecisions({ status: 'suggested' })).toEqual(['accept', 'reject']);
  expect(healDecisions({ status: 'applied' })).toEqual(['revert']);
  expect(healDecisions({ status: 'accepted' })).toEqual(['revert']);
  expect(healDecisions({ status: 'rejected' })).toEqual([]);
});

test('Review opens broken pages first, then pages to review, then the first suggestion', () => {
  const pages = [page('p1', 'home', { needs_review: 1 }), page('p2', 'cart', { broken: 1 }), page('p3', 'login')];
  expect(firstAttention(pages, [])).toEqual({ pageId: 'p2', health: 'broken', elementId: null });
  expect(firstAttention([pages[0], pages[2]], [])).toEqual({ pageId: 'p1', health: 'needs_review', elementId: null });
  const healthy = [page('p3', 'login')];
  expect(firstAttention(healthy, [heal('gone.button', 'x'), heal('login.submit', 'x', 'e9')])).toEqual({ pageId: 'p3', health: null, elementId: 'e9' });
  expect(firstAttention(healthy, [])).toBeNull();
});

test('a heal belongs to the page in its key, and the newest comes first', () => {
  const pages = [page('p1', 'login'), page('p2', 'login_extra')];
  expect(pageForHeal(pages, { key: 'login_extra.ok' })?.id).toBe('p2');
  expect(pageForHeal(pages, { key: 'other.ok' })).toBeNull();
  const sorted = newestFirst([heal('a.x', '2026-12-01T10:00:00Z'), heal('b.x', '2026-12-03T10:00:00Z')]);
  expect(sorted.map(({ key }) => key)).toEqual(['b.x', 'a.x']);
});

test('search finds pages by name or pattern, and elements by key, text, or Playwright call', () => {
  expect(matchesPage(page('p', 'checkout'), 'CHECK')).toBe(true);
  expect(matchesPage(page('p', 'checkout'), '/check')).toBe(true);
  expect(matchesPage(page('p', 'checkout'), 'login')).toBe(false);
  const element = {
    key: 'login.submit', name: 'submit', description: 'Sends the form', element_type: 'button',
    locators: [{ strategy: 'role', value: 'button', options: { name: 'Sign in' } }],
  } as unknown as ObjectElement;
  expect(matchesElement(element, 'sign in')).toBe(true);
  expect(matchesElement(element, 'getByRole')).toBe(true);
  expect(matchesElement(element, 'sends')).toBe(true);
  expect(matchesElement(element, 'cart')).toBe(false);
});

test('save errors join FastAPI validation messages', () => {
  expect(saveError({ message: 'x', detail: [{ msg: 'name is taken' }, { msg: 'too many locators' }] })).toBe('name is taken; too many locators');
  expect(saveError({ message: 'Page not found' })).toBe('Page not found');
});

test('relative times', () => {
  const now = Date.parse('2026-12-05T12:00:00Z');
  expect(formatRelative(null, now)).toBe('Never');
  expect(formatRelative('2026-12-05T11:59:30Z', now)).toBe('just now');
  expect(formatRelative('2026-12-05T11:00:00Z', now)).toBe('1 hour ago');
  expect(formatRelative('2026-12-02T12:00:00Z', now)).toBe('3 days ago');
});

test('documents: index status words, and polling only while one is still indexing', () => {
  expect(indexStatus('processing').label).toBe('Indexing…');
  expect(indexStatus('completed').label).toBe('Indexed');
  expect(indexStatus('weird')).toEqual({ label: 'weird', variant: 'outline' });
  expect(isIndexing([{ embedding_status: 'completed' }, { embedding_status: 'pending' }])).toBe(true);
  expect(isIndexing([{ embedding_status: 'completed' }, { embedding_status: 'failed' }])).toBe(false);
  expect(formatBytes(0)).toBe('0 B');
  expect(formatBytes(1536)).toBe('1.5 KB');
  expect(formatBytes(2048)).toBe('2 KB');
  expect(formatBytes(20 * 1024 * 1024)).toBe('20 MB');
});

test('Jira status: the last sync result first, with the old words', () => {
  expect(jiraStatus({ last_jira_sync_status: 'success', jira_sync_status: 'failed' }).label).toBe('Done');
  expect(jiraStatus({ last_jira_sync_status: null, jira_sync_status: 'SYNC_FAILED' })).toEqual({ label: 'Sync Failed', variant: 'destructive' });
  expect(jiraStatus({ last_jira_sync_status: null, jira_sync_status: 'error' }).label).toBe('Failed');
  expect(jiraStatus({ last_jira_sync_status: null, jira_sync_status: null }).label).toBe('Pending');
  expect(jiraStatus({ last_jira_sync_status: 'sync_pending', jira_sync_status: null }).label).toBe('Sync Pending');
  expect(jiraStatus({ last_jira_sync_status: 'in_progress', jira_sync_status: null }).label).toBe('In Progress');
  expect(jiraStatus({ last_jira_sync_status: 'Blocked', jira_sync_status: null })).toEqual({ label: 'Blocked', variant: 'secondary' });
});

test('Jira links are shown only for http and https', () => {
  expect(safeLink('https://acme.atlassian.net/browse/QA-1')).toBe('https://acme.atlassian.net/browse/QA-1');
  expect(safeLink('javascript:alert(1)')).toBeNull();
  expect(safeLink('not a url')).toBeNull();
  expect(safeLink(null)).toBeNull();
});
