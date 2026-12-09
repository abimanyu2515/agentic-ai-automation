// Shared formatting for locator heals (spec 0011): the Object Repository drawer and the
// Self healing card show the method and confidence the same way.

export const HEAL_METHOD_LABELS = { deterministic: 'Matching rules', llm: 'AI pick among page candidates' };

// Confidence (0 to 1) as a whole percent, or null when there is none.
export function healConfidencePercent(confidence) {
  if (confidence === null || confidence === undefined || confidence === '') return null;
  const value = Number(confidence);
  return Number.isFinite(value) ? Math.round(value * 100) : null;
}

export function healMethodLabel(method) {
  return method ? (HEAL_METHOD_LABELS[method] || String(method)) : '';
}
