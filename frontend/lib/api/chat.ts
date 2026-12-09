import { api, apiResponse } from './client';

// The chat assistant (spec 0005). Replies stream as server sent events over a
// POST, read with `fetch`, so they share the login refresh of every request.

export type ActionStatus = 'proposed' | 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled' | 'expired';

/** A record an action touches. A `children` row is a count, not a record. */
export interface ActionTarget {
  type: string;
  id?: string | null;
  name?: string | null;
}

export interface ChatAction {
  type: string;
  params: Record<string, any>;
  /** Written by the model. Shown only as small secondary text. */
  summary?: string | null;
  targets: ActionTarget[];
  danger: 'change' | 'delete';
  status: ActionStatus;
  /** The views whose data changes when it succeeds. */
  affects?: string[];
  result?: { summary?: string | null; link_view?: string | null; link_id?: string | null } | null;
  error?: string | null;
}

export interface ChatMessage {
  id: string;
  seq?: number;
  role: 'user' | 'assistant';
  content: string;
  interrupted?: boolean;
  action?: ChatAction | null;
  created_at?: string;
}

export interface ChatThread {
  id: string;
  title: string;
  last_activity_at: string;
}

/** What the next message is about. The server drops anything it does not know. */
export interface ViewContext {
  view: string;
  item_type: string | null;
  item_id: string | null;
}

export type ChatEvent =
  | { event: 'thread'; data: { thread_id: string; title: string } }
  | { event: 'message_start'; data: { user_message_id?: string; assistant_message_id: string } }
  | { event: 'token'; data: { text: string } }
  | { event: 'tool'; data: { name: string; state: 'start' | 'end' } }
  | { event: 'action'; data: { message_id: string; action: ChatAction } }
  | { event: 'done'; data: { assistant_message_id: string } }
  | { event: 'error'; data: { code: string; message: string; retryable: boolean } };

/** One event block of a stream, or null for a keep alive comment or a block that is not JSON. */
export function parseEventBlock(block: string): ChatEvent | null {
  let name = 'message';
  const data: string[] = [];
  for (const line of block.split('\n')) {
    if (line.startsWith(':')) continue;
    if (line.startsWith('event:')) name = line.slice(6).trim();
    else if (line.startsWith('data:')) data.push(line.slice(5).trimStart());
  }
  if (!data.length) return null;
  try {
    return { event: name, data: JSON.parse(data.join('\n')) } as ChatEvent;
  } catch {
    return null;
  }
}

/** Hand each event to `onEvent` as it arrives, until the stream ends. */
export async function readEvents(response: Response, onEvent: (event: ChatEvent) => void): Promise<void> {
  if (!response.body) return;
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, '\n');
    let boundary;
    while ((boundary = buffer.indexOf('\n\n')) !== -1) {
      const event = parseEventBlock(buffer.slice(0, boundary));
      buffer = buffer.slice(boundary + 2);
      if (event) onEvent(event);
    }
  }
  const last = buffer.trim() ? parseEventBlock(buffer) : null;
  if (last) onEvent(last);
}

const base = (projectId: string) => `/api/v1/projects/${encodeURIComponent(projectId)}/chat`;

async function stream(path: string, json: unknown, onEvent: (event: ChatEvent) => void, signal: AbortSignal) {
  const response = await apiResponse(path, { method: 'POST', json, headers: { Accept: 'text/event-stream' }, signal });
  await readEvents(response, onEvent);
}

export const sendMessage = (
  projectId: string,
  body: { thread_id: string | null; content: string; view_context: ViewContext | null },
  onEvent: (event: ChatEvent) => void,
  signal: AbortSignal,
) => stream(`${base(projectId)}/messages`, body, onEvent, signal);

/** Help mode, without a project. Nothing is saved on the server. */
export const sendHelp = (
  body: { content: string; history: { role: 'user' | 'assistant'; content: string }[] },
  onEvent: (event: ChatEvent) => void,
  signal: AbortSignal,
) => stream('/api/v1/chat/help', body, onEvent, signal);

export const retryTurn = (projectId: string, threadId: string, onEvent: (event: ChatEvent) => void, signal: AbortSignal) =>
  stream(`${base(projectId)}/threads/${encodeURIComponent(threadId)}/retry`, {}, onEvent, signal);

export const listThreads = (projectId: string, cursor: string | null) =>
  api<{ items: ChatThread[]; next_cursor: string | null }>(
    `${base(projectId)}/threads${cursor ? `?${new URLSearchParams({ cursor })}` : ''}`,
  );

export const listMessages = (projectId: string, threadId: string, beforeSeq: number | null = null) =>
  api<{ items: ChatMessage[]; has_more: boolean }>(
    `${base(projectId)}/threads/${encodeURIComponent(threadId)}/messages${beforeSeq ? `?before_seq=${beforeSeq}` : ''}`,
  );

export const deleteThread = (projectId: string, threadId: string) =>
  api<void>(`${base(projectId)}/threads/${encodeURIComponent(threadId)}`, { method: 'DELETE' });

/** Only `confirm_text` is sent. The server runs the parameters saved with the proposal. */
export const confirmAction = (projectId: string, messageId: string, confirmText: string | null) =>
  api<ChatAction>(`${base(projectId)}/messages/${encodeURIComponent(messageId)}/action/confirm`, {
    method: 'POST',
    json: { confirm_text: confirmText },
  });

export const cancelAction = (projectId: string, messageId: string) =>
  api<ChatAction>(`${base(projectId)}/messages/${encodeURIComponent(messageId)}/action/cancel`, { method: 'POST' });

export const getAction = (projectId: string, messageId: string) =>
  api<ChatAction>(`${base(projectId)}/messages/${encodeURIComponent(messageId)}/action`);
