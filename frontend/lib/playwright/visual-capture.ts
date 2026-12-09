// Visual regression capture after execution (spec 0013, AC-1, AC-2).
//
// It reuses the accessibility URL recorder (`startA11yRecorder`). While the
// test runs, only settled URLs are noted. After the test, capturePages() opens
// each recorded URL again in a new page of the same signed-in browser context,
// and takes a full page screenshot at a fixed viewport:
// - animations are disabled and the caret is hidden;
// - the project's mask selectors are masked;
// - the shot is retaken until two shots match.
// This all happens within the page cap and the total time budget.
//
// The backend compares the screenshots with the approved baselines. This file
// never sees a baseline. Capture is best effort. A failure on one page only
// sets that page's `error`. A failure of the whole capture is reported as
// `status: "failed"`. No error ever escapes to the test.

import * as crypto from 'crypto';
import * as fs from 'fs';
import * as path from 'path';
import { normalizeHarvestPath } from './object-harvest-session';

export interface VisualCaptureSettings {
  enabled: boolean;
  width: number;
  height: number;
  maxPages: number;
  budgetMs: number;
  maskSelectors: string[];
  shotDir: string;
}

export type VisualPageError = 'budget' | 'requires_login' | 'navigation_failed' | 'capture_error';

export interface VisualPageRecord {
  url: string;
  path_key: string;
  file: string | null;
  width: number;
  height: number;
  captured_at: string | null;
  error: VisualPageError | string | null;
}

export interface VisualRawReport {
  status: 'succeeded' | 'failed';
  error: string | null;
  login_status?: string;
  viewport: string;
  pages: VisualPageRecord[];
  elapsed_ms: number;
  truncated: boolean;
}

export interface VisualCaptureOptions {
  // The test's browser context, so pages behind login stay signed in.
  context: any;
  urls: string[];
  settings: VisualCaptureSettings;
  // Earlier captures in this run, so the cap, budget, and dedupe span the run.
  previous: VisualRawReport;
  log?: (message: string) => void;
  // Runs after a page opens and before the screenshot. Returning false skips
  // the page; the check sets `record.error` (standalone check, AC-9).
  beforeCapture?: (page: any, url: string, record: VisualPageRecord) => Promise<boolean>;
}

const SETTLE_MS = 500;
const MAX_RETAKES = 2;
const SHOT_TIMEOUT_MS = 15000;

export function emptyVisualReport(settings: Pick<VisualCaptureSettings, 'width' | 'height'>): VisualRawReport {
  return {
    status: 'succeeded',
    error: null,
    viewport: `${settings.width}x${settings.height}`,
    pages: [],
    elapsed_ms: 0,
    truncated: false,
  };
}

export function visualShotName(pathKey: string): string {
  return `${crypto.createHash('sha1').update(pathKey).digest('hex').slice(0, 16)}.png`;
}

function withDeadline<T>(promise: Promise<T>, ms: number): Promise<T | null> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  const deadline = new Promise<null>((resolve) => {
    timer = setTimeout(() => resolve(null), Math.max(0, ms));
  });
  return Promise.race([promise, deadline]).finally(() => clearTimeout(timer));
}

function pngSize(buffer: Buffer): { width: number; height: number } {
  // IHDR: width and height are big endian at bytes 16 and 20.
  if (buffer.length < 24) return { width: 0, height: 0 };
  return { width: buffer.readUInt32BE(16), height: buffer.readUInt32BE(20) };
}

async function settle(page: any, timeLeft: () => number): Promise<void> {
  await withDeadline(page.waitForLoadState('networkidle').catch(() => {}), Math.min(5000, timeLeft()));
  await withDeadline(
    page.evaluate(() => (document as any).fonts?.ready?.then(() => true) ?? true).catch(() => true),
    Math.min(3000, timeLeft()),
  );
  await page.waitForTimeout(Math.min(SETTLE_MS, Math.max(0, timeLeft())));
}

async function stableShot(page: any, settings: VisualCaptureSettings, timeLeft: () => number): Promise<Buffer | null> {
  const mask = settings.maskSelectors.map((selector) => page.locator(selector));
  const take = async (): Promise<Buffer | null> =>
    withDeadline<Buffer>(
      page.screenshot({
        fullPage: true,
        animations: 'disabled',
        caret: 'hide',
        mask,
        maskColor: '#FF00FF',
        timeout: Math.max(1000, Math.min(SHOT_TIMEOUT_MS, timeLeft())),
      }),
      timeLeft(),
    );
  let shot = await take();
  for (let attempt = 0; shot && attempt < MAX_RETAKES && timeLeft() > 0; attempt += 1) {
    await page.waitForTimeout(Math.min(250, Math.max(0, timeLeft())));
    const again = await take();
    if (!again) break;
    if (again.equals(shot)) return again;
    shot = again;
  }
  return shot;
}

