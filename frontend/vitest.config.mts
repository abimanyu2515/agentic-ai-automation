import { defineConfig } from 'vitest/config';

export default defineConfig({
  resolve: { alias: { '@': import.meta.dirname } },
  test: {
    environment: 'node',
    // Never `.spec.ts`: those are browser tests, and generated scripts in artifacts/.
    include: ['**/*.test.{ts,tsx}'],
    exclude: ['node_modules/**', 'artifacts/**', 'public/**', '.next/**', 'e2e/**'],
  },
});
