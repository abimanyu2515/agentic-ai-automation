import { NextRequest, NextResponse } from 'next/server';

// The workspace has no login, and /api/execute runs any script it is given, so
// it only answers its own pages on this machine. The dev and start scripts bind
// to 127.0.0.1, which keeps other machines out. This keeps other websites open
// in the user's browser out. There is no matcher on purpose: it covers every
// route and the files under public/.
const LOCAL_HOST = /^(localhost|127\.0\.0\.1)(:\d+)?$/i;
const READ_METHODS = ['GET', 'HEAD', 'OPTIONS'];

export function proxy(request: NextRequest) {
  // A hostile domain can resolve to 127.0.0.1, but the browser still sends its name.
  const host = request.headers.get('host') ?? '';
  if (!LOCAL_HOST.test(host)) {
    return NextResponse.json({ error: 'The workspace only answers on localhost' }, { status: 403 });
  }

  // Browsers send Origin on every write. Local tools such as curl send none.
  const origin = request.headers.get('origin');
  if (!READ_METHODS.includes(request.method) && origin !== null && origin !== `http://${host}`) {
    return NextResponse.json({ error: 'Cross-origin request refused' }, { status: 403 });
  }

  return NextResponse.next();
}
