'use client';

import { type RefObject, useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { usePathname } from 'next/navigation';
import { useQueryClient } from '@tanstack/react-query';
import { ListIcon, Maximize2Icon, MessageSquareIcon, Minimize2Icon, PlusIcon, Trash2Icon, XIcon } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Spinner } from '@/components/ui/spinner';
import { Textarea } from '@/components/ui/textarea';
import { ApiError } from '@/lib/api/client';
import {
  type ChatAction, type ChatEvent, type ChatMessage, type ChatThread, cancelAction, confirmAction, deleteThread, getAction, listMessages,
  listThreads, retryTurn, sendHelp, sendMessage,
} from '@/lib/api/chat';
import { SEND_ERROR_TEXT, affectedKeys, chatLink, chatViewOf, contextLine, isActive, toolText } from '@/lib/chat';
import { currentItem, toViewContext, useChatItemVersion } from '@/lib/chat-context';
import { keys } from '@/lib/query';
import { useStored } from '@/lib/stored';
import { useMenuProject } from '@/lib/use-project';
import type { Requirement } from '@/lib/api/requirements';
import { cn } from '@/lib/utils';
import { ActionCard } from './action-card';
import { Markdown } from './markdown';

// The chat assistant (spec 0005; spec 0014, AC-17). It lives in the shell, so
// moving between pages never resets it. The open state and the thread of each
// project are hints in `localStorage`; the thread itself always comes from the server.

const OPEN = 'chat_panel_open';
const EXPANDED = 'chat_panel_expanded';
const threadKey = (projectId: string) => `chat_thread_${projectId}`;
const POLL_MS = 3000;
const HELP_HISTORY = 10;

interface Message extends ChatMessage {
  /** Stable for React while the server ID arrives. */
  key: string;
  pending?: boolean;
  /** The read tool running now. */
  tool?: string | null;
  error?: string | null;
  isBusy?: boolean;
  actionError?: string | null;
}

let localCount = 0;
const localKey = () => `local-${Date.now()}-${(localCount += 1)}`;
const isLocal = (message: Message) => message.id.startsWith('local-');
const fromServer = (message: ChatMessage): Message => ({ ...message, key: message.id });
const isAbort = (error: unknown) => error instanceof DOMException && error.name === 'AbortError';
const messageOf = (error: unknown) => (error instanceof Error ? error.message : 'Something went wrong');

export function ChatPanel() {
  const project = useMenuProject();
  const [open, setOpen] = useStored(OPEN);
  const [expanded, setExpanded] = useStored(EXPANDED);
  const isOpen = open === '1';
  const isExpanded = expanded === '1';
  const fab = useRef<HTMLButtonElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);

  const close = () => {
    setOpen('0');
    fab.current?.focus();
  };

  return (
    <>
      <section
        aria-label="AI assistant"
        hidden={!isOpen}
        onKeyDown={(event) => {
          if (event.key === 'Escape' && !event.defaultPrevented) close();
        }}
        className={cn(
          'fixed right-6 bottom-24 z-40 flex flex-col overflow-hidden rounded-2xl border bg-background shadow-2xl',
          isExpanded ? 'h-[calc(100vh-8rem)] w-[min(52rem,calc(100vw-3rem))]' : 'h-[600px] max-h-[calc(100vh-8rem)] w-[400px]',
          'max-sm:inset-0 max-sm:h-auto max-sm:max-h-none max-sm:w-auto max-sm:rounded-none',
          !isOpen && 'hidden',
        )}
      >
        <ChatBody
          key={project?.id ?? 'help'}
          projectId={project?.id ?? null}
          isOpen={isOpen}
          isExpanded={isExpanded}
          input={input}
          onToggleExpanded={() => setExpanded(isExpanded ? '0' : '1')}
          onClose={close}
        />
      </section>
      <button
        ref={fab}
        type="button"
        aria-label={isOpen ? 'Close the AI assistant' : 'Ask the AI assistant'}
        aria-expanded={isOpen}
        title="Ask the AI assistant"
        onClick={() => {
          setOpen(isOpen ? '0' : '1');
          if (!isOpen) requestAnimationFrame(() => input.current?.focus());
        }}
        className={cn(
          'fixed right-6 bottom-6 z-40 flex size-14 items-center justify-center rounded-full bg-primary text-primary-foreground shadow-lg',
          'outline-none hover:bg-primary/85 focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background',
          isOpen && 'max-sm:hidden',
        )}
      >
        {isOpen ? <XIcon className="size-6" aria-hidden /> : <MessageSquareIcon className="size-6" aria-hidden />}
      </button>
    </>
  );
}

