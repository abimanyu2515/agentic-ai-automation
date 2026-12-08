'use client';

import { useEffect, useSyncExternalStore } from 'react';
import { usePathname } from 'next/navigation';
import type { ViewContext } from '@/lib/api/chat';
import type { Requirement } from '@/lib/api/requirements';
import { requirementLabel } from '@/lib/requirements';
import { type ChatView, OpenRows, chatViewOf } from '@/lib/chat';

// What the next chat message is about (spec 0005, *View context vocabulary*).
// Pages report what they have open. State is never read from the DOM, lives in
// memory only, and each tab has its own.

export interface ChatItem {
  type: string;
  id: string;
  /** From data the page already loaded. Only for the context line, never sent. */
  name?: string | null;
}

/** The list pages whose rows can be the item, and the kind of row. */
const ROW_VIEWS: Record<string, string> = {
  scenarios: 'scenario',
  'scenario-approval': 'scenario',
  testcases: 'test_case',
  'testcase-approval': 'test_case',
};

const rows = new OpenRows();
const names = new Map<string, string>();
let pageItem: { owner: object; item: ChatItem } | null = null;
let version = 0;
const listeners = new Set<() => void>();

function changed() {
  version += 1;
  listeners.forEach((listener) => listener());
}

const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
};

/** The chat view of the list page in the address, such as `scenario-approval`. */
export function useChatListView(): string {
  return chatViewOf(usePathname()).view ?? '';
}

/** A row of a list page. It is the item while it is expanded (or being edited). */
export function useChatRow(view: string, id: string, name: string, isExpanded: boolean) {
  useEffect(() => {
    names.set(id, name);
    changed();
  }, [id, name]);
  useEffect(() => {
    rows.setExpanded(view, id, isExpanded);
    changed();
  }, [view, id, isExpanded]);
  // Deleted, another requirement chosen, or the page left.
  useEffect(() => () => {
    rows.remove(view, id);
    changed();
  }, [view, id]);
}

/** The edit dialog of a row. Opening it makes the row the most recent. */
export function useChatRowEditing(view: string, id: string, isEditing: boolean) {
  useEffect(() => {
    if (!isEditing) return;
    rows.setEditing(view, id, true);
    changed();
    return () => {
      rows.setEditing(view, id, false);
      changed();
    };
  }, [view, id, isEditing]);
}

/**
 * The item of a page when no row is open: the chosen requirement, the test case
 * in the workspace, the run whose triage is open, the selected page.
 */
export function useChatItem(item: ChatItem | null) {
  const { type, id, name } = item ?? {};
  useEffect(() => {
    if (!type || !id) return;
    const owner = {};
    pageItem = { owner, item: { type, id, name } };
    changed();
    return () => {
      if (pageItem?.owner !== owner) return;
      pageItem = null;
      changed();
    };
  }, [type, id, name]);
}

/** The requirement fallback of the list pages, named as the page names it. */
export function requirementItem(requirement: Requirement | null): ChatItem | null {
  return requirement ? { type: 'requirement', id: requirement.id, name: requirementLabel(requirement) } : null;
}

/** The item of the current page, by the open item rules. */
export function currentItem(view: ChatView): ChatItem | null {
  const rowType = view.view ? ROW_VIEWS[view.view] : undefined;
  const rowId = view.view && rowType ? rows.current(view.view) : null;
  if (rowType && rowId) return { type: rowType, id: rowId, name: names.get(rowId) ?? null };
  if (view.routeItem) {
    const same = pageItem?.item.id === view.routeItem.id ? pageItem.item : null;
    // An execution has no title. Without its test case's, its name is the start of its ID.
    return same ?? { ...view.routeItem, name: view.routeItem.id.slice(0, 8) };
  }
  return pageItem?.item ?? null;
}

/** The context sent with a message, or null when the page sends none. */
export function toViewContext(view: ChatView, item: ChatItem | null): ViewContext | null {
  if (!view.view) return null;
  return { view: view.view, item_type: item?.type ?? null, item_id: item?.id ?? null };
}

/** Redraws when any page reports a change. */
export function useChatItemVersion(): number {
  return useSyncExternalStore(subscribe, () => version, () => 0);
}
