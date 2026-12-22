// Server side only (spec 0027). The database Better Auth uses: the same one
// FastAPI uses, so both see the same users and sessions.
//
// REPOSITORY_PROVIDER=postgres: DATABASE_URL (Supabase, or a local PostgreSQL).
// Otherwise: FastAPI's SQLite fallback file, through Node's built-in SQLite.
import path from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import { Pool } from 'pg';

const SUPABASE_HOST = /(^|\.)supabase\.(co|com)$/i;
const DEFAULT_SQLITE = path.resolve(process.cwd(), '..', 'backend', 'database', 'local_fallback.db');

export type AuthDatabase =
  | { kind: 'postgres'; db: Pool }
  | { kind: 'sqlite'; db: DatabaseSync };

/** A SQLAlchemy address as `pg` reads it: no `+driver`, and SSL set by `pg` options instead of `sslmode`. */
function postgresConfig(raw: string) {
  const url = new URL(raw.replace(/^postgres(ql)?\+[a-z0-9]+:/i, 'postgresql:'));
  const sslmode = url.searchParams.get('sslmode');
  url.searchParams.delete('sslmode');
  const supabase = SUPABASE_HOST.test(url.hostname);
  // Like FastAPI (spec 0026): encrypted, without checking the certificate chain.
  const ssl = supabase || (sslmode && sslmode !== 'disable') ? { rejectUnauthorized: false } : undefined;
  // The free plan allows few connections, and FastAPI needs most of them.
  return { connectionString: url.toString(), ssl, max: 3, idleTimeoutMillis: 30_000, connectionTimeoutMillis: 10_000 };
}

/** The SQLite file of SQLITE_FALLBACK_URL (`sqlite:///./backend/...` is relative to the repository root). */
function sqlitePath(): string {
  const raw = process.env.SQLITE_FALLBACK_URL;
  if (!raw) return DEFAULT_SQLITE;
  const file = raw.replace(/^sqlite:\/\/\//, '');
  return path.isAbsolute(file) ? file : path.resolve(process.cwd(), '..', file);
}

export function openAuthDatabase(): AuthDatabase {
  const provider = (process.env.REPOSITORY_PROVIDER || 'json').trim().toLowerCase();
  const url = process.env.DATABASE_URL?.trim();
  if (provider === 'postgres') {
    if (!url) throw new Error('DATABASE_URL must be set in frontend/.env.local when REPOSITORY_PROVIDER=postgres');
    const config = postgresConfig(url);
    // The host only: the address holds the password.
    console.info(`Better Auth database: PostgreSQL at ${new URL(config.connectionString).hostname}`);
    return { kind: 'postgres', db: new Pool(config) };
  }
  console.info(`Better Auth database: SQLite at ${sqlitePath()} (set REPOSITORY_PROVIDER=postgres and DATABASE_URL in frontend/.env.local for Supabase)`);
  const db = new DatabaseSync(sqlitePath());
  db.exec('PRAGMA foreign_keys = ON');
  return { kind: 'sqlite', db };
}

/** One query for the hooks in server.ts. `?` placeholders work on both databases. */
export async function queryRows<T>(database: AuthDatabase, sql: string, params: unknown[] = []): Promise<T[]> {
  if (database.kind === 'postgres') {
    let n = 0;
    const result = await database.db.query(sql.replace(/\?/g, () => `$${++n}`), params);
    return result.rows as T[];
  }
  return database.db.prepare(sql).all(...(params as (string | number | null)[])) as T[];
}
