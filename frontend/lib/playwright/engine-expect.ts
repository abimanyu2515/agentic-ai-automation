// Default wait for web-first assertions when the script passes no timeout.
// Pages that confirm after a server-side delay (a booking that takes about 5s
// to show its order number) failed at Playwright's 5000ms although the page
// was correct.
export const EXPECT_TIMEOUT_MS = 15000;

const CHOICE_POLL_MS = 250;

// A styled radio or checkbox hides its native input and shows its <label>
// instead, so the input never becomes visible.
async function choiceLabelVisible(locator: any): Promise<boolean> {
  try {
    return await locator.evaluate((el: any) => {
      const type = String(el.getAttribute?.('type') || '').toLowerCase();
      if (el.tagName !== 'INPUT' || !['radio', 'checkbox'].includes(type)) return false;
      return Array.from(el.labels || []).some((label: any) => {
        const box = label.getBoundingClientRect();
        const style = getComputedStyle(label);
        return box.width > 0 && box.height > 0 && style.visibility !== 'hidden' && style.display !== 'none';
      });
    }, undefined, { timeout: CHOICE_POLL_MS });
  } catch {
    return false;
  }
}

// Passes when Playwright's toBeVisible passes, or as soon as a radio or
// checkbox has a visible label. Otherwise fails with Playwright's own error.
async function toBeVisible(locator: any, matchers: any, options?: any): Promise<void> {
  if (options?.visible === false) return matchers.toBeVisible(options);
  let settled = false;
  const real = matchers.toBeVisible(options).finally(() => { settled = true; });
  const byLabel = (async () => {
    while (!settled) {
      if (await choiceLabelVisible(locator)) return;
      await new Promise((resolve) => setTimeout(resolve, CHOICE_POLL_MS));
    }
    throw new Error('no visible label');
  })();
  try {
    await Promise.any([real, byLabel]);
  } catch {
    await real;
  }
}

/**
 * The `expect` given to workspace scripts: Playwright's own, with a longer
 * default timeout and the styled radio/checkbox rule above. Do not reimplement
 * matchers here. A hand written copy once rejected `toHaveText(/regex/)` and
 * silently passed every matcher it did not know, so the same script passed in
 * the Python runner and failed here, or the other way round.
 *
 * The caller passes `expect` in, because a process may load only one copy of
 * Playwright's test package and the e2e tests have their own.
 */
export const createEngineExpect = (playwrightExpect: any): any => new Proxy(playwrightExpect.configure({ timeout: EXPECT_TIMEOUT_MS }), {
  apply(target: any, _thisArg, args: any[]) {
    const matchers = target(...args);
    const actual = args[0];
    if (typeof actual?.waitFor !== 'function' || typeof actual?.evaluate !== 'function') return matchers;
    return new Proxy(matchers, {
      get(inner, prop) {
        if (prop === 'toBeVisible') return (options?: any) => toBeVisible(actual, inner, options);
        return Reflect.get(inner, prop);
      },
    });
  },
});

/** Playwright colors its assertion errors for a terminal; they are shown in web pages here. */
export function stripAnsi(message: string): string {
  return message.replace(/\[[0-9;]*m/g, '');
}

/**
 * Identifies a failure, to notice the same one repeating across datasets.
 * The first line of a Playwright assertion error only names the matcher, so the
 * locator, expected and received lines count too; the call log does not.
 */
export function assertionKey(message: string): string {
  return message.split('\nCall log:')[0].trim();
}
