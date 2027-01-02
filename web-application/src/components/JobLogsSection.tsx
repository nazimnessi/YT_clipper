import { useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertCircle,
  Activity,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Circle,
  Film,
  Layers,
  List,
  Loader2,
  Pause,
  Play,
  RefreshCw,
  SkipForward,
  Terminal,
  XCircle,
} from 'lucide-react';
import { useJobLogs } from '../hooks/useJobLogs';
import { JobStatusBadge } from './JobStatusBadge';
import type { JobLog, JobLogLevel, JobStatus } from '../types/job';

interface JobLogsSectionProps {
  jobId: string;
  jobStatus: JobStatus;
  workerId?: string | null;
  startedAt?: string | null;
  completedAt?: string | null;
}

type LevelFilter = 'ALL' | JobLogLevel;
type StageState = 'pending' | 'running' | 'completed' | 'failed' | 'skipped';

const GLOBAL_STAGES: { key: string; label: string }[] = [
  { key: 'initializing', label: 'Initializing' },
  { key: 'ingest', label: 'Ingest' },
  { key: 'highlight', label: 'Highlight Detection' },
];

const CLIP_SUB_STAGES: { key: string; label: string }[] = [
  { key: 'fetch', label: 'Fetch' },
  { key: 'transcribe', label: 'Transcribe' },
  { key: 'frame', label: 'Frame' },
  { key: 'render', label: 'Render' },
  { key: 'publish', label: 'Publish' },
];

const LEVEL_BADGE_STYLES: Record<JobLogLevel, string> = {
  INFO: 'bg-sky-500/15 text-sky-400 border-sky-500/30',
  WARNING: 'bg-amber-500/15 text-amber-400 border-amber-500/30',
  ERROR: 'bg-red-500/15 text-red-400 border-red-500/30',
};

const LEVEL_ROW_STYLES: Record<JobLogLevel, string> = {
  INFO: 'text-zinc-200',
  WARNING: 'text-amber-300 bg-amber-500/5',
  ERROR: 'text-red-300 bg-red-500/10',
};

interface StageBucket {
  key: string;
  label: string;
  state: StageState;
  logs: JobLog[];
  startedAt: string | null;
  endedAt: string | null;
  durationSec: number | null;
  metadata: Record<string, unknown> | null;
}

interface ClipBucket {
  index: number;
  title: string | null;
  durationS: number | null;
  state: StageState;
  stages: StageBucket[];
}

function formatTimestamp(iso: string): string {
  try {
    return new Date(iso).toLocaleTimeString([], {
      hour12: false,
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
    });
  } catch {
    return iso;
  }
}

function formatElapsed(startedAt?: string | null, completedAt?: string | null, nowMs?: number): string {
  if (!startedAt) return '00:00';
  const start = new Date(startedAt).getTime();
  const end = completedAt ? new Date(completedAt).getTime() : (nowMs ?? Date.now());
  const diffSec = Math.max(0, Math.floor((end - start) / 1000));
  const mins = Math.floor(diffSec / 60);
  const secs = diffSec % 60;
  return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
}

function formatDuration(sec: number | null): string | null {
  if (sec === null || Number.isNaN(sec)) return null;
  if (sec < 60) return `${sec.toFixed(1)}s`;
  const m = Math.floor(sec / 60);
  const s = Math.round(sec % 60);
  return `${m}m ${s}s`;
}

function getClipIndex(entry: JobLog): number | null {
  const raw = entry.metadata?.clip_index;
  if (typeof raw === 'number' && Number.isFinite(raw)) return raw;
  if (typeof raw === 'string' && /^\d+$/.test(raw)) return Number(raw);
  const match = entry.message.match(/\bclip\s+(\d+)\b/i);
  if (match) return Number(match[1]);
  return null;
}

function deriveDuration(startedAt: string | null, endedAt: string | null, meta: Record<string, unknown> | null): number | null {
  const stepDur = meta?.duration_s_step;
  if (typeof stepDur === 'number' && Number.isFinite(stepDur)) return stepDur;
  if (!startedAt || !endedAt) return null;
  const diff = (new Date(endedAt).getTime() - new Date(startedAt).getTime()) / 1000;
  return diff >= 0 ? diff : null;
}