interface BodyProps {
  /** Null runs help mode: answers from the app guide, nothing saved (AC-3). */
  projectId: string | null;
  isOpen: boolean;
  isExpanded: boolean;
  input: RefObject<HTMLTextAreaElement | null>;
  onToggleExpanded: () => void;
  onClose: () => void;
}

function ChatBody({ projectId, isOpen, isExpanded, input, onToggleExpanded, onClose }: BodyProps) {
  const client = useQueryClient();
  const pathname = usePathname();
  useChatItemVersion();
  const view = chatViewOf(pathname);
  const item = currentItem(view);

  const [threadId, setThreadId] = useStored(threadKey(projectId ?? ''));
  const [messages, setMessages] = useState<Message[]>([]);
  const [hasMore, setHasMore] = useState(false);
  const [isLoading, setIsLoading] = useState(false);
  const [isStreaming, setIsStreaming] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [text, setText] = useState('');
  const [isShowingThreads, setIsShowingThreads] = useState(false);

  const controller = useRef<AbortController | null>(null);
  const loaded = useRef<string | null>(null);
  const latest = useRef(messages);
  const box = useRef<HTMLDivElement>(null);
  const isNearBottom = useRef(true);
  const restoreFrom = useRef<number | null>(null);
  const loadingOlder = useRef(false);

  useLayoutEffect(() => {
    latest.current = messages;
    const node = box.current;
    if (!node) return;
    if (restoreFrom.current !== null) {
      node.scrollTop = node.scrollHeight - restoreFrom.current;
      restoreFrom.current = null;
    } else if (isNearBottom.current) {
      node.scrollTop = node.scrollHeight;
    }
  }, [messages]);

  // Leaving the project ends its reply. The server keeps what was written.
  useEffect(() => () => controller.current?.abort(), []);

  const thread = projectId ? threadId : null;
  const setThread = useCallback((id: string | null) => {
    if (projectId) setThreadId(id);
  }, [projectId, setThreadId]);

  const patch = (key: string, change: (message: Message) => Partial<Message>) =>
    setMessages((list) => list.map((message) => (message.key === key ? { ...message, ...change(message) } : message)));

  const loadThread = useCallback(async (id: string) => {
    if (!projectId) return;
    loaded.current = id;
    setIsLoading(true);
    setNotice(null);
    setMessages([]);
    setHasMore(false);
    isNearBottom.current = true;
    try {
      const page = await listMessages(projectId, id);
      if (loaded.current !== id) return;
      setMessages(page.items.map(fromServer));
      setHasMore(page.has_more);
    } catch (error) {
      if (loaded.current !== id) return;
      // Purged or deleted elsewhere: drop the hint and start a new chat (AC-2).
      if (error instanceof ApiError && error.status === 404) setThread(null);
      else setNotice(messageOf(error));
    } finally {
      if (loaded.current === id) setIsLoading(false);
    }
  }, [projectId, setThread]);

  // Open the remembered thread when the panel opens, or when another is chosen.
  useEffect(() => {
    if (isOpen && thread && loaded.current !== thread && !controller.current) void loadThread(thread);
  }, [isOpen, thread, loadThread]);

  const loadOlder = async () => {
    const first = latest.current[0];
    if (!projectId || !thread || !hasMore || loadingOlder.current || first?.seq === undefined) return;
    loadingOlder.current = true;
    try {
      const page = await listMessages(projectId, thread, first.seq);
      if (loaded.current !== thread) return;
      const node = box.current;
      if (node) restoreFrom.current = node.scrollHeight - node.scrollTop;
      setMessages((list) => [...page.items.map(fromServer), ...list]);
      setHasMore(page.has_more);
    } catch {
      // Scrolling up again tries again.
    } finally {
      loadingOlder.current = false;
    }
  };

  /** A status the panel saw. Reaching `succeeded` loads the changed data again (AC-16). */
  const applyAction = useCallback((key: string, action: ChatAction) => {
    const before = latest.current.find((message) => message.key === key)?.action?.status;
    setMessages((list) => list.map((message) => (message.key === key ? { ...message, action } : message)));
    if (projectId && action.status === 'succeeded' && before !== 'succeeded') {
      for (const queryKey of affectedKeys(projectId, action.affects ?? [])) void client.invalidateQueries({ queryKey });
    }
  }, [client, projectId]);

  // Poll every 3 seconds while a card is queued or running (AC-15).
  const [pollRound, setPollRound] = useState(0);
  const hasActive = messages.some((message) => isActive(message.action?.status));
  useEffect(() => {
    if (!projectId || !hasActive) return;
    const timer = setTimeout(async () => {
      const active = latest.current.filter((message) => isActive(message.action?.status) && !isLocal(message));
      await Promise.all(active.map(async (message) => {
        try {
          applyAction(message.key, await getAction(projectId, message.id));
        } catch (error) {
          if (error instanceof ApiError && error.status === 404 && message.action) {
            patch(message.key, () => ({ action: { ...message.action!, status: 'failed', error: 'This conversation no longer exists.' } }));
          }
        }
      }));
      setPollRound((round) => round + 1);
    }, POLL_MS);
    return () => clearTimeout(timer);
  }, [projectId, hasActive, pollRound, applyAction]);

  /** Stream one turn into the reply `replyKey`. */
  const stream = async (
    replyKey: string,
    userKey: string | null,
    start: (onEvent: (event: ChatEvent) => void, signal: AbortSignal) => Promise<void>,
  ): Promise<{ error: unknown; isEmpty: boolean }> => {
    const abort = new AbortController();
    controller.current = abort;
    setIsStreaming(true);
    let isEmpty = true;
    const onEvent = (event: ChatEvent) => {
      switch (event.event) {
        case 'thread':
          loaded.current = event.data.thread_id;
          setThread(event.data.thread_id);
          break;
        case 'message_start':
          setMessages((list) => list.map((message) => {
            if (message.key === replyKey) return { ...message, id: event.data.assistant_message_id };
            if (message.key === userKey && event.data.user_message_id) return { ...message, id: event.data.user_message_id };
            return message;
          }));
          break;
        case 'token':
          isEmpty = false;
          patch(replyKey, (message) => ({ content: message.content + event.data.text, tool: null }));
          break;
        case 'tool':
          patch(replyKey, () => ({ tool: event.data.state === 'start' ? event.data.name : null }));
          break;
        case 'action':
          isEmpty = false;
          patch(replyKey, () => ({ action: event.data.action }));
          break;
        case 'done':
          patch(replyKey, () => ({ pending: false, tool: null }));
          break;
        case 'error':
          isEmpty = false;
          patch(replyKey, () => ({ pending: false, tool: null, interrupted: true, error: event.data.message }));
          break;
      }
    };
    let failure: unknown = null;
    try {
      await start(onEvent, abort.signal);
    } catch (error) {
      failure = error;
      if (isAbort(error)) patch(replyKey, () => ({ interrupted: true }));
    } finally {
      patch(replyKey, () => ({ pending: false, tool: null }));
      if (controller.current === abort) controller.current = null;
      setIsStreaming(false);
    }
    return { error: isAbort(failure) ? null : failure, isEmpty };
  };

  const send = async () => {
    const content = text.trim();
    if (!content || isStreaming) return;
    setText('');
    setNotice(null);
    isNearBottom.current = true;
    const user: Message = { id: localKey(), key: localKey(), role: 'user', content };
    const reply: Message = { id: localKey(), key: localKey(), role: 'assistant', content: '', pending: true };

    if (!projectId) {
      const history = latest.current
        .filter((message) => !message.pending && !message.error && message.content)
        .slice(-HELP_HISTORY)
        .map(({ role, content: said }) => ({ role, content: said }));
      setMessages((list) => [...list, user, reply]);
      const { error, isEmpty } = await stream(reply.key, user.key, (onEvent, signal) => sendHelp({ content, history }, onEvent, signal));
      if (error) failTurn(reply.key, error, isEmpty);
      setMessages((list) => list.slice(-HELP_HISTORY));
      return;
    }

    // The server expires every earlier card still waiting for Run (AC-14).
    setMessages((list) => [
      ...list.map((message) => (message.action?.status === 'proposed' ? { ...message, action: { ...message.action, status: 'expired' as const } } : message)),
      user,
      reply,
    ]);
    const viewContext = toViewContext(view, item);
    const { error, isEmpty } = await stream(reply.key, user.key, (onEvent, signal) =>
      sendMessage(projectId, { thread_id: thread, content, view_context: viewContext }, onEvent, signal));
    if (error) {
      failTurn(reply.key, error, isEmpty);
      if (error instanceof ApiError && error.status === 404) setThread(null);
    }
  };

  /** A turn refused before any reply: show why, and drop the empty reply. */
  const failTurn = (replyKey: string, error: unknown, isEmpty: boolean) => {
    const reason = (error instanceof ApiError && SEND_ERROR_TEXT[error.status]) || messageOf(error);
    if (isEmpty) {
      setMessages((list) => list.filter((message) => message.key !== replyKey));
      setNotice(reason);
    } else {
      patch(replyKey, () => ({ error: reason }));
    }
  };

  const retry = async (message: Message) => {
    if (isStreaming || !projectId || !thread) return;
    setNotice(null);
    patch(message.key, () => ({ content: '', error: null, interrupted: false, pending: true, tool: null, action: null }));
    const { error } = await stream(message.key, null, (onEvent, signal) => retryTurn(projectId, thread, onEvent, signal));
    if (error) patch(message.key, () => ({ error: (error instanceof ApiError && SEND_ERROR_TEXT[error.status]) || messageOf(error) }));
  };

  const decide = async (message: Message, run: (projectId: string) => Promise<ChatAction>) => {
    if (!projectId || message.isBusy || isLocal(message)) return;
    patch(message.key, () => ({ isBusy: true, actionError: null }));
    try {
      applyAction(message.key, await run(projectId));
    } catch (error) {
      const status = error instanceof ApiError ? error.status : 0;
      let actionError: string | null = status === 403 ? 'You no longer have permission' : messageOf(error);
      // Expired, cancelled, or already confirmed elsewhere: show the real status.
      if (status === 409) {
        try {
          const action = await getAction(projectId, message.id);
          applyAction(message.key, action);
          if (action.status === 'expired') actionError = null;
        } catch {
          // Keep the refusal.
        }
      }
      patch(message.key, () => ({ actionError }));
    } finally {
      patch(message.key, () => ({ isBusy: false }));
    }
  };

  const newChat = () => {
    if (isStreaming) return;
    // Clears the panel only. The server makes the thread on the first message (AC-5).
    loaded.current = null;
    setThread(null);
    setMessages([]);
    setHasMore(false);
    setNotice(null);
    setIsShowingThreads(false);
    input.current?.focus();
  };

  const openThread = (id: string) => {
    setIsShowingThreads(false);
    if (isStreaming) return;
    setThread(id);
    void loadThread(id);
  };

  const requirementIds = projectId
    ? (client.getQueryData<Requirement[]>(keys.requirements(projectId)) ?? []).map(({ id }) => id)
    : [];
  const line = projectId ? contextLine(view.label, item) : null;

  return (
    <>
      <header className="flex items-center gap-1 border-b px-2 py-2">
        {projectId && (
          <Button
            variant="ghost" size="icon-sm" aria-label="Conversations" title="Conversations" aria-expanded={isShowingThreads}
            onClick={() => setIsShowingThreads(!isShowingThreads)}
          >
            <ListIcon />
          </Button>
        )}
        <div className="flex min-w-0 flex-1 flex-col px-1">
          <h2 className="text-sm font-semibold">AI Assistant</h2>
          <p className="truncate text-xs text-muted-foreground">AI can make mistakes. Check important results.</p>
        </div>
        <Button variant="ghost" size="icon-sm" aria-label="New chat" title="New chat" disabled={isStreaming} onClick={newChat}>
          <PlusIcon />
        </Button>
        <Button
          variant="ghost" size="icon-sm" className="max-sm:hidden" aria-label={isExpanded ? 'Make smaller' : 'Expand'}
          title={isExpanded ? 'Make smaller' : 'Expand'} onClick={onToggleExpanded}
        >
          {isExpanded ? <Minimize2Icon /> : <Maximize2Icon />}
        </Button>
        <Button variant="ghost" size="icon-sm" aria-label="Close" title="Close" onClick={onClose}><XIcon /></Button>
      </header>

      {projectId && isShowingThreads ? (
        <ThreadList projectId={projectId} activeId={thread} onOpen={openThread} onDeleted={(id) => id === thread && newChat()} />
      ) : (
        <div
          ref={box}
          role="log"
          aria-label="Conversation"
          aria-busy={isStreaming}
          className="flex flex-1 flex-col gap-3 overflow-y-auto p-3"
          onScroll={(event) => {
            const node = event.currentTarget;
            isNearBottom.current = node.scrollHeight - node.scrollTop - node.clientHeight < 120;
            if (node.scrollTop < 40) void loadOlder();
          }}
        >
          {isLoading ? (
            <p className="m-auto flex items-center gap-2 text-sm text-muted-foreground"><Spinner />Loading…</p>
          ) : messages.length === 0 ? (
            <EmptyChat isHelp={!projectId} />
          ) : (
            <>
              {hasMore && <p className="text-center text-xs text-muted-foreground">Scroll up for older messages</p>}
              {messages.map((message) => (
                <Bubble
                  key={message.key}
                  message={message}
                  canRetry={Boolean(projectId) && !isStreaming}
                  link={projectId && message.action?.result
                    ? chatLink(projectId, message.action.result.link_view, message.action.result.link_id, requirementIds)
                    : null}
                  onRetry={() => void retry(message)}
                  onRun={(confirmText) => void decide(message, (id) => confirmAction(id, message.id, confirmText))}
                  onCancel={() => void decide(message, (id) => cancelAction(id, message.id))}
                  onOpenLink={() => {
                    // The action may have run while another page was open.
                    if (projectId) for (const queryKey of affectedKeys(projectId, message.action?.affects ?? [])) void client.invalidateQueries({ queryKey });
                  }}
                />
              ))}
            </>
          )}
          {notice && <p role="alert" className="text-center text-sm text-destructive">{notice}</p>}
        </div>
      )}

      {line && <p className="truncate border-t px-3 pt-2 text-xs text-muted-foreground" title={line}>{line}</p>}
      <form
        className="flex flex-col gap-2 p-3 pt-2"
        onSubmit={(event) => {
          event.preventDefault();
          void send();
        }}
      >
        <Textarea
          ref={input}
          rows={2}
          maxLength={4000}
          value={text}
          disabled={isStreaming}
          aria-label="Message"
          placeholder={projectId ? 'Ask about this project (Enter to send, Shift+Enter for a new line)' : 'Ask how to use the app'}
          className="max-h-40 min-h-16 resize-none"
          onChange={(event) => setText(event.target.value)}
          onKeyDown={(event) => {
            // Enter sends, Shift+Enter adds a line. Not while an input method is composing.
            if (event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing) return;
            event.preventDefault();
            void send();
          }}
        />
        <div className="flex justify-end gap-2">
          {isStreaming ? (
            <Button type="button" variant="outline" size="sm" onClick={() => controller.current?.abort()}>Stop</Button>
          ) : (
            <Button type="submit" size="sm" disabled={!text.trim()}>Send</Button>
          )}
        </div>
      </form>
    </>
  );
}

