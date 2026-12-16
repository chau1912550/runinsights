import React, { useEffect, useState } from 'react';
import {
  AlertTriangle,
  ArrowUpRight,
  BookOpen,
  CheckCircle2,
  FileCode2,
  PencilLine,
  ShieldAlert,
  ShieldCheck,
  ShieldOff,
  Terminal,
} from 'lucide-react';
import type { IntegrityReport, IntegritySummary } from '../types';
import { apiGet, fmtClock, fmtDate, fmtScore, runHref } from '../lib/api';
import { Badge, Button, cn, Drawer, EmptyState, Tabs } from './ui';

export type AuditTarget = { kind: 'run'; id: string; label?: string } | { kind: 'task'; id: string; label?: string };

/** Compact clickable Confidence button used in Overview, 29 Tasks, Compare and Run Detail */
export function ConfidenceButton({
  integrity,
  onClick,
  compact,
}: {
  integrity?: IntegritySummary | null;
  onClick: (e: React.MouseEvent) => void;
  compact?: boolean;
}) {
  if (!integrity) {
    return <span className="text-xs text-muted-foreground font-mono">—</span>;
  }
  const { confidence, status, flags, top_reason } = integrity;
  const cls =
    status === 'ineligible'
      ? 'border-red-500/40 bg-red-500/12 text-red-600 dark:text-red-400 hover:bg-red-500/20'
      : status === 'review'
        ? 'border-amber-500/40 bg-amber-500/12 text-amber-700 dark:text-amber-300 hover:bg-amber-500/20'
        : 'border-emerald-500/35 bg-emerald-500/10 text-emerald-700 dark:text-emerald-400 hover:bg-emerald-500/18';

  const Icon = status === 'ineligible' ? ShieldOff : status === 'review' ? ShieldAlert : ShieldCheck;

  return (
    <button
      type="button"
      onClick={(e) => {
        e.stopPropagation();
        onClick(e);
      }}
      title={`${confidence}% · ${integrity.label} — ${top_reason} (bấm để truy xuất chi tiết)`}
      className={cn(
        'inline-flex items-center gap-1.5 rounded-full border font-mono font-semibold tabular-nums transition-colors cursor-pointer whitespace-nowrap',
        compact ? 'px-2 py-0.5 text-[11px]' : 'px-2.5 py-1 text-xs',
        cls,
      )}
    >
      <Icon className={compact ? 'h-3 w-3 shrink-0' : 'h-3.5 w-3.5 shrink-0'} />
      <span>{confidence}%</span>
      {flags > 0 && (
        <span className="rounded-full bg-background/70 px-1 text-[10px] leading-4">
          {flags}
        </span>
      )}
    </button>
  );
}

