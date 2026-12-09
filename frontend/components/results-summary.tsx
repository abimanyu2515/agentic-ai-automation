'use client';

import type { ReactNode } from 'react';
import { CircleCheckIcon, CircleXIcon, ClockIcon, ImageIcon, ListIcon } from 'lucide-react';
import { EvidenceImage, screenshotUrl } from '@/components/evidence';
import { Badge } from '@/components/ui/badge';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import type { ExecutionStatus } from '@/lib/playwright/execution-queue';
import { runStatusLook } from '@/lib/run-status';

interface TimelineEvent {
  timestamp: string;
  time: number;
  event: string;
  details?: string;
  type: 'info' | 'success' | 'warning' | 'error';
}

interface ResultsSummaryProps {
  status: ExecutionStatus;
  duration: number;
  screenshots: string[];
  timeline: TimelineEvent[];
  executionId: string;
}

function mapEventToStep(event: TimelineEvent, index: number, executionId: string, screenshots: string[] = []) {
  const eventName = event.event;
  const timeVal = event.time;
  const evtType = event.type;
  const details = event.details || "";

  // Check if this event represents a screenshot or has a screenshot details
  const screenshotFilename = details.endsWith(".png") ? details : null;
  const stepScreenshot = screenshotFilename ? screenshotUrl(executionId, screenshotFilename, 'screenshots') : null;

  let title = eventName;
  let action = `Execute test step: '${eventName}'.`;
  let observation = `Timeline logged event of type '${evtType}'.`;
  let result = "Step executed successfully.";

  if (evtType === "error" || eventName.toLowerCase().includes("error")) {
    title = "Execution Failure";
    const detailsLower = details.toLowerCase();
    if (detailsLower.includes("strict mode violation")) {
      action = "Select unique target element on screen";
      observation = "Playwright strict mode violation: The test code attempted to click or interact with an element, but the browser found multiple elements matching that description.";
      result = "The selector is ambiguous. To resolve this, update the test script locator to be more specific, such as using the exact button/link text (e.g. 'Enter Vehicle Data') or targeting its unique ID/attributes (e.g. '#entervehicledata').";
    } else if (detailsLower.includes("element is not an <input>") || detailsLower.includes("locator resolved to <select") || detailsLower.includes("selectoption") || detailsLower.includes("select option")) {
      action = "Select dropdown option value";
      observation = "Playwright tried to type or fill text into a dropdown selection element (<select>) instead of choosing one of its options.";
      result = "A dropdown (<select>) element cannot be filled with text. The automation script must be corrected to use 'selectOption' (e.g. page.selectOption('#make', 'Toyota') or page.locator('#make').selectOption('Toyota')) instead of 'fill'.";
    } else if (detailsLower.includes("timeout") || detailsLower.includes("waiting for locator") || detailsLower.includes("waiting for selector")) {
      action = "Wait for target element to become visible / interactive on page";
      observation = "Playwright timed out waiting for the target element to load or appear on the page (the element remained hidden or was not rendered within the timeout period).";
      result = "Verify if the preceding test steps executed successfully, check if the website response was slow, or confirm if the element's selector is correct.";
    } else if (detailsLower.includes("is hidden") || detailsLower.includes("is not visible") || detailsLower.includes("intercepts pointer events") || detailsLower.includes("disabled")) {
      action = "Interact with target element";
      observation = "The target element was found on the page, but it was hidden, disabled, or blocked/intercepted by another page element (like a modal popup, overlay, or loading spinner).";
      result = "Ensure the target element is fully active and visible, and close any blocking modals or overlays before interacting with it.";
    } else if (detailsLower.includes("net::err") || detailsLower.includes("navigation failed") || detailsLower.includes("page.goto")) {
      action = "Load application landing page";
      observation = "The browser failed to navigate to the target URL. The application server might be down, the hostname might be invalid, or the server is refusing connections.";
      result = "Verify that the target application is running locally or online, and that your local network connection / proxy settings are active.";
    } else if (detailsLower.includes("expect") || detailsLower.includes("assertionerror") || detailsLower.includes("assertion")) {
      action = "Verify expected test condition (Assertion)";
      observation = "The test run successfully completed its actions, but the final validation check failed. The page content or page state did not match the expected assertion criteria.";
      result = "Verify if the application behaved unexpectedly, or if the test assertion value needs to be updated.";
    } else {
      action = "Interact with target page controls / elements.";
      observation = `Playwright runner logged error: ${details}`;
      result = `Error details: ${details || 'Timeout/Assertion failure'}`;
    }
  } else if (screenshotFilename) {
    const filenameOnly = screenshotFilename.includes('/') 
      ? screenshotFilename.split('/').pop() || ''
      : screenshotFilename;
    const fnLower = filenameOnly.toLowerCase();
    
    // Check if the timeline event name is a generic placeholder event
    const eventLower = eventName.toLowerCase();
    const isPlaceholder = eventLower.includes("screenshot captured") || eventLower === "screenshot" || eventLower === "visual state capture";

    title = isPlaceholder ? "Visual State Capture" : eventName;
    action = isPlaceholder ? "Capture screenshot to record browser visual state." : `Execute test step: '${eventName}'.`;
    observation = isPlaceholder ? `Visual state captured in file '${screenshotFilename}'.` : "Browser successfully navigated / interacted. Verified visual state layout.";
    result = isPlaceholder ? "Screenshot image saved on disk." : "Step executed successfully.";
  }

  let finalScreenshotUrl = stepScreenshot;
  if (!finalScreenshotUrl && (evtType === "error" || eventName.toLowerCase().includes("error"))) {
    let errorFilename = screenshots.find(
      s => s.toLowerCase().includes('error') || s.toLowerCase().includes('failed')
    );
    if (!errorFilename && screenshots.length > 0) {
      errorFilename = screenshots[screenshots.length - 1];
    }
    if (errorFilename) {
      finalScreenshotUrl = screenshotUrl(executionId, errorFilename, 'screenshots');
    }
  }

  return {
    title,
    time: `+${timeVal.toFixed(2)}s`,
    action,
    observation,
    result,
    screenshotUrl: finalScreenshotUrl
  };
}

