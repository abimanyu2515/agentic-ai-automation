import { getSessionCookie } from 'better-auth/cookies';
import { NextRequest, NextResponse } from 'next/server';

// Covers every route and the files under public/, so there is no matcher on
// purpose. /api/execute runs any script it is given, so the app only answers its
// own pages on this machine. The dev and start scripts bind to 127.0.0.1, which
// keeps other machines out. The host and origin checks keep other websites out.
const LOCAL_HOST = /^(localhost|127\.0\.0\.1)(:\d+)?$/i;
const READ_METHODS = ['GET', 'HEAD', 'OPTIONS'];
// Pages anyone may open: sign in, sign up, and the email links (spec 0027).
const OPEN_PAGES = new Set(['/login', '/signup', '/forgot-password', '/reset-password', '/verify-email', '/pending']);

// The path as the static file server will see it. It decodes the address, and
// Windows ignores case and accepts backslashes.
function filePath(pathname: string): string | null {
  try {
    return decodeURIComponent(pathname).replace(/[\\/]+/g, '/').toLowerCase();
  } catch {
    return null;
  }
}

// A page, not an API route, a build file, or a file from public/.
function isPage(method: string, path: string): boolean {
  if (method !== 'GET' && method !== 'HEAD') return false;
  if (path === '/api' || path.startsWith('/api/') || path.startsWith('/_next/')) return false;
  return !path.slice(path.lastIndexOf('/')).includes('.');
}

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

  const { pathname, search } = request.nextUrl;
  const path = filePath(pathname);
  if (path === null) {
    return NextResponse.json({ error: 'Invalid address' }, { status: 400 });
  }

  // Evidence is served by /api/artifacts, which checks the caller (spec 0014, AC-8).
  if (path === '/artifacts' || path.startsWith('/artifacts/')) {
    return NextResponse.json({ error: 'Not found' }, { status: 404 });
  }

  if (isPage(request.method, path)) {
    // Cookies belong to one host name, so pages live on localhost only. Next.js
    // takes both names for one host and cuts a Location between them down to its
    // path, which loops. It leaves a Refresh header alone.
    if (host.startsWith('127.')) {
      const address = `http://${host.replace('127.0.0.1', 'localhost')}${pathname}${search}`;
      return new NextResponse(`This app is at ${address}`, {
        headers: { Refresh: `0;url=${address}`, 'Content-Type': 'text/plain; charset=utf-8', 'Cache-Control': 'no-store' },
      });
    }
    // Only a shortcut: it sees whether Better Auth's cookie is there, not whether it is valid.
    // The real check is always FastAPI.
    if (!OPEN_PAGES.has(path) && !getSessionCookie(request)) {
      return NextResponse.redirect(`http://${host}/login?next=${encodeURIComponent(pathname + search)}`, 307);
    }
  }

  return NextResponse.next();
}
