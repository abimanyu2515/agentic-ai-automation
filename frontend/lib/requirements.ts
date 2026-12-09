import type { Requirement } from '@/lib/api/requirements';

type Named = Pick<Requirement, 'title' | 'requirement_id' | 'requirement_title'>;

export function requirementLabel({ title, requirement_id, requirement_title }: Named): string {
  if (requirement_id && requirement_title) return `${requirement_id}: ${requirement_title}`;
  return requirement_title || title || 'Untitled requirement';
}

/** The search of the requirement pickers: title, ID, and description. */
export function matchesRequirement(requirement: Named & Pick<Requirement, 'description'>, search: string): boolean {
  const text = search.trim().toLowerCase();
  return [requirementLabel(requirement), requirement.title, requirement.description].some((part) => part.toLowerCase().includes(text));
}
