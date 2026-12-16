import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Archive,
  Check,
  Copy,
  Download,
  ExternalLink,
  Eye,
  FileCode2,
  FileSpreadsheet,
  FileText,
  FolderOpen,
  Image as ImageIcon,
  Mail,
  Maximize2,
  Search,
  X,
} from 'lucide-react';
import type { TaskBundleData, TaskBundleFile, TaskFileDetail } from '../types';
import { apiGet, apiPost, fmtBytes, foldVi } from '../lib/api';
import { Badge, Button, cn, EmptyState, Tabs } from './ui';

const KIND_INFO: Record<string, { label: string; badge: 'bad' | 'good' | 'primary' | 'warn' | 'mono' | 'outline' }> = {
  pdf: { label: 'PDF', badge: 'bad' },
  xlsx: { label: 'XLSX', badge: 'good' },
  docx: { label: 'DOCX', badge: 'primary' },
  eml: { label: 'Email', badge: 'warn' },
  image: { label: 'Ảnh', badge: 'mono' },
  text: { label: 'Văn bản', badge: 'outline' },
  zip: { label: 'ZIP', badge: 'mono' },
  other: { label: 'Khác', badge: 'outline' },
};

function FileKindIcon({ kind, className }: { kind: string; className?: string }) {
  const c = cn('h-3.5 w-3.5 shrink-0', className);
  if (kind === 'pdf') return <FileText className={cn(c, 'text-red-500')} />;
  if (kind === 'xlsx') return <FileSpreadsheet className={cn(c, 'text-emerald-500')} />;
  if (kind === 'docx') return <FileText className={cn(c, 'text-blue-500')} />;
  if (kind === 'eml') return <Mail className={cn(c, 'text-amber-500')} />;
  if (kind === 'image') return <ImageIcon className={cn(c, 'text-cyan-500')} />;
  if (kind === 'zip') return <Archive className={cn(c, 'text-zinc-400')} />;
  return <FileCode2 className={cn(c, 'text-muted-foreground')} />;
}

/** Shared Quick Location helper (opens folder or selects file in Windows Explorer via local server) */
async function triggerOpenLocation(
  task: string,
  path: string | undefined,
  fallbackPath: string,
  onToast?: (m: string) => void,
) {
  try {
    const res = await apiPost<{ ok: boolean; win_path: string; selected?: boolean; error?: string }>(
      '/api/task/open-location',
      { task, path: path || '' },
    );
    if (res.ok && res.data.ok) {
      onToast?.(path ? `Đã định vị tệp trong Explorer` : `Đã mở thư mục đề trong Explorer`);
      return;
    }
    const target = res.data.win_path || fallbackPath;
    await navigator.clipboard?.writeText(target).catch(() => {});
    onToast?.(res.data.error || `Đã chép đường dẫn: ${target}`);
  } catch {
    await navigator.clipboard?.writeText(fallbackPath).catch(() => {});
    onToast?.(`Đã chép đường dẫn: ${fallbackPath}`);
  }
}