function StageIcon({ state }: { state: StageState }) {
  switch (state) {
    case 'completed':
      return <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400 shrink-0" />;
    case 'running':
      return <Loader2 className="h-3.5 w-3.5 text-sky-400 animate-spin shrink-0" />;
    case 'failed':
      return <XCircle className="h-3.5 w-3.5 text-red-400 shrink-0" />;
    case 'skipped':
      return <SkipForward className="h-3.5 w-3.5 text-zinc-500 shrink-0" />;
    default:
      return <Circle className="h-3.5 w-3.5 text-zinc-600 shrink-0" />;
  }
}

function StatePill({ state }: { state: StageState }) {
  const styles: Record<StageState, string> = {
    pending: 'bg-zinc-800 text-zinc-400 border-zinc-700',
    running: 'bg-sky-500/15 text-sky-400 border-sky-500/30',
    completed: 'bg-emerald-500/15 text-emerald-400 border-emerald-500/30',
    failed: 'bg-red-500/15 text-red-400 border-red-500/30',
    skipped: 'bg-zinc-800 text-zinc-500 border-zinc-700',
  };
  return (
    <span className={`rounded border px-1.5 py-0.5 text-[10px] font-medium uppercase tracking-wide ${styles[state]}`}>
      {state}
    </span>
  );
}

function InitSummaryCard({ metadata }: { metadata: Record<string, unknown> }) {
  const rows: { label: string; value: string }[] = [];
  if (metadata.video_title) rows.push({ label: 'Video', value: String(metadata.video_title) });
  if (metadata.channel) rows.push({ label: 'Channel', value: String(metadata.channel) });
  if (metadata.duration_min != null) rows.push({ label: 'Duration', value: `${metadata.duration_min} min` });
  if (metadata.clips_requested != null) {
    const minS = metadata.clip_min_s;
    const maxS = metadata.clip_max_s;
    const range = minS != null && maxS != null ? ` (${minS}-${maxS}s)` : '';
    rows.push({ label: 'Clips', value: `${metadata.clips_requested}${range}` });
  }
  if (metadata.layout) rows.push({ label: 'Layout', value: String(metadata.layout) });
  if (metadata.upload_enabled != null) {
    rows.push({ label: 'YouTube Upload', value: metadata.upload_enabled ? 'Enabled' : 'Disabled' });
  }
  if (metadata.video_url) rows.push({ label: 'URL', value: String(metadata.video_url) });
  if (rows.length === 0) return null;

  return (
    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2 px-4 py-3 bg-zinc-900/50 border-b border-zinc-800/80 text-xs">
      {rows.map((r) => (
        <div key={r.label} className="min-w-0">
          <div className="text-[10px] uppercase tracking-wider text-zinc-500">{r.label}</div>
          <div className="text-zinc-200 truncate" title={r.value}>
            {r.value}
          </div>
        </div>
      ))}
    </div>
  );
}

