import React from 'react';
import type { ModelCall, RunSummary } from '../types';
import { fmtScore, fmtUsd, fmtSecs, KIND_META, isNum, runHref, runName } from '../lib/api';
import { cn } from './ui';

export function ScoreStripPlot({ runs }: { runs: RunSummary[] }) {
  const byTask = new Map<string, RunSummary[]>();
  for (const r of runs) {
    if (!isNum(r.score)) continue;
    const arr = byTask.get(r.task) || [];
    arr.push(r);
    byTask.set(r.task, arr);
  }
  const rows = [...byTask.entries()]
    .map(([task, rs]) => {
      const pool = rs.some((r) => r.counts) ? rs.filter((r) => r.counts) : rs;
      const best = Math.max(...pool.map((r) => r.score as number));
      return { task, best, runs: rs };
    })
    .sort((a, b) => b.best - a.best || a.task.localeCompare(b.task));

  if (!rows.length) {
    return <div className="py-8 text-center text-xs text-muted-foreground">Chưa có lượt nào có điểm đo được.</div>;
  }

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between text-[11px] text-muted-foreground px-1">
        <span>Bài PLE</span>
        <div className="flex items-center gap-12 font-mono tabular-nums">
          <span>0.0</span>
          <span>0.5</span>
          <span>1.0</span>
        </div>
      </div>
      <div className="divide-y divide-border/60">
        {rows.map((row) => (
          <div key={row.task} className="grid grid-cols-[minmax(120px,180px)_minmax(0,1fr)_52px] items-center gap-3 py-2.5">
            <a
              href={`#/so?bai=${encodeURIComponent(row.task)}`}
              className="font-mono text-xs font-medium text-foreground hover:text-blue-500 truncate no-underline"
              title={row.task}
            >
              {row.task}
            </a>
            <div className="relative h-6 flex items-center">
              <div className="absolute inset-x-0 h-1 rounded-full bg-muted" />
              <div className="absolute left-1/2 top-1 bottom-1 w-px bg-border" />
              {row.runs.map((r) => {
                const pct = Math.max(0, Math.min(100, (r.score as number) * 100));
                const isBest = r.score === row.best;
                return (
                  <a
                    key={r.id}
                    href={runHref(r)}
                    title={`${row.task} · ${runName(r)} (${r.harness}): ${fmtScore(r.score)}${isNum(r.usd) ? ` · ${fmtUsd(r.usd)}` : ''}`}
                    style={{ left: `${pct}%` }}
                    className={cn(
                      'absolute -translate-x-1/2 rounded-full transition-transform hover:scale-125 ring-2 ring-card',
                      isBest ? 'h-3.5 w-3.5 bg-blue-500 z-10' : 'h-2.5 w-2.5 bg-blue-400/65',
                    )}
                  />
                );
              })}
            </div>
            <span className="text-right font-mono text-xs font-semibold tabular-nums">{fmtScore(row.best)}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

export function CostScoreScatter({ runs }: { runs: RunSummary[] }) {
  const pts = runs.filter((r) => r.route === 'api' && isNum(r.usd) && isNum(r.score));
  if (!pts.length) {
    return <div className="py-8 text-center text-xs text-muted-foreground">Chưa có lượt API có đủ tiền & điểm.</div>;
  }
  const maxUsd = Math.max(...pts.map((r) => r.usd as number), 1) * 1.1;
  const W = 460;
  const H = 200;
  const pad = { t: 16, r: 18, b: 28, l: 38 };
  const iw = W - pad.l - pad.r;
  const ih = H - pad.t - pad.b;

  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full h-auto overflow-visible">
      {[0, 0.5, 1].map((v) => {
        const y = pad.t + ih * (1 - v);
        return (
          <g key={v}>
            <line x1={pad.l} x2={W - pad.r} y1={y} y2={y} stroke="var(--border)" strokeDasharray={v === 0.5 ? '3 3' : undefined} />
            <text x={pad.l - 8} y={y + 4} textAnchor="end" className="fill-muted-foreground text-[10px] font-mono">
              {v.toFixed(1)}
            </text>
          </g>
        );
      })}
      {[0, maxUsd / 2, maxUsd].map((v, i) => {
        const x = pad.l + (v / maxUsd) * iw;
        return (
          <text key={i} x={x} y={H - 6} textAnchor="middle" className="fill-muted-foreground text-[10px] font-mono">
            ${v.toFixed(1)}
          </text>
        );
      })}
      {pts.map((r) => {
        const x = pad.l + ((r.usd as number) / maxUsd) * iw;
        const y = pad.t + (1 - (r.score as number)) * ih;
        return (
          <a key={r.id} href={runHref(r)}>
            <g className="cursor-pointer group">
              <circle
                cx={x}
                cy={y}
                r={5.5}
                className="fill-blue-500/85 stroke-card stroke-2 transition-all group-hover:fill-blue-400"
              />
              <title>{`${r.task} · ${runName(r)} (${r.harness})\nĐiểm: ${fmtScore(r.score)} | Tiền: ${fmtUsd(r.usd)}`}</title>
            </g>
          </a>
        );
      })}
    </svg>
  );
}

export function ToolStackBar({ kinds, total }: { kinds: Record<string, number> | null; total: number | null }) {
  if (!kinds || !total) return <span className="text-xs text-muted-foreground">—</span>;
  const order = ['read', 'run', 'write', 'calc', 'other'];
  return (
    <div className="flex h-2 w-full overflow-hidden rounded-full bg-muted gap-0.5">
      {order.map((k) => {
        const n = kinds[k] || 0;
        if (!n) return null;
        const pct = (n / total) * 100;
        return (
          <div
            key={k}
            title={`${KIND_META[k]?.label || k}: ${n}`}
            style={{ width: `${pct}%`, backgroundColor: KIND_META[k]?.color || '#71717a' }}
            className="h-full min-w-[2px]"
          />
        );
      })}
    </div>
  );
}

export function CallTimeline({
  calls,
  selectedIdx,
  onSelect,
  markers,
}: {
  calls: ModelCall[];
  selectedIdx: number;
  onSelect: (idx: number) => void;
  markers?: { i: number; kind: string; label: string }[] | Record<string, string[]>;
}) {
  const maxSecs = Math.max(...calls.map((c) => c.secs || 0), 1);
  const markerMap = new Map<number, string[]>();
  if (Array.isArray(markers)) {
    for (const m of markers) {
      const arr = markerMap.get(m.i) || [];
      arr.push(m.kind);
      markerMap.set(m.i, arr);
    }
  } else if (markers) {
    for (const [k, vals] of Object.entries(markers)) {
      markerMap.set(Number(k), vals || []);
    }
  }
  return (
    <div className="space-y-2">
      <div className="flex items-end gap-1 h-22 w-full overflow-x-auto pb-1">
        {calls.map((c, idx) => {
          const hPct = Math.max(10, Math.round(((c.secs || 0) / maxSecs) * 100));
          const sel = idx === selectedIdx;
          const m = markerMap.get(c.i) || [];
          const hasErr = Boolean(
            c.verdict?.status === 'issue' || c.error || c.blocked || (c.status && c.status >= 400) || m.includes('error'),
          );
          const isWarn = c.verdict?.status === 'warn' || m.includes('slow') || m.includes('cost') || m.includes('cache');
          return (
            <button
              key={c.i}
              type="button"
              onClick={() => onSelect(idx)}
              title={`Step #${c.i} · ${c.verdict?.label || ''} · ${fmtSecs(c.secs)} · ${fmtUsd(c.usd)} · ${c.tools.length} tool`}
              className={cn(
                'group relative flex-1 min-w-[10px] max-w-[26px] h-full flex items-end rounded-sm cursor-pointer transition-opacity',
                sel ? 'bg-blue-500/18 ring-1 ring-blue-500' : 'hover:bg-accent',
              )}
            >
              <span
                style={{ height: `${hPct}%` }}
                className={cn(
                  'w-full rounded-t-sm transition-all',
                  hasErr
                    ? 'bg-red-500'
                    : sel
                      ? 'bg-blue-500'
                      : isWarn
                        ? 'bg-amber-500/85'
                        : 'bg-emerald-500/55 group-hover:bg-emerald-500/80',
                )}
              />
            </button>
          );
        })}
      </div>
      <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-muted-foreground">
        <span>{calls.length} bước · Chiều cao = thời lượng (max {fmtSecs(maxSecs)})</span>
        <div className="flex items-center gap-3">
          <span className="inline-flex items-center gap-1"><i className="h-2 w-2 rounded-xs bg-emerald-500/75" /> Đúng</span>
          <span className="inline-flex items-center gap-1"><i className="h-2 w-2 rounded-xs bg-amber-500" /> Cần chú ý</span>
          <span className="inline-flex items-center gap-1"><i className="h-2 w-2 rounded-xs bg-red-500" /> Có vấn đề</span>
          <span className="inline-flex items-center gap-1"><i className="h-2 w-2 rounded-xs bg-blue-500" /> Đang chọn</span>
        </div>
      </div>
    </div>
  );
}
