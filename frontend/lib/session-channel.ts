// Tells the other tabs of this browser who is signed in. They all share one cookie.

export type SessionNews = { type: 'signed-out' } | { type: 'signed-in'; userId: string };

const NAME = 'session';

export function announceSession(news: SessionNews) {
  const channel = new BroadcastChannel(NAME);
  channel.postMessage(news);
  channel.close();
}

export function onSessionNews(listener: (news: SessionNews) => void): () => void {
  const channel = new BroadcastChannel(NAME);
  channel.onmessage = (event) => listener(event.data);
  return () => channel.close();
}
