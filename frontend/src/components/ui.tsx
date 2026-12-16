import React, { useEffect } from 'react';
import { X } from 'lucide-react';

export function cn(...parts: (string | false | null | undefined)[]): string {
  return parts.filter(Boolean).join(' ');
}

export function Card({
  className,
  children,
}: {
  className?: string;
  children: React.ReactNode;
}) {
  return (
    <div
      className={cn(
        'rounded-xl border border-border bg-card text-card-foreground shadow-xs dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.04)]',
        className,
      )}
    >
      {children}
    </div>
  );
}

export function CardHeader({
  title,
  subtitle,
  icon,
  action,
  className,
}: {
  title: React.ReactNode;
  subtitle?: React.ReactNode;
  icon?: React.ReactNode;
  action?: React.ReactNode;
  className?: string;
}) {
  return (
    <div className={cn('flex flex-wrap items-center justify-between gap-2 px-5 py-3.5 border-b border-border', className)}>
      <div className="flex items-center gap-2 min-w-0">
        {icon && <span className="text-muted-foreground shrink-0">{icon}</span>}
        <div className="min-w-0">
          <h2 className="text-sm font-semibold tracking-tight text-foreground truncate">{title}</h2>
          {subtitle && <p className="text-xs text-muted-foreground truncate">{subtitle}</p>}
        </div>
      </div>
      {action && <div className="flex items-center gap-2 shrink-0">{action}</div>}
    </div>
  );
}

export type BadgeTone = 'default' | 'primary' | 'good' | 'warn' | 'bad' | 'outline' | 'mono';

const BADGE_CLS: Record<BadgeTone, string> = {
  default: 'bg-muted text-muted-foreground border-border',
  primary: 'bg-blue-500/12 text-blue-600 dark:text-blue-400 border-blue-500/25',
  good: 'bg-emerald-500/12 text-emerald-700 dark:text-emerald-400 border-emerald-500/25',
  warn: 'bg-amber-500/12 text-amber-700 dark:text-amber-400 border-amber-500/25',
  bad: 'bg-red-500/12 text-red-700 dark:text-red-400 border-red-500/25',
  outline: 'bg-transparent text-muted-foreground border-border',
  mono: 'bg-muted text-foreground border-border font-mono',
};

export function Badge({
  tone = 'default',
  dot,
  className,
  children,
}: {
  tone?: BadgeTone;
  dot?: boolean;
  className?: string;
  children: React.ReactNode;
}) {
  const dotColor =
    tone === 'good'
      ? 'bg-emerald-500'
      : tone === 'warn'
        ? 'bg-amber-500'
        : tone === 'bad'
          ? 'bg-red-500'
          : tone === 'primary'
            ? 'bg-blue-500'
            : 'bg-zinc-400';
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[11.5px] font-medium leading-4 whitespace-nowrap',
        BADGE_CLS[tone],
        className,
      )}
    >
      {dot && <span className={cn('h-1.5 w-1.5 rounded-full shrink-0', dotColor)} />}
      {children}
    </span>
  );
}

export function Button({
  variant = 'secondary',
  size = 'md',
  className,
  ...props
}: React.ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: 'primary' | 'secondary' | 'ghost' | 'danger';
  size?: 'sm' | 'md' | 'icon';
}) {
  const v =
    variant === 'primary'
      ? 'bg-blue-600 hover:bg-blue-500 text-white border-blue-600 dark:bg-blue-600 dark:hover:bg-blue-500 shadow-xs'
      : variant === 'danger'
        ? 'bg-red-600/15 hover:bg-red-600/25 text-red-600 dark:text-red-400 border-red-500/30'
        : variant === 'ghost'
          ? 'bg-transparent hover:bg-accent text-muted-foreground hover:text-foreground border-transparent'
          : 'bg-card hover:bg-accent text-foreground border-border shadow-2xs';
  const s =
    size === 'sm'
      ? 'h-8 px-2.5 text-xs gap-1.5'
      : size === 'icon'
        ? 'h-8 w-8 p-0 justify-center'
        : 'h-9 px-3.5 text-[13px] gap-2';
  return (
    <button
      type="button"
      {...props}
      className={cn(
        'inline-flex items-center justify-center rounded-lg border font-medium whitespace-nowrap transition-all cursor-pointer active:scale-[0.98] disabled:opacity-45 disabled:cursor-not-allowed disabled:active:scale-100 focus-visible:outline-2 focus-visible:outline-blue-500 focus-visible:outline-offset-2',
        v,
        s,
        className,
      )}
    />
  );
}

