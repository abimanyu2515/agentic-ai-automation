import * as path from 'path';

// Each part must be one plain file or folder name. `..`, separators, and drive
// letters would let a URL reach files outside the artifacts folder.
function isPlainName(part: string): boolean {
  return part !== '' && part !== '.' && part !== '..' && !/[\\/:\0]/.test(part);
}

/**
 * A path inside `public/artifacts/<executionId>/`. Throws when a part is not a
 * plain name, so call it inside the `try` that answers 404. Use it for every
 * artifact path built from a request.
 */
export function artifactPath(executionId: string, ...parts: string[]): string {
  const names = [executionId, ...parts];
  if (!names.every(isPlainName)) {
    throw new Error('Invalid artifact path');
  }
  return path.join(process.cwd(), 'public', 'artifacts', ...names);
}
