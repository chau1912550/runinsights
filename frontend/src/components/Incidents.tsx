import { AlertTriangle, OctagonAlert } from 'lucide-react';
import type { Incident } from '../types';
import { Badge, Card, CardHeader, cn } from './ui';

/** Machine-side problems of a run (no submission, cap, hung requests…), as the server finds them in the logs. */

export function IncidentBadges({ items, max = 2 }: { items?: Incident[] | null; max?: number }) {
  if (!items || !items.length) return null;
  const shown = items.slice(0, max);
  const more = items.length - shown.length;
  return (
    <div className="mt-1 flex flex-wrap items-center gap-1">
      {shown.map((x) => (
        <span key={x.kind + x.title} title={`${x.title}: ${x.detail}`} className="min-w-0 max-w-[280px]">
          <Badge tone={x.level === 'bad' ? 'bad' : 'warn'} dot className="max-w-full">
            <span className="truncate">{x.title}</span>
          </Badge>
        </span>
      ))}
      {more > 0 && (
        <span title={items.slice(max).map((x) => x.title).join(' · ')}>
          <Badge tone="outline">+{more} sự cố</Badge>
        </span>
      )}
    </div>
  );
}

export function IncidentPanel({ items }: { items?: Incident[] | null }) {
  if (!items || !items.length) return null;
  const bad = items.filter((x) => x.level === 'bad').length;
  return (
    <Card>
      <CardHeader
        title={`Sự cố máy (${items.length})`}
        subtitle={`${bad} lỗi, ${items.length - bad} cảnh báo · lỗi phía harness, proxy, cổng model; không phải lỗi kỹ thuật ngành`}
        icon={<OctagonAlert className="h-4 w-4" />}
      />
      <ul className="divide-y divide-border/70">
        {items.map((x) => (
          <li key={x.kind + x.title} className="flex items-start gap-3 px-5 py-3">
            {x.level === 'bad' ? (
              <OctagonAlert className="mt-0.5 h-4 w-4 shrink-0 text-red-500" aria-hidden />
            ) : (
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-500" aria-hidden />
            )}
            <div className="min-w-0 flex-1 space-y-0.5">
              <div className="flex flex-wrap items-center gap-2">
                <span className={cn('text-[13px] font-semibold', x.level === 'bad' ? 'text-red-700 dark:text-red-300' : 'text-foreground')}>
                  {x.title}
                </span>
                <Badge tone={x.level === 'bad' ? 'bad' : 'warn'}>{x.level === 'bad' ? 'Lỗi' : 'Cảnh báo'}</Badge>
              </div>
              <p className="text-xs leading-5 text-muted-foreground">{x.detail}</p>
            </div>
            {x.evidence && (
              <span className="hidden shrink-0 font-mono text-[11px] text-muted-foreground sm:inline" title="Nguồn">
                {x.evidence}
              </span>
            )}
          </li>
        ))}
      </ul>
    </Card>
  );
}
