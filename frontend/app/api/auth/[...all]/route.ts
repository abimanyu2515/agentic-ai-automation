// Better Auth's routes (spec 0027): sign up, sign in, OAuth callbacks, email links, sessions.
import { toNextJsHandler } from 'better-auth/next-js';
import { auth } from '@/lib/auth/server';

export const { GET, POST } = toNextJsHandler(auth);
