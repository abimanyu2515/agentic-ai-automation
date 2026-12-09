'use client';

import { useState } from 'react';
import Link from 'next/link';
import { TriangleAlertIcon } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { buttonVariants } from '@/components/ui/button';
import type { A11yFinding, A11yReport } from '@/lib/api/scans';
import { a11yScreenshotUrl } from '@/lib/api/scans';
import { routes } from '@/lib/routes';
import {
  A11Y_DISCLAIMER, IMPACTS, MANUAL_NOTE, PAGE_ERROR, coverageHint, coverageText, gateLook, loginNote, notScannedReason,
} from '@/lib/scans';
import { cn } from '@/lib/utils';
import { GuardedImage } from './guarded-image';

export function GateBadge({ report, kind }: { report: { gate_status?: A11yReport['gate_status'] }; kind: 'accessibility' | 'visual' }) {
  const look = gateLook(report.gate_status, kind);
  return <Badge variant={look.badge}>{look.label}</Badge>;
}

/** Heading, gate, and gate mode, shared by both kinds of report. */
export function ReportHeader({ title, headingId, gate, mode }: { title: string; headingId?: string; gate: React.ReactNode; mode?: string | null }) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-3">
      <h2 id={headingId} tabIndex={-1} className="text-lg font-semibold outline-none">{title}</h2>
      <div className="flex items-center gap-2" aria-label="Release gate">
        {gate}
        {mode && <span className="text-xs text-muted-foreground">gate mode: {mode}</span>}
      </div>
    </div>
  );
}

/** The release gate, counts by impact, and the findings of one report (spec 0011, AC-12). */
export function AccessibilityReport({ projectId, report, title = 'Accessibility', headingId }: {
  projectId: string;
  report: A11yReport;
  title?: string;
  headingId?: string;
}) {
  const status = report.gate_status ?? 'NOT_SCANNED';
  const header = <ReportHeader title={title} headingId={headingId} gate={<GateBadge report={report} kind="accessibility" />} mode={report.gate_mode} />;
  if (status === 'NOT_SCANNED') {
    return (
      <div className="flex flex-col gap-3">
        {header}
        <p className="text-sm text-muted-foreground">{notScannedReason(report)}</p>
        <p className="text-xs text-muted-foreground">{A11Y_DISCLAIMER}</p>
      </div>
    );
  }
  const findings = report.findings ?? [];
  const violations = findings.filter((finding) => finding.kind === 'violation');
  const review = findings.filter((finding) => finding.kind === 'needs_review');
  const coverage = coverageText(report.pages);
  const login = loginNote(report);
  const counts = report.counts ?? {};

  return (
    <div className="flex flex-col gap-4">
      {header}
      {coverage && (
        <p className="flex items-start gap-2 text-sm">
          <TriangleAlertIcon aria-hidden className="mt-0.5 size-4 shrink-0 text-warning" />
          <span><strong>{coverage}.</strong> {coverageHint(report)}</span>
        </p>
      )}
      {login && <p className="text-sm text-muted-foreground">{login}</p>}
      <ul aria-label="Findings by impact" className="flex flex-wrap gap-2">
        {[...IMPACTS, 'needs_review' as const].map((key) => (
          <li key={key} className="rounded-md border px-3 py-1.5 text-sm">
            <span className="font-mono font-semibold">{counts[key] ?? 0}</span>{' '}
            {key === 'needs_review' ? 'Check manually' : key[0].toUpperCase() + key.slice(1)}
          </li>
        ))}
      </ul>
      <FindingGroup projectId={projectId} reportId={report.id} title="Violations" findings={violations} empty="No violations found on the scanned pages." />
      <FindingGroup projectId={projectId} reportId={report.id} title="Check manually" findings={review} empty="Nothing needs a manual check." note={MANUAL_NOTE} />
      <details className="rounded-md border px-3 py-2">
        <summary className="cursor-pointer text-sm font-medium">Scanned pages ({(report.pages ?? []).length})</summary>
        {(report.pages ?? []).length ? (
          <ul className="mt-2 flex flex-col gap-1 text-sm">
            {report.pages!.map((page) => (
              <li key={page.url} className="break-all">
                <code className="font-mono text-xs">{page.url}</code>
                {page.title && <> · {page.title}</>}
                {page.error && <span className="text-muted-foreground"> ({PAGE_ERROR[page.error] ?? page.error})</span>}
              </li>
            ))}
          </ul>
        ) : <p className="mt-2 text-sm text-muted-foreground">No pages were scanned.</p>}
      </details>
      <p className="text-xs text-muted-foreground">{A11Y_DISCLAIMER}</p>
    </div>
  );
}

