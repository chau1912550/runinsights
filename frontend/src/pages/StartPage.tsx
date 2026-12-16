import { useEffect, useRef, useState } from 'react';
import { Check, ClipboardCopy, ExternalLink, FastForward, PlugZap, RotateCw } from 'lucide-react';
import agentPrompt from '../../../PROMPT-AGENT.md?raw';
import { Badge, Button, Card, cn } from '../components/ui';

/**
 * The page shown before anything else when this web has no data to show: no local server answers (as on a static
 * host) or the server answers with 0 runs. It types out the prompt a teammate hands to their own coding agent so the
 * agent installs the web, plugs their runs in and starts it.
 */

const REPO = 'https://github.com/chau1912550/runinsights';
const TYPE_MS = 3000; // the whole prompt appears in about 3 seconds, whatever its length and the frame rate

function reducedMotion(): boolean {
  return typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
}

export function StartPage({
  reason,
  detail,
  onRetry,
}: {
  reason: 'no-server' | 'no-data' | 'manual';
  detail?: string;
  onRetry?: () => void;
}) {
  const full = agentPrompt.trim();
  const [shown, setShown] = useState(() => (reducedMotion() ? full.length : 0));
  const [copied, setCopied] = useState(false);
  const boxRef = useRef<HTMLPreElement | null>(null);
  const follow = useRef(true); // keep the newest line in view until the reader scrolls up
  const done = shown >= full.length;

  useEffect(() => {
    if (done) return;
    // by elapsed time, not by frame count: a throttled tab (background, slow machine) still finishes on time
    const from = shown;
    const t0 = performance.now();
    let raf = 0;
    const step = (now: number) => {
      const n = Math.min(full.length, from + Math.ceil(((now - t0) / TYPE_MS) * full.length));
      setShown((cur) => Math.max(cur, n));
      if (n < full.length) raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [done, full.length]);

  useEffect(() => {
    const el = boxRef.current;
    if (el && follow.current && !done) el.scrollTop = el.scrollHeight;
  }, [shown, done]);

  useEffect(() => {
    if (!copied) return;
    const t = window.setTimeout(() => setCopied(false), 2200);
    return () => window.clearTimeout(t);
  }, [copied]);

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(full);
    } catch {
      const ta = document.createElement('textarea');
      ta.value = full;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand('copy');
      ta.remove();
    }
    setCopied(true);
  };

  const status =
    reason === 'no-server'
      ? { tone: 'warn' as const, text: `Chưa có máy chủ trên máy này${detail ? ` (${detail})` : ''}` }
      : reason === 'no-data'
        ? { tone: 'warn' as const, text: 'Máy chủ đang chạy nhưng chưa có lượt chạy nào' }
        : { tone: 'primary' as const, text: 'Hướng dẫn cài cho thành viên mới' };

  const steps = [
    { n: '1', title: 'Chép prompt', body: 'Bấm Sao chép ở khung bên dưới.' },
    { n: '2', title: 'Dán cho agent của bạn', body: 'Claude Code, Antigravity, Cursor… Agent kiểm máy và báo lại trước khi làm.' },
    { n: '3', title: 'Mở web', body: 'Agent bật máy chủ trong WSL, bạn mở http://localhost:8795.' },
  ];

  return (
    <div className="mx-auto max-w-4xl space-y-5 py-2">
      <div className="space-y-2 start-rise">
        <Badge tone={status.tone} dot>
          {status.text}
        </Badge>
        <h1 className="text-2xl font-semibold tracking-tight text-foreground">Bắt đầu với Run Insights</h1>
        <p className="max-w-2xl text-sm leading-6 text-muted-foreground">
          Web này đọc các lượt chạy harness PLE <strong className="text-foreground">trên máy của bạn</strong>: điểm, chỗ mất
          điểm, tiền, số lần gọi model, tool và sự cố máy. Repo chỉ có mã web, không có dữ liệu của ai. Đưa prompt dưới đây
          cho agent của bạn để nó cài web và lắp kết quả của bạn vào.
        </p>
      </div>

      <ol className="grid grid-cols-1 gap-2.5 sm:grid-cols-3">
        {steps.map((s, i) => (
          <li
            key={s.n}
            className="start-rise flex gap-3 rounded-xl border border-border bg-card p-3.5"
            style={{ animationDelay: `${80 + i * 70}ms` }}
          >
            <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-blue-500/12 font-mono text-xs font-semibold text-blue-600 dark:text-blue-400">
              {s.n}
            </span>
            <div className="min-w-0">
              <div className="text-[13px] font-semibold text-foreground">{s.title}</div>
              <div className="text-xs leading-5 text-muted-foreground">{s.body}</div>
            </div>
          </li>
        ))}
      </ol>

      <Card className="start-rise overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-2.5">
          <div className="flex min-w-0 items-center gap-2">
            <PlugZap className="h-4 w-4 shrink-0 text-blue-500" aria-hidden />
            <span className="truncate font-mono text-xs text-foreground">PROMPT-AGENT.md</span>
            <span className="text-[11px] text-muted-foreground tabular-nums">
              {done ? `${full.split('\n').length} dòng` : `${Math.round((100 * shown) / full.length)}%`}
            </span>
          </div>
          <div className="flex items-center gap-1.5">
            {!done && (
              <Button size="sm" variant="ghost" onClick={() => setShown(full.length)}>
                <FastForward className="h-3.5 w-3.5" /> Hiện hết
              </Button>
            )}
            <Button size="sm" variant={copied ? 'secondary' : 'primary'} onClick={copy} aria-live="polite">
              {copied ? <Check className="h-3.5 w-3.5" /> : <ClipboardCopy className="h-3.5 w-3.5" />}
              {copied ? 'Đã chép' : 'Sao chép prompt'}
            </Button>
          </div>
        </div>
        <pre
          ref={boxRef}
          onScroll={(e) => {
            const el = e.currentTarget;
            follow.current = el.scrollHeight - el.scrollTop - el.clientHeight < 24;
          }}
          className="max-h-[52vh] min-h-[240px] overflow-auto whitespace-pre-wrap break-words bg-[var(--code-bg)] px-4 py-3.5 font-mono text-[12.5px] leading-[1.65] text-foreground"
          aria-label="Prompt cho agent"
        >
          {full.slice(0, shown)}
          <span className={cn('start-caret', done && 'start-caret-done')} aria-hidden />
        </pre>
      </Card>

      <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
        <a
          href={REPO}
          target="_blank"
          rel="noreferrer"
          className="inline-flex items-center gap-1 font-medium text-blue-600 no-underline hover:underline dark:text-blue-400"
        >
          <ExternalLink className="h-3.5 w-3.5" /> Mã nguồn trên GitHub
        </a>
        <span aria-hidden>·</span>
        <span>Prompt đầy đủ cũng nằm ở tệp PROMPT-AGENT.md trong repo.</span>
        {onRetry && (
          <Button size="sm" variant="ghost" className="ml-auto" onClick={onRetry}>
            <RotateCw className="h-3.5 w-3.5" /> Thử kết nối lại
          </Button>
        )}
      </div>
    </div>
  );
}