export function ResultsSummary({
  status,
  duration,
  screenshots,
  timeline,
  executionId,
}: ResultsSummaryProps) {
  const look = runStatusLook(status);
  const isPassed = status === 'completed';
  const isOver = status === 'completed' || status === 'failed' || status === 'stopped';

  // Only the steps with a screenshot or a failure make the walkthrough.
  const steps = (timeline || [])
    .filter((evt) => evt.type === 'error' || (evt.details && evt.details.endsWith('.png')))
    .map((evt, idx) => mapEventToStep(evt, idx, executionId, screenshots));

  return (
    <div className="flex flex-col gap-6">
      <Card edge={look.edge ?? undefined}>
        <CardContent className="flex items-center gap-4">
          {isPassed
            ? <CircleCheckIcon aria-hidden="true" className="size-8 shrink-0 text-success" />
            : <CircleXIcon aria-hidden="true" className={isOver ? 'size-8 shrink-0 text-destructive' : 'size-8 shrink-0 text-muted-foreground'} />}
          <div className="flex flex-col gap-1">
            <h2 className="text-2xl font-semibold">{isOver ? (isPassed ? 'Passed' : look.label) : 'Not finished yet'}</h2>
            <p className="text-muted-foreground">Run <span className="font-mono">{executionId.slice(0, 8)}</span></p>
          </div>
        </CardContent>
      </Card>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
        <Metric icon={<ClockIcon />} label="Duration" value={`${(duration || 0).toFixed(2)}s`} />
        <Metric icon={<ImageIcon />} label="Screenshots" value={screenshots.length} />
        <Metric icon={<ListIcon />} label="Timeline events" value={timeline.length} />
      </div>

      <Card>
        <CardHeader><CardTitle><h3>Step by step walkthrough</h3></CardTitle></CardHeader>
        <CardContent>
          {steps.length === 0 ? (
            <p className="text-sm text-muted-foreground">No walkthrough steps yet.</p>
          ) : (
            <ol className="flex flex-col gap-4">
              {steps.map((step, idx) => (
                <li key={idx} className="grid grid-cols-1 gap-4 rounded-xl border bg-muted/30 p-4 lg:grid-cols-2">
                  <div className="flex flex-col gap-3">
                    <div className="flex items-center gap-3">
                      <Badge>Step {idx + 1}</Badge>
                      <span className="font-medium">{step.title}</span>
                      <span className="ml-auto font-mono text-xs text-muted-foreground">{step.time}</span>
                    </div>
                    <dl className="flex flex-col gap-2 border-t pt-3 text-sm">
                      <StepPart term="Action taken">{step.action}</StepPart>
                      <StepPart term="Observation">{step.observation}</StepPart>
                      <StepPart term="Result"><span className="font-medium">{step.result}</span></StepPart>
                    </dl>
                  </div>
                  <div className="flex aspect-video items-center justify-center overflow-hidden rounded-lg border bg-muted">
                    {step.screenshotUrl
                      ? <EvidenceImage src={step.screenshotUrl} alt={`Step ${idx + 1}: ${step.title}`} className="h-full w-full object-contain" />
                      : <span className="text-xs text-muted-foreground">No screenshot for this step</span>}
                  </div>
                </li>
              ))}
            </ol>
          )}
        </CardContent>
      </Card>

      {screenshots.length > 0 && (
        <Card>
          <CardHeader><CardTitle><h3>Screenshots ({screenshots.length})</h3></CardTitle></CardHeader>
          <CardContent>
            <ul className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3">
              {screenshots.map((file, index) => (
                <li key={index} className="overflow-hidden rounded-xl border">
                  <div className="flex aspect-video items-center justify-center bg-muted">
                    <EvidenceImage src={screenshotUrl(executionId, file)} alt={`Screenshot ${index + 1}`} className="h-full w-full object-cover" />
                  </div>
                  <p className="p-2 text-xs text-muted-foreground">Screenshot {index + 1}</p>
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
      )}

      {timeline.length > 0 && (
        <Card>
          <CardHeader><CardTitle><h3>Last log lines</h3></CardTitle></CardHeader>
          <CardContent>
            <ul className="flex flex-col">
              {timeline.slice(-8).map((event, index) => (
                <li key={index} className="flex items-center justify-between gap-4 border-b py-2 last:border-0">
                  <span className="flex items-center gap-2 text-sm">
                    <span
                      aria-hidden="true"
                      className={`size-2 shrink-0 rounded-full ${event.type === 'error' ? 'bg-destructive' : event.type === 'warning' ? 'bg-warning' : 'bg-success'}`}
                    />
                    {event.event}
                  </span>
                  <span className="font-mono text-xs text-muted-foreground">
                    +{typeof event.time === 'number' ? event.time.toFixed(2) : event.time}s
                  </span>
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
      )}
    </div>
  );
}

function Metric({ icon, label, value }: { icon: ReactNode; label: string; value: string | number }) {
  return (
    <Card size="sm">
      <CardContent className="flex flex-col gap-1">
        <span className="flex items-center gap-2 text-xs font-medium tracking-wide text-muted-foreground uppercase [&>svg]:size-4 [&>svg]:text-primary">
          {icon}{label}
        </span>
        <span className="font-mono text-2xl font-semibold">{value}</span>
      </CardContent>
    </Card>
  );
}

function StepPart({ term, children }: { term: string; children: ReactNode }) {
  return (
    <div>
      <dt className="text-xs font-medium tracking-wide text-muted-foreground uppercase">{term}</dt>
      <dd>{children}</dd>
    </div>
  );
}
