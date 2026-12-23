// Server side only (spec 0027). Better Auth: sign up, sign in (email and
// password, Google, GitHub), email links, and sessions. Never import this from
// a client component. FastAPI reads the same sessions (backend/services/auth_service.py)
// and keeps roles and permissions.
import { randomUUID } from 'node:crypto';
import { betterAuth } from 'better-auth';
import { APIError } from 'better-auth/api';
import { nextCookies } from 'better-auth/next-js';
import { bearer } from 'better-auth/plugins';
import { emails, sendEmail } from './email';
import { openAuthDatabase, queryRows } from './database';
import { socialProviderConfig } from './providers';
import { publishSignupNotification } from '@/lib/server/signup-notifications';

export const authDatabase = openAuthDatabase();
const database = authDatabase;
const baseURL = (process.env.BETTER_AUTH_URL || 'http://localhost:3000').replace(/\/+$/, '');

export const PENDING_APPROVAL = 'PENDING_APPROVAL';
const DECIDERS = ['Admin', 'Superadmin'];
// Equal to SESSION_DAYS and EMAIL_LINK_HOURS in backend/services/auth_service.py (docs/compliance/retention.md).
export const SESSION_DAYS = 7;
export const EMAIL_LINK_HOURS = 1;

type UserRow = { email: string; approval_status: string; is_active: boolean | number };

/** Approved, active Admins and Superadmins: they get the sign up request emails. */
async function deciders(): Promise<string[]> {
  const rows = await queryRows<{ email: string }>(
    database,
    `SELECT email FROM users WHERE approval_status = 'approved' AND is_active = ? AND role IN (?, ?)`,
    [database.kind === 'sqlite' ? 1 : true, ...DECIDERS],
  );
  return rows.map((row) => row.email);
}

/** The first Superadmin (spec 0027): INITIAL_SUPERADMIN_EMAIL, only while no approved Superadmin exists. */
async function isBootstrapSuperadmin(email: string): Promise<boolean> {
  const wanted = process.env.INITIAL_SUPERADMIN_EMAIL?.trim().toLowerCase();
  if (!wanted || email.trim().toLowerCase() !== wanted) return false;
  const rows = await queryRows(database, `SELECT 1 FROM users WHERE role = 'Superadmin' AND approval_status = 'approved'`);
  return rows.length === 0;
}

export const auth = betterAuth({
  appName: 'Agentic AI Automation',
  baseURL,
  secret: process.env.BETTER_AUTH_SECRET,
  trustedOrigins: [baseURL],
  database: database.db,
  onAPIError: { errorURL: `${baseURL}/login` },

  // Better Auth's models on the app's own tables (see backend/database/db_models.py).
  user: {
    modelName: 'users',
    fields: { name: 'full_name', emailVerified: 'email_verified', createdAt: 'created_at', updatedAt: 'updated_at' },
    additionalFields: {
      role: { type: 'string', required: false, input: false },
      isActive: { type: 'boolean', required: false, defaultValue: true, input: false, fieldName: 'is_active' },
      approvalStatus: { type: 'string', required: false, defaultValue: 'pending', input: false, fieldName: 'approval_status' },
      // Unused; an older SQLite fallback file still has this column NOT NULL.
      passwordHash: { type: 'string', required: false, defaultValue: '', input: false, returned: false, fieldName: 'password_hash' },
    },
  },
  session: {
    modelName: 'auth_sessions',
    fields: {
      userId: 'user_id', expiresAt: 'expires_at', ipAddress: 'ip_address', userAgent: 'user_agent',
      createdAt: 'created_at', updatedAt: 'updated_at',
    },
    expiresIn: 60 * 60 * 24 * SESSION_DAYS,
    updateAge: 60 * 60 * 24,
  },
  account: {
    modelName: 'auth_accounts',
    fields: {
      userId: 'user_id', accountId: 'account_id', providerId: 'provider_id', accessToken: 'access_token',
      refreshToken: 'refresh_token', idToken: 'id_token', accessTokenExpiresAt: 'access_token_expires_at',
      refreshTokenExpiresAt: 'refresh_token_expires_at', createdAt: 'created_at', updatedAt: 'updated_at',
    },
  },
  verification: {
    modelName: 'auth_verifications',
    fields: { expiresAt: 'expires_at', createdAt: 'created_at', updatedAt: 'updated_at' },
  },
  advanced: {
    database: {
      // SQLAlchemy keeps UUIDs on SQLite as 32 hex digits, so Better Auth must too.
      generateId: () => (database.kind === 'sqlite' ? randomUUID().replaceAll('-', '') : randomUUID()),
    },
  },

  emailAndPassword: {
    enabled: true,
    autoSignIn: false,
    requireEmailVerification: true,
    minPasswordLength: 8,
    resetPasswordTokenExpiresIn: 60 * 60 * EMAIL_LINK_HOURS,
    sendResetPassword: async ({ user, url }) => {
      const [subject, text] = emails.reset(user.name, url);
      void sendEmail(user.email, subject, text, url);
    },
  },
  emailVerification: {
    sendOnSignUp: true,
    sendOnSignIn: true,
    autoSignInAfterVerification: false,
    expiresIn: 60 * 60 * EMAIL_LINK_HOURS,
    sendVerificationEmail: async ({ user, url }) => {
      const [subject, text] = emails.verify(user.name, url);
      void sendEmail(user.email, subject, text, url);
    },
  },
  socialProviders: socialProviderConfig(),

  databaseHooks: {
    user: {
      create: {
        // Every new account waits for an Admin, whatever the request sent.
        before: async (user) => {
          const bootstrap = await isBootstrapSuperadmin(user.email);
          return {
            data: {
              ...user,
              role: bootstrap ? 'Superadmin' : null,
              isActive: true,
              approvalStatus: bootstrap ? 'approved' : 'pending',
            },
          };
        },
        after: async (user) => {
          if ((user as { approvalStatus?: string }).approvalStatus === 'approved') return;
          // Open Admin and Superadmin pages get an in-app notice at once; email
          // is the fallback for whoever is away.
          publishSignupNotification({
            name: user.name,
            email: user.email,
            createdAt: (user as { createdAt?: string | Date | null }).createdAt,
          });
          const to = await deciders();
          if (to.length === 0) {
            console.warn('[auth] A sign up request is waiting, but no approved Admin or Superadmin exists to email');
            return;
          }
          const url = `${baseURL}/settings/users`;
          const [subject, text] = emails.newRequest({ name: user.name, email: user.email }, url);
          void sendEmail(to, subject, text, url);
        },
      },
    },
    session: {
      create: {
        // The one gate for email and OAuth sign in alike: approved and active only.
        before: async (session) => {
          const [row] = await queryRows<UserRow>(
            database, 'SELECT email, approval_status, is_active FROM users WHERE id = ?', [session.userId],
          );
          if (!row || row.approval_status !== 'approved') {
            throw new APIError('FORBIDDEN', {
              code: PENDING_APPROVAL,
              message: 'Your account is waiting for an administrator to approve it.',
            });
          }
          if (!row.is_active) {
            throw new APIError('FORBIDDEN', { code: 'ACCOUNT_DEACTIVATED', message: 'Your account is deactivated.' });
          }
          return { data: session };
        },
      },
    },
  },

  // bearer: API clients send `Authorization: Bearer <session token>`. nextCookies stays last.
  plugins: [bearer(), nextCookies()],
});
