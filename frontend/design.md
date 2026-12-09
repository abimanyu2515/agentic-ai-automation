---
name: agentic-ai-automation
status: approved 2026-12-05 (spec 0014, task 4)
source: image (docs/specs/nextjs-frontend/design/Des_1.png and Des_2.png)
character: "A calm, dark control room. Near black page, warm brown black cards, one periwinkle main color, and status colors that stand out because little else is bright."
tokens: "The values live in app/globals.css and only there. See them all at /design"
contrast: "tests/tokens.test.ts checks every pair in all three themes (light, dark, midnight): text 4.5:1, field borders, focus ring, and chart marks 3:1"
---

## Build mandate

Every page is a complete product surface: a title with one line of context, a clear order of importance, real text, and its loading, failed, and empty states. Never a lone form or table on an empty page.

## Composition

* Sidebar on the left with small uppercase group labels. The active item has a soft fill and text in the main color.
* Page title and one line of description first, with the main action at the right.
* Numbers that matter sit in a row of metric cards. Charts come next, then tables.
* Cards have a thin border, large rounded corners, and no shadow.
* Pages work from 1024 px wide. A wide table scrolls inside itself.

## Rules

* **Main color**: one main button per area, the active menu item, links, and focus. Not decoration.
* **Badges**: filled for a status, outlined for a category. A badge always has text, so color is never the only sign.
* **Colored left edge**: the `edge` prop of `Card` and `TableRow`. On a row it repeats the status badge.
* **Charts**: series take `--chart-1` to `--chart-5` in that order, and keep their color when a filter changes. One measure uses one color. Red means failure and is never a series. The order was checked for color blind readers, so do not reorder it. One y axis per chart.
* **Passed and failed in a chart**: use `--success` and `--destructive`, with labels, because the two are close for color blind readers.
* **Type**: Geist for text, Geist Mono for times, IDs, and code.
* **Warning**: use it as a fill with `warning-foreground` on it. It is too light for text in the light theme.
* No color values in components. Add a token when one is missing, and add its pair to the contrast test.
* Dark is the default theme. `ThemeToggle` opens a menu of Light, Dark, and Midnight, and the browser remembers the choice.
* Midnight is a dark theme, so every `dark:` style applies to it. Use `midnight:` only for what differs, and keep its look in tokens.

## Differences from the images

* Muted text is lighter (`#958984`, was `#7a6e6c`). The original has 3.8:1 on a card.
* Failure red is lighter in the dark theme, so it can also be used as text.
* Field borders are stronger than card borders, so you can see where a field starts.
* Chart slots 3 and 4 are a darker amber and a pink. Teal next to green, and green next to red, are hard to tell apart.
* The light theme is derived from the same hues. No image shows it.
* Midnight comes from des_4.png: deep navy page, blue glass cards, cyan main color. Its gradients and glows are reduced to a faint page glow and card sheen, and its chart slots keep the order of the other themes (main color, second hue, amber, pink, green).
