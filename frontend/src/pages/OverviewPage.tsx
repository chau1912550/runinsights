import React, { useEffect, useMemo, useState } from 'react';
import {
  Activity,
  Award,
  Coins,
  Cpu,
  Download,
  FileCheck2,
  Filter,
  Grid2x2,
  ListChecks,
  MessageSquare,
  Sparkles,
  Wrench,
} from 'lucide-react';
import type { LiveRun, OverviewData, RunSummary } from '../types';
import {
  apiGet,
  fmtDate,
  fmtMin,
  fmtNum,
  fmtScore,
  fmtUsd,
  isNum,
  KIND_META,
  kindOf,
  median,
  runHref,
  runName,
  runState,
  sum,
} from '../lib/api';
import { Badge, Button, Card, CardHeader, EmptyState, KpiCard, Tabs, cn } from '../components/ui';
import { CostScoreScatter, ScoreStripPlot, ToolStackBar } from '../components/Charts';
import { ConfidenceButton, IntegrityAuditDrawer, type AuditTarget } from '../components/IntegrityAuditDrawer';
import { IncidentBadges } from '../components/Incidents';

export function OverviewPage({ data, onToast }: { data: OverviewData; onToast: (m: string) => void }) {
  const [harness, setHarness] = useState<string>('@hermes');
  const [task, setTask] = useState<string>('');
  const [onlyOk, setOnlyOk] = useState<boolean>(true);
  const [onlyApi, setOnlyApi] = useState<boolean>(false);
  const [tab, setTab] = useState<'runs' | 'matrix' | 'tools' | 'notes'>('runs');
  const [picked, setPicked] = useState<string[]>([]);
  const [liveRuns, setLiveRuns] = useState<LiveRun[]>(data.live || []);
  const [auditTarget, setAuditTarget] = useState<AuditTarget | null>(null);

  useEffect(() => {
    setLiveRuns(data.live || []);
    const iv = window.setInterval(() => {
      apiGet<{ live: LiveRun[] }>('/api/live')
        .then((res) => setLiveRuns(res.live || []))
        .catch(() => {});
    }, 12000);
    return () => window.clearInterval(iv);
  }, [data.live]);

  const tasksList = useMemo(
    () =>
      data.tasks?.length
        ? data.tasks.map((t) => t.id).sort()
        : [...new Set(data.runs.map((r) => r.task))].sort(),
    [data],
  );
  const harnesses = useMemo(() => [...new Set(data.runs.map((r) => r.harness))].sort(), [data.runs]);

  const scoped = useMemo(
    () =>
      data.runs.filter((r) => {
        if (task && r.task !== task) return false;
        if (harness) {
          if (harness.startsWith('@')) {
            if (r.family !== harness.slice(1)) return false;
          } else if (r.harness !== harness) return false;
        }
        return true;
      }),
    [data.runs, task, harness],
  );

  const runs = useMemo(
    () => scoped.filter((r) => (!onlyOk || r.ok) && (!onlyApi || r.route === 'api')),
    [scoped, onlyOk, onlyApi],
  );

  const counted = useMemo(() => runs.filter((r) => r.counts && isNum(r.score)), [runs]);
  const bestRun = useMemo(
    () =>
      counted.reduce<RunSummary | null>(
        (a, b) => (!a || (b.score as number) > (a.score as number) ? b : a),
        null,
      ),
    [counted],
  );
  const meanBest = useMemo(() => {
    const map = new Map<string, number>();
    for (const r of counted) {
      const cur = map.get(r.task);
      if (cur === undefined || (r.score as number) > cur) map.set(r.task, r.score as number);
    }
    return map.size ? sum([...map.values()]) / map.size : null;
  }, [counted]);
  const apiRuns = useMemo(() => runs.filter((r) => r.route === 'api'), [runs]);

  const toolTotals = useMemo(() => {
    const m: Record<string, number> = {};
    for (const r of runs) {
      if (!r.tools) continue;
      for (const [k, v] of Object.entries(r.tools)) m[k] = (m[k] || 0) + v;
    }
    return Object.entries(m).sort((a, b) => b[1] - a[1]);
  }, [runs]);

  const matrix = useMemo(() => {
    const hs = [...new Set(runs.map((r) => r.harness))].sort();
    const ts = [...new Set(runs.map((r) => r.task))].sort();
    const cells = new Map<string, { best: number | null; count: number; run?: RunSummary }>();
    for (const r of runs) {
      const key = `${r.task}::${r.harness}`;
      const cur = cells.get(key) || { best: null, count: 0 };
      cur.count += 1;
      if (r.counts && isNum(r.score) && (cur.best === null || r.score > cur.best)) {
        cur.best = r.score;
        cur.run = r;
      }
      cells.set(key, cur);
    }
    return { hs, ts, cells };
  }, [runs]);

  const togglePick = (id: string) =>
    setPicked((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));

  const pickedRuns = runs.filter((r) => picked.includes(r.id));
  const pickedTasks = [...new Set(pickedRuns.map((r) => r.task))];
  const canCompare = pickedRuns.length >= 2 && pickedTasks.length === 1;

  const exportCsv = () => {
    const cols: (keyof RunSummary)[] = ['task', 'run', 'date', 'harness', 'model', 'score', 'status', 'usd', 'minutes', 'model_calls', 'tool_calls', 'variant', 'lost'];
    const esc = (v: unknown) => {
      const s = v == null ? '' : String(v);
      return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
    };
    const csv = [cols.join(','), ...runs.map((r) => cols.map((c) => esc(r[c])).join(','))].join('\n');
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob(['\ufeff' + csv], { type: 'text/csv' }));
    a.download = `run-insights-${new Date().toISOString().slice(0, 10)}.csv`;
    a.click();
    onToast(`Đã xuất ${runs.length} lượt ra CSV`);
  };

  return (
    <div className="space-y-5">
      {/* Live Run Banner */}
      {liveRuns.length > 0 && (
        <div className="rounded-xl border border-amber-500/30 bg-amber-500/8 px-4 py-3 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2.5 min-w-0">
            <span className="h-2.5 w-2.5 rounded-full bg-amber-500 animate-pulse shrink-0" />
            <div className="text-xs sm:text-[13px] min-w-0">
              <span className="font-semibold text-foreground">Đang chạy ({liveRuns.length}): </span>
              {liveRuns.slice(0, 2).map((lv, i) => (
                <a key={lv.id} href={runHref(lv)} className="text-foreground hover:text-blue-500 font-mono no-underline mr-3">
                  {i > 0 && '· '}
                  {lv.task} ({lv.harness}) · #{lv.current_call_i ?? 0} · {fmtUsd(lv.usd)}/{lv.cap ?? '?'}
                </a>
              ))}
            </div>
          </div>
          <Badge tone="warn" dot>Live 12s</Badge>
        </div>
      )}

      {/* Header + Inline Filter Bar */}
      <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">Tổng quan lượt chạy</h1>
          <p className="text-xs text-muted-foreground">
            {runs.length} lượt đang lọc · {new Set(runs.map((r) => r.task)).size} bài PLE
            {bestRun && (
              <>
                {' · Cao nhất: '}
                <a href={runHref(bestRun)} className="font-medium text-foreground hover:text-blue-500 no-underline">
                  {bestRun.task} {runName(bestRun)} ({fmtScore(bestRun.score)})
                </a>
              </>
            )}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label="Lọc bài"
            value={task}
            onChange={(e) => setTask(e.target.value)}
            className="h-8 rounded-lg border border-border bg-card px-2.5 text-xs text-foreground outline-none focus:border-blue-500"
          >
            <option value="">Tất cả ({tasksList.length} bài)</option>
            {tasksList.map((t) => (
              <option key={t} value={t}>{t}</option>
            ))}
          </select>

          <select
            aria-label="Lọc harness"
            value={harness}
            onChange={(e) => setHarness(e.target.value)}
            className="h-8 rounded-lg border border-border bg-card px-2.5 text-xs text-foreground outline-none focus:border-blue-500"
          >
            <option value="@hermes">Hermes (mặc định)</option>
            <option value="">Mọi harness</option>
            <option value="@agy">agy</option>
            <option value="@other">Khác</option>
            {harnesses.map((h) => (
              <option key={h} value={h}>{h}</option>
            ))}
          </select>

          <button
            type="button"
            onClick={() => setOnlyOk((v) => !v)}
            className={cn(
              'h-8 rounded-lg border px-2.5 text-xs font-medium transition-colors cursor-pointer',
              onlyOk ? 'border-blue-500/50 bg-blue-500/12 text-blue-600 dark:text-blue-400' : 'border-border bg-card text-muted-foreground',
            )}
          >
            Đo được
          </button>

          <button
            type="button"
            onClick={() => setOnlyApi((v) => !v)}
            className={cn(
              'h-8 rounded-lg border px-2.5 text-xs font-medium transition-colors cursor-pointer',
              onlyApi ? 'border-blue-500/50 bg-blue-500/12 text-blue-600 dark:text-blue-400' : 'border-border bg-card text-muted-foreground',
            )}
          >
            Có log API
          </button>

          {(task || harness !== '@hermes' || !onlyOk || onlyApi) && (
            <Button variant="ghost" size="sm" onClick={() => { setTask(''); setHarness('@hermes'); setOnlyOk(true); setOnlyApi(false); }}>
              <Filter className="h-3.5 w-3.5" /> Mặc định
            </Button>
          )}
        </div>
      </div>

      {/* 5 Tremor KPI Cards */}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
        <KpiCard
          label="Lượt đo được"
          value={fmtNum(scoped.filter((r) => r.ok).length)}
          sub={`trên ${scoped.length} lượt trong bộ lọc`}
          icon={<FileCheck2 className="h-4 w-4" />}
        />
        <KpiCard
          label="Điểm cao nhất"
          value={fmtScore(bestRun?.score)}
          meter={bestRun?.score}
          accent
          sub={bestRun ? `${bestRun.task} · ${runName(bestRun)}` : 'Chưa có'}
          icon={<Award className="h-4 w-4 text-blue-500" />}
        />
        <KpiCard
          label="TB điểm tốt nhất"
          value={fmtScore(meanBest)}
          meter={meanBest}
          sub={`${new Set(counted.map((r) => r.task)).size} bài có điểm`}
          icon={<Activity className="h-4 w-4" />}
        />
        <KpiCard
          label="Chi phí API"
          value={apiRuns.length ? fmtUsd(sum(apiRuns.map((r) => r.usd))) : '—'}
          sub={apiRuns.length ? `${apiRuns.length} lượt · TB ${fmtUsd(sum(apiRuns.map((r) => r.usd)) / apiRuns.length)}` : 'Không có log API'}
          icon={<Coins className="h-4 w-4" />}
        />
        <KpiCard
          label="Gọi model / lượt"
          value={fmtNum(median(apiRuns.map((r) => r.model_calls)))}
          sub={apiRuns.length ? `Trung vị · ${fmtNum(median(apiRuns.map((r) => r.tool_calls)))} tool` : 'Chỉ đo trên API'}
          icon={<Cpu className="h-4 w-4" />}
        />
      </div>

      {/* Headline Insight Pill */}
      {data.insights.headline && !task && (
        <div className="flex items-start gap-2.5 rounded-xl border border-blue-500/20 bg-blue-500/6 px-4 py-3 text-xs">
          <Sparkles className="h-4 w-4 text-blue-500 shrink-0 mt-0.5" />
          <div className="min-w-0">
            <span className="text-foreground">{data.insights.headline.text}</span>
            <span className="ml-2 text-muted-foreground">({data.insights.headline.source})</span>
          </div>
        </div>
      )}

      {/* Bento 2-Col Visuals: Score Strip + Cost vs Score */}
      <div className="grid gap-4 lg:grid-cols-12">
        <Card className="lg:col-span-7">
          <CardHeader title="Điểm theo bài" subtitle="Bấm chấm để mở chi tiết lượt" />
          <div className="p-4">
            <ScoreStripPlot runs={runs} />
          </div>
        </Card>
        <Card className="lg:col-span-5">
          <CardHeader title="Chi phí & Điểm" subtitle="Góc trên trái = điểm cao, tốn ít" />
          <div className="p-4">
            <CostScoreScatter runs={runs} />
          </div>
        </Card>
      </div>

      {/* Modular Tabbed Bottom Workspace */}
      <Card>
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border px-4 py-3">
          <Tabs
            value={tab}
            onChange={setTab}
            items={[
              { id: 'runs', label: 'Mọi lượt', count: runs.length, icon: <ListChecks className="h-3.5 w-3.5" /> },
              { id: 'matrix', label: 'Ma trận Bài × Cấu hình', count: matrix.ts.length, icon: <Grid2x2 className="h-3.5 w-3.5" /> },
              { id: 'tools', label: 'Top Tools', count: toolTotals.length, icon: <Wrench className="h-3.5 w-3.5" /> },
              { id: 'notes', label: 'Ghi chú sổ', count: data.insights.items.length, icon: <MessageSquare className="h-3.5 w-3.5" /> },
            ]}
          />
          <div className="flex items-center gap-2">
            {picked.length > 0 && (
              <Button
                size="sm"
                variant="primary"
                disabled={!canCompare}
                title={canCompare ? undefined : 'Chọn ≥ 2 lượt của cùng 1 bài'}
                onClick={() =>
                  (location.hash = `#/so?bai=${encodeURIComponent(pickedTasks[0])}&luot=${pickedRuns.map((r) => encodeURIComponent(r.id)).join('|')}`)
                }
              >
                So {picked.length} lượt
              </Button>
            )}
            {tab === 'runs' && (
              <Button size="sm" variant="secondary" onClick={exportCsv}>
                <Download className="h-3.5 w-3.5" /> CSV
              </Button>
            )}
          </div>
        </div>

        {tab === 'runs' && (
          <div className="overflow-x-auto">
            {!runs.length ? (
              <div className="p-6">
                <EmptyState title="Không có lượt nào khớp bộ lọc" />
              </div>
            ) : (
              <table className="w-full text-left text-[13px] border-collapse">
                <thead>
                  <tr className="border-b border-border bg-muted/40 text-[11.5px] font-medium text-muted-foreground">
                    <th className="w-9 py-2.5 pl-4"></th>
                    <th className="py-2.5 px-3">Bài & Lượt</th>
                    <th className="py-2.5 px-3">Harness</th>
                    <th className="py-2.5 px-3">Điểm & Phần chấm</th>
                    <th className="py-2.5 px-3">Confidence</th>
                    <th className="py-2.5 px-3 text-right">Tiền</th>
                    <th className="py-2.5 px-3 text-right">Thời gian</th>
                    <th className="py-2.5 px-3 text-right">Model</th>
                    <th className="py-2.5 pr-4 pl-3 min-w-[140px]">Tools</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border/70">
                  {runs.map((r) => {
                    const st = runState(r);
                    return (
                      <tr key={r.id} className="hover:bg-accent/50 transition-colors">
                        <td className="py-2.5 pl-4">
                          <input
                            type="checkbox"
                            checked={picked.includes(r.id)}
                            onChange={() => togglePick(r.id)}
                            aria-label={`Chọn ${r.task} ${runName(r)}`}
                            className="h-3.5 w-3.5 accent-blue-600 cursor-pointer"
                          />
                        </td>
                        <td className="py-2.5 px-3">
                          <a href={runHref(r)} className="font-mono text-xs font-semibold text-foreground hover:text-blue-500 no-underline">
                            {r.task}
                          </a>
                          <div className="text-[11.5px] text-muted-foreground">
                            {runName(r)} · {fmtDate(r.date)}
                          </div>
                        </td>
                        <td className="py-2.5 px-3">
                          <Badge tone="mono">{r.harness}</Badge>
                          {r.variant && <div className="mt-0.5 font-mono text-[11px] text-muted-foreground truncate max-w-[200px]">{r.variant}</div>}
                        </td>
                        <td className="py-2.5 px-3">
                          <div className="flex items-center gap-2">
                            <span className="font-mono font-semibold tabular-nums">{fmtScore(r.score)}</span>
                            {st.tone !== 'good' && <Badge tone={st.tone === 'muted' ? 'default' : st.tone} dot>{st.label}</Badge>}
                          </div>
                          <div className="text-[11.5px] text-muted-foreground truncate max-w-[260px]" title={r.lost}>{r.lost}</div>
                          <IncidentBadges items={(r.incidents || []).filter((x) => x.title !== st.label)} />
                        </td>
                        <td className="py-2.5 px-3">
                          <ConfidenceButton
                            compact
                            integrity={r.integrity}
                            onClick={() =>
                              setAuditTarget({ kind: 'run', id: r.id, label: `${r.task} · ${runName(r)} (${r.harness})` })
                            }
                          />
                        </td>
                        <td className="py-2.5 px-3 text-right font-mono tabular-nums text-xs">{fmtUsd(r.usd)}</td>
                        <td className="py-2.5 px-3 text-right font-mono tabular-nums text-xs">{fmtMin(r.minutes)}</td>
                        <td className="py-2.5 px-3 text-right font-mono tabular-nums text-xs">{fmtNum(r.model_calls)}</td>
                        <td className="py-2.5 pr-4 pl-3">
                          <div className="flex items-center gap-2">
                            <span className="font-mono text-xs tabular-nums w-8 text-right">{fmtNum(r.tool_calls)}</span>
                            <ToolStackBar kinds={r.kinds} total={r.tool_calls} />
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            )}
          </div>
        )}

        {tab === 'matrix' && (
          <div className="overflow-x-auto">
            {!matrix.ts.length ? (
              <div className="p-6"><EmptyState title="Chưa có dữ liệu ma trận" /></div>
            ) : (
              <table className="w-full text-left text-xs border-collapse">
                <thead>
                  <tr className="border-b border-border bg-muted/40 text-muted-foreground">
                    <th className="py-2.5 pl-4 pr-3 font-medium">Bài PLE</th>
                    {matrix.hs.map((h) => (
                      <th key={h} className="py-2.5 px-3 font-mono font-medium text-right">{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-border/70">
                  {matrix.ts.map((t) => (
                    <tr key={t} className="hover:bg-accent/40">
                      <td className="py-2.5 pl-4 pr-3 font-mono font-medium">
                        <a href={`#/so?bai=${encodeURIComponent(t)}`} className="text-foreground hover:text-blue-500 no-underline">{t}</a>
                      </td>
                      {matrix.hs.map((h) => {
                        const cell = matrix.cells.get(`${t}::${h}`);
                        if (!cell) return <td key={h} className="py-2.5 px-3 text-right text-muted-foreground/50">—</td>;
                        const alpha = isNum(cell.best) ? Math.round(cell.best * 28) : 0;
                        return (
                          <td
                            key={h}
                            style={alpha ? { backgroundColor: `rgba(59, 130, 246, ${alpha / 100})` } : undefined}
                            className="py-2.5 px-3 text-right font-mono tabular-nums"
                          >
                            {cell.run ? (
                              <a href={runHref(cell.run)} className="font-semibold text-foreground hover:underline no-underline">
                                {fmtScore(cell.best)}
                              </a>
                            ) : (
                              <span>—</span>
                            )}
                            <span className="ml-1 text-[10.5px] text-muted-foreground">({cell.count})</span>
                          </td>
                        );
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        )}

        {tab === 'tools' && (
          <div className="p-5 space-y-2.5">
            {!toolTotals.length ? (
              <EmptyState title="Không có nhật ký tool" />
            ) : (
              toolTotals.slice(0, 14).map(([name, count]) => {
                const pct = (count / toolTotals[0][1]) * 100;
                const k = kindOf(name);
                return (
                  <div key={name} className="grid grid-cols-[140px_minmax(0,1fr)_52px] items-center gap-3 text-xs">
                    <span className="font-mono font-medium truncate">{name}</span>
                    <div className="h-2.5 overflow-hidden rounded-full bg-muted">
                      <div style={{ width: `${pct}%`, backgroundColor: KIND_META[k]?.color || '#3b82f6' }} className="h-full rounded-full" />
                    </div>
                    <span className="text-right font-mono font-semibold tabular-nums">{fmtNum(count)}</span>
                  </div>
                );
              })
            )}
          </div>
        )}

        {tab === 'notes' && (
          <div className="p-4 grid gap-2.5 md:grid-cols-2">
            {data.insights.items.map((it, i) => (
              <div key={i} className="rounded-lg border border-border bg-muted/30 p-3.5 space-y-1">
                <div className="flex items-center justify-between gap-2">
                  <Badge tone="mono">{it.task}</Badge>
                  {it.source && <span className="text-[11px] text-muted-foreground truncate">{it.source}</span>}
                </div>
                <p className="text-xs text-foreground leading-relaxed">{it.text}</p>
                {it.meaning && <p className="text-[11.5px] text-muted-foreground">{it.meaning}</p>}
              </div>
            ))}
          </div>
        )}
      </Card>

      <IntegrityAuditDrawer
        target={auditTarget}
        onClose={() => setAuditTarget(null)}
        onSelectTarget={setAuditTarget}
      />
    </div>
  );
}