export function KpiCard({
  label,
  value,
  sub,
  icon,
  meter,
  accent,
}: {
  label: string;
  value: React.ReactNode;
  sub?: React.ReactNode;
  icon?: React.ReactNode;
  meter?: number | null;
  accent?: boolean;
}) {
  return (
    <div className="flex flex-col justify-between gap-2 rounded-xl border border-border bg-card p-4 shadow-xs dark:shadow-[inset_0_1px_0_rgba(255,255,255,0.04)] min-w-0">
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs font-medium text-muted-foreground truncate">{label}</span>
        {icon && <span className="text-muted-foreground/80 shrink-0">{icon}</span>}
      </div>
      <div className={cn('text-2xl font-semibold tracking-tight tabular-nums truncate', accent && 'text-blue-600 dark:text-blue-400')}>
        {value}
      </div>
      {typeof meter === 'number' && Number.isFinite(meter) && (
        <div className="h-1.5 w-full overflow-hidden rounded-full bg-muted">
          <div
            className="h-full rounded-full bg-blue-500 transition-all duration-500"
            style={{ width: `${Math.max(2, Math.min(100, meter * 100))}%` }}
          />
        </div>
      )}
      {sub && <div className="text-[11.5px] text-muted-foreground truncate">{sub}</div>}
    </div>
  );
}

export function Tabs<T extends string>({
  items,
  value,
  onChange,
  className,
}: {
  items: { id: T; label: string; count?: number; icon?: React.ReactNode }[];
  value: T;
  onChange: (v: T) => void;
  className?: string;
}) {
  return (
    <div
      role="tablist"
      className={cn('inline-flex flex-wrap items-center gap-1 rounded-lg border border-border bg-muted/70 p-1', className)}
    >
      {items.map((it) => {
        const active = it.id === value;
        return (
          <button
            key={it.id}
            type="button"
            role="tab"
            aria-selected={active}
            onClick={() => onChange(it.id)}
            className={cn(
              'inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition-all cursor-pointer whitespace-nowrap',
              active
                ? 'bg-card text-foreground shadow-xs ring-1 ring-border'
                : 'text-muted-foreground hover:text-foreground',
            )}
          >
            {it.icon}
            <span>{it.label}</span>
            {it.count !== undefined && (
              <span
                className={cn(
                  'rounded-full px-1.5 py-0.2 text-[11px] tabular-nums',
                  active ? 'bg-blue-500/15 text-blue-600 dark:text-blue-400' : 'bg-background/70 text-muted-foreground',
                )}
              >
                {it.count}
              </span>
            )}
          </button>
        );
      })}
    </div>
  );
}

export function EmptyState({
  icon,
  title,
  desc,
  action,
}: {
  icon?: React.ReactNode;
  title: string;
  desc?: string;
  action?: React.ReactNode;
}) {
  return (
    <div className="flex flex-col items-center justify-center gap-2 rounded-xl border border-border bg-muted/30 px-6 py-10 text-center">
      {icon && <div className="rounded-lg border border-border bg-card p-2.5 text-muted-foreground">{icon}</div>}
      <div className="text-sm font-semibold text-foreground">{title}</div>
      {desc && <p className="max-w-md text-xs text-muted-foreground">{desc}</p>}
      {action && <div className="mt-2">{action}</div>}
    </div>
  );
}

export function Drawer({
  open,
  onClose,
  title,
  subtitle,
  children,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  subtitle?: string;
  children: React.ReactNode;
}) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex justify-end">
      <div className="fixed inset-0 bg-black/55 backdrop-blur-[2px]" onClick={onClose} />
      <div className="relative z-10 flex h-full w-full max-w-lg flex-col border-l border-border bg-card shadow-2xl">
        <div className="flex items-center justify-between gap-3 border-b border-border px-5 py-4">
          <div className="min-w-0">
            <h2 className="text-sm font-semibold text-foreground truncate">{title}</h2>
            {subtitle && <p className="text-xs text-muted-foreground truncate">{subtitle}</p>}
          </div>
          <Button variant="ghost" size="icon" onClick={onClose} aria-label="Đóng">
            <X className="h-4 w-4" />
          </Button>
        </div>
        <div className="flex-1 overflow-y-auto p-5">{children}</div>
      </div>
    </div>
  );
}

export function Modal({
  open,
  onClose,
  title,
  children,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  children: React.ReactNode;
}) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <div className="fixed inset-0 bg-black/60 backdrop-blur-[2px]" onClick={onClose} />
      <div className="relative z-10 flex max-h-[88vh] w-full max-w-2xl flex-col rounded-xl border border-border bg-card shadow-2xl">
        <div className="flex items-center justify-between gap-3 border-b border-border px-5 py-3.5">
          <h2 className="text-sm font-semibold text-foreground">{title}</h2>
          <Button variant="ghost" size="icon" onClick={onClose} aria-label="Đóng">
            <X className="h-4 w-4" />
          </Button>
        </div>
        <div className="flex-1 overflow-y-auto p-5">{children}</div>
      </div>
    </div>
  );
}
