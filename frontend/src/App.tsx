import React, { useCallback, useEffect, useMemo, useState } from 'react';
import type { OverviewData } from './types';
import { apiGet } from './lib/api';
import { Shell, type NavKey } from './components/Shell';
import { OverviewPage } from './pages/OverviewPage';
import { TasksPage } from './pages/TasksPage';
import { ComparePage } from './pages/ComparePage';
import { RunDetailPage } from './pages/RunDetailPage';
import { StudioPage } from './pages/StudioPage';
import { TeamHarnessPage } from './pages/TeamHarnessPage';
import { SuggestionsPage } from './pages/SuggestionsPage';
import { StartPage } from './pages/StartPage';

interface RouteState {
  page: NavKey;
  runId: string;
  params: URLSearchParams;
}

function parseHash(rawHash: string): RouteState {
  const clean = (rawHash || '#/').replace(/^#/, '') || '/';
  const [pathPart, queryPart = ''] = clean.split('?');
  const params = new URLSearchParams(queryPart);
  const path = pathPart.replace(/\/+$/, '') || '/';

  if (path === '/' || path === '') return { page: 'overview', runId: '', params };
  if (path === '/bai') return { page: 'tasks', runId: '', params };
  if (path === '/so') return { page: 'compare', runId: '', params };
  if (path === '/cau-hinh') return { page: 'studio', runId: '', params };
  if (path === '/team') return { page: 'team', runId: '', params };
  if (path === '/goi-y') return { page: 'suggestions', runId: '', params };
  if (path === '/bat-dau') return { page: 'start', runId: '', params };
  if (path.startsWith('/luot/')) {
    const id = decodeURIComponent(path.slice('/luot/'.length));
    return { page: 'run', runId: id, params };
  }
  return { page: 'overview', runId: '', params };
}

export function App() {
  const [route, setRoute] = useState<RouteState>(() => parseHash(location.hash));
  const [overview, setOverview] = useState<OverviewData | null>(null);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState('');
  const [toast, setToast] = useState<string | null>(null);

  const showToast = useCallback((msg: string) => {
    setToast(msg);
  }, []);

  useEffect(() => {
    if (!toast) return;
    const t = window.setTimeout(() => setToast(null), 2800);
    return () => window.clearTimeout(t);
  }, [toast]);

  useEffect(() => {
    const onHash = () => {
      setRoute(parseHash(location.hash));
      window.scrollTo({ top: 0, behavior: 'instant' as ScrollBehavior });
    };
    window.addEventListener('hashchange', onHash);
    return () => window.removeEventListener('hashchange', onHash);
  }, []);

  const loadOverview = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    setErr('');
    try {
      const d = await apiGet<OverviewData>('/api/overview');
      setOverview(d);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      if (!silent) setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadOverview(false);
  }, [loadOverview]);

  // Background poll every 20s only while live runs are active
  useEffect(() => {
    if (!overview?.live?.length) return;
    const id = window.setInterval(() => {
      loadOverview(true);
    }, 20_000);
    return () => window.clearInterval(id);
  }, [overview?.live?.length, loadOverview]);

  const crumbs = useMemo(() => {
    if (route.page === 'overview') return [{ label: 'Tổng quan' }];
    if (route.page === 'tasks') return [{ label: 'Tổng quan', href: '#/' }, { label: 'Bài & lượt chạy (29 bài PLE)' }];
    if (route.page === 'compare') {
      const bai = route.params.get('bai');
      return bai
        ? [{ label: 'So sánh lượt', href: '#/so' }, { label: bai }]
        : [{ label: 'Tổng quan', href: '#/' }, { label: 'So sánh lượt Hermes' }];
    }
    if (route.page === 'studio') return [{ label: 'Tổng quan', href: '#/' }, { label: 'Skill & Tool Studio' }];
    if (route.page === 'team') return [{ label: 'Tổng quan', href: '#/' }, { label: 'Đồng nhất Harness Đội (5 thành viên)' }];
    if (route.page === 'suggestions') return [{ label: 'Tổng quan', href: '#/' }, { label: 'AI Gợi ý' }];
    if (route.page === 'start') return [{ label: 'Bắt đầu' }];
    if (route.page === 'run') {
      const [taskPart, runPart] = route.runId.split('/');
      return [
        { label: 'Bài & lượt chạy', href: '#/bai' },
        { label: taskPart || route.runId, href: `#/so?bai=${encodeURIComponent(taskPart || '')}` },
        { label: runPart || 'Chi tiết lượt' },
      ];
    }
    return [{ label: 'Run Insights' }];
  }, [route]);

  useEffect(() => {
    const titleMap: Record<NavKey, string> = {
      overview: 'Tổng quan · Run Insights',
      tasks: '29 Bài & lượt chạy · Run Insights',
      compare: 'So sánh lượt · Run Insights',
      studio: 'Skill & Tool Studio · Run Insights',
      team: 'Harness Đội (5 thành viên) · Run Insights',
      suggestions: 'AI Gợi ý · Run Insights',
      start: 'Bắt đầu · Run Insights',
      run: `${route.runId} · Run Insights`,
    };
    document.title = titleMap[route.page] || 'Run Insights';
  }, [route]);

  const handleRefresh = useCallback(() => {
    loadOverview(false);
    showToast('Đã đọc lại dữ liệu mới nhất');
  }, [loadOverview, showToast]);

  return (
    <Shell active={route.page} crumbs={crumbs} data={overview} loading={loading} onRefresh={handleRefresh}>
      {route.page === 'start' ? (
        <StartPage
          reason={err && !overview ? 'no-server' : overview && !overview.runs.length ? 'no-data' : 'manual'}
          detail={err}
          onRetry={err && !overview ? () => loadOverview(false) : undefined}
        />
      ) : err && !overview ? (
        // no local server answers (a static host, or server.py not started): the start page, not an error box
        <StartPage reason="no-server" detail={err} onRetry={() => loadOverview(false)} />
      ) : overview && !overview.runs.length && route.page === 'overview' ? (
        <StartPage reason="no-data" />
      ) : !overview && route.page !== 'studio' && route.page !== 'run' && route.page !== 'team' ? (
        <div className="grid grid-cols-2 lg:grid-cols-5 gap-3">
          {[1, 2, 3, 4, 5].map((n) => (
            <div key={n} className="h-24 rounded-xl border border-border bg-card animate-pulse" />
          ))}
        </div>
      ) : (
        <>
          {route.page === 'overview' && overview && (
            <OverviewPage data={overview} onToast={showToast} />
          )}
          {route.page === 'tasks' && overview && <TasksPage data={overview} onToast={showToast} />}
          {route.page === 'compare' && overview && (
            <ComparePage data={overview} query={route.params} onToast={showToast} />
          )}
          {route.page === 'run' && (
            <RunDetailPage
              runId={route.runId}
              initialStep={route.params.get('step') ? Number(route.params.get('step')) : null}
              onToast={showToast}
            />
          )}
          {route.page === 'studio' && (
            <StudioPage
              queryDoc={route.params.get('doc') || ''}
              queryMode={route.params.get('mode') || ''}
              queryTab={route.params.get('tab') || ''}
              queryTool={route.params.get('tool') || ''}
              onToast={showToast}
              onOverviewRefresh={() => loadOverview(true)}
            />
          )}
          {route.page === 'team' && <TeamHarnessPage onToast={showToast} />}
          {route.page === 'suggestions' && overview && (
            <SuggestionsPage data={overview} query={route.params} onToast={showToast} />
          )}
        </>
      )}

      {/* Bottom Toast */}
      {toast && (
        <div
          role="status"
          aria-live="polite"
          className="fixed bottom-20 md:bottom-6 left-1/2 -translate-x-1/2 z-50 rounded-full border border-border bg-zinc-900 dark:bg-zinc-100 px-4 py-2 text-xs font-medium text-white dark:text-zinc-900 shadow-lg"
        >
          {toast}
        </div>
      )}
    </Shell>
  );
}
