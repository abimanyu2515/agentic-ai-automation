import type { Scenario } from '@/lib/api/scenarios';

/** Nobody approved or rejected it yet, so it is in the review queue. */
export const isWaiting = ({ approved, rejected }: Pick<Scenario, 'approved' | 'rejected'>) => !approved && !rejected;

/** `path_type` is happy_path, negative, or edge_case, or the type of a generated test data row. FastAPI reads it the same way. */
export const isPositive = ({ path_type }: Pick<Scenario, 'path_type'>) => /happy|positive/i.test(path_type);
