import React, { useEffect, useMemo, useState } from 'react';
import { Eye, RefreshCw, ShieldAlert, ShieldCheck, Sparkles, Wrench } from 'lucide-react';
import type { AIPreviewResponse, AIResultResponse, OverviewData, SuggestionCard, SuggestionsResponse } from '../types';
import { apiGet, apiPost, handoffPatch } from '../lib/api';
import { Badge, Button, Card, Drawer, EmptyState, Tabs, cn } from '../components/ui';

const CATS = [
  { id: 'all', label: 'Tất cả' },
  { id: 'score', label: 'Tăng điểm' },
  { id: 'speed', label: 'Tăng tốc' },
  { id: 'knowledge', label: 'Kiến thức' },
  { id: 'output', label: 'Đề & Output' },
] as const;

export function SuggestionsPage({
  data,
  query,
  onToast,
}: {
  data: OverviewData | null;
  query: URLSearchParams;
  onToast: (m: string) => void;
}) {
  const [task, setTask] = useState(query.get('bai') || '');
  const [harness, setHarness] = useState(query.get('harness') || '');
  const [cat, setCat] = useState<string>(query.get('nhom') || 'all');

  const [resp, setResp] = useState<SuggestionsResponse | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [preview, setPreview] = useState<AIPreviewResponse | null>(null);
  const [drawerOpen, setDrawerOpen] = useState(false);

  const [aiBusy, setAiBusy] = useState(false);
  const [aiResult, setAiResult] = useState<AIResultResponse | null>(null);
  const [aiErr, setAiErr] = useState<string | null>(null);

  const scopeQs = useMemo(() => {
    const p = new URLSearchParams();
    if (task) p.set('task', task);
    if (harness) p.set('harness', harness);
    return p.toString();
  }, [task, harness]);

  const load = () => {
    setErr(null);
    apiGet<SuggestionsResponse>(`/api/suggestions${scopeQs ? `?${scopeQs}` : ''}`)
      .then((d) => {
        setResp(d);
        if (d.ai.configured && d.cards.length) {
          apiGet<AIPreviewResponse>(`/api/suggestions/ai/preview${scopeQs ? `?${scopeQs}` : ''}`)
            .then(setPreview)
            .catch(() => {});
        }
      })
      .catch((e) => setErr(e.message));
  };

  useEffect(() => {
    setAiResult(null);
    setAiErr(null);
    setPreview(null);
    load();
  }, [scopeQs]);

  const openPreview = () => {
    setDrawerOpen(true);
    if (!preview) {
      apiGet<AIPreviewResponse>(`/api/suggestions/ai/preview${scopeQs ? `?${scopeQs}` : ''}`)
        .then(setPreview)
        .catch((e) => onToast(`Lỗi xem payload: ${e.message}`));
    }
  };

  const runAI = async (force: boolean) => {
    if (!resp?.ai.configured) return;
    if (resp.ai.provider === 'anthropic' && !preview?.cached) {
      if (!confirm(`Gửi bản tóm tắt ẩn danh tới Anthropic (${resp.ai.model})? Đây là lần gọi API trả tiền.`)) return;
    }
    setAiBusy(true);
    setAiErr(null);
    const scope: Record<string, unknown> = {};
    if (task) scope.task = task;
    if (harness) scope.harness = harness;
    const res = await apiPost<AIResultResponse>('/api/suggestions/ai', { scope, force });
    setAiBusy(false);
    if (res.ok) {
      setAiResult(res.data);
      onToast(res.data.cached ? 'Đã nạp kết quả lưu từ cache' : 'Model đã hoàn tất phân tích');
    } else {
      setAiErr(res.data.error || `HTTP ${res.status}`);
    }
  };

  const cards = useMemo(() => {
    const all = resp?.cards || [];
    return cat === 'all' ? all : all.filter((c) => c.category === cat);
  }, [resp, cat]);

  const tasks = useMemo(() => {
    const set = new Set((data?.runs || []).filter((r) => r.family === 'hermes').map((r) => r.task));
    if (task) set.add(task);
    return [...set].sort();
  }, [data, task]);

  const harnesses = useMemo(() => {
    const set = new Set((data?.runs || []).filter((r) => r.family === 'hermes').map((r) => r.harness));
    if (harness) set.add(harness);
    return [...set].sort();
  }, [data, harness]);

  const ai = resp?.ai;

  return (
    <div className="space-y-5">
      {/* Header + Filters */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">AI Gợi ý tối ưu</h1>
          <p className="text-xs text-muted-foreground">
            Tầng 1 chạy luật cục bộ (0 USD) · Tầng 2 tổng hợp AI có Leak Guard 2 chiều
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <select
            value={task}
            onChange={(e) => setTask(e.target.value)}
            className="h-8 rounded-lg border border-border bg-card px-2.5 text-xs font-mono text-foreground outline-none focus:border-blue-500"
          >
            <option value="">Mọi bài ({tasks.length})</option>
            {tasks.map((t) => <option key={t} value={t}>{t}</option>)}
          </select>
          <select
            value={harness}
            onChange={(e) => setHarness(e.target.value)}
            className="h-8 rounded-lg border border-border bg-card px-2.5 text-xs font-mono text-foreground outline-none focus:border-blue-500"
          >
            <option value="">Mọi harness Hermes</option>
            {harnesses.map((h) => <option key={h} value={h}>{h}</option>)}
          </select>
        </div>
      </div>

      {/* Compact Tier 2 AI Strip */}
      <Card className="border-t-2 border-t-blue-500 p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2.5 min-w-0">
            <Sparkles className="h-4 w-4 text-blue-500 shrink-0" />
            <span className="text-sm font-semibold">Tầng 2 · Phân tích sâu bằng AI</span>
            {ai ? (
              ai.configured ? (
                <Badge tone={ai.provider === 'mock' ? 'warn' : 'good'} dot>
                  {ai.provider === 'mock' ? 'Mock offline' : `${ai.provider} · ${ai.model}`}
                </Badge>
              ) : (
                <Badge tone="default" dot>Chưa bật (RI_AI_PROVIDER)</Badge>
              )
            ) : null}
            {preview?.cached && <Badge tone="primary">Có cache</Badge>}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <Button size="sm" variant="secondary" onClick={openPreview} disabled={!resp}>
              <Eye className="h-3.5 w-3.5" /> Xem payload
            </Button>
            {aiResult && ai?.configured && (
              <Button size="sm" variant="secondary" disabled={aiBusy} onClick={() => runAI(true)}>
                <RefreshCw className={cn('h-3.5 w-3.5', aiBusy && 'animate-spin')} /> Gọi lại
              </Button>
            )}
            <Button
              size="sm"
              variant="primary"
              disabled={!ai?.configured || aiBusy || !(resp?.cards.length)}
              onClick={() => runAI(false)}
            >
              <Sparkles className="h-3.5 w-3.5" />
              {aiBusy ? 'Đang phân tích…' : 'Phân tích AI'}
            </Button>
          </div>
        </div>

        {ai && !ai.configured && <div className="text-xs text-muted-foreground">{ai.reason}</div>}
        {aiErr && <div className="rounded-lg border border-red-500/30 bg-red-500/10 px-3 py-2 text-xs text-red-500">{aiErr}</div>}

        {aiResult && (
          <div className="space-y-3 pt-3 border-t border-border">
            <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
              <Badge tone="primary">{aiResult.cached ? 'Từ cache' : 'Mới gọi'}</Badge>
              <span>{aiResult.provider} · {aiResult.model}</span>
              {aiResult.usage?.input_tokens != null && (
                <span className="font-mono">{aiResult.usage.input_tokens} in / {aiResult.usage.output_tokens} out tokens</span>
              )}
            </div>
            <div className="grid gap-3 md:grid-cols-2">
              {aiResult.suggestions.map((c) => (
                <SuggestionCardView key={c.id} card={c} onToast={onToast} />
              ))}
            </div>
            {aiResult.rejected.length > 0 && (
              <div className="rounded-lg border border-red-500/30 bg-red-500/8 p-3 text-xs space-y-1">
                <div className="font-semibold text-red-500 flex items-center gap-1.5">
                  <ShieldAlert className="h-3.5 w-3.5" /> {aiResult.rejected.length} bản vá AI bị Leak Guard chặn
                </div>
                {aiResult.rejected.map((r, i) => (
                  <div key={i} className="text-muted-foreground">· {r.title}</div>
                ))}
              </div>
            )}
          </div>
        )}
      </Card>

      {/* Faceted Category Tabs */}
      <Tabs
        value={cat}
        onChange={setCat}
        items={CATS.map((c) => ({
          id: c.id,
          label: c.label,
          count: c.id === 'all' ? resp?.cards.length : resp?.counts[c.id],
        }))}
      />

      {/* Tier 1 Cards Grid */}
      {err ? (
        <EmptyState title="Lỗi tải gợi ý" desc={err} />
      ) : !resp ? (
        <div className="grid gap-3 md:grid-cols-2"><div className="h-44 animate-pulse rounded-xl bg-muted" /><div className="h-44 animate-pulse rounded-xl bg-muted" /></div>
      ) : !cards.length ? (
        <EmptyState title="Không có gợi ý trong nhóm đang chọn" />
      ) : (
        <div className="grid gap-3.5 md:grid-cols-2">
          {cards.map((c) => (
            <SuggestionCardView key={c.id} card={c} onToast={onToast} />
          ))}
        </div>
      )}

      {/* Payload Preview Drawer */}
      <Drawer
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        title="Dữ liệu ẩn danh gửi Tầng 2"
        subtitle={preview ? `Cache key: ${preview.cache_key.slice(0, 12)}` : undefined}
      >
        {!preview ? (
          <div className="h-32 animate-pulse rounded-lg bg-muted" />
        ) : (
          <div className="space-y-3">
            <div className="flex items-center gap-2">
              {preview.leak.ok ? (
                <Badge tone="good" dot><ShieldCheck className="h-3 w-3" /> Leak Guard sạch (0 vi phạm)</Badge>
              ) : (
                <Badge tone="bad" dot><ShieldAlert className="h-3 w-3" /> Chặn {preview.leak.violations.length} dòng</Badge>
              )}
            </div>
            <pre className="rounded-lg border border-border bg-[var(--code-bg)] p-3 font-mono text-[11.5px] overflow-auto max-h-[70vh] whitespace-pre-wrap">
              {JSON.stringify(preview.payload, null, 2)}
            </pre>
          </div>
        )}
      </Drawer>
    </div>
  );
}

function SuggestionCardView({ card, onToast }: { card: SuggestionCard; onToast: (m: string) => void }) {
  const sevTone = card.severity === 'high' ? 'bad' : card.severity === 'medium' ? 'warn' : 'default';
  const catVi: Record<string, string> = { score: 'Tăng điểm', speed: 'Tăng tốc', knowledge: 'Kiến thức', output: 'Đề & Output' };

  return (
    <Card className={cn('flex flex-col justify-between p-4 gap-3 border-l-3', card.severity === 'high' ? 'border-l-red-500' : card.severity === 'medium' ? 'border-l-amber-500' : 'border-l-border')}>
      <div className="space-y-2.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-1.5">
            <Badge tone={sevTone} dot>{card.severity === 'high' ? 'Cao' : card.severity === 'medium' ? 'Vừa' : 'Thấp'}</Badge>
            <Badge tone="outline">{catVi[card.category] || card.category}</Badge>
            {card.source === 'ai' && <Badge tone="primary">AI</Badge>}
          </div>
          <span className="font-mono text-[11px] text-muted-foreground truncate max-w-[180px]">{card.target_skill_or_tool}</span>
        </div>

        <h3 className="text-sm font-semibold leading-snug text-foreground">{card.title}</h3>

        {card.evidence.length > 0 && (
          <ul className="space-y-1 text-xs text-muted-foreground list-disc pl-4">
            {card.evidence.slice(0, 2).map((e, i) => (
              <li key={i}>{e.text}</li>
            ))}
          </ul>
        )}
        {card.rationale && !card.evidence.length && <p className="text-xs text-muted-foreground">{card.rationale}</p>}

        <div className="rounded-lg border border-border bg-muted/35 p-2.5 text-xs space-y-1">
          <div><span className="font-semibold text-foreground">Đề xuất: </span><span className="text-muted-foreground">{card.action}</span></div>
          {card.expected_impact && (
            <div><span className="font-semibold text-foreground">Tác động: </span><span className="text-muted-foreground">{card.expected_impact}</span></div>
          )}
        </div>
      </div>

      <div className="space-y-2 pt-2 border-t border-border/70">
        {card.patch ? (
          <>
            <details className="rounded-lg border border-border bg-[var(--code-bg)]">
              <summary className="px-2.5 py-1.5 text-[11.5px] font-mono text-muted-foreground cursor-pointer select-none">
                Xem đoạn sẽ nối vào {card.patch.doc}
              </summary>
              <pre className="border-t border-border p-2.5 font-mono text-[11px] whitespace-pre-wrap overflow-x-auto">{card.patch.text}</pre>
            </details>
            <Button size="sm" variant="primary" className="w-full" onClick={() => handoffPatch(card.patch!, onToast)}>
              <Wrench className="h-3.5 w-3.5" /> Đưa vào bản nháp Skill & Tool
            </Button>
          </>
        ) : (
          <div className="text-[11.5px] text-muted-foreground">Cần chỉnh tay ở <code className="font-mono text-foreground">{card.target_skill_or_tool}</code> (không có bản vá tự nối).</div>
        )}
      </div>
    </Card>
  );
}
