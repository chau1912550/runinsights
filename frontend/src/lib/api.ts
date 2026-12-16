import type { RunSummary } from '../types';

export const PATCH_KEY = 'ri-incoming-patch';
export const DRAFT_KEY = 'ri-studio-draft';

export async function apiGet<T>(url: string): Promise<T> {
  const res = await fetch(url, { cache: 'no-store' });
  const data = await res.json().catch(() => ({ error: `HTTP ${res.status}` }));
  if (!res.ok) throw new Error(data?.error || `HTTP ${res.status}`);
  return data as T;
}

export async function apiPost<T>(url: string, body: unknown): Promise<{ status: number; ok: boolean; data: T & { error?: string } }> {
  const res = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    cache: 'no-store',
    body: JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({ error: `HTTP ${res.status}` }));
  return { status: res.status, ok: res.ok, data };
}

export const isNum = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v);

export function fmtNum(v: unknown, dp = 0): string {
  if (!isNum(v)) return '—';
  return v.toLocaleString('vi-VN', { maximumFractionDigits: dp, minimumFractionDigits: dp > 0 && Math.abs(v) < 10 ? Math.min(dp, 2) : 0 });
}

export function fmtScore(v: unknown): string {
  if (!isNum(v)) return '—';
  return v.toLocaleString('vi-VN', { minimumFractionDigits: 3, maximumFractionDigits: 3 });
}

export function fmtUsd(v: unknown): string {
  if (!isNum(v)) return '—';
  return `$${v.toFixed(2)}`;
}

export function fmtMin(v: unknown): string {
  if (!isNum(v)) return '—';
  if (v < 1) return `${Math.round(v * 60)}s`;
  return `${v < 10 ? v.toFixed(1) : Math.round(v)}m`;
}

export function fmtSecs(v: unknown): string {
  if (!isNum(v)) return '—';
  return v >= 60 ? `${Math.floor(v / 60)}m ${Math.round(v % 60)}s` : `${v.toFixed(1)}s`;
}

export function fmtPct(v: unknown, dp = 0): string {
  if (!isNum(v)) return '—';
  return `${(v * 100).toFixed(dp)}%`;
}

export function fmtTok(v: unknown): string {
  if (!isNum(v)) return '—';
  if (v >= 1_000_000) return `${(v / 1_000_000).toFixed(2)}M`;
  if (v >= 1_000) return `${(v / 1_000).toFixed(1)}k`;
  return String(Math.round(v));
}

export function fmtDate(s: string | null | undefined): string {
  if (!s) return '—';
  const m = /^(\d{4})-(\d{2})-(\d{2})\s+(\d{2}:\d{2})/.exec(s);
  return m ? `${m[3]}/${m[2]} ${m[4]}` : s;
}

export function fmtClock(sec: number): string {
  const m = Math.floor(sec / 60);
  const s = Math.round(sec % 60);
  return `${m}:${String(s).padStart(2, '0')}`;
}

export function fmtBytes(b: number): string {
  if (b < 1024) return `${b} B`;
  if (b < 1024 * 1024) return `${(b / 1024).toFixed(1)} KB`;
  return `${(b / (1024 * 1024)).toFixed(2)} MB`;
}

export function runName(r: { run: number | null; live?: boolean }): string {
  return r.run ? `Lượt ${r.run}` : r.live ? 'Đang chạy' : 'Chưa gom';
}

export function runShort(r: { run: number | null; live?: boolean }): string {
  return r.run ? `L${r.run}` : r.live ? 'LIVE' : 'Log';
}

export function runHref(r: { id: string }): string {
  return `#/luot/${encodeURIComponent(r.id)}`;
}

export function runState(
  r: Pick<RunSummary, 'live' | 'ok' | 'official' | 'measured' | 'status'> & Partial<Pick<RunSummary, 'incidents'>>,
): {
  tone: 'good' | 'warn' | 'bad' | 'muted';
  label: string;
} {
  if (r.live) return { tone: 'warn', label: 'Đang chạy' };
  // a graded run whose grade is 0 because nothing was handed in, or that was stopped: not "Đạt chuẩn"
  const fatal = (r.incidents || []).find((x) => x.kind === 'no_submission' || x.kind === 'interrupted');
  if (fatal) return { tone: 'bad', label: fatal.title };
  if (r.ok && !r.official) return { tone: 'warn', label: 'Judge tạm' };
  if (r.ok) return { tone: 'good', label: 'Đạt chuẩn' };
  if (r.status === 'chưa có trong results/') return { tone: 'muted', label: 'Chưa gom' };
  if (!r.measured) return { tone: 'bad', label: r.status || 'Chưa đo' };
  return { tone: 'bad', label: r.status || 'Lỗi' };
}

export const KIND_META: Record<string, { label: string; color: string; bg: string }> = {
  read: { label: 'Đọc', color: '#3b82f6', bg: 'bg-blue-500' },
  run: { label: 'Chạy lệnh', color: '#f97316', bg: 'bg-orange-500' },
  write: { label: 'Ghi/Sửa', color: '#10b981', bg: 'bg-emerald-500' },
  calc: { label: 'Tính toán', color: '#f59e0b', bg: 'bg-amber-500' },
  other: { label: 'Khác', color: '#ec4899', bg: 'bg-pink-500' },
};

export function kindOf(name: string): string {
  const n = name.replace(/^mcp_task_/, '').toLowerCase();
  if (n.includes('calc')) return 'calc';
  if (['terminal', 'shell', 'run_command', 'process', 'edit_and_run'].some((k) => n.includes(k))) return 'run';
  if (['read', 'view', 'search', 'list', 'skill', 'describe', 'find'].some((k) => n.includes(k))) return 'read';
  if (['write', 'create', 'edit', 'replace', 'patch'].some((k) => n.includes(k))) return 'write';
  return 'other';
}

export function median(nums: (number | null | undefined)[]): number | null {
  const a = nums.filter(isNum).sort((x, y) => x - y);
  if (!a.length) return null;
  const m = Math.floor(a.length / 2);
  return a.length % 2 ? a[m] : (a[m - 1] + a[m]) / 2;
}

export function sum(nums: (number | null | undefined)[]): number {
  return nums.filter(isNum).reduce((a, b) => a + b, 0);
}

export function foldVi(t: string): string {
  return t.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/đ/g, 'd');
}

export function handoffPatch(p: { doc: string; op?: string; text: string; title?: string; source?: string }, onToast?: (m: string) => void): void {
  try {
    sessionStorage.setItem(PATCH_KEY, JSON.stringify({ ...p, op: 'append' }));
  } catch {
    onToast?.('Không lưu tạm được bản vá vào sessionStorage');
    return;
  }
  location.hash = `#/cau-hinh?doc=${encodeURIComponent(p.doc)}&mode=diff`;
}