function EmptyChat({ isHelp }: { isHelp: boolean }) {
  return (
    <div className="m-auto flex max-w-72 flex-col gap-1 text-center text-sm">
      <p className="font-medium">{isHelp ? 'Need help getting started?' : 'Ask anything about this project.'}</p>
      <p className="text-muted-foreground">
        {isHelp
          ? 'Ask how to use the app. Select a project for answers about its data.'
          : 'For example: "What does the login requirement cover?" or "How do I generate a script?"'}
      </p>
    </div>
  );
}

interface BubbleProps {
  message: Message;
  canRetry: boolean;
  link: { href: string; label: string } | null;
  onRetry: () => void;
  onRun: (confirmText: string | null) => void;
  onCancel: () => void;
  onOpenLink: () => void;
}

function Bubble({ message, canRetry, link, onRetry, onRun, onCancel, onOpenLink }: BubbleProps) {
  if (message.role === 'user') {
    return (
      <div className="ml-8 self-end rounded-2xl rounded-br-sm bg-primary px-3 py-2 text-sm whitespace-pre-wrap break-words text-primary-foreground">
        {message.content}
      </div>
    );
  }
  const showsRetry = canRetry && !message.pending && (message.error || message.interrupted);
  // A proposal sent with no text shows the card alone.
  const hasText = message.content || message.pending || message.error || message.interrupted || !message.action;
  return (
    <div className="mr-8 flex flex-col gap-2">
      {hasText && (
        <div className="flex flex-col gap-2 rounded-2xl rounded-bl-sm bg-card px-3 py-2 text-sm">
          {message.content && <Markdown text={message.content} />}
          {message.pending && message.tool && <p className="text-muted-foreground">{toolText(message.tool)}</p>}
          {message.pending && !message.tool && !message.content && (
            <p className="flex items-center gap-2 text-muted-foreground"><Spinner />Writing…</p>
          )}
          {message.error && <p className="text-destructive">{message.error}</p>}
          {!message.error && message.interrupted && <p className="text-muted-foreground">Reply interrupted.</p>}
          {showsRetry && (
            <Button variant="link" size="sm" className="self-start px-0" onClick={onRetry}>Retry</Button>
          )}
        </div>
      )}
      {message.action && (
        <ActionCard
          action={message.action}
          isBusy={Boolean(message.isBusy) || isLocal(message)}
          error={message.actionError ?? null}
          link={link}
          onRun={onRun}
          onCancel={onCancel}
          onOpenLink={onOpenLink}
        />
      )}
    </div>
  );
}

