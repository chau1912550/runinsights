import React, { useMemo, useState } from 'react';
import { ChevronDown, ChevronRight, FileText, FolderKanban, GitCompareArrows, Search, ExternalLink } from 'lucide-react';
import type { OverviewData, RunSummary } from '../types';
import { fmtDate, fmtMin, fmtNum, fmtScore, fmtUsd, foldVi, isNum, runHref, runName, runState } from '../lib/api';
import { Badge, Button, Card, EmptyState, cn } from '../components/ui';
import { TaskQuickViewModal } from '../components/TaskSpecWorkbench';
import { ConfidenceButton, IntegrityAuditDrawer, type AuditTarget } from '../components/IntegrityAuditDrawer';

export function TasksPage({ data, onToast }: { data: OverviewData; onToast?: (m: string) => void }) {
  const [q, setQ] = useState('');
  const [status, setStatus] = useState<'all' | 'ran' | 'unrun'>('all');
  const [role, setRole] = useState<string>('');
  const [group, setGroup] = useState<string>('');
  const [openSet, setOpenSet] = useState<Record<string, boolean>>({});
  const [initDone, setInitDone] = useState(false);
  const [quickTask, setQuickTask] = useState<string | null>(null);
  const [auditTarget, setAuditTarget] = useState<AuditTarget | null>(null);

  const hermesRuns = useMemo(() => data.runs.filter((r) => r.family === 'hermes'), [data.runs]);

  const rows = useMemo(() => {
    const byTask = new Map<string, RunSummary[]>();
    for (const r of hermesRuns) {
      const arr = byTask.get(r.task) || [];
      arr.push(r);
      byTask.set(r.task, arr);
    }
    for (const arr of byTask.values()) {
      arr.sort((a, b) => b.date.localeCompare(a.date) || (b.run || 0) - (a.run || 0));
    }

    const base =
      data.tasks && data.tasks.length
        ? data.tasks
        : [...new Set(data.runs.map((r) => r.task))].sort().map((id) => ({
            id,
            group: null,
            grading: null,
            field: null,
            label: null,
            label_vi: 'chưa có',
            role: 'unknown' as const,
            role_vi: 'chưa phân loại',
            role_source: null,
            hermes_count: 0,
            best_hermes_score: null,
            latest_hermes_date: null,
            has_live: false,
            integrity: undefined,
          }));

    return base
      .map((t) => {
        const rs = byTask.get(t.id) || [];
        const counted = rs.filter((r) => r.counts && isNum(r.score));
        const bestRun = counted.reduce<RunSummary | null>((a, b) => (!a || (b.score as number) > (a.score as number) ? b : a), null);
        return {
          ...t,
          runs: rs,
          bestRun,
          bestScore: bestRun?.score ?? null,
          latestDate: rs[0]?.date || '',
          hasLive: rs.some((r) => r.live),
        };
      })
      .sort((a, b) => {
        const ha = a.runs.length > 0 ? 1 : 0;
        const hb = b.runs.length > 0 ? 1 : 0;
        if (ha !== hb) return hb - ha;
        if (ha) return b.latestDate.localeCompare(a.latestDate) || b.runs.length - a.runs.length;
        return (a.group || 'Z').localeCompare(b.group || 'Z') || a.id.localeCompare(b.id);
      });
  }, [data, hermesRuns]);

  // Expand tasks that have Hermes runs by default once
  if (!initDone && rows.length > 0) {
    const initial: Record<string, boolean> = {};
    for (const r of rows) if (r.runs.length > 0) initial[r.id] = true;
    setOpenSet(initial);
    setInitDone(true);
  }

  const withHermesCount = rows.filter((r) => r.runs.length > 0).length;
  const groups = [...new Set(rows.map((r) => r.group).filter(Boolean) as string[])].sort();

  const filtered = useMemo(() => {
    const words = foldVi(q).split(/\s+/).filter(Boolean);
    return rows.filter((t) => {
      if (status === 'ran' && !t.runs.length) return false;
      if (status === 'unrun' && t.runs.length) return false;
      if (role && t.role !== role) return false;
      if (group && t.group !== group) return false;
      if (words.length) {
        const hay = foldVi(`${t.id} ${t.field || ''} ${t.role_vi} nhom ${t.group || ''} ${t.runs.map((r) => `${r.harness} ${r.variant}`).join(' ')}`);
        if (!words.every((w) => hay.includes(w))) return false;
      }
      return true;
    });
  }, [rows, q, status, role, group]);

  const toggle = (id: string) => setOpenSet((s) => ({ ...s, [id]: !s[id] }));
  const toggleAll = () => {
    const ran = filtered.filter((t) => t.runs.length > 0);
    const allOpen = ran.every((t) => openSet[t.id]);
    const next = { ...openSet };
    for (const t of ran) next[t.id] = !allOpen;
    setOpenSet(next);
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">29 Bài PLE & Lượt Hermes</h1>
          <p className="text-xs text-muted-foreground">
            Đã chạy Hermes <b className="text-foreground">{withHermesCount}/{rows.length}</b> bài · {hermesRuns.length} lượt Hermes (chỉ giữ harness Hermes)
          </p>
        </div>

        {/* Faceted status pills */}
        <div className="inline-flex items-center gap-1 rounded-lg border border-border bg-muted/60 p-1">
          {[
            { id: 'all' as const, label: `Tất cả (${rows.length})` },
            { id: 'ran' as const, label: `Đã chạy (${withHermesCount})` },
            { id: 'unrun' as const, label: `Chưa chạy (${rows.length - withHermesCount})` },
          ].map((s) => (
            <button
              key={s.id}
              type="button"
              onClick={() => setStatus(s.id)}
              className={cn(
                'rounded-md px-2.5 py-1 text-xs font-medium transition-colors cursor-pointer',
                status === s.id ? 'bg-card text-foreground shadow-2xs ring-1 ring-border' : 'text-muted-foreground hover:text-foreground',
              )}
            >
              {s.label}
            </button>
          ))}
        </div>
      </div>

      {/* shadcn Tasks-style toolbar */}
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative flex-1 min-w-[200px] max-w-sm">
          <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
          <input
            type="search"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Tìm tên bài, ngành, cấu hình…"
            className="h-8 w-full rounded-lg border border-border bg-card pl-8 pr-3 text-xs text-foreground outline-none focus:border-blue-500"
          />
        </div>

        <select
          value={role}
          onChange={(e) => setRole(e.target.value)}
          className="h-8 rounded-lg border border-border bg-card px-2.5 text-xs text-foreground outline-none focus:border-blue-500"
        >
          <option value="">Mọi vai trò</option>
          <option value="design">Thiết kế</option>
          <option value="verification">Thẩm tra</option>
        </select>

        {groups.length > 0 && (
          <select
            value={group}
            onChange={(e) => setGroup(e.target.value)}
            className="h-8 rounded-lg border border-border bg-card px-2.5 text-xs text-foreground outline-none focus:border-blue-500"
          >
            <option value="">Mọi nhóm</option>
            {groups.map((g) => (
              <option key={g} value={g}>Nhóm {g}</option>
            ))}
          </select>
        )}

        <div className="ml-auto flex items-center gap-2">
          <Button size="sm" variant="secondary" onClick={toggleAll}>
            Mở / Thu gọn lượt
          </Button>
        </div>
      </div>

      {/* Data Table */}
      <Card className="overflow-hidden">
        {!filtered.length ? (
          <div className="p-6">
            <EmptyState icon={<FolderKanban className="h-5 w-5" />} title="Không có bài nào khớp bộ lọc" />
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-[13px] border-collapse">
              <thead>
                <tr className="border-b border-border bg-muted/40 text-[11.5px] font-medium text-muted-foreground">
                  <th className="w-10 py-2.5 pl-4"></th>
                  <th className="py-2.5 px-3">Bài PLE</th>
                  <th className="py-2.5 px-3">Vai trò</th>
                  <th className="py-2.5 px-3 text-right">Lượt Hermes</th>
                  <th className="py-2.5 px-3 min-w-[150px]">Điểm cao nhất</th>
                  <th className="py-2.5 px-3">Confidence</th>
                  <th className="py-2.5 px-3 text-right">Gần nhất</th>
                  <th className="py-2.5 pr-4 pl-3 text-right">Thao tác</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border/70">
                {filtered.map((t) => {
                  const has = t.runs.length > 0;
                  const isOpen = has && Boolean(openSet[t.id]);
                  return (
                    <React.Fragment key={t.id}>
                      <tr
                        onClick={() => has && toggle(t.id)}
                        className={cn(
                          'transition-colors',
                          has ? 'cursor-pointer hover:bg-accent/50' : 'opacity-65',
                          isOpen && 'bg-blue-500/6',
                        )}
                      >
                        <td className="py-2.5 pl-4">
                          {has ? (
                            isOpen ? (
                              <ChevronDown className="h-4 w-4 text-blue-500" />
                            ) : (
                              <ChevronRight className="h-4 w-4 text-muted-foreground" />
                            )
                          ) : (
                            <span className="text-muted-foreground/40">·</span>
                          )}
                        </td>
                        <td className="py-2.5 px-3">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span className="font-mono text-xs font-semibold text-foreground">{t.id}</span>
                            {t.group && <Badge tone="mono">Nhóm {t.group}</Badge>}
                            {t.hasLive && <Badge tone="warn" dot>Live</Badge>}
                          </div>
                          <div className="text-[11.5px] text-muted-foreground">
                            {[t.field, t.label_vi && t.label_vi !== 'chưa có' ? t.label_vi : null].filter(Boolean).join(' · ') || '—'}
                          </div>
                        </td>
                        <td className="py-2.5 px-3">
                          {t.role === 'design' || t.role === 'verification' ? (
                            <Badge tone="outline">{t.role_vi}</Badge>
                          ) : (
                            <span className="text-xs text-muted-foreground">—</span>
                          )}
                        </td>
                        <td className="py-2.5 px-3 text-right font-mono tabular-nums text-xs">
                          {has ? <b className="text-foreground">{t.runs.length}</b> : <span className="text-muted-foreground">0</span>}
                        </td>
                        <td className="py-2.5 px-3">
                          {isNum(t.bestScore) ? (
                            <div className="space-y-1">
                              <div className="flex items-center justify-between gap-2 font-mono text-xs">
                                <span className="font-semibold tabular-nums">{fmtScore(t.bestScore)}</span>
                                {t.bestRun && <span className="text-[11px] text-muted-foreground">{runName(t.bestRun)}</span>}
                              </div>
                              <div className="h-1.5 w-full overflow-hidden rounded-full bg-muted">
                                <div className="h-full rounded-full bg-blue-500" style={{ width: `${Math.max(3, t.bestScore * 100)}%` }} />
                              </div>
                            </div>
                          ) : (
                            <span className="text-xs text-muted-foreground">—</span>
                          )}
                        </td>
                        <td className="py-2.5 px-3" onClick={(e) => e.stopPropagation()}>
                          <ConfidenceButton
                            compact
                            integrity={t.integrity}
                            onClick={() => setAuditTarget({ kind: 'task', id: t.id, label: `Bài PLE: ${t.id}` })}
                          />
                        </td>
                        <td className="py-2.5 px-3 text-right font-mono text-xs text-muted-foreground tabular-nums">
                          {t.latestDate ? fmtDate(t.latestDate) : '—'}
                        </td>
                        <td className="py-2.5 pr-4 pl-3 text-right" onClick={(e) => e.stopPropagation()}>
                          <div className="inline-flex items-center justify-end gap-1.5">
                            <Button
                              size="sm"
                              variant="ghost"
                              onClick={() => setQuickTask(t.id)}
                              title={`Xem nhanh đề bài & hồ sơ của ${t.id}`}
                            >
                              <FileText className="h-3.5 w-3.5" /> Đề bài
                            </Button>
                            {t.runs.length >= 2 ? (
                              <a href={`#/so?bai=${encodeURIComponent(t.id)}`} className="no-underline">
                                <Button size="sm" variant="secondary">
                                  <GitCompareArrows className="h-3.5 w-3.5" /> So {t.runs.length} lượt
                                </Button>
                              </a>
                            ) : t.runs.length === 1 ? (
                              <a href={runHref(t.runs[0])} className="no-underline">
                                <Button size="sm" variant="secondary">
                                  Mở <ExternalLink className="h-3 w-3" />
                                </Button>
                              </a>
                            ) : null}
                          </div>
                        </td>
                      </tr>

                      {isOpen && (
                        <tr className="bg-muted/25">
                          <td colSpan={8} className="p-0">
                            <div className="ml-8 mr-4 my-2.5 overflow-x-auto rounded-lg border border-border border-l-2 border-l-blue-500 bg-card">
                              <table className="w-full text-left text-xs border-collapse">
                                <thead>
                                  <tr className="border-b border-border bg-muted/40 text-[11px] text-muted-foreground">
                                    <th className="py-2 px-3">Lượt Hermes</th>
                                    <th className="py-2 px-3">Cấu hình & Biến</th>
                                    <th className="py-2 px-3">Điểm & Phần chấm</th>
                                    <th className="py-2 px-3">Confidence</th>
                                    <th className="py-2 px-3 text-right">Tiền</th>
                                    <th className="py-2 px-3 text-right">Thời gian</th>
                                    <th className="py-2 px-3 text-right">Model / Tool</th>
                                  </tr>
                                </thead>
                                <tbody className="divide-y divide-border/60">
                                  {t.runs.map((r) => {
                                    const st = runState(r);
                                    return (
                                      <tr key={r.id} className="hover:bg-accent/50">
                                        <td className="py-2 px-3 whitespace-nowrap">
                                          <a href={runHref(r)} className="inline-flex items-center gap-1.5 font-semibold text-foreground hover:text-blue-500 no-underline">
                                            <span className="h-1.5 w-1.5 rounded-full bg-blue-500" />
                                            {runName(r)}
                                          </a>
                                          <div className="text-[11px] text-muted-foreground">{fmtDate(r.date)}</div>
                                        </td>
                                        <td className="py-2 px-3">
                                          <Badge tone="mono">{r.harness}</Badge>
                                          {r.variant && <div className="mt-0.5 font-mono text-[11px] text-muted-foreground">{r.variant}</div>}
                                        </td>
                                        <td className="py-2 px-3">
                                          <div className="flex items-center gap-1.5">
                                            <span className="font-mono font-semibold tabular-nums">{fmtScore(r.score)}</span>
                                            {st.tone !== 'good' && <Badge tone={st.tone === 'muted' ? 'default' : st.tone} dot>{st.label}</Badge>}
                                          </div>
                                          <div className="text-[11px] text-muted-foreground truncate max-w-[300px]" title={r.lost}>{r.lost}</div>
                                        </td>
                                        <td className="py-2 px-3">
                                          <ConfidenceButton
                                            compact
                                            integrity={r.integrity}
                                            onClick={() =>
                                              setAuditTarget({
                                                kind: 'run',
                                                id: r.id,
                                                label: `${t.id} · ${runName(r)} (${r.harness})`,
                                              })
                                            }
                                          />
                                        </td>
                                        <td className="py-2 px-3 text-right font-mono tabular-nums">{fmtUsd(r.usd)}</td>
                                        <td className="py-2 px-3 text-right font-mono tabular-nums">{fmtMin(r.minutes)}</td>
                                        <td className="py-2 px-3 text-right font-mono tabular-nums text-muted-foreground">
                                          {isNum(r.model_calls) || isNum(r.tool_calls) ? `${fmtNum(r.model_calls)} / ${fmtNum(r.tool_calls)}` : '—'}
                                        </td>
                                      </tr>
                                    );
                                  })}
                                </tbody>
                              </table>
                            </div>
                          </td>
                        </tr>
                      )}
                    </React.Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      <TaskQuickViewModal task={quickTask} onClose={() => setQuickTask(null)} onToast={onToast} />
      <IntegrityAuditDrawer
        target={auditTarget}
        onClose={() => setAuditTarget(null)}
        onSelectTarget={setAuditTarget}
      />
    </div>
  );
}