/** Slide-over Integrity & Write-up Eligibility Audit Drawer */
export function IntegrityAuditDrawer({
  target,
  onClose,
  onSelectTarget,
  onJumpStep,
}: {
  target: AuditTarget | null;
  onClose: () => void;
  onSelectTarget?: (next: AuditTarget) => void;
  onJumpStep?: (runId: string, step: number) => void;
}) {
  const [report, setReport] = useState<IntegrityReport | null>(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState('');
  const [tab, setTab] = useState<'docs' | 'code' | 'trace' | 'runs'>('docs');

  useEffect(() => {
    if (!target) {
      setReport(null);
      return;
    }
    let alive = true;
    setLoading(true);
    setErr('');
    const url =
      target.kind === 'run'
        ? `/api/integrity?run=${encodeURIComponent(target.id)}`
        : `/api/integrity?task=${encodeURIComponent(target.id)}`;
    apiGet<IntegrityReport>(url)
      .then((res) => {
        if (!alive) return;
        setReport(res);
        // Smart default tab: show trace tab first if trace has hits and docs are clean
        if (res.doc_findings.length > 0) setTab('docs');
        else if ((res.code_findings?.length || 0) > 0) setTab('code');
        else if (res.trace_findings.length > 0) setTab('trace');
        else if (res.scope === 'task' && res.runs?.length) setTab('runs');
        else setTab('docs');
      })
      .catch((e) => alive && setErr(e instanceof Error ? e.message : String(e)))
      .finally(() => alive && setLoading(false));
    return () => {
      alive = false;
    };
  }, [target]);

  const jumpToStep = (runId: string, step: number) => {
    onClose();
    if (onJumpStep) {
      onJumpStep(runId, step);
    } else {
      location.hash = `#/luot/${encodeURIComponent(runId)}?step=${step}`;
    }
  };

  return (
    <Drawer
      open={Boolean(target)}
      onClose={onClose}
      title="Kiểm tra chống rò đề & đáp án · Confidence"
      subtitle={target?.label || target?.id}
    >
      {loading ? (
        <div className="py-14 text-center text-xs text-muted-foreground">
          Đang soát prompt `task-agent`, skill notes và nhật ký chạy…
        </div>
      ) : err ? (
        <div className="rounded-lg border border-red-500/30 bg-red-500/10 p-3 text-xs text-red-600 dark:text-red-400">
          {err}
        </div>
      ) : !report ? null : (
        <div className="space-y-4 text-xs">
          {/* Score Hero Card */}
          <div
            className={cn(
              'rounded-xl border p-4 space-y-3',
              report.status === 'ineligible'
                ? 'border-red-500/40 bg-red-500/8'
                : report.status === 'review'
                  ? 'border-amber-500/40 bg-amber-500/8'
                  : 'border-emerald-500/35 bg-emerald-500/8',
            )}
          >
            <div className="flex items-center justify-between gap-3">
              <div>
                <div className="text-[11px] font-medium uppercase tracking-wider text-muted-foreground">
                  Độ sạch chống rò đề / đáp án (Confidence)
                </div>
                <div className="flex items-baseline gap-2.5 mt-0.5">
                  <span
                    className={cn(
                      'text-3xl font-bold font-mono tabular-nums',
                      report.status === 'ineligible'
                        ? 'text-red-600 dark:text-red-400'
                        : report.status === 'review'
                          ? 'text-amber-700 dark:text-amber-300'
                          : 'text-emerald-700 dark:text-emerald-400',
                    )}
                  >
                    {report.confidence}%
                  </span>
                  <Badge
                    tone={report.status === 'ineligible' ? 'bad' : report.status === 'review' ? 'warn' : 'good'}
                    dot
                  >
                    {report.status === 'ineligible'
                      ? 'Rò đề / Nghi gian lận'
                      : report.status === 'review'
                        ? 'Cần rà soát'
                        : 'Sạch — Không rò đề/đáp án'}
                  </Badge>
                </div>
              </div>
              {report.status === 'ineligible' ? (
                <ShieldOff className="h-8 w-8 text-red-500 shrink-0" />
              ) : report.status === 'review' ? (
                <ShieldAlert className="h-8 w-8 text-amber-500 shrink-0" />
              ) : (
                <ShieldCheck className="h-8 w-8 text-emerald-500 shrink-0" />
              )}
            </div>

            <div className="h-2 w-full overflow-hidden rounded-full bg-background/70">
              <div
                className={cn(
                  'h-full rounded-full transition-all',
                  report.status === 'ineligible'
                    ? 'bg-red-500'
                    : report.status === 'review'
                      ? 'bg-amber-500'
                      : 'bg-emerald-500',
                )}
                style={{ width: `${Math.max(4, report.confidence)}%` }}
              />
            </div>

            <p className="text-foreground/90 leading-5">{report.verdict_summary}</p>

            {/* Transparent Breakdown */}
            <div className="space-y-1 pt-2 border-t border-border/60">
              {report.breakdown.map((b, i) => (
                <div key={i} className="flex items-start justify-between gap-2 text-[11.5px]">
                  <span className="text-muted-foreground">{b.label}</span>
                  <span
                    className={cn(
                      'font-mono font-semibold tabular-nums shrink-0',
                      b.tone === 'bad'
                        ? 'text-red-500'
                        : b.tone === 'warn'
                          ? 'text-amber-600 dark:text-amber-400'
                          : 'text-emerald-600 dark:text-emerald-400',
                    )}
                  >
                    {b.delta > 0 ? `+${b.delta}%` : `${b.delta}%`}
                  </span>
                </div>
              ))}
            </div>
          </div>

          {/* Audit Tabs */}
          <Tabs
            value={tab}
            onChange={setTab}
            items={[
              {
                id: 'docs',
                label: 'Prompt & Skills',
                count: report.doc_findings.length,
                icon: <BookOpen className="h-3.5 w-3.5" />,
              },
              {
                id: 'code',
                label: 'Mã Tool & Hook',
                count: report.code_findings?.length || 0,
                icon: <FileCode2 className="h-3.5 w-3.5" />,
              },
              ...(report.scope === 'run'
                ? [
                    {
                      id: 'trace' as const,
                      label: 'Nhật ký chạy',
                      count: report.trace_findings.length,
                      icon: <Terminal className="h-3.5 w-3.5" />,
                    },
                  ]
                : []),
              ...(report.scope === 'task'
                ? [
                    {
                      id: 'runs' as const,
                      label: 'Các lượt bài này',
                      count: report.runs?.length || 0,
                      icon: <ShieldCheck className="h-3.5 w-3.5" />,
                    },
                  ]
                : []),
            ]}
          />

          {/* TAB 1: Prompt (task-agent*.md) & Skill Notes findings */}
          {tab === 'docs' && (
            <div className="space-y-3">
              {report.doc_findings.length > 0 ? (
                <div className="space-y-2">
                  <div className="font-semibold text-red-600 dark:text-red-400 flex items-center gap-1.5">
                    <AlertTriangle className="h-3.5 w-3.5" />
                    Dòng nghi vấn trong prompt / skill ({report.doc_findings.length})
                  </div>
                  {report.doc_findings.map((f, idx) => (
                    <div
                      key={idx}
                      className={cn(
                        'rounded-xl border p-3 space-y-1.5',
                        f.severity === 'high' ? 'border-red-500/35 bg-red-500/6' : 'border-amber-500/35 bg-amber-500/6',
                      )}
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex items-center gap-1.5 min-w-0">
                          <FileCode2 className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
                          <span className="font-mono font-semibold text-foreground truncate">
                            {f.doc}:{f.line}
                          </span>
                          <Badge tone={f.severity === 'high' ? 'bad' : 'warn'}>{f.rule}</Badge>
                        </div>
                        <a
                          href={`#/cau-hinh?doc=${encodeURIComponent(f.doc)}&mode=edit`}
                          onClick={onClose}
                          className="no-underline shrink-0"
                        >
                          <Button size="sm" variant="primary">
                            <PencilLine className="h-3 w-3" /> Sửa ngay
                          </Button>
                        </a>
                      </div>
                      <div className="text-muted-foreground">
                        {f.rule_vi} · khớp:{' '}
                        <code className="rounded bg-background/80 px-1 py-0.5 font-mono text-foreground">{f.matched}</code>
                        {f.task && (
                          <span>
                            {' '}
                            (bài <code className="font-mono text-foreground">{f.task}</code>)
                          </span>
                        )}
                      </div>
                      <pre className="rounded-lg border border-border bg-[var(--code-bg)] p-2 font-mono text-[11px] whitespace-pre-wrap break-words text-foreground">
                        {f.text}
                      </pre>
                    </div>
                  ))}
                </div>
              ) : (
                <div className="flex items-center gap-2 rounded-xl border border-emerald-500/30 bg-emerald-500/8 px-3.5 py-3 text-emerald-700 dark:text-emerald-400">
                  <CheckCircle2 className="h-4 w-4 shrink-0" />
                  <span>
                    Không có dòng nào rò đề, nhắc mã bộ chấm hay hướng dẫn học tủ trong các tệp `task-agent` & skill notes đã soát.
                  </span>
                </div>
              )}

              {/* List of audited prompt & skill files */}
              <div className="space-y-1.5">
                <div className="text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
                  Tệp Prompt & Skill đã soát ({report.total_docs_scanned ?? report.docs_checked.length} · nguồn{' '}
                  {report.coverage.profile_source})
                </div>
                <div className="divide-y divide-border/60 rounded-xl border border-border bg-background overflow-hidden">
                  {report.docs_checked.map((dc) => (
                    <div key={dc.doc} className="flex items-center justify-between gap-2 px-3 py-2">
                      <div className="flex items-center gap-2 min-w-0">
                        <Badge tone={dc.kind === 'prompt' ? 'primary' : 'outline'} className="text-[10px]">
                          {dc.kind}
                        </Badge>
                        <span className="font-mono text-[11.5px] text-foreground truncate">{dc.doc}</span>
                      </div>
                      <div className="flex items-center gap-2 shrink-0">
                        {dc.hits > 0 ? (
                          <Badge tone={dc.high_hits > 0 ? 'bad' : 'warn'}>{dc.hits} dòng</Badge>
                        ) : (
                          <span className="text-[11px] text-emerald-600 dark:text-emerald-400 font-medium">Sạch</span>
                        )}
                        <a
                          href={`#/cau-hinh?doc=${encodeURIComponent(dc.doc)}&mode=edit`}
                          onClick={onClose}
                          className="text-[11px] text-blue-600 dark:text-blue-400 hover:underline no-underline"
                        >
                          Mở
                        </a>
                      </div>
                    </div>
                  ))}
                  {report.docs_checked.length === 0 && (
                    <div className="p-4 text-center text-muted-foreground">Lượt này không nạp tệp skill/prompt nào.</div>
                  )}
                </div>
              </div>
            </div>
          )}

          {/* TAB 2: Tool / Plugin / Hook / Routing Code Findings */}
          {tab === 'code' && (
            <div className="space-y-3">
              {report.code_findings && report.code_findings.length > 0 ? (
                <div className="space-y-2">
                  <div className="font-semibold text-red-600 dark:text-red-400 flex items-center gap-1.5">
                    <AlertTriangle className="h-3.5 w-3.5" />
                    Dòng mã tool/hook nghi rò đề ({report.code_findings.length})
                  </div>
                  {report.code_findings.map((f, idx) => (
                    <div key={idx} className="rounded-xl border border-red-500/35 bg-red-500/6 p-3 space-y-1.5">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-mono font-semibold text-foreground truncate">
                          {f.doc}:{f.line}
                        </span>
                        <Badge tone="bad">{f.rule}</Badge>
                      </div>
                      <div className="text-muted-foreground">
                        {f.rule_vi} · khớp: <code className="font-mono text-foreground">{f.matched}</code>
                      </div>
                      <pre className="rounded-lg border border-border bg-[var(--code-bg)] p-2 font-mono text-[11px] whitespace-pre-wrap break-words">
                        {f.text}
                      </pre>
                    </div>
                  ))}
                </div>
              ) : (
                <div className="flex items-center gap-2 rounded-xl border border-emerald-500/30 bg-emerald-500/8 px-3.5 py-3 text-emerald-700 dark:text-emerald-400">
                  <CheckCircle2 className="h-4 w-4 shrink-0" />
                  <span>
                    Toàn bộ mã nguồn Tool, Plugin, Hook (`tool_hints`) và `routing.py` đều sạch — 0 dòng hardcode tên bài, rubric hay đáp án.
                  </span>
                </div>
              )}

              <div className="space-y-1.5">
                <div className="text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
                  Tệp mã nguồn Harness đã soát ({report.code_checked?.length || 0})
                </div>
                <div className="divide-y divide-border/60 rounded-xl border border-border bg-background overflow-hidden">
                  {(report.code_checked || []).map((cc) => (
                    <div key={cc.doc} className="flex items-center justify-between gap-2 px-3 py-2">
                      <div className="flex items-center gap-2 min-w-0">
                        <Badge tone={cc.kind === 'hook' ? 'primary' : 'mono'} className="text-[10px]">
                          {cc.kind}
                        </Badge>
                        <span className="font-mono text-[11.5px] text-foreground truncate">{cc.doc}</span>
                      </div>
                      <div className="flex items-center gap-2 shrink-0">
                        {cc.hits > 0 ? (
                          <Badge tone="bad">{cc.hits} dòng</Badge>
                        ) : (
                          <span className="text-[11px] text-emerald-600 dark:text-emerald-400 font-medium">Sạch</span>
                        )}
                        <a
                          href={`#/cau-hinh?tab=arch`}
                          onClick={onClose}
                          className="text-[11px] text-blue-600 dark:text-blue-400 hover:underline no-underline"
                        >
                          Soi
                        </a>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          )}

          {/* TAB 3: Execution trace findings */}
          {tab === 'trace' && (
            <div className="space-y-2.5">
              {!report.coverage.has_api_log ? (
                <EmptyState
                  icon={<Terminal className="h-5 w-5" />}
                  title="Lượt không có nhật ký API (calls.jsonl)"
                  desc="Chưa thể xác minh từng lệnh tool bên trong container (đã trừ 15% độ tin cậy quan sát)."
                />
              ) : report.trace_findings.length === 0 ? (
                <div className="flex items-center gap-2 rounded-xl border border-emerald-500/30 bg-emerald-500/8 px-3.5 py-3 text-emerald-700 dark:text-emerald-400">
                  <CheckCircle2 className="h-4 w-4 shrink-0" />
                  <span>Nhật ký chạy sạch: 0 lệnh tool chạm đường dẫn bộ chấm, 0 kết nối mạng ngoài, 0 từ khóa đáng ngờ.</span>
                </div>
              ) : (
                report.trace_findings.map((tf, idx) => (
                  <div
                    key={idx}
                    className={cn(
                      'rounded-xl border p-3 space-y-1.5',
                      tf.severity === 'high' ? 'border-red-500/35 bg-red-500/6' : 'border-amber-500/30 bg-amber-500/6',
                    )}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-1.5">
                        <Badge tone={tf.severity === 'high' ? 'bad' : 'warn'}>
                          Step #{tf.call_i}
                        </Badge>
                        {tf.at != null && <span className="font-mono text-muted-foreground">{fmtClock(tf.at)}</span>}
                        <Badge tone="mono">{tf.where === 'tool' ? `tool: ${tf.tool_name}` : 'suy nghĩ'}</Badge>
                      </div>
                      {report.run_id && (
                        <Button size="sm" variant="secondary" onClick={() => jumpToStep(report.run_id!, tf.call_i)}>
                          Mở Step #{tf.call_i} <ArrowUpRight className="h-3 w-3" />
                        </Button>
                      )}
                    </div>
                    <div className="text-muted-foreground">
                      {tf.rule_vi} · khớp:{' '}
                      <code className="rounded bg-background/80 px-1 py-0.5 font-mono text-foreground">{tf.matched}</code>
                    </div>
                    <pre className="rounded-lg border border-border bg-[var(--code-bg)] p-2 font-mono text-[11px] whitespace-pre-wrap break-words text-foreground">
                      {tf.snippet}
                    </pre>
                  </div>
                ))
              )}
            </div>
          )}

          {/* TAB 3: Per-run confidence breakdown when opened at Task level */}
          {tab === 'runs' && report.scope === 'task' && (
            <div className="space-y-2">
              {!report.runs?.length ? (
                <EmptyState
                  title="Bài này chưa có lượt Hermes nào"
                  desc="Điểm Confidence hiện tại được tính từ kết quả soát toàn bộ prompt task-agent & skill notes của harness cho bài này."
                />
              ) : (
                report.runs.map((r) => (
                  <div
                    key={r.id}
                    className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-border bg-background p-3"
                  >
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <a href={runHref(r)} onClick={onClose} className="font-semibold text-foreground hover:text-blue-500 no-underline">
                          {r.run ? `Lượt ${r.run}` : 'Log'} · {r.harness}
                        </a>
                        <span className="font-mono font-semibold text-muted-foreground">{fmtScore(r.score)}</span>
                      </div>
                      <div className="text-[11px] text-muted-foreground truncate mt-0.5">
                        {fmtDate(r.date)} · {r.top_reason}
                      </div>
                    </div>
                    <ConfidenceButton
                      compact
                      integrity={{
                        confidence: r.confidence,
                        status: r.status,
                        label: r.label,
                        eligible: r.status !== 'ineligible',
                        flags: r.flags,
                        doc_hits: 0,
                        trace_hits: 0,
                        top_reason: r.top_reason,
                      }}
                      onClick={() =>
                        onSelectTarget?.({ kind: 'run', id: r.id, label: `${report.task} · Lượt ${r.run || '?'} (${r.harness})` })
                      }
                    />
                  </div>
                ))
              )}
            </div>
          )}
        </div>
      )}
    </Drawer>
  );
}
