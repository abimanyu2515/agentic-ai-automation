import { NextRequest, NextResponse } from 'next/server';
import { guardDecider } from '@/lib/server/run-guard';
import { subscribeSignupNotifications } from '@/lib/server/signup-notifications';

export const dynamic = 'force-dynamic';

// Tells a quiet connection from a dead one.
const HEARTBEAT_MS = 15_000;

export async function GET(request: NextRequest) {
  // Checked when the stream opens, not again while it is open.
  const guard = await guardDecider(request);
  if (!guard.ok) return guard.response;

  const encoder = new TextEncoder();
  let stop = () => {};
  const stream = new ReadableStream({
    start(controller) {
      const send = (text: string) => {
        try {
          controller.enqueue(encoder.encode(text));
        } catch {
          stop(); // the reader is gone
        }
      };
      const unsubscribe = subscribeSignupNotifications((notification) =>
        send(`data: ${JSON.stringify(notification)}\n\n`),
      );
      const heartbeat = setInterval(() => send(': heartbeat\n\n'), HEARTBEAT_MS);
      stop = () => {
        clearInterval(heartbeat);
        unsubscribe();
      };
      request.signal.addEventListener('abort', () => {
        stop();
        try {
          controller.close();
        } catch {
          // already closed
        }
      });
      send(': connected\n\n');
    },
    cancel() {
      stop();
    },
  });

  return new Response(stream, {
    headers: {
      'Content-Type': 'text/event-stream',
      'Cache-Control': 'no-cache, no-transform',
      Connection: 'keep-alive',
      'X-Accel-Buffering': 'no',
    },
  });
}