function ThreadList({ projectId, activeId, onOpen, onDeleted }: {
  projectId: string;
  activeId: string | null;
  onOpen: (id: string) => void;
  onDeleted: (id: string) => void;
}) {
  const [threads, setThreads] = useState<ChatThread[] | null>(null);
  const [cursor, setCursor] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [isLoadingMore, setIsLoadingMore] = useState(false);

  const load = useCallback(async (after: string | null) => {
    setError(null);
    try {
      const page = await listThreads(projectId, after);
      setThreads((list) => (after ? [...(list ?? []), ...page.items] : page.items));
      setCursor(page.next_cursor);
    } catch (failure) {
      setError(messageOf(failure));
    }
  }, [projectId]);

  useEffect(() => {
    void load(null);
  }, [load]);

  const remove = async (thread: ChatThread) => {
    try {
      await deleteThread(projectId, thread.id);
      setThreads((list) => list?.filter(({ id }) => id !== thread.id) ?? null);
      onDeleted(thread.id);
    } catch (failure) {
      setError(messageOf(failure));
    }
  };

  return (
    <nav aria-label="Conversations" className="flex flex-1 flex-col gap-1 overflow-y-auto p-2">
      {error && <p role="alert" className="p-2 text-sm text-destructive">{error}</p>}
      {!threads && !error && <p className="m-auto flex items-center gap-2 text-sm text-muted-foreground"><Spinner />Loading…</p>}
      {threads?.length === 0 && <p className="m-auto text-sm text-muted-foreground">No conversations yet.</p>}
      {threads?.map((thread) => (
        <div key={thread.id} className={cn('flex items-center gap-1 rounded-lg', thread.id === activeId && 'bg-muted')}>
          <button
            type="button"
            aria-current={thread.id === activeId ? 'true' : undefined}
            onClick={() => onOpen(thread.id)}
            className="flex min-w-0 flex-1 flex-col rounded-lg px-2 py-1.5 text-left text-sm outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring"
          >
            <span className="truncate font-medium">{thread.title}</span>
            <span className="font-mono text-xs text-muted-foreground">{new Date(thread.last_activity_at).toLocaleString()}</span>
          </button>
          <Button variant="ghost" size="icon-sm" aria-label={`Delete ${thread.title}`} title="Delete conversation" onClick={() => void remove(thread)}>
            <Trash2Icon />
          </Button>
        </div>
      ))}
      {cursor && (
        <Button
          variant="link" size="sm" disabled={isLoadingMore}
          onClick={async () => {
            setIsLoadingMore(true);
            await load(cursor);
            setIsLoadingMore(false);
          }}
        >
          Load more
        </Button>
      )}
    </nav>
  );
}
