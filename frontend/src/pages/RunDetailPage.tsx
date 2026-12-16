import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  BookOpen,
  CheckCircle2,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Clock,
  Coins,
  Cpu,
  ExternalLink,
  FileCode2,
  FileText,
  GitCompareArrows,
  Layers,
  PencilLine,
  Search,
  ShieldAlert,
  ShieldCheck,
  Sliders,
  Sparkles,
  Terminal,
  Wrench,
  XCircle,
} from 'lucide-react';
import type {
  DeepCallDetail,
  DeepCallTool,
  GraderData,
  ModelCall,
  RelatedCallRef,
  RunDetail,
  StepVerdict,
} from '../types';
import {
  apiGet,
  fmtBytes,
  fmtClock,
  fmtDate,
  fmtMin,
  fmtNum,
  fmtPct,
  fmtScore,
  fmtSecs,
  fmtTok,
  fmtUsd,
  foldVi,
  isNum,
  KIND_META,
  kindOf,
  runHref,
  runName,
  runState,
} from '../lib/api';
import { Badge, Button, Card, CardHeader, Drawer, EmptyState, KpiCard, Tabs, cn } from '../components/ui';
import { CallTimeline } from '../components/Charts';
import { TopSuggestionsBar } from '../components/TopSuggestionsBar';
import { TaskQuickViewModal, TaskSpecPanel } from '../components/TaskSpecWorkbench';
import { ConfidenceButton, IntegrityAuditDrawer, type AuditTarget } from '../components/IntegrityAuditDrawer';
import { IncidentPanel } from '../components/Incidents';

function refCallIndex(r: RelatedCallRef): number {
  return typeof r === 'number' ? r : r.i;
}

function verdictTone(v?: StepVerdict): 'good' | 'warn' | 'bad' {
  if (v?.status === 'issue') return 'bad';
  if (v?.status === 'warn') return 'warn';
  return 'good';
}

function VerdictIcon({ status, className }: { status?: StepVerdict['status']; className?: string }) {
  if (status === 'issue') return <XCircle className={cn('h-3.5 w-3.5 text-red-500', className)} />;
  if (status === 'warn') return <AlertTriangle className={cn('h-3.5 w-3.5 text-amber-500', className)} />;
  return <CheckCircle2 className={cn('h-3.5 w-3.5 text-emerald-500', className)} />;
}

interface ParsedSection {
  title: string;
  body: string;
}

function parseMarkdownSections(md: string): ParsedSection[] {
  const lines = md.split('\n');
  const sections: ParsedSection[] = [];
  let curTitle = 'Tổng quan';
  let buf: string[] = [];
  for (const line of lines) {
    const m = /^#{1,3}\s+(.+)$/.exec(line.trim());
    if (m) {
      if (buf.join('\n').trim()) sections.push({ title: curTitle, body: buf.join('\n').trim() });
      curTitle = m[1].trim();
      buf = [];
    } else {
      buf.push(line);
    }
  }
  if (buf.join('\n').trim() || sections.length === 0) {
    sections.push({ title: curTitle, body: buf.join('\n').trim() });
  }
  return sections;
}

