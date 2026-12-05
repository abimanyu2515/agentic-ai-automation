// The start signal of "Generate test data and run" (spec 0014, *Client behavior*,
// Auto run). It lives in page memory only, so a link alone can never start a
// run, and a reload forgets it. The workspace still asks before it runs.

const offers = new Set<string>();

const keyOf = (projectId: string, testCaseIds: readonly string[]) =>
  `${projectId}:${[...testCaseIds].map((id) => id.trim()).filter(Boolean).sort().join(',')}`;

/** Offer to run exactly these test cases the next time the workspace opens them. */
export function offerRun(projectId: string, testCaseIds: readonly string[]) {
  offers.add(keyOf(projectId, testCaseIds));
}

/** True once for a matching offer, which is then used up. */
export function takeRunOffer(projectId: string, testCaseIds: readonly string[]): boolean {
  return offers.delete(keyOf(projectId, testCaseIds));
}
