import { readFileSync } from 'node:fs';
import { expect, test } from 'vitest';

// The contrast of the design tokens, WCAG 2.2 AA (spec 0014, AC-21).
const css = readFileSync(new URL('../app/globals.css', import.meta.url), 'utf8');

function tokens(selector: string): Record<string, string> {
  const block = css.split(`\n${selector} {`)[1].split('}')[0];
  return Object.fromEntries([...block.matchAll(/--([\w-]+):\s*(#[0-9a-f]{6});/g)].map(([, name, hex]) => [name, hex]));
}

function luminance(hex: string): number {
  const [r, g, b] = [1, 3, 5].map((at) => {
    const part = parseInt(hex.slice(at, at + 2), 16) / 255;
    return part <= 0.04045 ? part / 12.92 : ((part + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrast(one: string, two: string): number {
  const [light, dark] = [luminance(one), luminance(two)].sort((a, b) => b - a);
  return (light + 0.05) / (dark + 0.05);
}

const SURFACES = ['background', 'card', 'muted'];
const TEXT = [
  ...['foreground', 'muted-foreground', 'primary', 'success', 'destructive'].flatMap((text) => SURFACES.map((on) => [text, on])),
  ...['primary', 'secondary', 'success', 'warning', 'destructive', 'accent', 'popover'].map((fill) => [`${fill}-foreground`, fill]),
  ['foreground', 'field'],
  ['muted-foreground', 'field'],
  ['sidebar-foreground', 'sidebar'],
  ['sidebar-foreground', 'sidebar-accent'],
  ['muted-foreground', 'sidebar'],
  ['sidebar-accent-foreground', 'sidebar-accent'],
];
// Field borders, the focus ring, and chart marks.
const PARTS = [
  ...['input', 'ring'].flatMap((part) => ['background', 'card'].map((on) => [part, on])),
  ...[1, 2, 3, 4, 5].map((slot) => [`chart-${slot}`, 'card']),
];

test.each([':root', '.dark', '.midnight'])('the tokens of %s are readable', (selector) => {
  const value = tokens(selector);
  const tooLow = [...TEXT.map((pair) => [...pair, 4.5]), ...PARTS.map((pair) => [...pair, 3])]
    .map(([front, back, least]) => ({ front, back, least, ratio: contrast(value[front], value[back]) }))
    .filter(({ ratio, least }) => !(ratio >= Number(least)));
  expect(tooLow).toEqual([]);
});
