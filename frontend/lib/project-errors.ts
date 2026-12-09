import { ApiError } from '@/lib/api/client';

const FIELDS = ['name', 'description', 'target_url'] as const;
type ProjectField = (typeof FIELDS)[number] | 'root';

interface ProjectDetail {
  message?: string;
  invalid_fields?: Record<string, string>;
  missing_fields?: string[];
}

/** Which field each error of FastAPI belongs to (spec 0002). `root` when none does. */
export function projectErrors(error: Error): { field: ProjectField; message: string }[] {
  const detail = error instanceof ApiError && typeof error.detail === 'object' ? (error.detail as ProjectDetail | null) : null;
  const named = { ...Object.fromEntries((detail?.missing_fields ?? []).map((name) => [name, 'missing'])), ...detail?.invalid_fields };
  const found = FIELDS.filter((field) => named[field]).map((field) => ({
    field,
    message: named[field] === 'duplicate_url' ? 'A project with this target URL already exists for your account.' : error.message,
  }));
  return found.length ? found : [{ field: 'root', message: error.message }];
}
