import React, { useEffect, useMemo, useState } from 'react';
import {
  LayoutDashboard,
  FolderKanban,
  GitCompareArrows,
  SlidersHorizontal,
  Sparkles,
  Users,
  PanelLeft,
  Search,
  RefreshCw,
  Sun,
  Moon,
  Activity,
} from 'lucide-react';
import type { OverviewData } from '../types';
import { fmtDate, fmtScore, foldVi, runHref, runName } from '../lib/api';
import { Badge, Button, cn } from './ui';

export type NavKey = 'overview' | 'tasks' | 'compare' | 'studio' | 'team' | 'suggestions' | 'run' | 'start';

export function Shell({
  active,
  crumbs,
  data,
  loading,
  onRefresh,
  children,
}: {
  active: NavKey;
  crumbs: { label: string; href?: string }[];
  data: OverviewData | null;
  loading: boolean;
  onRefresh: () => void;
  children: React.ReactNode;
}) {
  const [collapsed, setCollapsed] = useState<boolean>(() => {
    try {
      return localStorage.getItem('ri-side') === 'collapsed';
    } catch {
      return false;
    }
  });
  const [dark, setDark] = useState<boolean>(() => document.documentElement.classList.contains('dark'));
  const [paletteOpen, setPaletteOpen] = useState(false);

  const toggleCollapsed = () => {
    const next = !collapsed;
    setCollapsed(next);
    try {
      localStorage.setItem('ri-side', next ? 'collapsed' : 'open');
    } catch {
      /* noop */
    }
  };

  const toggleTheme = () => {
    const next = !dark;
    setDark(next);
    document.documentElement.classList.toggle('dark', next);
    document.documentElement.dataset.theme = next ? 'dark' : 'light';
    try {
      localStorage.setItem('ri-theme', next ? 'dark' : 'light');
    } catch {
      /* noop */
    }
  };

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        setPaletteOpen((v) => !v);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  const totalTasks = data?.tasks?.length || 29;
  const hermesTasks = useMemo(
    () => (data ? new Set(data.runs.filter((r) => r.family === 'hermes').map((r) => r.task)).size : 0),
    [data],
  );
  const liveCount = data?.live?.length || 0;
  const sources = data?.sources;
  const okAll = Boolean(sources?.results && sources?.api && sources?.plan);

  const navItems = [
    { key: 'overview' as const, href: '#/', label: 'Tổng quan', short: 'Tổng quan', icon: LayoutDashboard },
    { key: 'tasks' as const, href: '#/bai', label: 'Bài & lượt chạy', short: '29 Bài', icon: FolderKanban, badge: `${hermesTasks}/${totalTasks}` },
    { key: 'compare' as const, href: '#/so', label: 'So sánh lượt', short: 'So lượt', icon: GitCompareArrows },
    { key: 'studio' as const, href: '#/cau-hinh', label: 'Skill & Tool', short: 'Studio', icon: SlidersHorizontal },
    { key: 'team' as const, href: '#/team', label: 'Harness Đội', short: 'Đội (5)', icon: Users, badge: '5' },
    { key: 'suggestions' as const, href: '#/goi-y', label: 'AI Gợi ý', short: 'Gợi ý', icon: Sparkles },
  ];

  const activeNav = active === 'run' ? 'tasks' : active;

  return (
    <div className="min-h-dvh bg-background text-foreground flex">
      {/* Desktop collapsible sidebar (shadcn-admin style) */}
      <aside
        className={cn(
          'hidden md:flex sticky top-0 h-dvh shrink-0 flex-col border-r border-border bg-[var(--sidebar)] transition-[width] duration-200',
          collapsed ? 'w-[60px]' : 'w-[232px]',
        )}
      >
        <a
          href="#/"
          className={cn(
            'flex h-13 items-center gap-2.5 border-b border-border px-3.5 text-foreground no-underline',
            collapsed && 'justify-center px-0',
          )}
        >
          <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-zinc-900 dark:bg-zinc-800 ring-1 ring-white/10">
            <svg viewBox="0 0 24 24" className="h-4 w-4">
              <rect x="4" y="12" width="3.5" height="8" rx="1" fill="#fafafa" />
              <rect x="10.2" y="7" width="3.5" height="13" rx="1" fill="#fafafa" />
              <rect x="16.5" y="4" width="3.5" height="16" rx="1" fill="#3b82f6" />
            </svg>
          </div>
          {!collapsed && (
            <div className="min-w-0 leading-tight">
              <div className="text-[13.5px] font-semibold tracking-tight truncate">Run Insights</div>
              <div className="text-[11px] text-muted-foreground truncate">PLE · Hermes Console</div>
            </div>
          )}
        </a>

        <nav className="flex-1 flex flex-col gap-1 p-2 overflow-y-auto" aria-label="Điều hướng chính">
          {navItems.map((it) => {
            const Icon = it.icon;
            const isAct = activeNav === it.key;
            return (
              <a
                key={it.key}
                href={it.href}
                title={collapsed ? it.label : undefined}
                aria-current={isAct ? 'page' : undefined}
                className={cn(
                  'group flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-[13px] font-medium no-underline transition-colors',
                  collapsed && 'justify-center px-0',
                  isAct
                    ? 'bg-blue-500/12 text-blue-600 dark:text-blue-400 font-semibold'
                    : 'text-muted-foreground hover:bg-accent hover:text-foreground',
                )}
              >
                <Icon className={cn('h-4 w-4 shrink-0', isAct ? 'text-blue-600 dark:text-blue-400' : 'text-muted-foreground group-hover:text-foreground')} />
                {!collapsed && <span className="flex-1 truncate">{it.label}</span>}
                {!collapsed && it.badge && (
                  <span
                    className={cn(
                      'rounded-full px-1.5 py-0.5 text-[10.5px] tabular-nums border',
                      isAct ? 'border-blue-500/30 bg-blue-500/10 text-blue-600 dark:text-blue-400' : 'border-border bg-muted text-muted-foreground',
                    )}
                  >
                    {it.badge}
                  </span>
                )}
              </a>
            );
          })}
        </nav>

        <div className={cn('border-t border-border p-2.5 flex flex-col gap-2', collapsed && 'items-center')}>
          {!collapsed && (
            <div className="flex items-center justify-between gap-2 px-1 text-[11px] text-muted-foreground">
              <span className="inline-flex items-center gap-1.5 truncate">
                <span className={cn('h-1.5 w-1.5 rounded-full', okAll ? 'bg-emerald-500' : 'bg-amber-500')} />
                {data ? (okAll ? 'Đủ 3 nguồn' : 'Thiếu nguồn log') : loading ? 'Đang tải…' : 'Chưa có máy chủ'}
              </span>
              {data && <span className="tabular-nums font-mono">{data.updated.slice(11, 16)}</span>}
            </div>
          )}
          <div className={cn('flex gap-1.5', collapsed ? 'flex-col' : 'grid grid-cols-2')}>
            <Button variant="secondary" size="sm" onClick={onRefresh} title="Đọc lại dữ liệu" className={collapsed ? 'w-9 px-0' : ''}>
              <RefreshCw className={cn('h-3.5 w-3.5', loading && 'animate-spin')} />
              {!collapsed && <span>Đọc lại</span>}
            </Button>
            <Button variant="secondary" size="sm" onClick={toggleTheme} title="Đổi sáng / tối" className={collapsed ? 'w-9 px-0' : ''}>
              {dark ? <Sun className="h-3.5 w-3.5" /> : <Moon className="h-3.5 w-3.5" />}
              {!collapsed && <span>{dark ? 'Sáng' : 'Tối'}</span>}
            </Button>
          </div>
        </div>
      </aside>

      {/* Main Column */}
      <div className="flex-1 min-w-0 flex flex-col">
        <header className="sticky top-0 z-20 flex h-13 items-center gap-3 border-b border-border bg-background/85 px-4 md:px-6 backdrop-blur-md">
          <div className="hidden md:block">
            <Button variant="ghost" size="icon" onClick={toggleCollapsed} title={collapsed ? 'Mở sidebar' : 'Thu gọn sidebar'}>
              <PanelLeft className="h-4 w-4" />
            </Button>
          </div>

          <nav className="flex items-center gap-1.5 text-[13px] min-w-0 flex-1" aria-label="Breadcrumb">
            {crumbs.map((c, idx) => (
              <React.Fragment key={idx}>
                {idx > 0 && <span className="text-muted-foreground/50">/</span>}
                {c.href ? (
                  <a href={c.href} className="text-muted-foreground hover:text-foreground no-underline truncate">
                    {c.label}
                  </a>
                ) : (
                  <span className="font-semibold text-foreground truncate">{c.label}</span>
                )}
              </React.Fragment>
            ))}
          </nav>

          {liveCount > 0 && (
            <a href="#/" className="no-underline hidden sm:inline-flex">
              <Badge tone="warn" dot>
                <Activity className="h-3 w-3" /> {liveCount} lượt đang chạy
              </Badge>
            </a>
          )}

          <button
            type="button"
            onClick={() => setPaletteOpen(true)}
            className="inline-flex h-8 items-center gap-2 rounded-lg border border-border bg-muted/60 px-2.5 text-xs text-muted-foreground hover:bg-accent hover:text-foreground transition-colors cursor-pointer"
          >
            <Search className="h-3.5 w-3.5" />
            <span className="hidden sm:inline">Tìm bài, lượt Hermes…</span>
            <kbd className="hidden sm:inline rounded border border-border bg-card px-1.5 py-0.5 font-mono text-[10px]">Ctrl K</kbd>
          </button>
        </header>

        <main className="flex-1 w-full max-w-[1440px] mx-auto px-4 md:px-6 py-5 pb-24 md:pb-10">
          {children}
        </main>
      </div>

      {/* Mobile Bottom Tabbar */}
      <nav className="md:hidden fixed inset-x-0 bottom-0 z-30 grid grid-cols-6 border-t border-border bg-card/95 backdrop-blur-md pb-[env(safe-area-inset-bottom)]">
        {navItems.map((it) => {
          const Icon = it.icon;
          const isAct = activeNav === it.key;
          return (
            <a
              key={it.key}
              href={it.href}
              className={cn(
                'flex flex-col items-center justify-center gap-1 py-2 text-[11px] font-medium no-underline',
                isAct ? 'text-blue-600 dark:text-blue-400' : 'text-muted-foreground',
              )}
            >
              <Icon className="h-4.5 w-4.5" />
              <span className="truncate">{it.short}</span>
            </a>
          );
        })}
      </nav>

      {/* Ctrl+K Command Palette */}
      {paletteOpen && <CommandPalette data={data} onClose={() => setPaletteOpen(false)} />}
    </div>
  );
}

