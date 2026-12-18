import { v4 as uuidv4 } from 'uuid';
import * as fs from 'fs';
import * as path from 'path';
import { artifactPath } from './artifact-path';
import type { HarvestSnapshot } from './object-harvest-session';

export type ExecutionStatus = 'queued' | 'running' | 'paused' | 'completed' | 'failed' | 'stopped';

export interface TimelineEvent {
  timestamp: string;
  time: number;
  event: string;
  details?: string;
  type: 'info' | 'success' | 'warning' | 'error';
}

export interface ExecutionMetadata {
  executionId: string;
  projectId?: string;
  requirementId?: string;
  scenarioIds?: string[];
  testCaseIds?: string[];
  testCycleId?: string;
  // Spec 0012: shared by every case of one workspace batch run.
  batchId?: string;
  browser: string;
  browserVersion?: string;
  status: ExecutionStatus;
  started: string;
  finished?: string;
  duration?: number;
  /** FastAPI has the result and copied the files (spec 0026). Missing on runs from before that. */
  reported?: boolean;
}

export interface ExecutionArtifacts {
  screenshots: string[];
  video?: string;
  trace?: string;
  htmlReport?: string;
  jsonReport?: string;
  logs: string[];
  console: string[];
}

export interface Execution {
  metadata: ExecutionMetadata;
  script: string;
  timeline: TimelineEvent[];
  artifacts: ExecutionArtifacts;
  error?: string;
}

class ExecutionQueueManager {
  private executions: Map<string, Execution> = new Map();
  private queue: string[] = [];
  private currentExecutionId: string | null = null;
  private maxConcurrent: number = 1;
  private restored = false;
  private lastTurn: Promise<void> = Promise.resolve();
  private pausedExecutions: Set<string> = new Set();
  // Object repository harvest per execution (spec 0004). Kept in memory, not
  // in metadata.json, because snapshots can be large.
  private harvests: Map<string, { paths: Set<string>; snapshots: HarvestSnapshot[] }> = new Map();

  harvestFor(executionId: string): { paths: Set<string>; snapshots: HarvestSnapshot[] } {
    let harvest = this.harvests.get(executionId);
    if (!harvest) {
      harvest = { paths: new Set(), snapshots: [] };
      this.harvests.set(executionId, harvest);
    }
    return harvest;
  }

  takeHarvest(executionId: string): HarvestSnapshot[] {
    const snapshots = this.harvests.get(executionId)?.snapshots || [];
    this.harvests.delete(executionId);
    return snapshots;
  }

  private static ACTIVE_FILE = path.join(process.cwd(), 'public', 'artifacts', 'active_executions.json');

  private saveToDisk(executionId: string): void {
    const execution = this.executions.get(executionId);
    if (!execution) return;
    try {
      const dir = path.join(process.cwd(), 'public', 'artifacts', executionId);
      if (!fs.existsSync(dir)) {
        fs.mkdirSync(dir, { recursive: true });
      }
      fs.writeFileSync(path.join(dir, 'metadata.json'), JSON.stringify(execution, null, 2), 'utf8');

      // Update the shared active_executions.json file
      let active: Record<string, Execution> = {};
      const activePath = ExecutionQueueManager.ACTIVE_FILE;
      const parentDir = path.dirname(activePath);
      if (!fs.existsSync(parentDir)) {
        fs.mkdirSync(parentDir, { recursive: true });
      }
      if (fs.existsSync(activePath)) {
        try {
          active = JSON.parse(fs.readFileSync(activePath, 'utf8'));
        } catch {}
      }
      active[executionId] = execution;
      
      // Prune old completed executions from active list to keep it fast
      const keys = Object.keys(active);
      if (keys.length > 50) {
        keys.sort((a, b) => new Date(active[b].metadata.started).getTime() - new Date(active[a].metadata.started).getTime());
        const pruned: Record<string, Execution> = {};
        keys.slice(0, 50).forEach(k => {
          pruned[k] = active[k];
        });
        active = pruned;
      }

      fs.writeFileSync(activePath, JSON.stringify(active, null, 2), 'utf8');
    } catch (err) {
      console.error('[ExecutionQueueManager] Failed to write metadata to disk:', err);
    }
  }

