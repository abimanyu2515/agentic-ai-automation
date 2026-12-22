// The browser side of Better Auth (spec 0027). Same origin, so no base URL.
import { createAuthClient } from 'better-auth/react';

export const authClient = createAuthClient();

/** Error codes the sign in form explains. */
export const AUTH_ERRORS = {
  PENDING_APPROVAL: 'PENDING_APPROVAL',
  ACCOUNT_DEACTIVATED: 'ACCOUNT_DEACTIVATED',
  EMAIL_NOT_VERIFIED: 'EMAIL_NOT_VERIFIED',
} as const;
