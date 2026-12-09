import { NextRequest, NextResponse } from 'next/server';
import { executionQueue } from '@/lib/playwright/execution-queue';
import { wsManager } from '@/lib/playwright/websocket-manager';
import { guardExecution } from '@/lib/server/run-guard';

export const dynamic = 'force-dynamic';

// Tells a quiet run from a dead connection.
const HEARTBEAT_MS = 15_000;

export async function GET(request: NextRequest) {
  const executionId = request.nextUrl.searchParams.get('id');
  if (!executionId) {
    return NextResponse.json({ error: 'Missing execution ID' }, { status: 400 });
  }

  // Checked when the stream opens, not again while it is open (spec 0014).
  const guard = await guardExecution(request, 'view', executionId);
  if (!guard.ok) return guard.response;

  const execution = executionQueue.getExecution(executionId);
  if (!execution) {
    return NextResponse.json({ error: 'Execution not found' }, { status: 404 });
  }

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
      const unsubscribe = wsManager.subscribe(executionId, (message) => send(`data: ${JSON.stringify(message)}\n\n`));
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
      // The state so far, so a reader that comes late misses nothing.
      send(`data: ${JSON.stringify(execution)}\n\n`);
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