  // The runs an earlier process left in active_executions.json. Read once: after
  // that this process writes the file, so memory is never older than the disk.
  private restoreActive(): void {
    if (this.restored) return;
    this.restored = true;
    try {
      if (!fs.existsSync(ExecutionQueueManager.ACTIVE_FILE)) return;
      const active: Record<string, Execution> = JSON.parse(fs.readFileSync(ExecutionQueueManager.ACTIVE_FILE, 'utf8'));
      for (const [id, execution] of Object.entries(active)) {
        if (!this.executions.has(id)) this.executions.set(id, execution);
      }
    } catch (err) {
      console.error('[ExecutionQueueManager] Failed to read active executions from disk:', err);
    }
  }

  private loadFromDisk(executionId: string): Execution | undefined {
    try {
      const execution = JSON.parse(fs.readFileSync(artifactPath(executionId, 'metadata.json'), 'utf8'));
      this.executions.set(executionId, execution);
      return execution;
    } catch {
      return undefined; // no evidence folder, or not a run of this workspace
    }
  }

  createExecution(script: string, metadata?: Partial<ExecutionMetadata>): string {
    const executionId = uuidv4();
    const now = new Date().toISOString();

    const execution: Execution = {
      metadata: {
        executionId,
        projectId: metadata?.projectId,
        requirementId: metadata?.requirementId,
        scenarioIds: metadata?.scenarioIds,
        testCaseIds: metadata?.testCaseIds,
        testCycleId: metadata?.testCycleId,
        batchId: metadata?.batchId,
        browser: metadata?.browser || 'chromium',
        status: 'queued',
        started: now,
        reported: false,
      },
      script,
      timeline: [
        {
          timestamp: now,
          time: 0,
          event: 'Execution Queued',
          type: 'info',
        },
      ],
      artifacts: {
        screenshots: [],
        logs: [],
        console: [],
      },
    };

    this.executions.set(executionId, execution);
    this.queue.push(executionId);
    this.saveToDisk(executionId);

    return executionId;
  }

  getExecution(executionId: string): Execution | undefined {
    this.restoreActive();
    return this.executions.get(executionId) ?? this.loadFromDisk(executionId);
  }

  getAllExecutions(): Execution[] {
    this.restoreActive();
    return Array.from(this.executions.values());
  }

  getQueue(): string[] {
    return this.queue;
  }

  addTimelineEvent(
    executionId: string,
    event: string,
    type: 'info' | 'success' | 'warning' | 'error' = 'info',
    details?: string
  ): void {
    const execution = this.executions.get(executionId);
    if (!execution) return;

    const started = new Date(execution.metadata.started).getTime();
    const now = new Date().getTime();
    const elapsed = (now - started) / 1000;

    execution.timeline.push({
      timestamp: new Date().toISOString(),
      time: elapsed,
      event,
      details,
      type,
    });

    this.saveToDisk(executionId);
  }

  setStatus(executionId: string, status: ExecutionStatus): void {
    const execution = this.executions.get(executionId);
    if (!execution) return;

    execution.metadata.status = status;

    if (status === 'completed' || status === 'failed' || status === 'stopped') {
      this.queue = this.queue.filter((id) => id !== executionId);
      execution.metadata.finished = new Date().toISOString();
      const started = new Date(execution.metadata.started).getTime();
      const finished = new Date(execution.metadata.finished).getTime();
      execution.metadata.duration = (finished - started) / 1000;
    }

    this.addTimelineEvent(executionId, `Status: ${status}`, 'info');
  }

  pauseExecution(executionId: string): void {
    const execution = this.executions.get(executionId);
    if (!execution || execution.metadata.status !== 'running') return;

    this.pausedExecutions.add(executionId);
    this.setStatus(executionId, 'paused');
  }