export function RunDetailPage({
  runId,
  initialStep,
  onToast,
}: {
  runId: string;
  initialStep?: number | null;
  onToast: (m: string) => void;
}) {
  const [d, setD] = useState<RunDetail | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [tab, setTab] = useState<'trace' | 'eval' | 'io' | 'tools'>('trace');
  const [callIdx, setCallIdx] = useState(0);
  const [showPassed, setShowPassed] = useState(false);

  // Step filter & search
  const [stepFilter, setStepFilter] = useState<'all' | 'ok' | 'warn' | 'issue' | 'tool_err' | 'skill' | 'loss'>('all');
  const [stepQuery, setStepQuery] = useState('');

  // Deep step call cache (/api/run/call?id=...&i=...)
  const [deepCache, setDeepCache] = useState<Record<number, DeepCallDetail>>({});
  const [deepLoading, setDeepLoading] = useState<number | null>(null);
  const [deepErr, setDeepErr] = useState<string>('');
  const [expandedTools, setExpandedTools] = useState<Record<string, boolean>>({});
  const [expandAllTools, setExpandAllTools] = useState(false);

  // Skill Inspector Drawer (loads /api/studio/doc?path=...)
  const [inspectDoc, setInspectDoc] = useState<{ path: string; label: string } | null>(null);
  const [docCache, setDocCache] = useState<Record<string, { content: string; sha: string }>>({});
  const [docLoading, setDocLoading] = useState(false);
  const [docErr, setDocErr] = useState('');
  const [docViewMode, setDocViewMode] = useState<'sections' | 'raw'>('sections');

  // Task Spec Quick View modal
  const [quickTaskFile, setQuickTaskFile] = useState<string | null | undefined>(undefined);
  // Integrity & Eligibility Audit Drawer
  const [auditTarget, setAuditTarget] = useState<AuditTarget | null>(null);

  useEffect(() => {
    let alive = true;
    setErr(null);
    setD(null);
    setDeepCache({});
    setExpandedTools({});
    setStepFilter('all');
    setStepQuery('');
    apiGet<RunDetail>(`/api/run?id=${encodeURIComponent(runId)}`)
      .then((res) => {
        if (!alive) return;
        setD(res);
        if (res.calls?.length) {
          setTab('trace');
          const jumpIdx = initialStep ? res.calls.findIndex((c) => c.i === initialStep) : -1;
          setCallIdx(jumpIdx >= 0 ? jumpIdx : 0);
        } else {
          setTab('eval');
          setCallIdx(0);
        }
      })
      .catch((e) => alive && setErr(e.message));
    return () => {
      alive = false;
    };
  }, [runId, initialStep]);

  const calls = d?.calls || [];
  const selCall: ModelCall | null = calls[callIdx] || null;

  // Lazy-fetch deep args + tool outputs for the currently selected step
  useEffect(() => {
    if (!d || tab !== 'trace' || !selCall || d.route !== 'api') return;
    const ci = selCall.i;
    if (deepCache[ci]) return;
    let alive = true;
    setDeepLoading(ci);
    setDeepErr('');
    apiGet<DeepCallDetail>(`/api/run/call?id=${encodeURIComponent(d.id)}&i=${encodeURIComponent(String(ci))}`)
      .then((res) => {
        if (!alive) return;
        setDeepCache((prev) => ({ ...prev, [ci]: res }));
      })
      .catch((e) => {
        if (alive) setDeepErr(e instanceof Error ? e.message : String(e));
      })
      .finally(() => {
        if (alive) setDeepLoading((cur) => (cur === ci ? null : cur));
      });
    return () => {
      alive = false;
    };
  }, [d, tab, selCall, deepCache]);

  // Open Skill / Prompt inspector drawer
  const openSkillInspector = useCallback(
    async (docPath: string, label?: string) => {
      setInspectDoc({ path: docPath, label: label || docPath });
      setDocErr('');
      setDocViewMode('sections');
      if (docCache[docPath]) return;
      setDocLoading(true);
      try {
        const res = await apiGet<{ path: string; sha: string; content: string }>(
          `/api/studio/doc?path=${encodeURIComponent(docPath)}`,
        );
        setDocCache((prev) => ({ ...prev, [docPath]: { content: res.content, sha: res.sha } }));
      } catch (e) {
        setDocErr(e instanceof Error ? e.message : String(e));
      } finally {
        setDocLoading(false);
      }
    },
    [docCache],
  );

  const hermesSibs = useMemo(() => {
    if (!d) return [];
    const pool = d.family === 'hermes' ? d.siblings.filter((x) => (x.harness || '').toLowerCase().startsWith('hermes')) : d.siblings;
    return pool.filter((x) => x.run).sort((a, b) => (a.run || 0) - (b.run || 0));
  }, [d]);

  const jumpToCall = (num: number) => {
    if (!d?.calls) return;
    const i = d.calls.findIndex((c) => c.i === num);
    if (i >= 0) {
      setStepFilter('all');
      setStepQuery('');
      setCallIdx(i);
      setTab('trace');
    }
  };

  const filteredSteps = useMemo(() => {
    const words = foldVi(stepQuery).split(/\s+/).filter(Boolean);
    return calls
      .map((c, idx) => ({ c, idx }))
      .filter(({ c }) => {
        if (stepFilter === 'ok' && c.verdict?.status !== 'ok') return false;
        if (stepFilter === 'warn' && c.verdict?.status !== 'warn') return false;
        if (stepFilter === 'issue' && c.verdict?.status !== 'issue') return false;
        if (stepFilter === 'tool_err' && !(c.tool_error_count && c.tool_error_count > 0)) return false;
        if (stepFilter === 'skill' && !(c.skills_touched && c.skills_touched.length > 0)) return false;
        if (stepFilter === 'loss' && !(c.related_losses && c.related_losses.length > 0)) return false;
        if (words.length) {
          const hay = foldVi(
            `step ${c.i} ${c.thought_title || ''} ${c.action_summary || ''} ${c.thoughts || ''} ${c.text || ''} ${c.tools
              .map((t) => `${t.name} ${t.brief}`)
              .join(' ')} ${(c.row_tags || []).map((t) => t.label).join(' ')}`,
          );
          if (!words.every((w) => hay.includes(w))) return false;
        }
        return true;
      });
  }, [calls, stepFilter, stepQuery]);

  const activeDeep: DeepCallDetail | null = selCall ? deepCache[selCall.i] || null : null;

  const toggleToolCard = (key: string) => {
    setExpandedTools((prev) => ({ ...prev, [key]: !prev[key] }));
  };

  const handleToggleAllTools = () => {
    if (!selCall) return;
    const next = !expandAllTools;
    setExpandAllTools(next);
    const updated: Record<string, boolean> = { ...expandedTools };
    const total = activeDeep?.tools.length ?? selCall.tools.length;
    for (let ti = 0; ti < total; ti++) {
      updated[`${selCall.i}:${ti}`] = next;
    }
    setExpandedTools(updated);
  };

  if (err) {
    return (
      <EmptyState
        title="Không mở được lượt chạy"
        desc={err}
        action={
          <a href="#/bai" className="no-underline">
            <Button variant="secondary" size="sm">
              Về danh sách 29 bài
            </Button>
          </a>
        }
      />
    );
  }
  if (!d) {
    return (
      <div className="space-y-4">
        <div className="h-24 animate-pulse rounded-xl bg-muted" />
        <div className="h-64 animate-pulse rounded-xl bg-muted" />
      </div>
    );
  }

  const st = runState(d);
  const g: GraderData = d.grader || { kind: 'denied' };
  const fo = d.bottlenecks?.final_overwritten;
  const sctx = d.skills_context;
  const summary = d.step_summary;
  const inspectedContent = inspectDoc ? docCache[inspectDoc.path]?.content : undefined;
  const inspectedSections = inspectedContent ? parseMarkdownSections(inspectedContent) : [];

  return (
    <div className="space-y-4">
      {/* Compact Run Header + Hermes Siblings + Inline Skill/Prompt Bar */}
      <div className="rounded-xl border border-border bg-card p-4 space-y-3 shadow-xs">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="space-y-1 min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="text-lg font-semibold tracking-tight font-mono">{d.task}</h1>
              <Badge tone="primary">{runName(d)}</Badge>
              <Badge tone={st.tone === 'muted' ? 'default' : st.tone} dot>
                {st.label}
              </Badge>
              {d.task_kind?.group && <Badge tone="mono">Nhóm {d.task_kind.group}</Badge>}
              {d.task_kind?.role_vi && d.task_kind.role_vi !== 'chưa phân loại' && (
                <Badge tone="outline">{d.task_kind.role_vi}</Badge>
              )}
            </div>
            <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
              <span className="font-mono text-foreground">{d.harness}</span>
              <span>·</span>
              <span>{d.model}</span>
              <span>·</span>
              <span>{fmtDate(d.date)}</span>
              {d.variant && (
                <>
                  <span>·</span>
                  <span className="font-mono">{d.variant}</span>
                </>
              )}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-1.5">
            {hermesSibs.length > 1 &&
              hermesSibs.map((x) => (
                <a
                  key={x.id}
                  href={runHref(x)}
                  className={cn(
                    'inline-flex items-center gap-1.5 rounded-lg border px-2 py-1 text-xs no-underline transition-colors',
                    x.id === d.id
                      ? 'border-blue-500/60 bg-blue-500/12 text-foreground font-semibold'
                      : 'border-border bg-muted/40 text-muted-foreground hover:text-foreground',
                  )}
                >
                  <span>L{x.run}</span>
                  <span className="font-mono tabular-nums">{fmtScore(x.score)}</span>
                </a>
              ))}
            <ConfidenceButton
              integrity={d.integrity}
              onClick={() => setAuditTarget({ kind: 'run', id: d.id, label: `${d.task} · ${runName(d)} (${d.harness})` })}
            />
            <Button size="sm" variant="secondary" onClick={() => setQuickTaskFile(null)} title="Xem nhanh đề bài & toàn bộ tệp hồ sơ đầu vào">
              <FileText className="h-3.5 w-3.5" /> Xem đề bài
            </Button>
            {hermesSibs.length > 1 && (
              <a href={`#/so?bai=${encodeURIComponent(d.task)}`} className="no-underline">
                <Button size="sm" variant="secondary">
                  <GitCompareArrows className="h-3.5 w-3.5" /> So sánh
                </Button>
              </a>
            )}
          </div>
        </div>

        {/* 5 Compact Inline KPIs */}
        <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-5 pt-2 border-t border-border/70">
          <KpiCard label="Điểm" value={fmtScore(d.score)} meter={d.score} accent sub={d.lost} />
          <KpiCard
            label="Chi phí"
            value={fmtUsd(d.usd)}
            sub={isNum(d.cap) ? `trần $${d.cap}` : 'không đo'}
            icon={<Coins className="h-3.5 w-3.5" />}
          />
          <KpiCard
            label="Thời gian"
            value={fmtMin(d.minutes)}
            sub={isNum(d.trace?.model_min) ? `model ${fmtMin(d.trace?.model_min)}` : 'tổng'}
            icon={<Clock className="h-3.5 w-3.5" />}
          />
          <KpiCard
            label="Bước / Tool"
            value={`${fmtNum(d.model_calls)} / ${fmtNum(d.tool_calls)}`}
            sub={
              summary
                ? `${summary.ok} đúng · ${summary.warn} chú ý · ${summary.issue} lỗi`
                : d.errors
                  ? `${d.errors} lời gọi lỗi`
                  : '0 lỗi gọi model'
            }
            icon={<Cpu className="h-3.5 w-3.5" />}
          />
          <KpiCard
            label="Skill & Prompt"
            value={
              sctx
                ? `${sctx.in_prompt.length + sctx.opened.length} skill`
                : d.notes
                  ? `${d.notes.length} note`
                  : '—'
            }
            sub={
              sctx
                ? `${sctx.in_prompt.length} nạp sẵn · ${sctx.opened.length} tự mở`
                : d.notes?.length
                  ? d.notes.slice(0, 2).join(', ')
                  : 'skill_view = 0'
            }
            icon={<BookOpen className="h-3.5 w-3.5" />}
          />
        </div>

        {/* Clickable Skill & Prompt Drill-down Strip */}
        {sctx && (
          <div className="flex flex-wrap items-center gap-1.5 pt-2 border-t border-border/60 text-xs">
            <span className="inline-flex items-center gap-1 text-[11px] font-medium text-muted-foreground mr-1">
              <Layers className="h-3.5 w-3.5" /> Skill & Prompt đang dùng (bấm để soi / sửa):
            </span>

            <button
              type="button"
              onClick={() => openSkillInspector(sctx.prompt_doc, `Prompt hệ thống (${sctx.prompt_doc})`)}
              className="inline-flex items-center gap-1.5 rounded-full border border-border bg-muted/60 px-2.5 py-1 text-[11.5px] font-mono text-foreground hover:border-blue-500 hover:bg-blue-500/10 transition-colors cursor-pointer"
            >
              <FileCode2 className="h-3 w-3 text-blue-500" />
              {sctx.prompt_doc.replace(/^prompts\//, '')}
            </button>

            {sctx.in_prompt.map((sk) => (
              <button
                key={`in-${sk.name}`}
                type="button"
                onClick={() => openSkillInspector(sk.doc, `Skill nạp sẵn: ${sk.name}`)}
                className="inline-flex items-center gap-1.5 rounded-full border border-blue-500/30 bg-blue-500/10 px-2.5 py-1 text-[11.5px] font-mono text-blue-700 dark:text-blue-300 hover:bg-blue-500/20 transition-colors cursor-pointer"
              >
                <BookOpen className="h-3 w-3" />
                <span>{sk.name}</span>
                <span className="text-[10px] opacity-75">nạp sẵn</span>
              </button>
            ))}

            {sctx.opened.map((sk) => (
              <button
                key={`op-${sk.name}`}
                type="button"
                onClick={() => openSkillInspector(sk.doc, `Skill model mở (skill_view): ${sk.name}`)}
                className="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-1 text-[11.5px] font-mono text-emerald-700 dark:text-emerald-300 hover:bg-emerald-500/20 transition-colors cursor-pointer"
              >
                <Sparkles className="h-3 w-3" />
                <span>{sk.name}</span>
                {sk.views ? <span className="text-[10px] opacity-75">×{sk.views}</span> : null}
              </button>
            ))}

            {sctx.in_prompt.length === 0 && sctx.opened.length === 0 && (
              <span className="text-[11.5px] text-muted-foreground">Không nạp skill nào (`TEAM_SKILLS=0`)</span>
            )}

            <a
              href={`#/cau-hinh?doc=${encodeURIComponent(sctx.in_prompt[0]?.doc || sctx.prompt_doc)}&mode=edit`}
              className="ml-auto inline-flex items-center gap-1 text-[11.5px] font-medium text-blue-600 dark:text-blue-400 hover:underline no-underline"
            >
              <PencilLine className="h-3 w-3" /> Mở trong Skill & Tool Studio
            </a>
          </div>
        )}
      </div>

      {/* Alert if final_message overwritten (L92) */}
      {fo?.flag && (
        <div className="flex items-start gap-2.5 rounded-xl border border-red-500/35 bg-red-500/10 px-4 py-3 text-xs text-red-700 dark:text-red-300">
          <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5 text-red-500" />
          <div>
            <b>Lời kết có dấu hiệu bị thông báo lỗi ghi đè:</b> {fo.reason}
          </div>
        </div>
      )}

      {/* Machine-side problems found in the logs (no submission, cap, hung requests…) */}
      <IncidentPanel items={d.incidents} />

      {/* Workspace Tabs */}
      <Tabs
        value={tab}
        onChange={setTab}
        items={[
          { id: 'trace', label: 'Diễn biến từng bước', count: calls.length || undefined, icon: <Terminal className="h-3.5 w-3.5" /> },
          { id: 'eval', label: 'Chấm điểm & Gợi ý', icon: <ShieldCheck className="h-3.5 w-3.5" /> },
          { id: 'io', label: 'Đề bài ↔ Bài nộp', count: d.deliverables?.total_files, icon: <FileText className="h-3.5 w-3.5" /> },
          { id: 'tools', label: 'Skill & Tool', count: d.tool_calls || undefined, icon: <Wrench className="h-3.5 w-3.5" /> },
        ]}
      />

      {/* TAB 1: Deep Step-by-Step Execution Trace with Row Tags, Verdict & Drill-down */}
      {tab === 'trace' && (
        <div className="space-y-4">
          {!calls.length ? (
            <EmptyState
              title="Lượt này không có nhật ký từng bước API"
              desc="Chỉ các lượt chạy qua API proxy mới ghi từng bước (calls.jsonl). Xem phân tích điểm ở tab Chấm điểm & Gợi ý."
              action={
                <Button size="sm" variant="secondary" onClick={() => setTab('eval')}>
                  Mở Chấm điểm & Gợi ý
                </Button>
              }
            />
          ) : (
            <>
              {/* Timeline + Verdict Filter Pills */}
              <Card className="p-4 space-y-3">
                <CallTimeline calls={calls} selectedIdx={callIdx} onSelect={setCallIdx} markers={d.bottlenecks?.markers} />

                <div className="flex flex-wrap items-center justify-between gap-2 pt-2.5 border-t border-border/70">
                  <div className="flex flex-wrap items-center gap-1.5">
                    {[
                      { id: 'all' as const, label: `Tất cả (${summary?.total ?? calls.length})` },
                      { id: 'ok' as const, label: `Đúng (${summary?.ok ?? 0})`, tone: 'good' },
                      { id: 'warn' as const, label: `Cần chú ý (${summary?.warn ?? 0})`, tone: 'warn' },
                      { id: 'issue' as const, label: `Có vấn đề (${summary?.issue ?? 0})`, tone: 'bad' },
                      ...(summary?.with_tool_error
                        ? [{ id: 'tool_err' as const, label: `Lỗi tool (${summary.with_tool_error})`, tone: 'bad' }]
                        : []),
                      ...(summary?.with_skill
                        ? [{ id: 'skill' as const, label: `Mở Skill (${summary.with_skill})`, tone: 'primary' }]
                        : []),
                      ...(summary?.with_loss_link
                        ? [{ id: 'loss' as const, label: `Liên quan mất điểm (${summary.with_loss_link})`, tone: 'warn' }]
                        : []),
                    ].map((f) => {
                      const active = stepFilter === f.id;
                      return (
                        <button
                          key={f.id}
                          type="button"
                          onClick={() => setStepFilter(f.id)}
                          className={cn(
                            'rounded-full border px-2.5 py-1 text-[11.5px] font-medium transition-colors cursor-pointer',
                            active
                              ? 'border-blue-500 bg-blue-500/15 text-blue-700 dark:text-blue-300'
                              : 'border-border bg-muted/40 text-muted-foreground hover:text-foreground',
                          )}
                        >
                          {f.label}
                        </button>
                      );
                    })}
                  </div>

                  <div className="relative min-w-[200px] sm:w-64">
                    <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
                    <input
                      type="search"
                      value={stepQuery}
                      onChange={(e) => setStepQuery(e.target.value)}
                      placeholder="Lọc theo tool, suy nghĩ, tag…"
                      className="h-8 w-full rounded-lg border border-border bg-background pl-8 pr-3 text-xs outline-none focus:border-blue-500"
                    />
                  </div>
                </div>
              </Card>

              {/* Split-Pane: Left Step Timeline (with Row Tags) + Right Deep Drill-down Inspector */}
              <div className="grid gap-4 lg:grid-cols-12 items-start">
                {/* Left Step List */}
                <Card className="lg:col-span-5 overflow-hidden">
                  <CardHeader
                    title={`Các bước thực thi (${filteredSteps.length}/${calls.length})`}
                    subtitle="Bấm từng bước để soi suy nghĩ, kết quả tool và skill"
                  />
                  <div className="max-h-[700px] overflow-y-auto divide-y divide-border/60">
                    {filteredSteps.length === 0 ? (
                      <div className="p-6 text-center text-xs text-muted-foreground">Không có bước nào khớp bộ lọc.</div>
                    ) : (
                      filteredSteps.map(({ c, idx }) => {
                        const active = idx === callIdx;
                        const vt = verdictTone(c.verdict);
                        return (
                          <button
                            key={c.i}
                            type="button"
                            onClick={() => {
                              setCallIdx(idx);
                              setExpandAllTools(false);
                            }}
                            className={cn(
                              'flex w-full flex-col gap-1.5 px-3.5 py-3 text-left text-xs transition-colors cursor-pointer',
                              active
                                ? 'bg-blue-500/10 border-l-2 border-l-blue-500'
                                : 'hover:bg-accent/60 border-l-2 border-l-transparent',
                            )}
                          >
                            {/* Top line: Step #, clock, verdict badge, cost/time */}
                            <div className="flex items-center justify-between gap-2">
                              <div className="flex items-center gap-1.5 min-w-0">
                                <VerdictIcon status={c.verdict?.status} className="shrink-0" />
                                <span className="font-mono font-semibold text-foreground">Step #{c.i}</span>
                                <span className="font-mono text-[11px] text-muted-foreground">{fmtClock(c.at)}</span>
                                <Badge tone={vt} className="text-[10.5px] py-0 px-1.5">
                                  {c.verdict?.label || 'Đúng'}
                                </Badge>
                              </div>
                              <div className="font-mono text-[11px] text-muted-foreground tabular-nums shrink-0">
                                <span className="text-foreground font-medium">{fmtUsd(c.usd)}</span> · {fmtSecs(c.secs)}
                              </div>
                            </div>

                            {/* Model thought title */}
                            {c.thought_title && (
                              <div className="text-[12.5px] font-medium text-foreground line-clamp-1">
                                {c.thought_title}
                              </div>
                            )}

                            {/* What agent did */}
                            <div className="font-mono text-[11px] text-muted-foreground truncate">
                              {c.action_summary || (c.tools.length ? c.tools.map((t) => t.name).join(', ') : 'Trả lời văn bản')}
                            </div>

                            {/* Row Tags */}
                            {c.row_tags && c.row_tags.length > 0 && (
                              <div className="flex flex-wrap gap-1 pt-0.5">
                                {c.row_tags.map((tg) => (
                                  <Badge key={tg.id} tone={tg.tone} className="text-[10px] py-0 px-1.5 leading-4">
                                    {tg.label}
                                  </Badge>
                                ))}
                              </div>
                            )}
                          </button>
                        );
                      })
                    )}
                  </div>
                </Card>

                {/* Right Deep Step Inspector */}
                <Card className="lg:col-span-7 flex flex-col min-w-0">
                  {selCall && (
                    <>
                      <CardHeader
                        title={
                          <span className="inline-flex items-center gap-2">
                            <span>Step #{selCall.i}</span>
                            <Badge tone={verdictTone(selCall.verdict)} dot>
                              {selCall.verdict?.label || 'Đúng'}
                            </Badge>
                            <span className="font-mono text-xs font-normal text-muted-foreground">
                              phút {fmtClock(selCall.at)} · {fmtSecs(selCall.secs)} · {fmtUsd(selCall.usd)}
                            </span>
                          </span>
                        }
                        action={
                          <div className="flex items-center gap-1">
                            <Button
                              size="icon"
                              variant="secondary"
                              disabled={callIdx === 0}
                              onClick={() => setCallIdx((i) => Math.max(0, i - 1))}
                              title="Bước trước"
                            >
                              <ChevronLeft className="h-4 w-4" />
                            </Button>
                            <Button
                              size="icon"
                              variant="secondary"
                              disabled={callIdx === calls.length - 1}
                              onClick={() => setCallIdx((i) => Math.min(calls.length - 1, i + 1))}
                              title="Bước tiếp"
                            >
                              <ChevronRight className="h-4 w-4" />
                            </Button>
                          </div>
                        }
                      />

                      <div className="p-4 space-y-4 overflow-y-auto max-h-[700px]">
                        {/* 1. Verdict / Classification Explanation */}
                        {selCall.verdict && (
                          <div
                            className={cn(
                              'rounded-xl border p-3.5 space-y-2 text-xs',
                              selCall.verdict.status === 'issue'
                                ? 'border-red-500/35 bg-red-500/8'
                                : selCall.verdict.status === 'warn'
                                  ? 'border-amber-500/35 bg-amber-500/8'
                                  : 'border-emerald-500/30 bg-emerald-500/8',
                            )}
                          >
                            <div className="flex items-center justify-between gap-2">
                              <span className="inline-flex items-center gap-1.5 font-semibold text-foreground">
                                <VerdictIcon status={selCall.verdict.status} />
                                Đánh giá bước #{selCall.i}: {selCall.verdict.label}
                              </span>
                              {selCall.row_tags && selCall.row_tags.length > 0 && (
                                <div className="flex flex-wrap gap-1">
                                  {selCall.row_tags.slice(0, 4).map((tg) => (
                                    <Badge key={tg.id} tone={tg.tone} className="text-[10px]">
                                      {tg.label}
                                    </Badge>
                                  ))}
                                </div>
                              )}
                            </div>
                            <ul className="list-disc pl-4 space-y-1 text-foreground/90">
                              {selCall.verdict.reasons.map((rs, i) => (
                                <li key={i}>{rs}</li>
                              ))}
                            </ul>

                            {selCall.related_losses && selCall.related_losses.length > 0 && (
                              <div className="pt-1.5 border-t border-border/50 flex flex-wrap items-center gap-1.5">
                                <span className="text-[11px] text-muted-foreground">Mục chấm liên quan:</span>
                                {selCall.related_losses.map((rl, i) => (
                                  <button
                                    key={i}
                                    type="button"
                                    onClick={() => setTab('eval')}
                                    title={rl.detail}
                                    className="inline-flex items-center gap-1 rounded-md border border-amber-500/40 bg-background/80 px-2 py-0.5 text-[11px] font-mono text-foreground hover:border-blue-500 cursor-pointer"
                                  >
                                    <ShieldAlert className="h-3 w-3 text-amber-500" />
                                    {rl.label}
                                  </button>
                                ))}
                              </div>
                            )}
                          </div>
                        )}

                        {/* Compact Step Metrics */}
                        <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs">
                          <div className="rounded-lg border border-border bg-muted/30 p-2.5">
                            <div className="text-[11px] text-muted-foreground">Prompt / Cache</div>
                            <div className="font-mono font-semibold">
                              {fmtTok(selCall.tok.p)} ({fmtPct(selCall.tok.p ? selCall.tok.c / selCall.tok.p : 0)})
                            </div>
                          </div>
                          <div className="rounded-lg border border-border bg-muted/30 p-2.5">
                            <div className="text-[11px] text-muted-foreground">Output / Suy nghĩ</div>
                            <div className="font-mono font-semibold">
                              {fmtTok(selCall.tok.o)} / {fmtTok(selCall.tok.t)}
                            </div>
                          </div>
                          <div className="rounded-lg border border-border bg-muted/30 p-2.5">
                            <div className="text-[11px] text-muted-foreground">TTFT / Trạng thái</div>
                            <div className="font-mono font-semibold">
                              {fmtSecs(selCall.fb)} · HTTP {selCall.status ?? '—'}
                            </div>
                          </div>
                          <div className="rounded-lg border border-border bg-muted/30 p-2.5">
                            <div className="text-[11px] text-muted-foreground">Chi phí cộng dồn</div>
                            <div className="font-mono font-semibold">{fmtUsd(selCall.usd_total)}</div>
                          </div>
                        </div>

                        {selCall.error && (
                          <div className="rounded-lg border border-red-500/30 bg-red-500/10 p-3 font-mono text-xs text-red-500">
                            {selCall.error}
                          </div>
                        )}

                        {/* 2. Model Reasoning & Assistant Text */}
                        {(activeDeep?.thoughts || selCall.thoughts) && (
                          <div className="space-y-1.5">
                            <div className="flex items-center justify-between">
                              <span className="text-xs font-semibold text-foreground">
                                Model suy nghĩ ở Step #{selCall.i}
                              </span>
                              <span className="font-mono text-[11px] text-muted-foreground">
                                {(activeDeep?.thoughts || selCall.thoughts).length.toLocaleString('vi-VN')} ký tự
                              </span>
                            </div>
                            <pre className="max-h-64 overflow-auto rounded-lg border border-border bg-[var(--code-bg)] p-3 font-mono text-xs leading-5 whitespace-pre-wrap break-words">
                              {activeDeep?.thoughts || selCall.thoughts}
                            </pre>
                          </div>
                        )}

                        {(activeDeep?.text || selCall.text) && (
                          <div className="space-y-1.5">
                            <div className="text-xs font-semibold text-foreground">Phản hồi của model</div>
                            <pre className="max-h-56 overflow-auto rounded-lg border border-border bg-[var(--code-bg)] p-3 font-mono text-xs leading-5 whitespace-pre-wrap break-words">
                              {activeDeep?.text || selCall.text}
                            </pre>
                          </div>
                        )}

                        {/* 3. Deep Tool Calls (Click to expand Input Args + Actual Output + Edit Tool/Skill) */}
                        <div className="space-y-2">
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <div className="text-xs font-semibold text-foreground">
                              Hành động của Agent — Tool Calls ({selCall.tools.length})
                              {deepLoading === selCall.i && (
                                <span className="ml-2 font-normal text-muted-foreground">Đang tải đầu vào/kết quả…</span>
                              )}
                            </div>
                            {selCall.tools.length > 0 && (
                              <Button size="sm" variant="ghost" onClick={handleToggleAllTools}>
                                {expandAllTools ? 'Thu gọn tất cả tool' : 'Mở sâu tất cả tool'}
                              </Button>
                            )}
                          </div>

                          {deepErr && (
                            <div className="rounded-lg border border-amber-500/35 bg-amber-500/10 px-3 py-2 text-xs text-amber-700 dark:text-amber-300">
                              Không tải được chi tiết sâu của bước #{selCall.i}: {deepErr}
                            </div>
                          )}

                          {selCall.tools.length === 0 ? (
                            <div className="rounded-lg border border-border bg-muted/20 px-3 py-2.5 text-xs text-muted-foreground">
                              Bước này model không gọi tool (chỉ suy nghĩ / trả lời).
                            </div>
                          ) : (
                            <div className="space-y-2">
                              {selCall.tools.map((t, ti) => {
                                const dt: DeepCallTool | undefined = activeDeep?.tools[ti];
                                const key = `${selCall.i}:${ti}`;
                                const isOpen = Boolean(expandedTools[key]);
                                const failed = dt ? dt.failed : Boolean(t.failed);
                                const skillName =
                                  dt?.skill_name || (t.name === 'skill_view' ? t.brief.trim() : null);
                                const skillDoc = dt?.skill_doc || (skillName ? `skills/${skillName}.md` : null);
                                const meta = sctx?.tools_meta?.[t.name];

                                return (
                                  <div
                                    key={key}
                                    className={cn(
                                      'rounded-xl border transition-colors overflow-hidden',
                                      failed
                                        ? 'border-red-500/40 bg-red-500/5'
                                        : isOpen
                                          ? 'border-blue-500/45 bg-card'
                                          : 'border-border bg-muted/20',
                                    )}
                                  >
                                    {/* Clickable Tool Header */}
                                    <div className="flex flex-wrap items-center justify-between gap-2 px-3 py-2.5">
                                      <button
                                        type="button"
                                        onClick={() => toggleToolCard(key)}
                                        className="flex flex-1 items-center gap-2 text-left min-w-0 cursor-pointer"
                                      >
                                        {isOpen ? (
                                          <ChevronDown className="h-3.5 w-3.5 text-blue-500 shrink-0" />
                                        ) : (
                                          <ChevronRight className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
                                        )}
                                        <span
                                          className="h-2 w-2 rounded-xs shrink-0"
                                          style={{ backgroundColor: KIND_META[t.kind]?.color || '#3b82f6' }}
                                        />
                                        <span className="font-mono text-xs font-semibold text-foreground shrink-0">
                                          {t.name}
                                        </span>
                                        {failed ? (
                                          <Badge tone="bad" className="text-[10px] py-0">
                                            Lỗi
                                          </Badge>
                                        ) : (
                                          <Badge tone="good" className="text-[10px] py-0">
                                            OK
                                          </Badge>
                                        )}
                                        {meta?.plugin && (
                                          <Badge tone="mono" className="text-[10px] py-0 hidden sm:inline-flex">
                                            plugin: {meta.plugin}
                                          </Badge>
                                        )}
                                        <span className="font-mono text-[11.5px] text-muted-foreground truncate">
                                          {t.brief}
                                        </span>
                                      </button>

                                      <div className="flex items-center gap-1.5 shrink-0">
                                        {skillDoc && (
                                          <Button
                                            size="sm"
                                            variant="secondary"
                                            onClick={() => openSkillInspector(skillDoc, `Skill: ${skillName}`)}
                                          >
                                            <BookOpen className="h-3 w-3" /> Soi Skill
                                          </Button>
                                        )}
                                        <a
                                          href={`#/cau-hinh?tab=tools&tool=${encodeURIComponent(t.name)}`}
                                          className="no-underline"
                                          title={`Mở cấu hình tool ${t.name} trong Studio`}
                                        >
                                          <Button size="sm" variant="ghost">
                                            <Sliders className="h-3 w-3" /> Sửa Tool
                                          </Button>
                                        </a>
                                      </div>
                                    </div>

                                    {/* Preview result brief when collapsed & failed */}
                                    {!isOpen && failed && t.result_brief && (
                                      <div className="border-t border-red-500/20 bg-red-500/8 px-3 py-1.5 font-mono text-[11px] text-red-700 dark:text-red-300 truncate">
                                        {t.result_brief}
                                      </div>
                                    )}

                                    {/* Level 3 Drill-Down: Full Input Args + Full Tool Output */}
                                    {isOpen && (
                                      <div className="border-t border-border bg-background p-3 space-y-3 text-xs">
                                        <div className="space-y-1">
                                          <div className="flex items-center justify-between text-[11px] font-semibold text-muted-foreground">
                                            <span>Đầu vào (Arguments)</span>
                                            {skillDoc && (
                                              <a
                                                href={`#/cau-hinh?doc=${encodeURIComponent(skillDoc)}&mode=edit`}
                                                className="inline-flex items-center gap-1 text-blue-600 dark:text-blue-400 hover:underline no-underline"
                                              >
                                                <PencilLine className="h-3 w-3" /> Sửa {skillDoc}
                                              </a>
                                            )}
                                          </div>
                                          <pre className="max-h-60 overflow-auto rounded-lg border border-border bg-[var(--code-bg)] p-2.5 font-mono text-[11.5px] leading-5 whitespace-pre-wrap break-words">
                                            {dt ? dt.args || '(không có tham số)' : deepLoading === selCall.i ? 'Đang tải…' : t.brief}
                                          </pre>
                                        </div>

                                        <div className="space-y-1">
                                          <div className="flex items-center justify-between text-[11px] font-semibold">
                                            <span className={failed ? 'text-red-500' : 'text-muted-foreground'}>
                                              Kết quả trả về cho model (Tool Output)
                                            </span>
                                            {dt && !dt.has_result && (
                                              <span className="text-muted-foreground font-normal">
                                                (bước cuối hoặc chuyển hội thoại — không có lượt gửi kết quả tiếp theo)
                                              </span>
                                            )}
                                          </div>
                                          <pre
                                            className={cn(
                                              'max-h-72 overflow-auto rounded-lg border p-2.5 font-mono text-[11.5px] leading-5 whitespace-pre-wrap break-words',
                                              failed
                                                ? 'border-red-500/40 bg-red-500/8 text-red-800 dark:text-red-200'
                                                : 'border-border bg-[var(--code-bg)] text-foreground',
                                            )}
                                          >
                                            {dt
                                              ? dt.has_result
                                                ? dt.result || '(rỗng)'
                                                : '—'
                                              : deepLoading === selCall.i
                                                ? 'Đang tải kết quả trả về…'
                                                : t.result_brief || '—'}
                                          </pre>
                                        </div>
                                      </div>
                                    )}
                                  </div>
                                );
                              })}
                            </div>
                          )}
                        </div>

                        {/* 4. Optional Prompt Input Preview for Step 1 / Conversation Start */}
                        {activeDeep?.prompt_text && (
                          <details className="rounded-xl border border-border bg-muted/20">
                            <summary className="px-3.5 py-2.5 text-xs font-semibold text-foreground cursor-pointer select-none">
                              Đầu vào Prompt / Tin nhắn gửi model ở bước #{selCall.i} (bấm để mở)
                            </summary>
                            <pre className="max-h-64 overflow-auto border-t border-border bg-[var(--code-bg)] p-3 font-mono text-[11.5px] leading-5 whitespace-pre-wrap break-words">
                              {activeDeep.prompt_text}
                            </pre>
                          </details>
                        )}
                      </div>
                    </>
                  )}
                </Card>
              </div>
            </>
          )}
        </div>
      )}

      {/* TAB 2: Grader + Top 3 Suggestions */}
      {tab === 'eval' && (
        <div className="space-y-4">
          <Card>
            <CardHeader
              title="Phân tích điểm chấm"
              subtitle={
                g.kind === 'rubric'
                  ? `Judge: ${g.judge || '—'} · Đạt ${fmtNum(g.points, 1)}/${fmtNum(g.possible)}`
                  : g.kind === 'package'
                    ? `0,4×${fmtScore(g.mean_p)} + 0,6×${fmtPct(g.hard_rate)}×${fmtScore(g.objective_raw)}`
                    : undefined
              }
            />
            <div className="p-4">
              {g.kind === 'denied' ? (
                <EmptyState
                  title="Chưa mở quyền đọc phần chấm"
                  desc="Thêm lượt này vào grader-allow.json để xem phân tích chấm."
                />
              ) : g.kind === 'none' ? (
                <EmptyState title={g.empty ? 'Thư mục chấm trống' : 'Không có thư mục chấm'} />
              ) : g.kind === 'failed' ? (
                <EmptyState
                  title={g.exec_status === 'ERR_NO_SUBMISSION' ? 'Không có tệp nộp: bộ chấm không chấm' : `Bộ chấm không chấm được (${g.exec_status})`}
                  desc={`Bộ chấm ghi ${g.exec_status}${g.note ? ` · ${g.note}` : ''}. Không có điểm từng phần; xem mục Sự cố máy ở trên để biết vì sao.`}
                />
              ) : g.kind === 'rubric' && g.items ? (
                <div className="space-y-3">
                  {(() => {
                    const lost = g.items.filter((x) => x.lost > 0).sort((a, b) => b.lost - a.lost);
                    const kept = g.items.filter((x) => x.lost <= 0).sort((a, b) => b.w - a.w);
                    return (
                      <>
                        <div className="flex items-center justify-between text-xs">
                          <span className="font-semibold text-foreground">Mất điểm ở {lost.length} tiêu chí</span>
                          {kept.length > 0 && (
                            <Button size="sm" variant="ghost" onClick={() => setShowPassed((v) => !v)}>
                              {showPassed ? 'Ẩn tiêu chí đạt' : `Xem ${kept.length} tiêu chí đạt`}
                            </Button>
                          )}
                        </div>
                        <div className="space-y-2">
                          {lost.map((x) => (
                            <div key={x.i} className="rounded-lg border border-border bg-muted/25 p-3 space-y-1.5">
                              <div className="flex items-start justify-between gap-3">
                                <div className="text-[13px] font-medium text-foreground">
                                  {x.criterion || `(Tiêu chí #${x.i})`}
                                </div>
                                <Badge tone="bad" className="font-mono shrink-0">
                                  −{fmtNum(x.lost, 1)} (#{x.i})
                                </Badge>
                              </div>
                              {x.reason && <p className="text-xs text-muted-foreground">{x.reason}</p>}
                              {x.related && x.related.length > 0 && (
                                <div className="flex flex-wrap items-center gap-1.5 pt-1">
                                  <span className="text-[11px] text-muted-foreground">Bước liên quan:</span>
                                  {x.related.map((ref, ri) => {
                                    const ci = refCallIndex(ref);
                                    return (
                                      <button
                                        key={`${ci}-${ri}`}
                                        type="button"
                                        onClick={() => jumpToCall(ci)}
                                        className="rounded border border-border bg-card px-2 py-0.5 font-mono text-[11px] hover:border-blue-500 hover:text-blue-500 cursor-pointer"
                                      >
                                        Step #{ci}
                                      </button>
                                    );
                                  })}
                                </div>
                              )}
                            </div>
                          ))}
                        </div>
                        {showPassed && kept.length > 0 && (
                          <div className="space-y-1.5 pt-2 border-t border-border">
                            {kept.map((x) => (
                              <div
                                key={x.i}
                                className="flex items-center justify-between gap-2 rounded-lg border border-border/60 px-3 py-2 text-xs"
                              >
                                <span className="text-muted-foreground">{x.criterion}</span>
                                <Badge tone="good" className="font-mono shrink-0">
                                  +{fmtNum(x.got, 1)}
                                </Badge>
                              </div>
                            ))}
                          </div>
                        )}
                      </>
                    );
                  })()}
                </div>
              ) : g.kind === 'package' && g.scenarios ? (
                <div className="space-y-4">
                  <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
                    <KpiCard label="mean_p" value={fmtScore(g.mean_p)} />
                    <KpiCard label="Cổng cứng (h=1)" value={fmtPct(g.hard_rate)} />
                    <KpiCard label="Mục tiêu O′" value={fmtScore(g.objective_raw)} />
                    {g.shape === 'items' ? (
                      <KpiCard
                        label="Sổ phủ yêu cầu cứng"
                        value={fmtPct(g.register?.recall_hard)}
                        sub={`${fmtNum(g.register?.rows_filed)} dòng${g.register?.missing_hard ? ` · thiếu ${g.register.missing_hard}` : ''}`}
                      />
                    ) : (
                      <KpiCard
                        label="Sổ sai dòng"
                        value={`${fmtNum(g.register?.wrong_rows)} / ${fmtNum(g.register?.rows_judged)}`}
                      />
                    )}
                  </div>
                  <div className="divide-y divide-border/60 rounded-lg border border-border">
                    {g.scenarios.map((s) => (
                      <div key={s.id} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2.5 text-xs">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-mono font-semibold min-w-12 whitespace-nowrap">{s.id}</span>
                          {s.failed.length ? (
                            <div className="flex flex-wrap items-center gap-1.5">
                              {s.failed.map((f) => {
                                const rels = s.failed_related?.[f] || [];
                                return (
                                  <span key={f} className="inline-flex items-center gap-1">
                                    <Badge tone={g.shape === 'items' && !(s.hard_failed || []).includes(f) && s.hard_ok !== false ? 'warn' : 'bad'}>
                                      {f}
                                      {(s.hard_failed || []).includes(f) ? ' · cứng' : ''}
                                    </Badge>
                                    {rels.map((r, ri) => {
                                      const ci = refCallIndex(r);
                                      return (
                                        <button
                                          key={`${f}-${ci}-${ri}`}
                                          type="button"
                                          onClick={() => jumpToCall(ci)}
                                          className="rounded border border-border bg-card px-1.5 py-0.5 font-mono text-[10.5px] hover:border-blue-500 hover:text-blue-500 cursor-pointer"
                                        >
                                          Step #{ci}
                                        </button>
                                      );
                                    })}
                                  </span>
                                );
                              })}
                            </div>
                          ) : (
                            <Badge tone="good" dot>
                              Đạt phép kiểm
                            </Badge>
                          )}
                        </div>
                        <span className="font-mono font-semibold tabular-nums">
                          {s.score != null ? fmtScore(s.score) : fmtScore(s.part_p)}
                        </span>
                      </div>
                    ))}
                  </div>
                  {g.missing_families && g.missing_families.length > 0 && (
                    <div className="flex flex-wrap items-center gap-1.5 text-xs">
                      <span className="text-muted-foreground">Họ thiếu trong sổ:</span>
                      {g.missing_families.map((f) => (
                        <Badge key={f} tone="warn">
                          {f}
                        </Badge>
                      ))}
                    </div>
                  )}
                </div>
              ) : (
                <EmptyState title="Định dạng phần chấm chưa hỗ trợ chi tiết" />
              )}
            </div>
          </Card>

          <TopSuggestionsBar
            query={`run=${encodeURIComponent(d.id)}`}
            allHref={`#/goi-y?bai=${encodeURIComponent(d.task)}`}
            onToast={onToast}
          />
        </div>
      )}

      {/* TAB 3: Task Statement + Input Files Explorer & Previewer <-> Deliverables Split-Pane */}
      {tab === 'io' && (
        <div className="grid gap-4 lg:grid-cols-2 items-start">
          <Card>
            <CardHeader
              title="Đề bài & Tệp hồ sơ (Task Spec)"
              subtitle={d.task_context?.source || `docs/tasks/de/*/${d.task}/`}
            />
            <div className="p-4">
              <TaskSpecPanel
                task={d.task}
                mode="inline"
                fallbackContext={
                  d.task_context
                    ? { ...d.task_context, outline: d.task_context.outline.map((o) => (typeof o === 'string' ? o : o.text)) }
                    : null
                }
                onToast={onToast}
                onExpandModal={(f) => setQuickTaskFile(f ?? null)}
              />
            </div>
          </Card>

          <Card>
            <CardHeader title={`Bài nộp & Lời kết (${d.deliverables?.total_files ?? 0} tệp)`} />
            <div className="p-4 space-y-4">
              {d.deliverables && d.deliverables.files.length > 0 ? (
                <div className="space-y-2">
                  {d.deliverables.files.map((f) => (
                    <details key={f.path} className="rounded-lg border border-border bg-muted/25">
                      <summary className="flex items-center justify-between gap-2 px-3 py-2 text-xs font-mono cursor-pointer select-none">
                        <span className="font-semibold truncate">{f.path}</span>
                        <span className="text-muted-foreground shrink-0">{fmtBytes(f.size)}</span>
                      </summary>
                      {f.preview?.text && (
                        <pre className="max-h-56 overflow-auto border-t border-border bg-[var(--code-bg)] p-3 font-mono text-[11.5px] whitespace-pre-wrap break-words">
                          {f.preview.text}
                        </pre>
                      )}
                    </details>
                  ))}
                </div>
              ) : (
                <div className="text-xs text-muted-foreground">Không có tệp deliverable nào trong thư mục lượt.</div>
              )}

              <div className="space-y-1.5 pt-2 border-t border-border">
                <div className="text-xs font-semibold">Lời kết (final_message.md)</div>
                {d.final_message ? (
                  <pre className="max-h-[340px] overflow-auto rounded-lg border border-border bg-[var(--code-bg)] p-3 font-mono text-xs whitespace-pre-wrap break-words">
                    {d.final_message}
                  </pre>
                ) : (
                  <div className="text-xs text-muted-foreground">Không có final_message.md</div>
                )}
              </div>
            </div>
          </Card>
        </div>
      )}

      {/* TAB 4: Deep Skill, Tool & Token Breakdown with 1-click Edit in Studio */}
      {tab === 'tools' && (
        <div className="space-y-4">
          {/* Skills & Prompt Card */}
          <Card>
            <CardHeader
              title="Skill & Prompt sử dụng trong lượt"
              subtitle="Bấm Soi nội dung để xem chi tiết từng mục trong skill, hoặc Sửa để chỉnh trực tiếp ở Studio"
              icon={<BookOpen className="h-4 w-4" />}
            />
            <div className="p-4 space-y-2.5 text-xs">
              {!sctx ? (
                <EmptyState title="Không có thông tin skill của lượt này" />
              ) : (
                <>
                  {/* System Prompt row */}
                  <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border bg-muted/25 px-3.5 py-2.5">
                    <div className="flex items-center gap-2 min-w-0">
                      <FileCode2 className="h-4 w-4 text-blue-500 shrink-0" />
                      <div className="min-w-0">
                        <div className="font-mono font-semibold text-foreground">{sctx.prompt_doc}</div>
                        <div className="text-[11px] text-muted-foreground">Prompt hệ thống của lượt này</div>
                      </div>
                    </div>
                    <div className="flex items-center gap-1.5">
                      <Button
                        size="sm"
                        variant="secondary"
                        onClick={() => openSkillInspector(sctx.prompt_doc, `Prompt hệ thống (${sctx.prompt_doc})`)}
                      >
                        Soi nội dung
                      </Button>
                      <a href={`#/cau-hinh?doc=${encodeURIComponent(sctx.prompt_doc)}&mode=edit`} className="no-underline">
                        <Button size="sm" variant="primary">
                          <PencilLine className="h-3 w-3" /> Sửa
                        </Button>
                      </a>
                    </div>
                  </div>

                  {/* In-prompt Skills */}
                  {sctx.in_prompt.map((sk) => (
                    <div
                      key={`card-in-${sk.name}`}
                      className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-blue-500/25 bg-blue-500/5 px-3.5 py-2.5"
                    >
                      <div className="flex items-center gap-2 min-w-0">
                        <BookOpen className="h-4 w-4 text-blue-500 shrink-0" />
                        <div className="min-w-0">
                          <div className="flex items-center gap-2">
                            <span className="font-mono font-semibold text-foreground">{sk.name}</span>
                            <Badge tone="primary">Nạp sẵn vào prompt</Badge>
                            {sk.size != null && (
                              <span className="text-[11px] text-muted-foreground font-mono">{fmtBytes(sk.size)}</span>
                            )}
                          </div>
                          <div className="font-mono text-[11px] text-muted-foreground">{sk.doc}</div>
                        </div>
                      </div>
                      <div className="flex items-center gap-1.5">
                        <Button
                          size="sm"
                          variant="secondary"
                          onClick={() => openSkillInspector(sk.doc, `Skill: ${sk.name}`)}
                        >
                          Soi nội dung
                        </Button>
                        <a href={`#/cau-hinh?doc=${encodeURIComponent(sk.doc)}&mode=edit`} className="no-underline">
                          <Button size="sm" variant="primary">
                            <PencilLine className="h-3 w-3" /> Sửa Skill
                          </Button>
                        </a>
                      </div>
                    </div>
                  ))}

                  {/* Dynamically opened skills (skill_view) */}
                  {sctx.opened.map((sk) => (
                    <div
                      key={`card-op-${sk.name}`}
                      className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-emerald-500/25 bg-emerald-500/5 px-3.5 py-2.5"
                    >
                      <div className="flex items-center gap-2 min-w-0">
                        <Sparkles className="h-4 w-4 text-emerald-500 shrink-0" />
                        <div className="min-w-0">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span className="font-mono font-semibold text-foreground">{sk.name}</span>
                            <Badge tone="good">Mở qua skill_view ×{sk.views || 1}</Badge>
                            {(sk.steps || []).map((si) => (
                              <button
                                key={si}
                                type="button"
                                onClick={() => jumpToCall(si)}
                                className="rounded border border-border bg-card px-1.5 py-0.5 font-mono text-[10.5px] hover:border-blue-500 cursor-pointer"
                              >
                                Step #{si}
                              </button>
                            ))}
                          </div>
                          <div className="font-mono text-[11px] text-muted-foreground">{sk.doc}</div>
                        </div>
                      </div>
                      <div className="flex items-center gap-1.5">
                        <Button
                          size="sm"
                          variant="secondary"
                          onClick={() => openSkillInspector(sk.doc, `Skill: ${sk.name}`)}
                        >
                          Soi nội dung
                        </Button>
                        <a href={`#/cau-hinh?doc=${encodeURIComponent(sk.doc)}&mode=edit`} className="no-underline">
                          <Button size="sm" variant="primary">
                            <PencilLine className="h-3 w-3" /> Sửa Skill
                          </Button>
                        </a>
                      </div>
                    </div>
                  ))}

                  {sctx.in_prompt.length === 0 && sctx.opened.length === 0 && (
                    <div className="text-muted-foreground px-1">
                      Lượt này chạy ở chế độ không nạp skill nào (`TEAM_SKILLS=0`).
                    </div>
                  )}
                </>
              )}
            </div>
          </Card>

          <div className="grid gap-4 lg:grid-cols-2">
            {/* Tools with error rate + Edit Tool link */}
            <Card>
              <CardHeader
                title={`Tools đã gọi (${fmtNum(d.tool_calls)})`}
                subtitle="Bấm Sửa để mở tab Tool & Env tương ứng trong Studio"
              />
              <div className="p-4 space-y-2.5">
                {!d.tools || !Object.keys(d.tools).length ? (
                  <EmptyState title="Không có nhật ký tool" />
                ) : (
                  (() => {
                    const ranked = Object.entries(d.tools).sort((a, b) => b[1] - a[1]);
                    const mx = ranked[0][1] || 1;
                    return ranked.map(([name, cnt]) => {
                      const meta = sctx?.tools_meta?.[name];
                      const hasErr = Boolean(meta && meta.errors > 0);
                      return (
                        <div key={name} className="space-y-1">
                          <div className="flex items-center justify-between gap-2 text-xs">
                            <div className="flex items-center gap-1.5 min-w-0">
                              <span className="font-mono font-semibold text-foreground truncate">{name}</span>
                              {meta?.plugin ? (
                                <Badge tone="mono" className="text-[10px] py-0">
                                  plugin
                                </Badge>
                              ) : (
                                <Badge tone="outline" className="text-[10px] py-0">
                                  core
                                </Badge>
                              )}
                              {hasErr && (
                                <Badge tone="bad" className="text-[10px] py-0">
                                  {meta!.errors}/{meta!.seen} lỗi ({fmtPct(meta!.error_rate, 0)})
                                </Badge>
                              )}
                            </div>
                            <div className="flex items-center gap-2 shrink-0">
                              <span className="font-mono font-semibold tabular-nums">{cnt}</span>
                              <a
                                href={`#/cau-hinh?tab=tools&tool=${encodeURIComponent(name)}`}
                                className="inline-flex items-center gap-1 text-[11px] text-blue-600 dark:text-blue-400 hover:underline no-underline"
                              >
                                Sửa <ExternalLink className="h-3 w-3" />
                              </a>
                            </div>
                          </div>
                          <div className="h-2 overflow-hidden rounded-full bg-muted">
                            <div
                              style={{
                                width: `${(cnt / mx) * 100}%`,
                                backgroundColor: hasErr ? '#ef4444' : KIND_META[kindOf(name)]?.color || '#3b82f6',
                              }}
                              className="h-full rounded-full"
                            />
                          </div>
                        </div>
                      );
                    });
                  })()
                )}
              </div>
            </Card>

            {/* Token & Cache + Notes */}
            <Card>
              <CardHeader
                title="Token & Cache"
                subtitle={isNum(d.cache_share) ? `Cache trúng ${fmtPct(d.cache_share, 1)}` : undefined}
              />
              <div className="p-4 space-y-3">
                {!d.tokens?.prompt ? (
                  <EmptyState title="Không có thống kê token" />
                ) : (
                  (() => {
                    const rows: [string, number][] = [
                      ['Prompt mới', d.tokens.prompt - d.tokens.cached],
                      ['Prompt từ cache', d.tokens.cached],
                      ['Output', d.tokens.output],
                      ['Suy nghĩ', d.tokens.thoughts],
                    ];
                    const mx = Math.max(...rows.map((x) => x[1]), 1);
                    return rows.map(([lbl, val]) => (
                      <div key={lbl} className="grid grid-cols-[120px_minmax(0,1fr)_64px] items-center gap-3 text-xs">
                        <span className="text-muted-foreground">{lbl}</span>
                        <div className="h-2.5 overflow-hidden rounded-full bg-muted">
                          <div style={{ width: `${(val / mx) * 100}%` }} className="h-full rounded-full bg-blue-500" />
                        </div>
                        <span className="text-right font-mono font-semibold tabular-nums">{fmtTok(val)}</span>
                      </div>
                    ));
                  })()
                )}
                {d.notes_md && (
                  <div className="pt-3 border-t border-border space-y-1">
                    <div className="text-xs font-semibold">Nhận xét (summary.md)</div>
                    <p className="text-xs text-muted-foreground whitespace-pre-wrap">{d.notes_md}</p>
                  </div>
                )}
              </div>
            </Card>
          </div>
        </div>
      )}

      {/* Skill & Prompt Deep Inspector Drawer */}
      <Drawer
        open={Boolean(inspectDoc)}
        onClose={() => setInspectDoc(null)}
        title={inspectDoc?.label || 'Chi tiết Skill'}
        subtitle={inspectDoc?.path}
      >
        {inspectDoc && (
          <div className="space-y-4 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-2 pb-3 border-b border-border">
              <Tabs
                value={docViewMode}
                onChange={setDocViewMode}
                items={[
                  { id: 'sections', label: `Theo mục (${inspectedSections.length})` },
                  { id: 'raw', label: 'Toàn văn Markdown' },
                ]}
              />
              <a
                href={`#/cau-hinh?doc=${encodeURIComponent(inspectDoc.path)}&mode=edit`}
                onClick={() => setInspectDoc(null)}
                className="no-underline"
              >
                <Button size="sm" variant="primary">
                  <PencilLine className="h-3.5 w-3.5" /> Sửa trong Studio
                </Button>
              </a>
            </div>

            {docLoading ? (
              <div className="py-12 text-center text-muted-foreground">Đang đọc {inspectDoc.path}…</div>
            ) : docErr ? (
              <div className="rounded-lg border border-red-500/30 bg-red-500/10 p-3 text-red-600 dark:text-red-400">
                {docErr}
              </div>
            ) : !inspectedContent ? (
              <EmptyState title="Không đọc được nội dung tệp" />
            ) : docViewMode === 'sections' ? (
              <div className="space-y-2.5">
                {inspectedSections.map((sec, idx) => (
                  <details key={idx} open={idx < 3} className="rounded-xl border border-border bg-background overflow-hidden">
                    <summary className="flex items-center justify-between gap-2 px-3.5 py-2.5 font-semibold text-foreground cursor-pointer select-none bg-muted/30 hover:bg-muted/50">
                      <span className="truncate">{sec.title}</span>
                      <span className="font-mono text-[10.5px] font-normal text-muted-foreground shrink-0">
                        {sec.body.split('\n').length} dòng
                      </span>
                    </summary>
                    <pre className="p-3 font-mono text-[11.5px] leading-5 whitespace-pre-wrap break-words text-foreground/90 border-t border-border bg-[var(--code-bg)]">
                      {sec.body || '(mục tiêu đề)'}
                    </pre>
                  </details>
                ))}
              </div>
            ) : (
              <pre className="rounded-xl border border-border bg-[var(--code-bg)] p-3.5 font-mono text-[11.5px] leading-5 whitespace-pre-wrap break-words">
                {inspectedContent}
              </pre>
            )}
          </div>
        )}
      </Drawer>
      {/* Task Spec Quick View Full-Screen Modal */}
      <TaskQuickViewModal
        task={quickTaskFile !== undefined ? d.task : null}
        initialFile={quickTaskFile ?? null}
        onClose={() => setQuickTaskFile(undefined)}
        onToast={onToast}
      />

      {/* Integrity & Eligibility Audit Drawer */}
      <IntegrityAuditDrawer
        target={auditTarget}
        onClose={() => setAuditTarget(null)}
        onSelectTarget={setAuditTarget}
        onJumpStep={(rid, step) => {
          if (rid === d.id) {
            jumpToCall(step);
          } else {
            location.hash = `#/luot/${encodeURIComponent(rid)}?step=${step}`;
          }
        }}
      />
    </div>
  );
}