function formatHms(totalSec: number | null): string {
  if (totalSec === null || !Number.isFinite(totalSec) || totalSec < 0) return '--:--:--';
  const sec = Math.floor(totalSec);
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = sec % 60;
  return `${h}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
}

function estimateEtaSeconds(elapsedSec: number, pct: number): number | null {
  if (elapsedSec <= 0 || pct <= 0 || pct >= 100) return null;
  const totalEst = elapsedSec / (pct / 100);
  return Math.max(0, totalEst - elapsedSec);
}

function RichProgressBarRow({
  label,
  percent,
  elapsedSec,
  etaSec,
  active,
  indeterminate,
}: {
  label: string;
  percent: number;
  elapsedSec: number;
  etaSec: number | null;
  active: boolean;
  indeterminate?: boolean;
}) {
  const clamped = Math.max(0, Math.min(100, Math.round(percent)));
  return (
    <div className="flex items-center gap-3 font-mono text-xs">
      <div className="flex items-center gap-2 w-48 sm:w-56 shrink-0 min-w-0">
        {active ? (
          <Loader2 className="h-3.5 w-3.5 text-emerald-400 animate-spin shrink-0" />
        ) : clamped >= 100 ? (
          <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400 shrink-0" />
        ) : (
          <Circle className="h-3.5 w-3.5 text-zinc-600 shrink-0" />
        )}
        <span className="truncate text-cyan-300" title={label}>
          {label}
        </span>
      </div>
      <div className="flex-1 h-1.5 rounded-full bg-zinc-800 overflow-hidden">
        {indeterminate ? (
          <div className="h-full w-1/3 rounded-full bg-pink-500 animate-pulse" />
        ) : (
          <div
            className="h-full rounded-full bg-pink-500 transition-[width] duration-300 ease-out"
            style={{ width: `${clamped}%` }}
          />
        )}
      </div>
      <div className="flex items-center gap-2 shrink-0 tabular-nums">
        <span className="w-9 text-right text-violet-400">{clamped}%</span>
        <span className="text-amber-300">{formatHms(elapsedSec)}</span>
        <span className="text-zinc-500">ETA</span>
        <span className="text-sky-400 w-16 text-right">{formatHms(etaSec)}</span>
      </div>
    </div>
  );
}

function LogRow({ entry }: { entry: JobLog }) {
  return (
    <div className={`flex items-start gap-3 px-4 py-1.5 ${LEVEL_ROW_STYLES[entry.level]}`}>
      <span className="shrink-0 text-zinc-500 select-none">
        {formatTimestamp(entry.created_at)}
      </span>
      <span
        className={`shrink-0 rounded border px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${LEVEL_BADGE_STYLES[entry.level]}`}
      >
        {entry.level}
      </span>
      <span className="whitespace-pre-wrap break-words min-w-0 flex-1">
        {entry.message}
      </span>
    </div>
  );
}

export function JobLogsSection({
  jobId,
  jobStatus,
  workerId,
  startedAt,
  completedAt,
}: JobLogsSectionProps) {
  const { logs, loading, error, refetch } = useJobLogs(jobId, jobStatus);
  const [levelFilter, setLevelFilter] = useState<LevelFilter>('ALL');
  const [viewMode, setViewMode] = useState<'sections' | 'raw' | 'progress'>('progress');
  const [autoScroll, setAutoScroll] = useState(true);
  const [expanded, setExpanded] = useState<Set<string>>(() => new Set());
  const userToggledRef = useRef<Set<string>>(new Set());
  const [nowMs, setNowMs] = useState(() => Date.now());
  const scrollContainerRef = useRef<HTMLDivElement | null>(null);

  const isPolling = jobStatus === 'processing' || jobStatus === 'pending';

  useEffect(() => {
    if (!isPolling || !startedAt) return;
    const timer = window.setInterval(() => setNowMs(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [isPolling, startedAt]);

  const filteredLogs = useMemo(() => {
    if (levelFilter === 'ALL') return logs;
    return logs.filter((entry) => entry.level === levelFilter);
  }, [logs, levelFilter]);

  const { globalStages, clips, overallPercent, completedStagesCount, totalStagesCount, currentStageLabel, isIndeterminate } =
    useMemo(() => {
      const globalMap = new Map<string, StageBucket>();
      for (const s of GLOBAL_STAGES) {
        globalMap.set(s.key, {
          key: s.key,
          label: s.label,
          state: 'pending',
          logs: [],
          startedAt: null,
          endedAt: null,
          durationSec: null,
          metadata: null,
        });
      }

      const clipMap = new Map<number, ClipBucket>();
      const ensureClip = (idx: number): ClipBucket => {
        let bucket = clipMap.get(idx);
        if (!bucket) {
          bucket = {
            index: idx,
            title: null,
            durationS: null,
            state: 'pending',
            stages: CLIP_SUB_STAGES.map((s) => ({
              key: s.key,
              label: s.label,
              state: 'pending',
              logs: [],
              startedAt: null,
              endedAt: null,
              durationSec: null,
              metadata: null,
            })),
          };
          clipMap.set(idx, bucket);
        }
        return bucket;
      };

      const applyEvent = (bucket: StageBucket, entry: JobLog) => {
        if (entry.event_type === 'step_started') {
          bucket.state = 'running';
          if (!bucket.startedAt) bucket.startedAt = entry.created_at;
        } else if (entry.event_type === 'step_completed') {
          bucket.state = 'completed';
          bucket.endedAt = entry.created_at;
          if (entry.metadata) bucket.metadata = { ...(bucket.metadata ?? {}), ...entry.metadata };
        } else if (entry.event_type === 'step_failed') {
          bucket.state = 'failed';
          bucket.endedAt = entry.created_at;
          if (entry.metadata) bucket.metadata = { ...(bucket.metadata ?? {}), ...entry.metadata };
        } else if (entry.event_type === 'step_skipped') {
          bucket.state = 'skipped';
          bucket.endedAt = entry.created_at;
        }
        bucket.durationSec = deriveDuration(bucket.startedAt, bucket.endedAt, bucket.metadata);
      };

      for (const entry of logs) {
        const step = entry.step || 'initializing';
        const clipIdx = getClipIndex(entry);
        const isClipStage = CLIP_SUB_STAGES.some((s) => s.key === step);

        if (clipIdx !== null && isClipStage) {
          const clip = ensureClip(clipIdx);
          if (entry.metadata?.clip_title && !clip.title) {
            clip.title = String(entry.metadata.clip_title);
          }
          if (typeof entry.metadata?.duration_s === 'number' && clip.durationS === null) {
            clip.durationS = entry.metadata.duration_s;
          }
          const sub = clip.stages.find((s) => s.key === step);
          if (sub) {
            applyEvent(sub, entry);
            if (levelFilter === 'ALL' || entry.level === levelFilter) {
              sub.logs.push(entry);
            }
          }
        } else if (globalMap.has(step)) {
          const g = globalMap.get(step)!;
          applyEvent(g, entry);
          if (levelFilter === 'ALL' || entry.level === levelFilter) {
            g.logs.push(entry);
          }
        } else if (levelFilter === 'ALL' || entry.level === levelFilter) {
          // Attach unmatched logs to initializing so nothing is silently hidden
          globalMap.get('initializing')!.logs.push(entry);
        }
      }

      const clipList = Array.from(clipMap.values()).sort((a, b) => a.index - b.index);
      for (const clip of clipList) {
        if (clip.stages.some((s) => s.state === 'failed')) clip.state = 'failed';
        else if (clip.stages.some((s) => s.state === 'running')) clip.state = 'running';
        else if (clip.stages.every((s) => s.state === 'completed' || s.state === 'skipped')) clip.state = 'completed';
        else if (clip.stages.some((s) => s.state === 'completed')) clip.state = 'running';
      }

      const allGlobal = Array.from(globalMap.values());
      const allStages = [...allGlobal, ...clipList.flatMap((c) => c.stages.filter((s) => s.key !== 'publish' || s.state !== 'pending'))];
      const total = Math.max(allStages.length, 1);
      const done = allStages.filter((s) => s.state === 'completed' || s.state === 'skipped').length;
      const running = allStages.find((s) => s.state === 'running');
      const pct = jobStatus === 'completed' ? 100 : Math.round((done / total) * 100);

      return {
        globalStages: allGlobal,
        clips: clipList,
        completedStagesCount: done,
        totalStagesCount: total,
        overallPercent: pct,
        currentStageLabel:
          jobStatus === 'completed'
            ? 'Completed'
            : jobStatus === 'failed'
            ? 'Failed'
            : running?.label ?? (isPolling ? 'Running...' : 'Idle'),
        isIndeterminate: isPolling && done === 0 && !running,
      };
    }, [logs, levelFilter, jobStatus, isPolling]);

  // Auto-expand running or failed stages unless the user manually toggled them
  useEffect(() => {
    setExpanded((prev) => {
      const next = new Set(prev);
      let changed = false;
      for (const g of globalStages) {
        const id = `global:${g.key}`;
        if (!userToggledRef.current.has(id) && (g.state === 'running' || g.state === 'failed')) {
          if (!next.has(id)) {
            next.add(id);
            changed = true;
          }
        }
      }
      for (const c of clips) {
        const cid = `clip:${c.index}`;
        if (!userToggledRef.current.has(cid) && (c.state === 'running' || c.state === 'failed')) {
          if (!next.has(cid)) {
            next.add(cid);
            changed = true;
          }
        }
        for (const s of c.stages) {
          const sid = `clip:${c.index}:${s.key}`;
          if (!userToggledRef.current.has(sid) && (s.state === 'running' || s.state === 'failed')) {
            if (!next.has(sid)) {
              next.add(sid);
              changed = true;
            }
          }
        }
      }
      return changed ? next : prev;
    });
  }, [globalStages, clips]);

  const toggleSection = (id: string) => {
    userToggledRef.current.add(id);
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  useEffect(() => {
    if (viewMode !== 'raw' || !autoScroll) return;
    const el = scrollContainerRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [filteredLogs.length, autoScroll, viewMode]);

  return (
    <section className="rounded-xl border border-zinc-800 bg-zinc-950 overflow-hidden shadow-lg">
      {/* Top Status & Controls Header */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-zinc-800 bg-zinc-900/80 px-4 py-3">
        <div className="flex items-center gap-3">
          <div className="flex items-center gap-2 text-zinc-100 font-medium text-sm">
            <Terminal className="h-4 w-4 text-sky-400" />
            <span>Pipeline Logs</span>
          </div>
          <JobStatusBadge status={jobStatus} />
          {workerId && (
            <span className="hidden sm:inline-flex items-center rounded bg-zinc-800 px-2 py-0.5 text-[11px] font-mono text-zinc-400">
              worker: {workerId}
            </span>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {/* View Toggle */}
          <div className="flex items-center rounded-lg border border-zinc-800 bg-zinc-950 p-0.5">
            <button
              type="button"
              onClick={() => setViewMode('progress')}
              className={`inline-flex items-center gap-1 rounded-md px-2 py-1 text-[11px] font-medium transition-colors ${
                viewMode === 'progress'
                  ? 'bg-zinc-800 text-white'
                  : 'text-zinc-400 hover:text-zinc-200'
              }`}
            >
              <Activity className="h-3 w-3" />
              Live Progress
            </button>
            <button
              type="button"
              onClick={() => setViewMode('sections')}
              className={`inline-flex items-center gap-1 rounded-md px-2 py-1 text-[11px] font-medium transition-colors ${
                viewMode === 'sections'
                  ? 'bg-zinc-800 text-white'
                  : 'text-zinc-400 hover:text-zinc-200'
              }`}
            >
              <Layers className="h-3 w-3" />
              Stages
            </button>
            <button
              type="button"
              onClick={() => setViewMode('raw')}
              className={`inline-flex items-center gap-1 rounded-md px-2 py-1 text-[11px] font-medium transition-colors ${
                viewMode === 'raw'
                  ? 'bg-zinc-800 text-white'
                  : 'text-zinc-400 hover:text-zinc-200'
              }`}
            >
              <List className="h-3 w-3" />
              Raw
            </button>
          </div>

          {/* Level Filters */}
          <div className="flex items-center rounded-lg border border-zinc-800 bg-zinc-950 p-0.5">
            {(['ALL', 'INFO', 'WARNING', 'ERROR'] as LevelFilter[]).map((lvl) => (
              <button
                key={lvl}
                type="button"
                onClick={() => setLevelFilter(lvl)}
                className={`rounded-md px-2 py-1 text-[11px] font-medium transition-colors ${
                  levelFilter === lvl
                    ? 'bg-zinc-800 text-white'
                    : 'text-zinc-400 hover:text-zinc-200'
                }`}
              >
                {lvl}
              </button>
            ))}
          </div>

          {viewMode === 'raw' && (
            <button
              type="button"
              onClick={() => setAutoScroll((prev) => !prev)}
              className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-xs transition-colors ${
                autoScroll
                  ? 'border-sky-500/40 bg-sky-500/10 text-sky-400'
                  : 'border-zinc-700 bg-zinc-900 text-zinc-400 hover:text-zinc-200'
              }`}
            >
              {autoScroll ? <Pause className="h-3 w-3" /> : <Play className="h-3 w-3" />}
              <span>{autoScroll ? 'Auto-scroll' : 'Paused'}</span>
            </button>
          )}

          <button
            type="button"
            onClick={() => void refetch()}
            className="inline-flex items-center gap-1 rounded-lg border border-zinc-700 bg-zinc-900 px-2.5 py-1 text-xs text-zinc-300 hover:bg-zinc-800 transition-colors"
            title="Refresh logs"
          >
            <RefreshCw className="h-3 w-3" />
          </button>
        </div>
      </div>

      {/* Main Content */}
      {loading && logs.length === 0 ? (
        <div className="flex items-center justify-center gap-2 py-14 text-sm text-zinc-400 font-mono">
          <Loader2 className="h-4 w-4 animate-spin text-sky-400" />
          Loading logs...
        </div>
      ) : error ? (
        <div className="m-4 flex items-center gap-2.5 rounded-lg border border-red-500/30 bg-red-500/10 p-4 text-sm text-red-400">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      ) : logs.length === 0 ? (
        <div className="flex flex-col items-center justify-center py-14 text-center text-sm text-zinc-500 font-mono">
          <p className="text-zinc-300">No logs recorded yet</p>
          <p className="mt-1 text-xs">
            {isPolling ? 'Waiting for pipeline output...' : 'Logs will appear here when available.'}
          </p>
        </div>
      ) : viewMode === 'progress' ? (
        (() => {
          const elapsedSec = startedAt
            ? Math.max(
                0,
                Math.floor(
                  ((completedAt ? new Date(completedAt).getTime() : nowMs) -
                    new Date(startedAt).getTime()) /
                    1000
                )
              )
            : 0;

          const activeGlobal = globalStages.find((s) => s.state === 'running');
          const activeClip = clips.find((c) => c.state === 'running');
          const activeClipStage = activeClip?.stages.find((s) => s.state === 'running');
          const activeStage = activeClipStage ?? activeGlobal ?? null;

          const lastStageLog =
            activeStage && activeStage.logs.length > 0
              ? activeStage.logs[activeStage.logs.length - 1]
              : logs[logs.length - 1] ?? null;

          let stagePct = activeStage?.state === 'completed' ? 100 : 0;
          let stageLabel = activeClip && activeClipStage
            ? `clip ${activeClip.index} · ${activeClipStage.label}`
            : currentStageLabel;
          let stageElapsedSec = elapsedSec;

          if (activeStage?.startedAt) {
            stageElapsedSec = Math.max(
              0,
              Math.floor(
                ((completedAt ? new Date(completedAt).getTime() : nowMs) -
                  new Date(activeStage.startedAt).getTime()) /
                  1000
              )
            );
          }

          const metaPct = lastStageLog?.metadata?.stage_pct ?? lastStageLog?.metadata?.percent;
          if (typeof metaPct === 'number' && Number.isFinite(metaPct)) {
            stagePct = metaPct;
          } else if (lastStageLog?.message) {
            const pctMatch = lastStageLog.message.match(/(\d{1,3})\s*%/);
            const ratioMatch = lastStageLog.message.match(/(\d+(?:\.\d+)?)\s*\/\s*(\d+(?:\.\d+)?)\s*s?/);
            if (pctMatch) {
              stagePct = Number(pctMatch[1]);
            } else if (ratioMatch) {
              const cur = Number(ratioMatch[1]);
              const tot = Number(ratioMatch[2]);
              if (tot > 0) stagePct = (cur / tot) * 100;
              stageLabel = `${activeStage?.key ?? 'stage'} ${ratioMatch[1]}/${ratioMatch[2]}s`;
            }
          }

          if (typeof lastStageLog?.metadata?.stage_label === 'string') {
            stageLabel = lastStageLog.metadata.stage_label;
          }

          const overallEta =
            jobStatus === 'completed' || jobStatus === 'failed'
              ? 0
              : estimateEtaSeconds(elapsedSec, overallPercent);
          const stageEta =
            jobStatus === 'completed' || jobStatus === 'failed'
              ? 0
              : estimateEtaSeconds(stageElapsedSec, stagePct);

          const recentLogs = filteredLogs.slice(-12);

          return (
            <div className="divide-y divide-zinc-800/80">
              <div className="bg-black/40 px-4 py-4 space-y-2.5">
                <div className="flex items-center justify-between text-[11px] font-mono text-zinc-500 mb-1">
                  <span>
                    Stage {completedStagesCount}/{totalStagesCount}
                  </span>
                  <span>
                    {isPolling
                      ? 'Live preview (updates from latest stage logs / metadata)'
                      : `Job ${jobStatus}`}
                  </span>
                </div>
                <RichProgressBarRow
                  label="Overall"
                  percent={jobStatus === 'completed' ? 100 : overallPercent}
                  elapsedSec={elapsedSec}
                  etaSec={overallEta}
                  active={isPolling}
                  indeterminate={isIndeterminate}
                />
                <RichProgressBarRow
                  label={stageLabel}
                  percent={jobStatus === 'completed' ? 100 : stagePct}
                  elapsedSec={stageElapsedSec}
                  etaSec={stageEta}
                  active={isPolling}
                  indeterminate={isPolling && stagePct === 0}
                />
              </div>
              <div className="max-h-[360px] overflow-y-auto font-mono text-xs divide-y divide-zinc-900">
                {recentLogs.length === 0 ? (
                  <div className="py-8 text-center text-xs text-zinc-500 font-mono">
                    No {levelFilter} logs
                  </div>
                ) : (
                  recentLogs.map((entry) => <LogRow key={entry.id} entry={entry} />)
                )}
              </div>
            </div>
          );
        })()
      ) : viewMode === 'raw' ? (
        <div
          ref={scrollContainerRef}
          className="max-h-[480px] overflow-y-auto font-mono text-xs divide-y divide-zinc-900"
        >
          {filteredLogs.length === 0 ? (
            <div className="py-10 text-center text-xs text-zinc-500 font-mono">
              No {levelFilter} logs
            </div>
          ) : (
            filteredLogs.map((entry) => <LogRow key={entry.id} entry={entry} />)
          )}
        </div>
      ) : (
        <div className="max-h-[540px] overflow-y-auto p-3 space-y-2">
          {/* Global Pipeline Stages */}
          {globalStages.map((stage) => {
            const id = `global:${stage.key}`;
            const isOpen = expanded.has(id);
            const dur = formatDuration(stage.durationSec);
            return (
              <div key={stage.key} className="rounded-lg border border-zinc-800 bg-zinc-900/30 overflow-hidden">
                <button
                  type="button"
                  onClick={() => toggleSection(id)}
                  className="w-full flex items-center justify-between gap-2 px-3 py-2 text-left hover:bg-zinc-900/70 transition-colors"
                >
                  <div className="flex items-center gap-2 min-w-0">
                    {isOpen ? (
                      <ChevronDown className="h-3.5 w-3.5 text-zinc-500 shrink-0" />
                    ) : (
                      <ChevronRight className="h-3.5 w-3.5 text-zinc-500 shrink-0" />
                    )}
                    <StageIcon state={stage.state} />
                    <span className="text-xs font-medium text-zinc-100 truncate">{stage.label}</span>
                    <StatePill state={stage.state} />
                  </div>
                  <div className="flex items-center gap-3 text-[11px] font-mono text-zinc-500 shrink-0">
                    {dur && <span>{dur}</span>}
                    <span>{stage.logs.length} logs</span>
                  </div>
                </button>
                {isOpen && (
                  <div className="border-t border-zinc-800/80 bg-zinc-950">
                    {stage.key === 'initializing' && stage.metadata && (
                      <InitSummaryCard metadata={stage.metadata} />
                    )}
                    {stage.logs.length === 0 ? (
                      <div className="px-4 py-3 text-xs font-mono text-zinc-500">No logs in this stage.</div>
                    ) : (
                      <div className="font-mono text-xs divide-y divide-zinc-900 max-h-64 overflow-y-auto">
                        {stage.logs.map((entry) => (
                          <LogRow key={entry.id} entry={entry} />
                        ))}
                      </div>
                    )}
                  </div>
                )}
              </div>
            );
          })}

          {/* Per-Clip Section */}
          {clips.length > 0 && (
            <div className="pt-2 space-y-2">
              <div className="flex items-center gap-2 px-1 text-[11px] font-semibold uppercase tracking-wider text-zinc-500">
                <Film className="h-3.5 w-3.5" />
                <span>Clips ({clips.length})</span>
              </div>
              {clips.map((clip) => {
                const cid = `clip:${clip.index}`;
                const isClipOpen = expanded.has(cid);
                const totalClipLogs = clip.stages.reduce((acc, s) => acc + s.logs.length, 0);
                return (
                  <div key={clip.index} className="rounded-lg border border-zinc-800 bg-zinc-900/20 overflow-hidden">
                    <button
                      type="button"
                      onClick={() => toggleSection(cid)}
                      className="w-full flex items-center justify-between gap-2 px-3 py-2 text-left hover:bg-zinc-900/60 transition-colors"
                    >
                      <div className="flex items-center gap-2 min-w-0">
                        {isClipOpen ? (
                          <ChevronDown className="h-3.5 w-3.5 text-zinc-500 shrink-0" />
                        ) : (
                          <ChevronRight className="h-3.5 w-3.5 text-zinc-500 shrink-0" />
                        )}
                        <StageIcon state={clip.state} />
                        <span className="text-xs font-semibold text-zinc-100 shrink-0">
                          Clip {clip.index}
                        </span>
                        {clip.title && (
                          <span className="text-xs text-zinc-400 truncate" title={clip.title}>
                            — {clip.title}
                          </span>
                        )}
                        <StatePill state={clip.state} />
                      </div>
                      <div className="flex items-center gap-3 text-[11px] font-mono text-zinc-500 shrink-0">
                        {clip.durationS != null && <span>{clip.durationS.toFixed(0)}s</span>}
                        <span>{totalClipLogs} logs</span>
                      </div>
                    </button>
                    {isClipOpen && (
                      <div className="border-t border-zinc-800/80 p-2 space-y-1.5 bg-zinc-950/60">
                        {clip.stages.map((sub) => {
                          const sid = `clip:${clip.index}:${sub.key}`;
                          const isSubOpen = expanded.has(sid);
                          const subDur = formatDuration(sub.durationSec);
                          return (
                            <div
                              key={sub.key}
                              className="rounded-md border border-zinc-800/80 bg-zinc-900/30 overflow-hidden"
                            >
                              <button
                                type="button"
                                onClick={() => toggleSection(sid)}
                                className="w-full flex items-center justify-between gap-2 px-3 py-1.5 text-left hover:bg-zinc-900/70 transition-colors"
                              >
                                <div className="flex items-center gap-2 min-w-0">
                                  {isSubOpen ? (
                                    <ChevronDown className="h-3 w-3 text-zinc-500 shrink-0" />
                                  ) : (
                                    <ChevronRight className="h-3 w-3 text-zinc-500 shrink-0" />
                                  )}
                                  <StageIcon state={sub.state} />
                                  <span className="text-xs text-zinc-200">{sub.label}</span>
                                  <StatePill state={sub.state} />
                                </div>
                                <div className="flex items-center gap-3 text-[11px] font-mono text-zinc-500 shrink-0">
                                  {subDur && <span>{subDur}</span>}
                                  <span>{sub.logs.length} logs</span>
                                </div>
                              </button>
                              {isSubOpen && (
                                <div className="border-t border-zinc-800/80 bg-zinc-950">
                                  {sub.logs.length === 0 ? (
                                    <div className="px-4 py-2 text-xs font-mono text-zinc-500">
                                      No logs in this step.
                                    </div>
                                  ) : (
                                    <div className="font-mono text-xs divide-y divide-zinc-900 max-h-56 overflow-y-auto">
                                      {sub.logs.map((entry) => (
                                        <LogRow key={entry.id} entry={entry} />
                                      ))}
                                    </div>
                                  )}
                                </div>
                              )}
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* Fixed Bottom Progress Section */}
      <div className="border-t border-zinc-800 bg-zinc-900/90 px-4 py-3 space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-2 text-xs font-mono">
          <div className="flex items-center gap-3">
            <span className="text-zinc-300 font-semibold">{overallPercent}%</span>
            <span className="text-zinc-400">
              Stage: <span className="text-zinc-200">{currentStageLabel}</span>
            </span>
          </div>
          <div className="flex items-center gap-4 text-zinc-400">
            <span>
              {completedStagesCount} / {totalStagesCount} stages
            </span>
            <span>Elapsed: {formatElapsed(startedAt, completedAt, nowMs)}</span>
          </div>
        </div>
        <div className="h-2 w-full overflow-hidden rounded-full bg-zinc-800">
          <div
            className={`h-full transition-all duration-500 ${
              jobStatus === 'failed'
                ? 'bg-red-500'
                : jobStatus === 'completed'
                ? 'bg-emerald-500'
                : isIndeterminate
                ? 'bg-sky-500 animate-pulse'
                : 'bg-sky-500'
            }`}
            style={{ width: `${Math.max(overallPercent, isIndeterminate ? 8 : 0)}%` }}
          />
        </div>
      </div>
    </section>
  );
}
