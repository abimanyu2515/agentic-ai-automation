// Standalone visual regression check (spec 0013, AC-9).
//
// The backend writes `scan-input.json` into the run folder and runs a fixed
// template spec that calls runStandaloneVisualCheck(). It writes the same
// `visual.json` and `visual-shots/` an execution capture writes, so the
// backend processes both the same way.
//
// It works like the standalone accessibility scan:
// 1. Every chosen page is opened with no session. A page that redirects to a
//    visible password field is marked `requires_login`, and a page that
//    leaves the origin is marked `navigation_failed`.
// 2. With `include_login` on, the same generic login (`genericLogin`) runs,
//    and the `requires_login` pages are captured signed in.
//
// Credentials only arrive as TARGET_USERNAME and TARGET_PASSWORD and are never
// logged. Never throws: a failure of the whole check is `status: "failed"`.

import * as fs from 'fs';
import * as path from 'path';
import { normalizeHarvestPath } from './object-harvest-session';
import { genericLogin, hasVisiblePassword } from './a11y-standalone-scan';
import {
  capturePages,
  emptyVisualReport,
  VisualCaptureSettings,
  VisualPageRecord,
  VisualRawReport,
  writeVisualFile,
} from './visual-capture';

export interface StandaloneVisualInput {
  urls: string[];
  origin: string;
  target_url: string;
  include_login: boolean;
  viewport_width: number;
  viewport_height: number;
  max_pages: number;
  page_budget_ms: number;
  mask_selectors: string[];
}

export interface StandaloneVisualOptions {
  browser: any;
  runDir: string;
  username?: string;
  password?: string;
  log?: (message: string) => void;
}

function originOf(url: string): string | null {
  try {
    return new URL(url).origin;
  } catch {
    return null;
  }
}

function publicCheck(origin: string) {
  return async (page: any, url: string, record: VisualPageRecord): Promise<boolean> => {
    const landed = page.url();
    const redirected = normalizeHarvestPath(landed) !== normalizeHarvestPath(url) || originOf(landed) !== origin;
    if (redirected && (await hasVisiblePassword(page))) {
      record.error = 'requires_login';
      return false;
    }
    if (originOf(landed) !== origin) {
      record.error = 'navigation_failed';
      return false;
    }
    return true;
  };
}

function signedInCheck(origin: string) {
  return async (page: any, _url: string, record: VisualPageRecord): Promise<boolean> => {
    if (originOf(page.url()) !== origin) {
      record.error = (await hasVisiblePassword(page)) ? 'requires_login' : 'navigation_failed';
      return false;
    }
    return true;
  };
}

export async function runStandaloneVisualCheck(options: StandaloneVisualOptions): Promise<VisualRawReport> {
  const log = options.log || ((message: string) => console.log(message));
  const file = path.join(options.runDir, 'visual.json');
  let report = emptyVisualReport({ width: 1280, height: 800 });
  try {
    const input: StandaloneVisualInput = JSON.parse(fs.readFileSync(path.join(options.runDir, 'scan-input.json'), 'utf8'));
    const settings: VisualCaptureSettings = {
      enabled: true,
      width: input.viewport_width,
      height: input.viewport_height,
      maxPages: input.max_pages,
      budgetMs: input.page_budget_ms,
      maskSelectors: input.mask_selectors || [],
      shotDir: path.join(options.runDir, 'visual-shots'),
    };
    report = emptyVisualReport(settings);
    report.login_status = input.include_login ? 'failed' : 'not_requested';

    const publicContext = await options.browser.newContext({ viewport: { width: settings.width, height: settings.height } });
    try {
      report = await capturePages({
        context: publicContext, urls: input.urls, settings, previous: report, log,
        beforeCapture: publicCheck(input.origin),
      });
    } finally {
      await publicContext.close().catch(() => {});
    }

    if (input.include_login && report.status !== 'failed') {
      const loginUrls = report.pages.filter((p) => p.error === 'requires_login').map((p) => p.url);
      const signedIn = await options.browser.newContext({ viewport: { width: settings.width, height: settings.height } });
      try {
        const ok = await genericLogin(signedIn, input.target_url, options.username, options.password, log);
        report.login_status = ok ? 'succeeded' : 'failed';
        if (ok && loginUrls.length) {
          // Drop the first pass records so these pages are captured again, signed in.
          const again = new Set(loginUrls.map((u) => normalizeHarvestPath(u)));
          report.pages = report.pages.filter((p) => !again.has(p.path_key));
          report = await capturePages({
            context: signedIn, urls: loginUrls, settings, previous: report, log,
            beforeCapture: signedInCheck(input.origin),
          });
        }
      } finally {
        await signedIn.close().catch(() => {});
      }
    }
  } catch (error: any) {
    log(`[VISUAL] Standalone check failed: ${String(error?.message || error).split('\n')[0]}`);
    report.status = 'failed';
    report.error = 'capture_error';
  }
  writeVisualFile(file, report);
  return report;
}
