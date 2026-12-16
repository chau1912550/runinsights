import React, { useEffect, useMemo, useState } from 'react';
import { Copy, FileText, GitCompareArrows, Layers, ShieldAlert, Table2, Wrench } from 'lucide-react';
import type { CompareData, OverviewData, RunSummary } from '../types';
import { apiGet, fmtDate, fmtMin, fmtNum, fmtPct, fmtScore, fmtUsd, isNum, runHref, runName, runShort } from '../lib/api';
import { Badge, Button, Card, CardHeader, EmptyState, Tabs, cn } from '../components/ui';
import { TopSuggestionsBar } from '../components/TopSuggestionsBar';
import { TaskQuickViewModal } from '../components/TaskSpecWorkbench';
import { ConfidenceButton, IntegrityAuditDrawer, type AuditTarget } from '../components/IntegrityAuditDrawer';

const MAX = 5;

export function ComparePage({
  data,
  query,
  onToast,
}: {
  data: OverviewData;
  query: URLSearchParams;
  onToast: (m: string) => void;
}) {
  const [tab, setTab] = useState<'metrics' | 'config' | 'grader' | 'tools'>('metrics');
  const [cmp, setCmp] = useState<CompareData | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [quickOpen, setQuickOpen] = useState(false);
  const [auditTarget, setAuditTarget] = useState<AuditTarget | null>(null);

  const hermesRuns = useMemo(() => data.runs.filter((r) => r.family === 'hermes'), [data.runs]);
  const catalog = useMemo(() => {
    if (data.tasks?.length) return data.tasks;
    return [...new Set(data.runs.map((r) => r.task))].sort().map((id) => ({
      id,
      group: null,
      grading: null,
      field: null,
      label: null,
      label_vi: 'chưa có',
      role: 'unknown' as const,
      role_vi: 'chưa phân loại',
      role_source: null,
      hermes_count: hermesRuns.filter((r) => r.task === id).length,
      best_hermes_score: null,
      latest_hermes_date: null,
      has_live: false,
    }));
  }, [data, hermesRuns]);

  const withHermes = useMemo(
    () =>
      catalog
        .filter((t) => hermesRuns.some((r) => r.task === t.id))
        .sort((a, b) => {
          const ca = hermesRuns.filter((r) => r.task === a.id).length;
          const cb = hermesRuns.filter((r) => r.task === b.id).length;
          return cb - ca || a.id.localeCompare(b.id);
        }),
    [catalog, hermesRuns],
  );
  const noHermes = useMemo(
    () => catalog.filter((t) => !hermesRuns.some((r) => r.task === t.id)).sort((a, b) => a.id.localeCompare(b.id)),
    [catalog, hermesRuns],
  );

  const qBai = query.get('bai') || '';
  const preferred = withHermes.find((t) => hermesRuns.filter((r) => r.task === t.id).length >= 2) || withHermes[0] || catalog[0];
  const task = catalog.some((t) => t.id === qBai) ? qBai : preferred?.id || '';
  const taskInfo = catalog.find((t) => t.id === task);

  const allHermes = useMemo(
    () => hermesRuns.filter((r) => r.task === task).sort((a, b) => a.date.localeCompare(b.date)),
    [hermesRuns, task],
  );

  const selectedIds = useMemo(() => {
    const raw = (query.get('luot') || '')
      .split('|')
      .map((s) => {
        try {
          return decodeURIComponent(s);
        } catch {
          return s;
        }
      })
      .filter((id) => allHermes.some((r) => r.id === id));
    if (raw.length) return raw.slice(0, MAX);
    return allHermes.slice(-MAX).map((r) => r.id);
  }, [query, allHermes]);

  const go = (t: string, ids?: string[]) => {
    location.hash = `#/so?bai=${encodeURIComponent(t)}${ids && ids.length ? `&luot=${ids.map(encodeURIComponent).join('|')}` : ''}`;
  };

  useEffect(() => {
    if (!selectedIds.length) {
      setCmp(null);
      return;
    }
    let alive = true;
    setErr(null);
    apiGet<CompareData>(`/api/compare?ids=${encodeURIComponent(selectedIds.join('|'))}`)
      .then((d) => alive && setCmp(d))
      .catch((e) => alive && setErr(e.message));
    return () => {
      alive = false;
    };
  }, [selectedIds.join('|')]);

  const runs = useMemo(() => (cmp?.runs || []).slice().sort((a, b) => a.date.localeCompare(b.date)), [cmp]);
  const bestOf = (get: (r: RunSummary) => number | null | undefined, low: boolean) => {
    const vals = runs.map(get).filter(isNum);
    return vals.length > 1 && new Set(vals).size > 1 ? (low ? Math.min(...vals) : Math.max(...vals)) : null;
  };

  const metricRows: { label: string; show: (r: RunSummary) => string; sub?: (r: RunSummary) => string; val?: (r: RunSummary) => number | null | undefined; low?: boolean }[] = [
    { label: 'Điểm', show: (r) => fmtScore(r.score), val: (r) => r.score, low: false },
    { label: 'Chi phí API', show: (r) => fmtUsd(r.usd), sub: (r) => (isNum(r.cap) ? `trần $${r.cap}` : ''), val: (r) => r.usd, low: true },
    { label: 'Thời gian', show: (r) => fmtMin(r.minutes), sub: (r) => (isNum(r.model_min) ? `model ${fmtMin(r.model_min)}` : ''), val: (r) => r.minutes, low: true },
    { label: 'Lời gọi model', show: (r) => fmtNum(r.model_calls), sub: (r) => (isNum(r.convs) ? `${r.convs} vòng` : ''), val: (r) => r.model_calls, low: true },
    { label: 'Lần gọi tool', show: (r) => fmtNum(r.tool_calls), val: (r) => r.tool_calls, low: true },
    { label: 'Calculator (thư viện)', show: (r) => (isNum(r.calc) ? `${r.calc} lần` : '—'), sub: (r) => (isNum(r.calc_formula) ? `${r.calc_formula} bước công thức` : '') },
    { label: 'Cache share', show: (r) => fmtPct(r.cache_share, 1), val: (r) => r.cache_share, low: false },
    { label: 'Variant / Model', show: (r) => r.variant || r.harness, sub: (r) => r.model },
    { label: 'Điểm mất', show: (r) => r.lost || '—' },
  ];

  const copyMd = () => {
    const header = `| Chỉ số | ${runs.map((r) => `${runName(r)} (${r.harness})`).join(' | ')} |`;
    const sep = `|---|${runs.map(() => '--:').join('|')}|`;
    const lines = metricRows.map((row) => `| ${row.label} | ${runs.map((r) => row.show(r)).join(' | ')} |`);
    navigator.clipboard?.writeText(`### ${task}\n\n${header}\n${sep}\n${lines.join('\n')}\n`).then(() => onToast('Đã chép bảng Markdown'));
  };

  const envKeys = useMemo(() => {
    const set = new Set<string>(['TEAM_SKILLS', 'TEAM_PROMPT', 'TEAM_PLUGINS', 'TEAM_ENGTOOLS', 'TEAM_AUDITS']);
    for (const r of runs) Object.keys(r.config?.env || {}).forEach((k) => set.add(k));
    return [...set];
  }, [runs]);

  const toolNames = useMemo(() => {
    const set = new Set<string>();
    for (const r of runs) Object.keys(r.tools || {}).forEach((t) => set.add(t));
    return [...set].sort((a, b) => Math.max(...runs.map((r) => r.tools?.[b] || 0)) - Math.max(...runs.map((r) => r.tools?.[a] || 0)));
  }, [runs]);

  return (
    <div className="space-y-4">
      {/* Header + 29-Task Selector + Hermes Run Pills */}
      <div className="flex flex-col gap-3 rounded-xl border border-border bg-card p-4 shadow-xs">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2 min-w-0">
            <GitCompareArrows className="h-4.5 w-4.5 text-blue-500 shrink-0" />
            <h1 className="text-base font-semibold tracking-tight">So sánh lượt Hermes</h1>
            {taskInfo?.group && <Badge tone="mono">Nhóm {taskInfo.group}</Badge>}
            {taskInfo?.role_vi && taskInfo.role_vi !== 'chưa phân loại' && <Badge tone="outline">{taskInfo.role_vi}</Badge>}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <select
              aria-label="Chọn bài PLE"
              value={task}
              onChange={(e) => go(e.target.value)}
              className="h-9 min-w-[260px] max-w-full rounded-lg border border-border bg-muted/50 px-3 text-xs font-mono text-foreground outline-none focus:border-blue-500"
            >
              {withHermes.length > 0 && (
                <optgroup label={`Đã có lượt Hermes (${withHermes.length} bài)`}>
                  {withHermes.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.id} ({hermesRuns.filter((r) => r.task === t.id).length} lượt)
                    </option>
                  ))}
                </optgroup>
              )}
              {noHermes.length > 0 && (
                <optgroup label={`Chưa chạy Hermes (${noHermes.length} bài)`}>
                  {noHermes.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.id} (0 lượt)
                    </option>
                  ))}
                </optgroup>
              )}
            </select>
            {task && (
              <Button size="sm" variant="secondary" onClick={() => setQuickOpen(true)} title="Xem nhanh đề bài & tệp đầu vào">
                <FileText className="h-3.5 w-3.5" /> Xem đề bài
              </Button>
            )}
          </div>
        </div>

        {/* Hermes-only selectable run pills */}
        <div className="flex flex-wrap items-center gap-2 pt-2 border-t border-border/70">
          <span className="text-[11.5px] font-medium text-muted-foreground mr-1">Lượt Hermes (tối đa {MAX}):</span>
          {!allHermes.length ? (
            <span className="text-xs text-muted-foreground">Bài này chưa có lượt chạy Hermes nào.</span>
          ) : (
            allHermes.map((r) => {
              const on = selectedIds.includes(r.id);
              const disabled = (!on && selectedIds.length >= MAX) || (on && selectedIds.length === 1);
              return (
                <button
                  key={r.id}
                  type="button"
                  disabled={disabled}
                  onClick={() =>
                    go(
                      task,
                      on
                        ? selectedIds.filter((x) => x !== r.id)
                        : allHermes.filter((x) => selectedIds.includes(x.id) || x.id === r.id).map((x) => x.id),
                    )
                  }
                  className={cn(
                    'inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-xs font-medium transition-colors cursor-pointer disabled:opacity-45 disabled:cursor-not-allowed',
                    on
                      ? 'border-blue-500/50 bg-blue-500/12 text-foreground'
                      : 'border-border bg-muted/40 text-muted-foreground hover:text-foreground',
                  )}
                >
                  <span className="font-mono font-semibold">{runShort(r)}</span>
                  <span>{r.harness.replace(/^hermes-/, '')}</span>
                  <span className="font-mono tabular-nums text-blue-600 dark:text-blue-400">{fmtScore(r.score)}</span>
                </button>
              );
            })
          )}
        </div>
      </div>

      {!allHermes.length ? (
        <EmptyState
          icon={<GitCompareArrows className="h-5 w-5" />}
          title={`Bài ${task} chưa có lượt chạy Hermes`}
          desc="Màn hình này chỉ so sánh các lượt của harness Hermes (không hiển thị agy hay cc)."
          action={
            <a href="#/bai" className="no-underline">
              <Button variant="secondary" size="sm">Xem bảng 29 bài PLE</Button>
            </a>
          }
        />
      ) : err ? (
        <EmptyState title="Lỗi tải dữ liệu so sánh" desc={err} />
      ) : !cmp ? (
        <div className="h-40 animate-pulse rounded-xl bg-muted" />
      ) : (
        <>
          <Card>
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border px-4 py-3">
              <Tabs
                value={tab}
                onChange={setTab}
                items={[
                  { id: 'metrics', label: 'Bảng chỉ số', icon: <Table2 className="h-3.5 w-3.5" /> },
                  { id: 'config', label: 'Diff cấu hình', icon: <Layers className="h-3.5 w-3.5" /> },
                  { id: 'grader', label: 'Điểm mất chung/riêng', icon: <ShieldAlert className="h-3.5 w-3.5" /> },
                  { id: 'tools', label: 'So Tool', count: toolNames.length, icon: <Wrench className="h-3.5 w-3.5" /> },
                ]}
              />
              {tab === 'metrics' && (
                <Button size="sm" variant="secondary" onClick={copyMd}>
                  <Copy className="h-3.5 w-3.5" /> Markdown
                </Button>
              )}
            </div>

            {tab === 'metrics' && (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-[13px] border-collapse">
                  <thead>
                    <tr className="border-b border-border bg-muted/40 text-xs">
                      <th className="py-2.5 pl-4 pr-3 font-medium text-muted-foreground min-w-[160px]">Chỉ số</th>
                      {runs.map((r) => (
                        <th key={r.id} className="py-2.5 px-3 min-w-[160px]">
                          <a href={runHref(r)} className="font-semibold text-foreground hover:text-blue-500 no-underline">{runName(r)}</a>
                          <div className="text-[11px] font-normal text-muted-foreground">{r.harness} · {fmtDate(r.date)}</div>
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border/70">
                    <tr className="hover:bg-accent/40">
                      <td className="py-2.5 pl-4 pr-3 text-xs font-medium text-muted-foreground">Confidence (Hợp lệ)</td>
                      {runs.map((r) => (
                        <td key={r.id} className="py-2.5 px-3">
                          <ConfidenceButton
                            compact
                            integrity={r.integrity}
                            onClick={() =>
                              setAuditTarget({ kind: 'run', id: r.id, label: `${r.task} · ${runName(r)} (${r.harness})` })
                            }
                          />
                        </td>
                      ))}
                    </tr>
                    {metricRows.map((row) => {
                      const b = row.val ? bestOf(row.val, Boolean(row.low)) : null;
                      return (
                        <tr key={row.label} className="hover:bg-accent/40">
                          <th className="py-2.5 pl-4 pr-3 font-medium text-muted-foreground text-xs">{row.label}</th>
                          {runs.map((r) => {
                            const isBest = row.val && b !== null && row.val(r) === b;
                            return (
                              <td key={r.id} className={cn('py-2.5 px-3', isBest && 'bg-blue-500/8 font-semibold text-foreground')}>
                                <div className="font-mono tabular-nums text-xs">{row.show(r)}</div>
                                {row.sub && row.sub(r) && <div className="text-[11px] font-normal text-muted-foreground">{row.sub(r)}</div>}
                              </td>
                            );
                          })}
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}

            {tab === 'config' && (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs border-collapse">
                  <thead>
                    <tr className="border-b border-border bg-muted/40">
                      <th className="py-2.5 pl-4 pr-3 font-medium text-muted-foreground">Cấu hình</th>
                      {runs.map((r) => (
                        <th key={r.id} className="py-2.5 px-3 font-semibold">{runName(r)}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border/70">
                    {envKeys.map((k) => {
                      const vals = runs.map((r) => r.config?.env?.[k] ?? '(mặc định)');
                      const differs = new Set(vals).size > 1;
                      return (
                        <tr key={k} className={cn(differs && 'bg-blue-500/5')}>
                          <th className="py-2.5 pl-4 pr-3 font-mono font-medium text-muted-foreground">{k}</th>
                          {vals.map((v, i) => (
                            <td key={runs[i].id} className="py-2.5 px-3 font-mono">
                              <span className={cn(differs && i > 0 && v !== vals[0] && 'font-semibold text-blue-600 dark:text-blue-400')}>{String(v)}</span>
                            </td>
                          ))}
                        </tr>
                      );
                    })}
                    <tr>
                      <th className="py-2.5 pl-4 pr-3 font-medium text-muted-foreground">Note mở (skill_view)</th>
                      {runs.map((r) => (
                        <td key={r.id} className="py-2.5 px-3 font-mono text-[11.5px]">
                          {r.config?.notes_opened?.length ? r.config.notes_opened.join(', ') : <span className="text-muted-foreground">0 note</span>}
                        </td>
                      ))}
                    </tr>
                    <tr>
                      <th className="py-2.5 pl-4 pr-3 font-medium text-muted-foreground">Hồ sơ áp dụng trước lượt</th>
                      {runs.map((r) => (
                        <td key={r.id} className="py-2.5 px-3 font-mono">
                          {r.config?.applied_profile?.id ? <Badge tone="primary">{r.config.applied_profile.id}</Badge> : <span className="text-muted-foreground">—</span>}
                        </td>
                      ))}
                    </tr>
                  </tbody>
                </table>
              </div>
            )}

            {tab === 'grader' && (
              <div className="p-5 space-y-4">
                {!cmp.common ? (
                  <EmptyState title="Chưa so được phần chấm" desc="Cần ≥ 2 lượt có cùng dạng tệp chấm và nằm trong grader-allow.json." />
                ) : cmp.common.kind === 'rubric' ? (
                  <div className="space-y-4">
                    <div>
                      <div className="mb-2 flex items-center gap-2 text-xs font-semibold">
                        <Badge tone="bad" dot>Mất chung ({cmp.common.all.length} tiêu chí · −{fmtNum(cmp.common.all_points, 1)}đ)</Badge>
                      </div>
                      <div className="space-y-1.5">
                        {cmp.common.all.map((x) => (
                          <div key={x.i} className="flex items-baseline gap-3 rounded-lg border border-border bg-muted/30 px-3 py-2 text-xs">
                            <span className="font-mono font-semibold text-red-500 shrink-0">−{x.w} (#{x.i})</span>
                            <span>{x.criterion || '(không có mô tả)'}</span>
                          </div>
                        ))}
                      </div>
                    </div>
                    <div className="grid gap-3 md:grid-cols-2">
                      {runs.map((r) => {
                        const own = cmp.common?.kind === 'rubric' ? cmp.common.own[r.id] || [] : [];
                        return (
                          <div key={r.id} className="rounded-lg border border-border p-3 space-y-2">
                            <div className="text-xs font-semibold">{runName(r)} · mất riêng {own.length} tiêu chí</div>
                            {!own.length ? (
                              <div className="text-xs text-muted-foreground">Không mất riêng tiêu chí nào.</div>
                            ) : (
                              own.map((x) => (
                                <div key={x.i} className="text-xs text-muted-foreground">
                                  <span className="font-mono text-foreground font-semibold mr-1.5">−{x.lost} (#{x.i})</span>
                                  {x.criterion}
                                </div>
                              ))
                            )}
                          </div>
                        );
                      })}
                    </div>
                  </div>
                ) : (
                  <div className="space-y-4">
                    <div className="overflow-x-auto rounded-lg border border-border">
                      <table className="w-full text-left text-xs border-collapse">
                        <thead>
                          <tr className="border-b border-border bg-muted/40">
                            <th className="py-2 px-3">Thành phần gói</th>
                            {runs.map((r) => (
                              <th key={r.id} className="py-2 px-3 text-right font-semibold">{runName(r)}</th>
                            ))}
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-border/60 font-mono tabular-nums">
                          {[
                            ['mean_p', (p: { mean_p: number | null }) => fmtScore(p.mean_p)],
                            ['hard_rate', (p: { hard_rate: number | null }) => fmtPct(p.hard_rate)],
                            ['objective_raw', (p: { objective_raw: number | null }) => fmtScore(p.objective_raw)],
                            ['wrong_rows', (p: { wrong_rows: number | null; rows_judged: number | null }) => `${fmtNum(p.wrong_rows)} / ${fmtNum(p.rows_judged)}`],
                            ['reward', (p: { reward: number | null }) => fmtScore(p.reward)],
                          ].map(([lbl, fn]) => (
                            <tr key={lbl as string}>
                              <th className="py-2 px-3 font-medium text-muted-foreground">{lbl as string}</th>
                              {runs.map((r) => {
                                const part = cmp.common?.kind === 'package' ? cmp.common.parts[r.id] : null;
                                return <td key={r.id} className="py-2 px-3 text-right">{part ? (fn as (x: never) => string)(part as never) : '—'}</td>;
                              })}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                    <div>
                      <div className="text-xs font-semibold mb-1.5">Phép kiểm lượt nào cũng trượt ({cmp.common.all.length})</div>
                      <div className="flex flex-wrap gap-1.5">
                        {cmp.common.all.length ? cmp.common.all.map((f) => <Badge key={f} tone="bad">{f}</Badge>) : <span className="text-xs text-muted-foreground">Không có</span>}
                      </div>
                    </div>
                  </div>
                )}
              </div>
            )}

            {tab === 'tools' && (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs border-collapse">
                  <thead>
                    <tr className="border-b border-border bg-muted/40">
                      <th className="py-2.5 pl-4 pr-3 font-medium text-muted-foreground">Tool</th>
                      {runs.map((r) => (
                        <th key={r.id} className="py-2.5 px-3 text-right font-semibold">{runName(r)}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border/60 font-mono tabular-nums">
                    {toolNames.map((name) => {
                      const mx = Math.max(...runs.map((r) => r.tools?.[name] || 0));
                      return (
                        <tr key={name} className="hover:bg-accent/40">
                          <td className="py-2 pl-4 pr-3 font-medium">{name}</td>
                          {runs.map((r) => {
                            const v = r.tools?.[name] || 0;
                            return (
                              <td key={r.id} className={cn('py-2 px-3 text-right', v === mx && v > 0 && 'font-bold text-blue-600 dark:text-blue-400')}>
                                {v}
                              </td>
                            );
                          })}
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </Card>

          <TopSuggestionsBar
            query={`task=${encodeURIComponent(task)}&runs=${encodeURIComponent(runs.map((r) => r.id).join('|'))}`}
            allHref={`#/goi-y?bai=${encodeURIComponent(task)}`}
            onToast={onToast}
          />
        </>
      )}

      <TaskQuickViewModal task={quickOpen && task ? task : null} onClose={() => setQuickOpen(false)} onToast={onToast} />
      <IntegrityAuditDrawer
        target={auditTarget}
        onClose={() => setAuditTarget(null)}
        onSelectTarget={setAuditTarget}
      />
    </div>
  );
}