function FindingGroup({ projectId, reportId, title, findings, empty, note }: {
  projectId: string;
  reportId?: string;
  title: string;
  findings: A11yFinding[];
  empty: string;
  note?: string;
}) {
  return (
    <section className="flex flex-col gap-2">
      <h3 className="font-semibold">{title} ({findings.length})</h3>
      {note && findings.length > 0 && <p className="text-sm text-muted-foreground">{note}</p>}
      {findings.length
        ? findings.map((finding) => <Finding key={finding.signature} projectId={projectId} reportId={reportId} finding={finding} />)
        : <p className="text-sm text-muted-foreground">{empty}</p>}
    </section>
  );
}

const IMPACT_BADGE: Record<string, 'destructive' | 'warning' | 'outline'> = { critical: 'destructive', serious: 'destructive', moderate: 'warning' };

function Finding({ projectId, reportId, finding }: { projectId: string; reportId?: string; finding: A11yFinding }) {
  // The element screenshot loads the first time the finding opens.
  const [wasOpened, setWasOpened] = useState(false);
  const isReview = finding.kind === 'needs_review';
  const impact = isReview ? 'check manually' : (finding.impact ?? 'unknown');
  const criteria = finding.wcag_criteria.length
    ? finding.wcag_criteria.map((criterion) => `WCAG ${criterion}`).join(', ')
    : 'No WCAG criterion (best practice)';

  return (
    <details className="rounded-md border px-3 py-2" onToggle={(event) => { if (event.currentTarget.open) setWasOpened(true); }}>
      <summary className="flex cursor-pointer flex-wrap items-center gap-2 text-sm">
        <code className="font-mono text-xs">{finding.rule_id}</code>
        <Badge variant={isReview ? 'outline' : IMPACT_BADGE[impact] ?? 'outline'}>{impact}</Badge>
        <span>{finding.help}</span>
      </summary>
      <div className="mt-3 flex flex-col gap-2 text-sm">
        <p>
          <strong>WCAG:</strong> {criteria}
          {finding.help_url && (
            <> · <a href={finding.help_url} target="_blank" rel="noopener noreferrer" className="text-primary underline-offset-4 hover:underline">
              Rule details<span className="sr-only"> for {finding.rule_id} (opens in a new tab)</span>
            </a></>
          )}
        </p>
        <p className="break-all"><strong>Element:</strong> <code className="font-mono text-xs">{finding.selector}</code></p>
        {finding.html_snippet && <pre className="overflow-x-auto rounded-md bg-muted p-2 font-mono text-xs whitespace-pre-wrap">{finding.html_snippet}</pre>}
        <div>
          <strong>Pages:</strong>
          <ul className="ml-4 list-disc">
            {finding.pages.map((url) => <li key={url} className="break-all"><code className="font-mono text-xs">{url}</code></li>)}
          </ul>
          {finding.occurrences > finding.pages.length && (
            <p className="text-muted-foreground">Seen {finding.occurrences} times in this run.</p>
          )}
        </div>
        <h4 className="font-medium">{finding.ai_source === 'llm' ? 'AI explanation' : 'Explanation (from axe)'}</h4>
        <p>{finding.ai_explanation || finding.help}</p>
        {finding.ai_fix && (
          <>
            <h4 className="font-medium">{isReview ? 'What a person must check' : 'Suggested fix'}</h4>
            <pre className="overflow-x-auto rounded-md bg-muted p-2 font-mono text-xs whitespace-pre-wrap">{finding.ai_fix}</pre>
          </>
        )}
        {finding.screenshot_path && reportId && wasOpened && (
          <figure className="flex flex-col gap-1">
            <GuardedImage
              src={a11yScreenshotUrl(projectId, reportId, finding.screenshot_path)}
              alt={`Screenshot of the element that fails ${finding.rule_id}`}
              missing="The element screenshot is no longer available."
              className="max-h-64 w-fit rounded-md border"
            />
            <figcaption className="text-xs text-muted-foreground">Element screenshot</figcaption>
          </figure>
        )}
        {finding.bug_report_id && (
          <Link href={routes.bugs(projectId, { report: finding.bug_report_id })} className={cn(buttonVariants({ variant: 'outline', size: 'sm' }), 'w-fit')}>
            Open bug report
          </Link>
        )}
      </div>
    </details>
  );
}
