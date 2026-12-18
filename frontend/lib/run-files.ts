import type { RunFile, RunFiles } from '@/lib/api/executions';

// What a page says where a file of a run was (spec 0026, AC-16).

const baseName = (path: string) => path.split(/[\\/]/).pop() ?? '';

/**
 * The screenshot a saved `screenshot_path` stands for. Backend runs keep theirs under
 * one fixed name, and save a path only when they fail. Without one it is the last screenshot.
 */
export function savedScreenshot(files: RunFiles | undefined, savedPath: string | null): RunFile | undefined {
  if (!savedPath) return files?.items.filter((file) => file.kind === 'screenshot').at(-1);
  const named = (name: string) => files?.items.find((file) => file.kind === 'screenshot' && file.file_name === name);
  return named(baseName(savedPath)) ?? named('failure-screenshot.png');
}

/** The screenshot behind an evidence address, such as `/api/artifacts/<id>/screenshot/<name>`. */
export function screenshotAt(files: RunFiles | undefined, src: string): RunFile | undefined {
  const name = src.split('?')[0].split('/').pop() ?? '';
  return files?.items.find((file) => file.kind === 'screenshot' && encodeURIComponent(file.file_name) === name);
}

/** The video or the trace of the run. It has one of each. */
export function fileOfKind(files: RunFiles | undefined, kind: 'video' | 'trace'): RunFile | undefined {
  return files?.items.find((file) => file.kind === kind);
}

/** Why a file is gone, or null when it is not, or when it was never captured. */
export function removedNote(files: RunFiles | undefined, file: RunFile | undefined): string | null {
  if (!files || !file || file.state === 'available') return null;
  if (file.state === 'removed_space') return 'Removed early to free space';
  return `Removed after ${files.retention_days} ${files.retention_days === 1 ? 'day' : 'days'}`;
}