/** Rich built-in previewer for PDF, XLSX sheets, DOCX, EML, CSV, Images, Markdown/Text, ZIP */
function FilePreviewCanvas({
  detail,
  loading,
  error,
  tall,
  onOpenLocation,
  onCopyPath,
  onOpenFullModal,
}: {
  detail: TaskFileDetail | null;
  loading: boolean;
  error: string;
  tall?: boolean;
  onOpenLocation: () => void;
  onCopyPath: () => void;
  onOpenFullModal?: () => void;
}) {
  const [sheetIdx, setSheetIdx] = useState(0);

  useEffect(() => {
    setSheetIdx(0);
  }, [detail?.path]);

  if (loading) {
    return (
      <div className="flex h-64 items-center justify-center text-xs text-muted-foreground">
        Đang đọc và dựng bản xem trước tệp…
      </div>
    );
  }
  if (error) {
    return (
      <div className="rounded-lg border border-red-500/30 bg-red-500/10 p-3 text-xs text-red-600 dark:text-red-400">
        {error}
      </div>
    );
  }
  if (!detail) {
    return (
      <EmptyState
        icon={<Eye className="h-5 w-5" />}
        title="Chọn một tệp đề ở danh sách"
        desc="Xem trực tiếp PDF, từng sheet Excel (XLSX), tài liệu Word (DOCX), email (EML), ảnh và bảng số liệu."
      />
    );
  }

  const p = detail.preview;
  const hCls = tall ? 'h-[66vh] min-h-[460px]' : 'h-[420px]';

  return (
    <div className="flex flex-col gap-3 min-w-0">
      {/* File Action Header */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border bg-muted/35 px-3 py-2">
        <div className="flex items-center gap-2 min-w-0">
          <FileKindIcon kind={detail.kind} />
          <div className="min-w-0">
            <div className="font-mono text-xs font-semibold text-foreground truncate" title={detail.path}>
              {detail.name}
            </div>
            <div className="font-mono text-[10.5px] text-muted-foreground truncate" title={detail.win_path}>
              {detail.path} · {fmtBytes(detail.size)}
            </div>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-1.5 shrink-0">
          <Button size="sm" variant="secondary" onClick={onOpenLocation} title="Chọn tệp này trong Windows Explorer">
            <FolderOpen className="h-3.5 w-3.5" /> Explorer
          </Button>
          <Button size="sm" variant="ghost" onClick={onCopyPath} title="Chép đường dẫn Windows">
            <Copy className="h-3.5 w-3.5" />
          </Button>
          <a href={detail.raw_url} target="_blank" rel="noreferrer" className="no-underline">
            <Button size="sm" variant="ghost" title="Mở tệp ở tab trình duyệt mới">
              <ExternalLink className="h-3.5 w-3.5" />
            </Button>
          </a>
          <a href={detail.download_url} className="no-underline">
            <Button size="sm" variant="ghost" title="Tải tệp về máy">
              <Download className="h-3.5 w-3.5" />
            </Button>
          </a>
          {onOpenFullModal && (
            <Button size="sm" variant="primary" onClick={onOpenFullModal} title="Mở rộng xem toàn màn hình">
              <Maximize2 className="h-3.5 w-3.5" /> Phóng to
            </Button>
          )}
        </div>
      </div>

      {/* Format-specific Preview Body */}
      {p.type === 'pdf' && (
        <div className="overflow-hidden rounded-lg border border-border bg-zinc-900">
          <iframe
            key={detail.raw_url}
            src={detail.raw_url}
            title={detail.name}
            className={cn('w-full border-0 bg-white', hCls)}
          />
        </div>
      )}

      {p.type === 'image' && (
        <div className="flex items-center justify-center overflow-auto rounded-lg border border-border bg-muted/25 p-3 max-h-[68vh]">
          <img src={detail.raw_url} alt={detail.name} className="max-w-full max-h-[62vh] rounded object-contain" />
        </div>
      )}

      {p.type === 'xlsx-sheets' && p.sheets && (
        <div className="space-y-2.5">
          <div className="flex flex-wrap items-center gap-1.5">
            {p.sheets.map((s, idx) => (
              <button
                key={`${s.name}-${idx}`}
                type="button"
                onClick={() => setSheetIdx(idx)}
                className={cn(
                  'rounded-md border px-2.5 py-1 text-xs font-medium transition-colors cursor-pointer',
                  idx === sheetIdx
                    ? 'border-emerald-500/60 bg-emerald-500/12 text-emerald-700 dark:text-emerald-300'
                    : 'border-border bg-muted/40 text-muted-foreground hover:text-foreground',
                )}
              >
                {s.name} <span className="font-mono text-[10.5px] opacity-75">({s.total_rows})</span>
              </button>
            ))}
            {p.truncated && (
              <span className="text-[11px] text-muted-foreground">
                Hiển thị {p.sheets.length}/{p.total_sheets} sheet
              </span>
            )}
          </div>

          {(() => {
            const cur = p.sheets[sheetIdx];
            if (!cur || !cur.rows.length) {
              return <div className="rounded-lg border border-border p-6 text-center text-xs text-muted-foreground">Sheet trống.</div>;
            }
            const maxCols = Math.max(...cur.rows.map((r) => r.length), 1);
            return (
              <div className={cn('overflow-auto rounded-lg border border-border bg-background', tall ? 'max-h-[58vh]' : 'max-h-[380px]')}>
                <table className="w-full border-collapse text-left font-mono text-[11.5px]">
                  <tbody className="divide-y divide-border/60">
                    {cur.rows.map((row, ri) => (
                      <tr key={ri} className={ri === 0 ? 'bg-muted/50 font-semibold sticky top-0' : 'hover:bg-accent/40'}>
                        <td className="w-9 border-r border-border/60 bg-muted/30 px-2 py-1 text-right text-[10.5px] text-muted-foreground select-none">
                          {ri + 1}
                        </td>
                        {Array.from({ length: maxCols }).map((_, ci) => (
                          <td key={ci} className="border-r border-border/40 px-2.5 py-1 whitespace-nowrap max-w-[260px] truncate" title={row[ci] || ''}>
                            {row[ci] || ''}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
                {cur.truncated && (
                  <div className="border-t border-border bg-muted/30 px-3 py-1.5 text-[11px] text-muted-foreground">
                    Đang hiển thị {cur.rows.length}/{cur.total_rows} dòng đầu (tối đa 20 cột). Mở Explorer hoặc Tải về để xem toàn bộ.
                  </div>
                )}
              </div>
            );
          })()}
        </div>
      )}

      {p.type === 'csv' && p.rows && (
        <div className={cn('overflow-auto rounded-lg border border-border bg-background', tall ? 'max-h-[60vh]' : 'max-h-[380px]')}>
          <table className="w-full border-collapse text-left font-mono text-[11.5px]">
            <tbody className="divide-y divide-border/60">
              {p.rows.map((row, ri) => (
                <tr key={ri} className={ri === 0 ? 'bg-muted/50 font-semibold sticky top-0' : 'hover:bg-accent/40'}>
                  {row.map((cell, ci) => (
                    <td key={ci} className="border-r border-border/40 px-2.5 py-1 whitespace-nowrap max-w-[260px] truncate" title={cell}>
                      {cell}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {p.type === 'eml' && p.headers && (
        <div className="space-y-3">
          <div className="rounded-lg border border-border bg-muted/25 p-3 text-xs space-y-1">
            {p.headers.subject && <div className="text-sm font-semibold text-foreground">{p.headers.subject}</div>}
            <div className="grid gap-1 pt-1 text-[11.5px]">
              {p.headers.from && <div><span className="text-muted-foreground">From:</span> <span className="font-mono">{p.headers.from}</span></div>}
              {p.headers.to && <div><span className="text-muted-foreground">To:</span> <span className="font-mono">{p.headers.to}</span></div>}
              {p.headers.cc && <div><span className="text-muted-foreground">Cc:</span> <span className="font-mono">{p.headers.cc}</span></div>}
              {p.headers.date && <div><span className="text-muted-foreground">Date:</span> <span className="font-mono">{p.headers.date}</span></div>}
            </div>
            {p.attachments && p.attachments.length > 0 && (
              <div className="flex flex-wrap items-center gap-1.5 pt-2 border-t border-border/60">
                <span className="text-muted-foreground">Đính kèm:</span>
                {p.attachments.map((a, i) => (
                  <Badge key={i} tone="mono">{a.name} ({fmtBytes(a.size)})</Badge>
                ))}
              </div>
            )}
          </div>
          <pre className={cn('overflow-auto rounded-lg border border-border bg-[var(--code-bg)] p-3.5 font-mono text-xs leading-5 whitespace-pre-wrap break-words', tall ? 'max-h-[48vh]' : 'max-h-[320px]')}>
            {p.body || '(Email không có nội dung văn bản)'}
          </pre>
        </div>
      )}

      {(p.type === 'docx-text' || p.type === 'text' || p.type === 'json') && (
        <div className="space-y-1.5">
          <pre className={cn('overflow-auto rounded-lg border border-border bg-[var(--code-bg)] p-3.5 font-mono text-xs leading-5 whitespace-pre-wrap break-words', tall ? 'max-h-[62vh]' : 'max-h-[400px]')}>
            {p.text || '(Tệp trống)'}
          </pre>
          {p.truncated && (
            <div className="text-[11px] text-muted-foreground">
              Đã cắt gọn ở 24 KB để xem nhanh — bấm Explorer hoặc Mở tab mới để đọc toàn tệp.
            </div>
          )}
        </div>
      )}

      {p.type === 'members' && p.members && (
        <div className="space-y-2 max-h-[56vh] overflow-y-auto">
          {p.members.map((m, i) => (
            <div key={i} className="flex items-center justify-between gap-2 rounded-lg border border-border bg-muted/25 px-3 py-2 font-mono text-xs">
              <span className="truncate">{m.name}</span>
              <span className="text-muted-foreground shrink-0">{fmtBytes(m.size)}</span>
            </div>
          ))}
        </div>
      )}

      {(p.type === 'binary' || p.type === 'none') && (
        <EmptyState
          icon={<FolderOpen className="h-5 w-5" />}
          title="Định dạng nhị phân / CAD chuyên dụng"
          desc={p.note || 'Mở trực tiếp tệp này trong Windows Explorer hoặc tải về để xem bằng phần mềm tương ứng.'}
          action={
            <div className="flex items-center gap-2">
              <Button size="sm" variant="primary" onClick={onOpenLocation}>
                <FolderOpen className="h-3.5 w-3.5" /> Định vị trong Explorer
              </Button>
              <a href={detail.download_url} className="no-underline">
                <Button size="sm" variant="secondary">
                  <Download className="h-3.5 w-3.5" /> Tải tệp
                </Button>
              </a>
            </div>
          }
        />
      )}
    </div>
  );
}

/**
 * TaskSpecPanel: embedded inside RunDetailPage ("Đề bài ↔ Bài nộp" left pane)
 * AND powers the full-screen Quick View Modal from anywhere in the app!
 */
export function TaskSpecPanel({
  task,
  mode = 'inline',
  initialFile,
  fallbackContext,
  onToast,
  onExpandModal,
}: {
  task: string;
  mode?: 'inline' | 'modal';
  initialFile?: string | null;
  fallbackContext?: TaskBundleData['context'] | null;
  onToast?: (m: string) => void;
  onExpandModal?: (selectedFile?: string | null) => void;
}) {
  const [bundle, setBundle] = useState<TaskBundleData | null>(null);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState('');

  const [subTab, setSubTab] = useState<'spec' | 'files'>(initialFile ? 'files' : 'spec');
  const [kindFilter, setKindFilter] = useState<string>('all');
  const [folderFilter, setFolderFilter] = useState<string>('');
  const [query, setQuery] = useState('');
  const [copiedLoc, setCopiedLoc] = useState(false);

  // Selected file preview state
  const [selectedPath, setSelectedPath] = useState<string | null>(initialFile || (mode === 'modal' ? 'DE-BAI.md' : null));
  const [previewCache, setPreviewCache] = useState<Record<string, TaskFileDetail>>({});
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewErr, setPreviewErr] = useState('');

  useEffect(() => {
    let alive = true;
    setLoading(true);
    setErr('');
    setBundle(null);
    setPreviewCache({});
    apiGet<TaskBundleData>(`/api/task?task=${encodeURIComponent(task)}`)
      .then((res) => {
        if (!alive) return;
        setBundle(res);
        if (initialFile) {
          setSelectedPath(initialFile);
          setSubTab('files');
        } else if (mode === 'modal') {
          setSelectedPath('DE-BAI.md');
        }
      })
      .catch((e) => alive && setErr(e instanceof Error ? e.message : String(e)))
      .finally(() => alive && setLoading(false));
    return () => {
      alive = false;
    };
  }, [task, mode, initialFile]);

  const loadFilePreview = useCallback(
    async (relPath: string) => {
      setSelectedPath(relPath);
      setPreviewErr('');
      if (previewCache[relPath]) return;
      setPreviewLoading(true);
      try {
        const res = await apiGet<TaskFileDetail>(
          `/api/task/file?task=${encodeURIComponent(task)}&path=${encodeURIComponent(relPath)}`,
        );
        setPreviewCache((prev) => ({ ...prev, [relPath]: res }));
      } catch (e) {
        setPreviewErr(e instanceof Error ? e.message : String(e));
      } finally {
        setPreviewLoading(false);
      }
    },
    [task, previewCache],
  );

  useEffect(() => {
    if (selectedPath && bundle) {
      loadFilePreview(selectedPath);
    }
  }, [selectedPath, bundle, loadFilePreview]);

  const filteredFiles = useMemo(() => {
    if (!bundle) return [];
    const words = foldVi(query).split(/\s+/).filter(Boolean);
    return bundle.files.filter((f) => {
      if (kindFilter !== 'all' && f.kind !== kindFilter) return false;
      if (folderFilter && f.folder !== folderFilter) return false;
      if (words.length) {
        const hay = foldVi(`${f.path} ${f.name} ${f.kind}`);
        if (!words.every((w) => hay.includes(w))) return false;
      }
      return true;
    });
  }, [bundle, kindFilter, folderFilter, query]);

  const copyFolderPath = async () => {
    if (!bundle) return;
    try {
      await navigator.clipboard.writeText(bundle.folder_win);
      setCopiedLoc(true);
      onToast?.(`Đã chép: ${bundle.folder_win}`);
      window.setTimeout(() => setCopiedLoc(false), 1600);
    } catch {
      onToast?.('Không sao chép được đường dẫn');
    }
  };

  if (loading) {
    return <div className="p-6 text-center text-xs text-muted-foreground">Đang đọc đề bài & danh sách tệp hồ sơ…</div>;
  }
  if (err || !bundle) {
    if (fallbackContext) {
      return (
        <div className="space-y-3">
          <div className="rounded-lg border border-amber-500/35 bg-amber-500/10 px-3 py-2 text-xs text-amber-800 dark:text-amber-300">
            Máy chủ `server.py` chưa có API `/api/task` ({err || 'bản cũ'}). Khởi động lại `server.py` trong WSL để bật Quick Location và xem trước toàn bộ tệp hồ sơ.
          </div>
          {fallbackContext.title && <div className="text-sm font-semibold text-foreground">{fallbackContext.title}</div>}
          {fallbackContext.facts.length > 0 && (
            <div className="grid gap-1.5 rounded-lg border border-border bg-muted/25 p-3 text-xs">
              {fallbackContext.facts.map((f, i) => (
                <div key={i} className="grid grid-cols-[112px_minmax(0,1fr)] gap-2">
                  <span className="text-muted-foreground font-medium">{f.k}</span>
                  <span className="text-foreground break-words">{f.v}</span>
                </div>
              ))}
            </div>
          )}
          <pre className="max-h-[440px] overflow-auto rounded-lg border border-border bg-[var(--code-bg)] p-3 font-mono text-xs leading-5 whitespace-pre-wrap break-words">
            {fallbackContext.text}
          </pre>
        </div>
      );
    }
    return (
      <EmptyState
        title="Không đọc được đề bài & tệp hồ sơ"
        desc={
          err?.includes('không có địa chỉ này')
            ? 'Máy chủ server.py đang chạy bản cũ chưa có API /api/task. Hãy khởi động lại server.py trong WSL rồi tải lại trang (Ctrl + Shift + R).'
            : err || `Chưa thấy docs/tasks/de/*/${task}/DE-BAI.md`
        }
      />
    );
  }

  const activeDetail = selectedPath ? previewCache[selectedPath] || null : null;
  const kindCounts = Object.entries(bundle.by_kind).sort((a, b) => b[1] - a[1]);

  const quickLocationBar = (
    <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border bg-muted/35 px-3 py-2 text-xs">
      <div className="flex items-center gap-2 min-w-0">
        <FolderOpen className="h-3.5 w-3.5 text-blue-500 shrink-0" />
        <code className="font-mono text-[11px] text-foreground truncate" title={bundle.folder_win}>
          {bundle.folder_win}
        </code>
      </div>
      <div className="flex flex-wrap items-center gap-1.5 shrink-0">
        <Button
          size="sm"
          variant="primary"
          onClick={() => triggerOpenLocation(task, undefined, bundle.folder_win, onToast)}
          title="Mở thẳng thư mục đề bài trong Windows Explorer"
        >
          <FolderOpen className="h-3.5 w-3.5" /> Mở thư mục
        </Button>
        <Button size="sm" variant="secondary" onClick={copyFolderPath} title="Chép đường dẫn thư mục đề">
          {copiedLoc ? <Check className="h-3.5 w-3.5 text-emerald-500" /> : <Copy className="h-3.5 w-3.5" />}
          <span>{copiedLoc ? 'Đã chép' : 'Chép path'}</span>
        </Button>
        {bundle.source_url && (
          <a href={bundle.source_url} target="_blank" rel="noreferrer" className="no-underline">
            <Button size="sm" variant="ghost" title="Mở trang đề bài gốc trên HuggingFace">
              <ExternalLink className="h-3.5 w-3.5" /> Gốc
            </Button>
          </a>
        )}
        {mode === 'inline' && onExpandModal && (
          <Button size="sm" variant="secondary" onClick={() => onExpandModal(selectedPath)} title="Mở Quick View toàn màn hình">
            <Maximize2 className="h-3.5 w-3.5" /> Quick View
          </Button>
        )}
      </div>
    </div>
  );

  // Full Quick View Modal Layout: 2-Column Split Pane (Left: Spec + File Tree | Right: Rich Previewer)
  if (mode === 'modal') {
    return (
      <div className="flex flex-col gap-3 h-full min-h-0">
        {quickLocationBar}

        <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 flex-1 min-h-0">
          {/* Left Rail: Quick Spec summary + Filterable Input Files */}
          <div className="lg:col-span-4 flex flex-col gap-2.5 min-h-0 rounded-xl border border-border bg-muted/20 p-3">
            <div className="space-y-1">
              {bundle.context.title && <div className="text-xs font-semibold text-foreground">{bundle.context.title}</div>}
              <div className="text-[11px] text-muted-foreground">
                {bundle.total_files} tệp · {fmtBytes(bundle.total_bytes)}
              </div>
            </div>

            <div className="relative">
              <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
              <input
                type="search"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Tìm tệp PDF, XLSX, DOCX, EML…"
                className="h-8 w-full rounded-lg border border-border bg-background pl-8 pr-2.5 text-xs outline-none focus:border-blue-500"
              />
            </div>

            <div className="flex flex-wrap gap-1">
              <button
                type="button"
                onClick={() => setKindFilter('all')}
                className={cn(
                  'rounded-full border px-2 py-0.5 text-[11px] font-medium cursor-pointer',
                  kindFilter === 'all'
                    ? 'border-blue-500 bg-blue-500/15 text-blue-600 dark:text-blue-400'
                    : 'border-border bg-background text-muted-foreground hover:text-foreground',
                )}
              >
                Tất cả ({bundle.total_files})
              </button>
              {kindCounts.map(([k, cnt]) => (
                <button
                  key={k}
                  type="button"
                  onClick={() => setKindFilter(k)}
                  className={cn(
                    'rounded-full border px-2 py-0.5 text-[11px] font-medium cursor-pointer',
                    kindFilter === k
                      ? 'border-blue-500 bg-blue-500/15 text-blue-600 dark:text-blue-400'
                      : 'border-border bg-background text-muted-foreground hover:text-foreground',
                  )}
                >
                  {KIND_INFO[k]?.label || k} ({cnt})
                </button>
              ))}
            </div>

            {bundle.folders.length > 1 && (
              <select
                value={folderFilter}
                onChange={(e) => setFolderFilter(e.target.value)}
                className="h-8 rounded-lg border border-border bg-background px-2 text-xs outline-none focus:border-blue-500"
              >
                <option value="">Mọi thư mục ({bundle.folders.length})</option>
                {bundle.folders.map((fl) => (
                  <option key={fl} value={fl}>{fl}</option>
                ))}
              </select>
            )}

            <div className="flex-1 overflow-y-auto divide-y divide-border/50 rounded-lg border border-border bg-background max-h-[54vh]">
              {filteredFiles.map((f) => {
                const active = selectedPath === f.path;
                return (
                  <button
                    key={f.path}
                    type="button"
                    onClick={() => setSelectedPath(f.path)}
                    className={cn(
                      'flex w-full items-start justify-between gap-2 px-2.5 py-2 text-left text-xs transition-colors cursor-pointer',
                      active ? 'bg-blue-500/12 border-l-2 border-l-blue-500' : 'hover:bg-accent/60 border-l-2 border-l-transparent',
                    )}
                  >
                    <div className="flex items-start gap-2 min-w-0">
                      <FileKindIcon kind={f.kind} className="mt-0.5" />
                      <div className="min-w-0">
                        <div className={cn('font-mono text-[11.5px] truncate', active ? 'font-semibold text-blue-600 dark:text-blue-400' : 'text-foreground')}>
                          {f.name}
                        </div>
                        {f.folder && <div className="font-mono text-[10px] text-muted-foreground truncate">{f.folder}</div>}
                      </div>
                    </div>
                    <span className="font-mono text-[10.5px] text-muted-foreground shrink-0 tabular-nums">
                      {fmtBytes(f.size)}
                    </span>
                  </button>
                );
              })}
              {filteredFiles.length === 0 && (
                <div className="p-4 text-center text-xs text-muted-foreground">Không có tệp nào khớp bộ lọc.</div>
              )}
            </div>
          </div>

          {/* Right Pane: Selected File Rich Preview + Facts Banner */}
          <div className="lg:col-span-8 flex flex-col gap-3 min-w-0 overflow-y-auto max-h-[76vh]">
            {selectedPath === 'DE-BAI.md' && bundle.context.facts.length > 0 && (
              <div className="grid gap-1.5 sm:grid-cols-2 rounded-lg border border-border bg-muted/25 p-3 text-xs">
                {bundle.context.facts.map((f, i) => (
                  <div key={i} className="flex gap-2 min-w-0">
                    <span className="text-muted-foreground font-medium shrink-0">{f.k}:</span>
                    <span className="text-foreground truncate" title={f.v}>{f.v}</span>
                  </div>
                ))}
              </div>
            )}

            <FilePreviewCanvas
              detail={activeDetail}
              loading={previewLoading}
              error={previewErr}
              tall
              onOpenLocation={() =>
                activeDetail && triggerOpenLocation(task, activeDetail.path, activeDetail.win_path, onToast)
              }
              onCopyPath={async () => {
                if (!activeDetail) return;
                await navigator.clipboard?.writeText(activeDetail.win_path).catch(() => {});
                onToast?.(`Đã chép: ${activeDetail.win_path}`);
              }}
            />
          </div>
        </div>
      </div>
    );
  }

  // Inline Layout inside RunDetailPage ("Đề bài ↔ Bài nộp" left pane)
  return (
    <div className="space-y-3">
      {quickLocationBar}

      <div className="flex flex-wrap items-center justify-between gap-2">
        <Tabs
          value={subTab}
          onChange={setSubTab}
          items={[
            { id: 'spec', label: 'Đề bài (DE-BAI.md)', icon: <FileText className="h-3.5 w-3.5" /> },
            { id: 'files', label: 'Tệp đề & Hồ sơ', count: bundle.total_files, icon: <FolderOpen className="h-3.5 w-3.5" /> },
          ]}
        />
        <span className="font-mono text-[11px] text-muted-foreground">{fmtBytes(bundle.total_bytes)}</span>
      </div>

      {subTab === 'spec' ? (
        <div className="space-y-3">
          {bundle.context.title && <div className="text-sm font-semibold text-foreground">{bundle.context.title}</div>}

          {bundle.context.facts.length > 0 && (
            <div className="grid gap-1.5 rounded-lg border border-border bg-muted/25 p-3 text-xs">
              {bundle.context.facts.map((f, i) => (
                <div key={i} className="grid grid-cols-[112px_minmax(0,1fr)] gap-2 items-baseline">
                  <span className="text-muted-foreground font-medium">{f.k}</span>
                  <div className="flex flex-wrap items-center justify-between gap-2 min-w-0">
                    <span className="text-foreground break-words">{f.v}</span>
                    {f.k === 'Tệp đầu vào' && (
                      <button
                        type="button"
                        onClick={() => setSubTab('files')}
                        className="text-[11px] font-medium text-blue-600 dark:text-blue-400 hover:underline cursor-pointer shrink-0"
                      >
                        Mở {bundle.total_files} tệp →
                      </button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}

          <pre className="max-h-[440px] overflow-auto rounded-lg border border-border bg-[var(--code-bg)] p-3 font-mono text-xs leading-5 whitespace-pre-wrap break-words">
            {bundle.context.text}
          </pre>
        </div>
      ) : (
        <div className="space-y-3">
          {/* Search + Kind filter pills */}
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative flex-1 min-w-[180px]">
              <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
              <input
                type="search"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Tìm tệp đầu vào (PDF, XLSX, DOCX, EML)…"
                className="h-8 w-full rounded-lg border border-border bg-background pl-8 pr-2.5 text-xs outline-none focus:border-blue-500"
              />
            </div>
            {bundle.folders.length > 1 && (
              <select
                value={folderFilter}
                onChange={(e) => setFolderFilter(e.target.value)}
                className="h-8 rounded-lg border border-border bg-background px-2 text-xs outline-none focus:border-blue-500 max-w-[200px]"
              >
                <option value="">Mọi thư mục ({bundle.folders.length})</option>
                {bundle.folders.map((fl) => (
                  <option key={fl} value={fl}>{fl}</option>
                ))}
              </select>
            )}
          </div>

          <div className="flex flex-wrap gap-1">
            <button
              type="button"
              onClick={() => setKindFilter('all')}
              className={cn(
                'rounded-full border px-2 py-0.5 text-[11px] font-medium cursor-pointer',
                kindFilter === 'all'
                  ? 'border-blue-500 bg-blue-500/15 text-blue-600 dark:text-blue-400'
                  : 'border-border bg-muted/40 text-muted-foreground hover:text-foreground',
              )}
            >
              Tất cả ({bundle.total_files})
            </button>
            {kindCounts.map(([k, cnt]) => (
              <button
                key={k}
                type="button"
                onClick={() => setKindFilter(k)}
                className={cn(
                  'rounded-full border px-2 py-0.5 text-[11px] font-medium cursor-pointer',
                  kindFilter === k
                    ? 'border-blue-500 bg-blue-500/15 text-blue-600 dark:text-blue-400'
                    : 'border-border bg-muted/40 text-muted-foreground hover:text-foreground',
                )}
              >
                {KIND_INFO[k]?.label || k} ({cnt})
              </button>
            ))}
          </div>

          {/* Compact File List */}
          <div className="max-h-[260px] overflow-y-auto divide-y divide-border/60 rounded-lg border border-border bg-background">
            {filteredFiles.map((f: TaskBundleFile) => {
              const active = selectedPath === f.path;
              return (
                <div
                  key={f.path}
                  className={cn(
                    'flex items-center justify-between gap-2 px-3 py-2 text-xs transition-colors',
                    active ? 'bg-blue-500/10' : 'hover:bg-accent/50',
                  )}
                >
                  <button
                    type="button"
                    onClick={() => setSelectedPath(f.path)}
                    className="flex flex-1 items-center gap-2 text-left min-w-0 cursor-pointer"
                  >
                    <FileKindIcon kind={f.kind} />
                    <div className="min-w-0">
                      <div className={cn('font-mono text-[11.5px] truncate', active ? 'font-semibold text-blue-600 dark:text-blue-400' : 'text-foreground')}>
                        {f.name}
                      </div>
                      {f.folder && <div className="font-mono text-[10px] text-muted-foreground truncate">{f.folder}</div>}
                    </div>
                  </button>

                  <div className="flex items-center gap-1.5 shrink-0">
                    <span className="font-mono text-[10.5px] text-muted-foreground tabular-nums">{fmtBytes(f.size)}</span>
                    <Button
                      size="sm"
                      variant={active ? 'primary' : 'secondary'}
                      onClick={() => setSelectedPath(f.path)}
                      title="Xem trước chi tiết tệp này"
                    >
                      <Eye className="h-3 w-3" /> Xem
                    </Button>
                    <Button
                      size="icon"
                      variant="ghost"
                      onClick={() => triggerOpenLocation(task, f.path, `${bundle.folder_win}\\${f.path.replace(/\//g, '\\')}`, onToast)}
                      title="Định vị tệp này trong Explorer"
                    >
                      <FolderOpen className="h-3.5 w-3.5" />
                    </Button>
                  </div>
                </div>
              );
            })}
            {filteredFiles.length === 0 && (
              <div className="p-6 text-center text-xs text-muted-foreground">Không có tệp nào khớp bộ lọc.</div>
            )}
          </div>

          {/* Inline Preview Canvas for the selected file */}
          {selectedPath && (
            <FilePreviewCanvas
              detail={activeDetail}
              loading={previewLoading}
              error={previewErr}
              onOpenLocation={() =>
                activeDetail && triggerOpenLocation(task, activeDetail.path, activeDetail.win_path, onToast)
              }
              onCopyPath={async () => {
                if (!activeDetail) return;
                await navigator.clipboard?.writeText(activeDetail.win_path).catch(() => {});
                onToast?.(`Đã chép: ${activeDetail.win_path}`);
              }}
              onOpenFullModal={onExpandModal ? () => onExpandModal(selectedPath) : undefined}
            />
          )}
        </div>
      )}
    </div>
  );
}

/** Wide Quick View Modal (94vw × 88vh) usable from 29 Tasks, Run Detail, and Compare */
export function TaskQuickViewModal({
  task,
  initialFile,
  onClose,
  onToast,
}: {
  task: string | null;
  initialFile?: string | null;
  onClose: () => void;
  onToast?: (m: string) => void;
}) {
  useEffect(() => {
    if (!task) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [task, onClose]);

  if (!task) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-3 md:p-5">
      <div className="fixed inset-0 bg-black/65 backdrop-blur-[2px]" onClick={onClose} />
      <div className="relative z-10 flex h-[90vh] w-full max-w-[1360px] flex-col rounded-2xl border border-border bg-card shadow-2xl overflow-hidden">
        <div className="flex items-center justify-between gap-3 border-b border-border px-5 py-3">
          <div className="flex items-center gap-2 min-w-0">
            <FileText className="h-4 w-4 text-blue-500 shrink-0" />
            <h2 className="font-mono text-sm font-semibold text-foreground truncate">{task}</h2>
            <Badge tone="primary">Quick View · Đề bài & Hồ sơ</Badge>
          </div>
          <Button variant="ghost" size="icon" onClick={onClose} aria-label="Đóng">
            <X className="h-4 w-4" />
          </Button>
        </div>
        <div className="flex-1 overflow-y-auto p-4 md:p-5">
          <TaskSpecPanel task={task} mode="modal" initialFile={initialFile} onToast={onToast} />
        </div>
      </div>
    </div>
  );
}
