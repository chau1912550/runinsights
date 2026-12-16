import React, { useEffect, useState } from 'react';
import { Sparkles, ArrowRight, Wrench } from 'lucide-react';
import type { SuggestionCard, SuggestionsResponse } from '../types';
import { apiGet, handoffPatch } from '../lib/api';
import { Badge, Button, Card, CardHeader } from './ui';

const CAT_LABEL: Record<string, string> = {
  score: 'Điểm',
  speed: 'Tốc độ',
  knowledge: 'Kiến thức',
  output: 'Output',
};

export function TopSuggestionsBar({
  query,
  allHref,
  onToast,
}: {
  query: string;
  allHref: string;
  onToast?: (m: string) => void;
}) {
  const [data, setData] = useState<SuggestionsResponse | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    setErr(null);
    apiGet<SuggestionsResponse>(`/api/suggestions?${query}`)
      .then((d) => alive && setData(d))
      .catch((e) => alive && setErr(e.message));
    return () => {
      alive = false;
    };
  }, [query]);

  const top: SuggestionCard[] = (data?.cards || []).slice(0, 3);

  return (
    <Card>
      <CardHeader
        icon={<Sparkles className="h-4 w-4 text-blue-500" />}
        title={`Gợi ý ưu tiên${data ? ` (${data.cards.length})` : ''}`}
        action={
          <a href={allHref} className="inline-flex items-center gap-1 text-xs font-medium text-blue-600 dark:text-blue-400 hover:underline no-underline">
            Xem tất cả <ArrowRight className="h-3.5 w-3.5" />
          </a>
        }
      />
      <div className="p-4">
        {err ? (
          <div className="text-xs text-red-500">Không tải được gợi ý: {err}</div>
        ) : !data ? (
          <div className="h-16 animate-pulse rounded-lg bg-muted" />
        ) : !top.length ? (
          <div className="text-xs text-muted-foreground">Chưa phát hiện điểm nghẽn vượt ngưỡng trong phạm vi này.</div>
        ) : (
          <div className="grid gap-3 md:grid-cols-3">
            {top.map((c) => (
              <div key={c.id} className="flex flex-col justify-between gap-2.5 rounded-lg border border-border bg-muted/30 p-3.5">
                <div className="space-y-1.5">
                  <div className="flex items-center gap-1.5">
                    <Badge tone={c.severity === 'high' ? 'bad' : c.severity === 'medium' ? 'warn' : 'default'} dot>
                      {c.severity === 'high' ? 'Cao' : c.severity === 'medium' ? 'Vừa' : 'Thấp'}
                    </Badge>
                    <Badge tone="outline">{CAT_LABEL[c.category] || c.category}</Badge>
                  </div>
                  <div className="text-[13px] font-semibold text-foreground leading-snug">{c.title}</div>
                  {c.evidence?.[0]?.text && (
                    <p className="text-xs text-muted-foreground line-clamp-2">{c.evidence[0].text}</p>
                  )}
                </div>
                <div className="flex items-center justify-between gap-2 pt-2 border-t border-border/60">
                  <span className="font-mono text-[11px] text-muted-foreground truncate">{c.target_skill_or_tool}</span>
                  {c.patch ? (
                    <Button size="sm" variant="secondary" onClick={() => handoffPatch(c.patch!, onToast)}>
                      <Wrench className="h-3 w-3" /> Bản nháp
                    </Button>
                  ) : null}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </Card>
  );
}