  resumeExecution(executionId: string): void {
    const execution = this.executions.get(executionId);
    if (!execution || execution.metadata.status !== 'paused') return;

    this.pausedExecutions.delete(executionId);
    this.setStatus(executionId, 'running');
  }

  stopExecution(executionId: string): void {
    const execution = this.executions.get(executionId);
    if (!execution) return;

    this.pausedExecutions.delete(executionId);
    this.setStatus(executionId, 'stopped');
  }

  addScreenshot(executionId: string, screenshotPath: string): void {
    const execution = this.executions.get(executionId);
    if (!execution) return;

    execution.artifacts.screenshots.push(screenshotPath);
    this.addTimelineEvent(executionId, 'Screenshot Captured', 'success', screenshotPath);
  }

  setArtifact(
    executionId: string,
    key: 'video' | 'trace' | 'htmlReport' | 'jsonReport',
    value: string
  ): void {
    const execution = this.executions.get(executionId);
    if (!execution) return;

    execution.artifacts[key] = value;
    this.addTimelineEvent(executionId, `${key} Generated`, 'success');
  }

  setBrowserVersion(executionId: string, version: string): void {
    const execution = this.executions.get(executionId);
    if (execution) {
      execution.metadata.browserVersion = version;
      this.saveToDisk(executionId);
    }
  }

  addLog(executionId: string, log: string): void {
    const execution = this.executions.get(executionId);
    if (!execution) return;

    execution.artifacts.logs.push(log);
    this.saveToDisk(executionId);
  }

  addConsole(executionId: string, message: string): void {
    const execution = this.executions.get(executionId);
    if (!execution) return;

    execution.artifacts.console.push(message);
    this.saveToDisk(executionId);
  }

  setError(executionId: string, error: string): void {
    const execution = this.executions.get(executionId);
    if (!execution) return;

    execution.error = error;
    this.addTimelineEvent(executionId, 'Error Occurred', 'error', error);
    this.setStatus(executionId, 'failed');
  }

  /**
   * Run when every earlier run has ended. The engine shares one browser page, so
   * a second run at the same time would close the page of the first.
   */
  runInTurn(executionId: string, run: () => Promise<void>): Promise<void> {
    const turn = this.lastTurn.then(async () => {
      if (this.executions.get(executionId)?.metadata.status !== 'queued') return; // stopped while it waited
      try {
        await run();
      } finally {
        if (this.currentExecutionId === executionId) this.currentExecutionId = null;
      }
    });
    this.lastTurn = turn.catch(() => {});
    return turn;
  }

  startNextExecution(): string | null {
    if (this.currentExecutionId) return null;
    if (this.queue.length === 0) return null;

    const executionId = this.queue.shift();
    if (!executionId) return null;

    const execution = this.executions.get(executionId);
    if (execution) {
      this.currentExecutionId = executionId;
      this.setStatus(executionId, 'running');
      this.addTimelineEvent(executionId, 'Browser Started', 'success');
    }

    return executionId;
  }

  startExecution(executionId: string): void {
    const execution = this.executions.get(executionId);
    if (execution) {
      this.currentExecutionId = executionId;
      this.setStatus(executionId, 'running');
      const idx = this.queue.indexOf(executionId);
      if (idx > -1) {
        this.queue.splice(idx, 1);
      }
    }
  }

  completeExecution(executionId: string): void {
    if (this.currentExecutionId === executionId) {
      this.currentExecutionId = null;
    }
    this.setStatus(executionId, 'completed');
  }

  markReported(executionId: string): void {
    const execution = this.executions.get(executionId);
    if (!execution) return;
    execution.metadata.reported = true;
    this.saveToDisk(executionId);
  }

  getCurrentExecution(): string | null {
    return this.currentExecutionId;
  }
}

// One queue per process. Kept on globalThis, because each route bundle and each
// reload in `next dev` evaluates this module again (spec 0014).
const shared = globalThis as typeof globalThis & { __executionQueue?: ExecutionQueueManager };
export const executionQueue = (shared.__executionQueue ??= new ExecutionQueueManager());