function CommandPalette({ data, onClose }: { data: OverviewData | null; onClose: () => void }) {
  const [q, setQ] = useState('');
  const [idx, setIdx] = useState(0);

  const items = useMemo(() => {
    const words = foldVi(q).split(/\s+/).filter(Boolean);
    const hermes = (data?.runs || []).filter((r) => r.family === 'hermes');
    const rHits = hermes
      .filter((r) => {
        const hay = foldVi(`${r.task} ${r.harness} ${r.variant} luot ${r.run} ${r.date}`);
        return words.every((w) => hay.includes(w));
      })
      .map((r) => ({
        kind: 'run' as const,
        key: r.id,
        title: `${r.task} · ${runName(r)}`,
        sub: `${r.harness} · ${fmtDate(r.date)}`,
        right: fmtScore(r.score),
        href: runHref(r),
      }));

    const tHits = (data?.tasks || [])
      .filter((t) => {
        const hay = foldVi(`${t.id} ${t.field || ''} ${t.role_vi} nhom ${t.group || ''}`);
        return words.length > 0 && words.every((w) => hay.includes(w));
      })
      .map((t) => ({
        kind: 'task' as const,
        key: `task:${t.id}`,
        title: t.id,
        sub: `${t.group ? `Nhóm ${t.group} · ` : ''}${t.field || 'Bài PLE'} · ${t.hermes_count} lượt Hermes`,
        right: t.hermes_count ? fmtScore(t.best_hermes_score) : 'Chưa chạy',
        href: `#/so?bai=${encodeURIComponent(t.id)}`,
      }));

    return [...rHits, ...tHits].slice(0, 30);
  }, [data, q]);

  useEffect(() => {
    setIdx(0);
  }, [q]);

  const pick = (href: string) => {
    onClose();
    location.hash = href;
  };

  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center pt-[12vh] px-4">
      <div className="fixed inset-0 bg-black/60 backdrop-blur-[2px]" onClick={onClose} />
      <div className="relative z-10 w-full max-w-xl overflow-hidden rounded-xl border border-border bg-card shadow-2xl">
        <div className="flex items-center gap-2.5 border-b border-border px-4">
          <Search className="h-4 w-4 text-muted-foreground" />
          <input
            autoFocus
            type="search"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Escape') onClose();
              else if (e.key === 'ArrowDown') {
                e.preventDefault();
                setIdx((i) => Math.min(items.length - 1, i + 1));
              } else if (e.key === 'ArrowUp') {
                e.preventDefault();
                setIdx((i) => Math.max(0, i - 1));
              } else if (e.key === 'Enter' && items[idx]) {
                pick(items[idx].href);
              }
            }}
            placeholder="Gõ tên bài (29 bài PLE) hoặc lượt Hermes…"
            className="h-12 w-full bg-transparent text-sm text-foreground outline-none placeholder:text-muted-foreground"
          />
          <kbd className="rounded border border-border bg-muted px-1.5 py-0.5 font-mono text-[10px] text-muted-foreground">ESC</kbd>
        </div>
        <ul className="max-h-[50vh] overflow-y-auto p-1.5">
          {items.length === 0 ? (
            <li className="px-3 py-8 text-center text-xs text-muted-foreground">Không tìm thấy bài hay lượt Hermes nào khớp.</li>
          ) : (
            items.map((it, i) => (
              <li key={it.key}>
                <button
                  type="button"
                  onClick={() => pick(it.href)}
                  onMouseEnter={() => setIdx(i)}
                  className={cn(
                    'flex w-full items-center justify-between gap-3 rounded-lg px-3 py-2 text-left transition-colors cursor-pointer',
                    i === idx ? 'bg-blue-500/12 text-foreground' : 'text-foreground hover:bg-accent',
                  )}
                >
                  <div className="flex items-center gap-2.5 min-w-0">
                    <span className={cn('h-2 w-2 rounded-full shrink-0', it.kind === 'run' ? 'bg-blue-500' : 'border border-muted-foreground')} />
                    <div className="min-w-0">
                      <div className="text-[13px] font-medium truncate">{it.title}</div>
                      <div className="text-[11.5px] text-muted-foreground truncate">{it.sub}</div>
                    </div>
                  </div>
                  <span className="font-mono text-xs font-semibold tabular-nums shrink-0">{it.right}</span>
                </button>
              </li>
            ))
          )}
        </ul>
      </div>
    </div>
  );
}