export async function capturePages(options: VisualCaptureOptions): Promise<VisualRawReport> {
  const { context, urls, settings, previous } = options;
  const log = options.log || ((message: string) => console.warn(message));
  const report: VisualRawReport = {
    ...previous,
    viewport: `${settings.width}x${settings.height}`,
    pages: [...previous.pages],
  };
  const seen = new Set(report.pages.map((p) => p.path_key));
  const started = Date.now();
  const spent = () => previous.elapsed_ms + (Date.now() - started);
  const timeLeft = () => settings.budgetMs - spent();
  let captured = report.pages.filter((p) => p.error !== 'budget').length;

  try {
    if (urls.length) fs.mkdirSync(settings.shotDir, { recursive: true });
    for (const url of urls) {
      const pathKey = normalizeHarvestPath(url);
      if (!pathKey || seen.has(pathKey)) continue;
      seen.add(pathKey);

      const record: VisualPageRecord = {
        url, path_key: pathKey, file: null, width: 0, height: 0, captured_at: null, error: null,
      };
      report.pages.push(record);
      if (captured >= settings.maxPages || timeLeft() <= 0) {
        record.error = 'budget';
        continue;
      }
      captured += 1;

      const page = await context.newPage();
      try {
        await page.setViewportSize({ width: settings.width, height: settings.height }).catch(() => {});
        try {
          const opened = await withDeadline(page.goto(url, { waitUntil: 'load', timeout: timeLeft() }), timeLeft());
          if (opened === null && timeLeft() <= 0) {
            record.error = 'budget';
            continue;
          }
        } catch (error: any) {
          record.error = timeLeft() <= 0 ? 'budget' : 'navigation_failed';
          log(`[VISUAL] Could not open ${pathKey}: ${error?.message || error}`);
          continue;
        }
        if (options.beforeCapture && !(await options.beforeCapture(page, url, record).catch(() => true))) continue;
        try {
          await settle(page, timeLeft);
          const shot = await stableShot(page, settings, timeLeft);
          if (!shot) {
            record.error = 'budget';
            log(`[VISUAL] Capture of ${pathKey} stopped at the ${settings.budgetMs} ms budget`);
            continue;
          }
          const file = visualShotName(pathKey);
          fs.writeFileSync(path.join(settings.shotDir, file), shot);
          const size = pngSize(shot);
          record.file = file;
          record.width = size.width;
          record.height = size.height;
          record.captured_at = new Date().toISOString();
        } catch (error: any) {
          record.error = 'capture_error';
          log(`[VISUAL] Capture of ${pathKey} failed: ${error?.message || error}`);
        }
      } finally {
        await page.close().catch(() => {});
      }
    }
  } catch (error: any) {
    // The context itself failed (closed, crashed): the whole capture failed.
    log(`[VISUAL] Capture failed: ${error?.message || error}`);
    report.status = 'failed';
    report.error = 'capture_error';
  }
  report.elapsed_ms = spent();
  return report;
}

// Run folder helpers for the Python runner's generated spec.
export function readVisualFile(file: string, settings: Pick<VisualCaptureSettings, 'width' | 'height'>): VisualRawReport {
  try {
    const data = JSON.parse(fs.readFileSync(file, 'utf8'));
    if (data && Array.isArray(data.pages)) return data;
  } catch {
    // Missing or unreadable: start fresh.
  }
  return emptyVisualReport(settings);
}

export function writeVisualFile(file: string, report: VisualRawReport): void {
  try {
    fs.writeFileSync(file, JSON.stringify(report));
  } catch (error: any) {
    console.warn(`[VISUAL] Could not write ${file}: ${error?.message || error}`);
  }
}

// The workspace webhook carries page metadata only; the PNGs stay on disk.
export function capVisualPayload(report: VisualRawReport, maxBytes: number): VisualRawReport {
  const copy: VisualRawReport = { ...report, pages: [...report.pages] };
  while (copy.pages.length && Buffer.byteLength(JSON.stringify(copy)) > maxBytes) {
    copy.pages.pop();
    copy.truncated = true;
  }
  return copy;
}
