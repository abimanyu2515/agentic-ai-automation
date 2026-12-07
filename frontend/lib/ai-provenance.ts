// Which model and prompt wrote a stored field (spec 0017). Filled by the backend.

export interface AIProvenance {
  model: string;
  role?: string | null;
  prompts?: string[];
  generated_at?: string | null;
  edited_by?: string | null;
  edited_at?: string | null;
}

/** Provenance per field, such as `steps` and `script` on a test case. */
export type ProvenanceMap = Partial<Record<string, AIProvenance>>;

export interface AiLabelOptions {
  /** The badge text. "AI" unless the content needs its own name, such as "AI draft". */
  label?: string;
  /**
   * Labels content that only agents create (scenarios, test cases) even when it
   * predates recorded provenance (AC-5: "AI · model not recorded").
   */
  unknownIsAI?: boolean;
}

export interface AiLabelText {
  /** The badge, such as "AI · edited by Sam". */
  text: string;
  /** Shown on hover and read by screen readers: model, prompt, time, editor. */
  details: string[];
}

const when = (value: string) => new Date(value).toLocaleString();

/** The words of an AI label, or null when the content was not written by AI (AC-3). */
export function aiLabelText(provenance: AIProvenance | null | undefined, { label = 'AI', unknownIsAI = false }: AiLabelOptions = {}): AiLabelText | null {
  if (!provenance) {
    return unknownIsAI ? { text: `${label} · model not recorded`, details: ['Written by AI. The model was not recorded.'] } : null;
  }
  const model = provenance.model && provenance.model !== 'unrecorded' ? provenance.model : 'not recorded';
  const details = ['Written by AI', `Model: ${model}${provenance.role ? ` (${provenance.role})` : ''}`];
  if (provenance.prompts?.length) details.push(`Prompt: ${provenance.prompts.join(', ')}`);
  if (provenance.generated_at) details.push(`Written: ${when(provenance.generated_at)}`);
  if (!provenance.edited_by) return { text: label, details };
  details.push(`Edited by ${provenance.edited_by}${provenance.edited_at ? ` on ${when(provenance.edited_at)}` : ''}`);
  return { text: `${label} · edited by ${provenance.edited_by}`, details };
}
