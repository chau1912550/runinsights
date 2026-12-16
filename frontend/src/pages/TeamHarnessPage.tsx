import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  ShieldCheck,
  ShieldAlert,
  CheckCircle2,
  AlertTriangle,
  Clock,
  Upload,
  RefreshCw,
  GitCompare,
  Copy,
  Search,
  Terminal,
  FileCode2,
} from 'lucide-react';
import type { TeamFileDiffResponse, TeamFileRow, TeamHarnessReport } from '../types';
import { apiGet, apiPost } from '../lib/api';
import { Badge, Button, Card, cn, EmptyState, Modal } from '../components/ui';

export function TeamHarnessPage({ onToast }: { onToast: (msg: string) => void }) {
  const [report, setReport] = useState<TeamHarnessReport | null>(null);
  const [baseline, setBaseline] = useState<string>(''); // '' = the server picks (first member with a package)
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState('');

  // File table filters
  const [onlyDiffs, setOnlyDiffs] = useState<boolean>(true);
  const [groupFilter, setGroupFilter] = useState<string>('all');
  const [fileQuery, setFileQuery] = useState<string>('');

  // Export modal
  const [exportOpen, setExportOpen] = useState(false);
  const [exportMember, setExportMember] = useState('');
  const [exportNote, setExportNote] = useState('');
  const [exportBusy, setExportBusy] = useState(false);
  const [exportErr, setExportErr] = useState('');

  // Diff modal
  const [diffPath, setDiffPath] = useState<string | null>(null);
  const [diffA, setDiffA] = useState<string>('');
  const [diffB, setDiffB] = useState<string>('local');
  const [diffData, setDiffData] = useState<TeamFileDiffResponse | null>(null);
  const [diffLoading, setDiffLoading] = useState(false);
  const [diffErr, setDiffErr] = useState('');

  // member ids come from team-harnesses/members.json on this machine: start the pickers on the first one
  useEffect(() => {
    const first = report?.members?.[0]?.id;
    if (!first) return;
    setExportMember((v) => v || first);
    setDiffA((v) => v || first);
  }, [report]);

  const loadReport = useCallback(
    async (base = baseline) => {
      setLoading(true);
      setErr('');
      try {
        const res = await apiGet<TeamHarnessReport>(`/api/team/harnesses?baseline=${encodeURIComponent(base)}`);
        setReport(res);
      } catch (e) {
        setErr(e instanceof Error ? e.message : String(e));
      } finally {
        setLoading(false);
      }
    },
    [baseline],
  );

  useEffect(() => {
    loadReport(baseline);
  }, [baseline, loadReport]);

  const loadDiff = useCallback(async (path: string, a: string, b: string) => {
    setDiffLoading(true);
    setDiffErr('');
    setDiffData(null);
    try {
      const res = await apiGet<TeamFileDiffResponse>(
        `/api/team/diff?path=${encodeURIComponent(path)}&a=${encodeURIComponent(a)}&b=${encodeURIComponent(b)}`,
      );
      setDiffData(res);
    } catch (e) {
      setDiffErr(e instanceof Error ? e.message : String(e));
    } finally {
      setDiffLoading(false);
    }
  }, []);

  const openFileDiff = (row: TeamFileRow) => {
    const uploaded = (report?.members || []).filter((m) => m.uploaded).map((m) => m.id);
    const a = uploaded.includes(baseline) ? baseline : uploaded[0] || 'local';
    // Pick first differing uploaded member as B, or local if only 1 member uploaded
    let b = uploaded.find((id) => id !== a && row.members[id]?.sha256 !== row.members[a]?.sha256);
    if (!b) b = uploaded.find((id) => id !== a) || 'local';
    setDiffPath(row.path);
    setDiffA(a);
    setDiffB(b);
    loadDiff(row.path, a, b);
  };

  const openExportModal = (memberId: string) => {
    setExportMember(memberId);
    const cur = report?.members.find((m) => m.id === memberId);
    setExportNote(cur?.note || `Cập nhật gói harness từ máy ${cur?.name || memberId}`);
    setExportErr('');
    setExportOpen(true);
  };

  const handleExport = async () => {
    setExportBusy(true);
    setExportErr('');
    try {
      const res = await apiPost<{ manifest: { display_name: string; files_count: number }; report: TeamHarnessReport }>(
        '/api/team/export',
        { member: exportMember, note: exportNote },
      );
      if (!res.ok) {
        setExportErr(res.data.error || `HTTP ${res.status}`);
        return;
      }
      setReport(res.data.report);
      setExportOpen(false);
      onToast(`Đã xuất gói harness sạch cho ${res.data.manifest.display_name} (${res.data.manifest.files_count} tệp)`);
    } catch (e) {
      setExportErr(e instanceof Error ? e.message : String(e));
    } finally {
      setExportBusy(false);
    }
  };

  const visibleFiles = useMemo(() => {
    if (!report) return [];
    const baseList = onlyDiffs ? report.diff_files : report.all_files;
    const q = fileQuery.trim().toLowerCase();
    return baseList.filter((r) => {
      if (groupFilter !== 'all' && r.group !== groupFilter) return false;
      if (q && !r.path.toLowerCase().includes(q) && !r.group_label.toLowerCase().includes(q)) return false;
      return true;
    });
  }, [report, onlyDiffs, groupFilter, fileQuery]);

  const verdict = report?.verdict;
  const members = report?.members || [];

  const verdictTone =
    verdict?.status === 'ready'
      ? 'border-emerald-500/35 bg-emerald-500/8'
      : verdict?.status === 'diverged'
        ? 'border-red-500/35 bg-red-500/8'
        : 'border-amber-500/35 bg-amber-500/8';

  const copyCmd = (cmd: string) => {
    navigator.clipboard?.writeText(cmd);
    onToast('Đã chép lệnh vào clipboard');
  };

  if (loading && !report) {
    return (
      <div className="flex flex-col gap-4">
        <div className="h-24 rounded-xl border border-border bg-card animate-pulse" />
        <div className="grid grid-cols-2 lg:grid-cols-5 gap-3">
          {[1, 2, 3, 4, 5].map((n) => (
            <div key={n} className="h-36 rounded-xl border border-border bg-card animate-pulse" />
          ))}
        </div>
      </div>
    );
  }

  if (err && !report) {
    return (
      <EmptyState
        icon={<AlertTriangle className="h-5 w-5 text-red-500" />}
        title="Không đọc được bảng Harness Đội"
        desc={err}
        action={<Button onClick={() => loadReport(baseline)}>Thử lại</Button>}
      />
    );
  }

  if (!report || !verdict) return null;

  const memberName = (id: string) =>
    id === 'local' ? 'Máy hiện tại' : members.find((m) => m.id === id)?.name || id;

  return (
    <div className="flex flex-col gap-5">
      {/* Top Verdict Banner */}
      <Card className={cn('p-4 flex flex-col gap-3', verdictTone)}>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="flex items-start gap-3 min-w-0">
            <div className="mt-0.5 shrink-0">
              {verdict.status === 'ready' ? (
                <CheckCircle2 className="h-5 w-5 text-emerald-500" />
              ) : verdict.status === 'diverged' ? (
                <AlertTriangle className="h-5 w-5 text-red-500" />
              ) : (
                <Clock className="h-5 w-5 text-amber-500" />
              )}
            </div>
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <h1 className="text-[15px] font-semibold text-foreground">
                  Kiểm tra đồng nhất Harness của 5 thành viên
                </h1>
                <Badge
                  tone={
                    verdict.status === 'ready'
                      ? 'good'
                      : verdict.status === 'diverged'
                        ? 'bad'
                        : 'warn'
                  }
                  dot
                >
                  {verdict.status === 'ready'
                    ? 'ĐỒNG NHẤT 100% · DÙNG CHUNG 1 HARNESS'
                    : verdict.status === 'diverged'
                      ? `CHƯA ĐỒNG NHẤT · LỆCH ${verdict.diff_files_count} TỆP`
                      : `ĐÃ NẠP ${verdict.uploaded_count}/${verdict.total_members} THÀNH VIÊN`}
                </Badge>
              </div>
              <p className="mt-1 text-xs text-foreground/90 leading-5">{verdict.summary_vi}</p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2 shrink-0">
            <label className="flex items-center gap-1.5 text-xs text-muted-foreground">
              <span>Mốc so:</span>
              <select
                value={baseline}
                onChange={(e) => setBaseline(e.target.value)}
                className="h-8 rounded-lg border border-border bg-background px-2.5 text-xs text-foreground outline-none focus:border-blue-500"
              >
                {members.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.name} {m.uploaded ? `(${m.short_hash})` : '(chưa nạp)'}
                  </option>
                ))}
                {report.local && (
                  <option value="local">Máy hiện tại ({report.local.short_hash})</option>
                )}
              </select>
            </label>

            <Button variant="secondary" size="sm" onClick={() => loadReport(baseline)}>
              <RefreshCw className={cn('h-3.5 w-3.5', loading && 'animate-spin')} /> Đọc lại
            </Button>
            <Button variant="primary" size="sm" onClick={() => openExportModal(baseline === 'local' || !baseline ? members[0]?.id || '' : baseline)}>
              <Upload className="h-3.5 w-3.5" /> Xuất gói máy này
            </Button>
          </div>
        </div>

        {report.local && (
          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border/60 pt-2.5 text-[11.5px] text-muted-foreground">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-medium text-foreground">Harness đang chạy trên máy này:</span>
              <code className="rounded bg-background/80 px-1.5 py-0.5 font-mono text-foreground border border-border">
                {report.local.short_hash}
              </code>
              <span>
                {report.local.files_count} tệp · {report.local.skills_count} skill · {report.local.plugins_count} plugin
              </span>
              {report.local.matched_members.length > 0 ? (
                <Badge tone="good" className="text-[10.5px]">
                  Khớp 100% với: {report.local.matched_members.map(memberName).join(', ')}
                </Badge>
              ) : (
                <Badge tone="warn" className="text-[10.5px]">
                  Chưa khớp bản nào trong team-harnesses/
                </Badge>
              )}
            </div>
            {report.local.leak_check?.checked && (
              <Badge tone={report.local.leak_check.clean ? 'good' : 'bad'} dot>
                {report.local.leak_check.clean
                  ? 'Leak Guard máy này: Sạch (0 rò đề)'
                  : `Leak Guard máy này: ${report.local.leak_check.hits} cảnh báo`}
              </Badge>
            )}
          </div>
        )}
      </Card>

      {/* 5 Member Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3">
        {members.map((m) => {
          const isBase = report.baseline === m.id;
          return (
            <Card
              key={m.id}
              className={cn(
                'p-3.5 flex flex-col justify-between gap-3',
                isBase && 'ring-1 ring-blue-500/50 border-blue-500/40',
              )}
            >
              <div className="flex flex-col gap-2">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2 min-w-0">
                    <div
                      className={cn(
                        'flex h-7 w-7 shrink-0 items-center justify-center rounded-lg text-xs font-bold',
                        m.uploaded
                          ? m.matches_baseline
                            ? 'bg-emerald-500/15 text-emerald-600 dark:text-emerald-400'
                            : 'bg-amber-500/15 text-amber-600 dark:text-amber-400'
                          : 'bg-muted text-muted-foreground',
                      )}
                    >
                      {m.name.charAt(0)}
                    </div>
                    <div className="min-w-0">
                      <div className="text-sm font-semibold text-foreground truncate flex items-center gap-1.5">
                        {m.name}
                        {isBase && (
                          <span className="rounded bg-blue-500/15 px-1.5 py-0 text-[10px] font-medium text-blue-600 dark:text-blue-400">
                            Mốc
                          </span>
                        )}
                      </div>
                      <div className="text-[11px] font-mono text-muted-foreground">{m.id}</div>
                    </div>
                  </div>
                  {m.uploaded ? (
                    m.matches_baseline ? (
                      <Badge tone="good" dot>
                        Khớp
                      </Badge>
                    ) : (
                      <Badge tone="bad" dot>
                        Lệch {m.diff_count}
                      </Badge>
                    )
                  ) : (
                    <Badge tone="outline">Chưa nạp</Badge>
                  )}
                </div>

                {m.uploaded ? (
                  <div className="flex flex-col gap-1.5 text-[11.5px]">
                    <div className="flex items-center justify-between text-muted-foreground tabular-nums">
                      <span>Mã tổng</span>
                      <code className="font-mono font-semibold text-foreground">{m.short_hash}</code>
                    </div>
                    <div className="flex items-center justify-between text-muted-foreground tabular-nums">
                      <span>Quy mô</span>
                      <span className="text-foreground">
                        {m.files_count} tệp · {m.skills_count} skill
                      </span>
                    </div>
                    <div className="flex items-center justify-between text-muted-foreground">
                      <span>TEAM_SKILLS</span>
                      <code className="font-mono text-foreground">{m.env?.TEAM_SKILLS ?? '∅'}</code>
                    </div>
                    {m.leak_check?.checked && (
                      <div className="flex items-center justify-between text-muted-foreground">
                        <span>Chống rò đề</span>
                        <span
                          className={cn(
                            'inline-flex items-center gap-1 font-medium',
                            m.leak_check.clean
                              ? 'text-emerald-600 dark:text-emerald-400'
                              : 'text-red-600 dark:text-red-400',
                          )}
                        >
                          {m.leak_check.clean ? (
                            <>
                              <ShieldCheck className="h-3.5 w-3.5" /> 100% Sạch
                            </>
                          ) : (
                            <>
                              <ShieldAlert className="h-3.5 w-3.5" /> {m.leak_check.hits} lỗi
                            </>
                          )}
                        </span>
                      </div>
                    )}
                    {m.note && (
                      <p className="text-[11px] text-muted-foreground line-clamp-2 pt-1 border-t border-border/60">
                        {m.note}
                      </p>
                    )}
                    {m.exported_at && (
                      <div className="text-[10.5px] text-muted-foreground tabular-nums">
                        Xuất: {m.exported_at}
                      </div>
                    )}
                  </div>
                ) : (
                  <div className="rounded-lg border border-dashed border-border bg-muted/20 p-2.5 text-[11px] text-muted-foreground leading-4">
                    Chưa có tệp <code className="font-mono">team-harnesses/{m.id}/manifest.json</code>. Cần {m.name} xuất gói harness sạch của mình lên repo.
                  </div>
                )}
              </div>

              <Button
                variant={m.uploaded ? 'secondary' : 'ghost'}
                size="sm"
                className="w-full justify-center"
                onClick={() => openExportModal(m.id)}
              >
                <Upload className="h-3.5 w-3.5" /> {m.uploaded ? `Cập nhật gói ${m.name}` : `Xuất máy này → ${m.name}`}
              </Button>
            </Card>
          );
        })}
      </div>

      {/* Single Unified 5-Member Consistency Table */}
      <Card className="overflow-hidden">
        <div className="px-4 py-3 border-b border-border flex flex-wrap items-center justify-between gap-2 bg-muted/25">
          <div>
            <h2 className="text-sm font-semibold text-foreground">
              Bảng đối chiếu đồng nhất 5 thành viên (1 bảng tổng hợp)
            </h2>
            <p className="text-xs text-muted-foreground">
              So từng biến môi trường và từng lớp mã/skill của từng thành viên so với mốc
            </p>
          </div>
          <Badge tone={verdict.uploaded_identical ? 'good' : 'bad'} dot>
            {verdict.uploaded_identical
              ? 'Các bản đã nạp khớp nhau 100%'
              : `${verdict.diff_files_count} tệp khác nhau`}
          </Badge>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-xs border-collapse">
            <thead>
              <tr className="border-b border-border bg-muted/40 text-left text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
                <th className="px-4 py-2.5 min-w-[240px]">Mục đối chiếu</th>
                {members.map((m) => (
                  <th key={m.id} className="px-3 py-2.5 min-w-[120px]">
                    <div className="flex items-center gap-1.5 text-foreground">
                      <span>{m.name}</span>
                      {report.baseline === m.id && (
                        <span className="rounded bg-blue-500/15 px-1 py-0 text-[9.5px] font-semibold text-blue-600 dark:text-blue-400">
                          Mốc
                        </span>
                      )}
                    </div>
                  </th>
                ))}
                <th className="px-4 py-2.5 text-right min-w-[110px]">Đồng nhất?</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border/70">
              {/* Section 1: Identity & submission metadata */}
              <tr className="bg-muted/25">
                <td colSpan={members.length + 2} className="px-4 py-1.5 text-[10.5px] font-semibold uppercase tracking-wider text-muted-foreground">
                  1. Định danh gói &amp; Model (submission.yaml)
                </td>
              </tr>
              <tr className="hover:bg-accent/30">
                <td className="px-4 py-2 font-medium text-foreground">Mã hash tổng (toàn bộ harness)</td>
                {members.map((m) => (
                  <td key={m.id} className="px-3 py-2 font-mono tabular-nums">
                    {!m.uploaded ? (
                      <span className="text-muted-foreground">—</span>
                    ) : (
                      <span
                        className={cn(
                          'rounded px-1.5 py-0.5',
                          m.matches_baseline
                            ? 'bg-emerald-500/12 text-emerald-700 dark:text-emerald-300'
                            : 'bg-red-500/12 text-red-700 dark:text-red-300 font-semibold',
                        )}
                      >
                        {m.short_hash}
                      </span>
                    )}
                  </td>
                ))}
                <td className="px-4 py-2 text-right">
                  <Badge tone={verdict.uploaded_identical ? 'good' : 'bad'}>
                    {verdict.uploaded_identical ? 'Đồng nhất' : 'Khác nhau'}
                  </Badge>
                </td>
              </tr>

              {report.meta_matrix.map((row) => (
                <tr key={row.key} className="hover:bg-accent/30">
                  <td className="px-4 py-2 font-mono text-foreground">{row.key}</td>
                  {members.map((m) => (
                    <td key={m.id} className="px-3 py-2 font-mono text-muted-foreground">
                      {!m.uploaded ? '—' : <span className="text-foreground">{row.values[m.id] ?? '∅'}</span>}
                    </td>
                  ))}
                  <td className="px-4 py-2 text-right">
                    <Badge tone={row.same ? 'good' : 'bad'}>{row.same ? 'Khớp' : 'Lệch'}</Badge>
                  </td>
                </tr>
              ))}

              {/* Section 2: Env Switches */}
              <tr className="bg-muted/25">
                <td colSpan={members.length + 2} className="px-4 py-1.5 text-[10.5px] font-semibold uppercase tracking-wider text-muted-foreground">
                  2. Biến môi trường điều khiển Harness (env)
                </td>
              </tr>
              {report.env_matrix.map((row) => (
                <tr key={row.key} className="hover:bg-accent/30">
                  <td className="px-4 py-2 font-mono text-foreground">{row.key}</td>
                  {members.map((m) => {
                    const cell = row.members[m.id];
                    return (
                      <td key={m.id} className="px-3 py-2 font-mono">
                        {!cell?.uploaded ? (
                          <span className="text-muted-foreground">—</span>
                        ) : (
                          <span
                            className={cn(
                              cell.value ? 'text-foreground font-medium' : 'text-muted-foreground',
                              !row.same && 'rounded bg-amber-500/15 px-1.5 py-0.5 text-amber-700 dark:text-amber-300',
                            )}
                          >
                            {cell.value ?? '∅'}
                          </span>
                        )}
                      </td>
                    );
                  })}
                  <td className="px-4 py-2 text-right">
                    <Badge tone={row.same ? 'good' : 'bad'}>{row.same ? 'Khớp' : 'Lệch'}</Badge>
                  </td>
                </tr>
              ))}

              {/* Section 3: 7 Harness Component Groups */}
              <tr className="bg-muted/25">
                <td colSpan={members.length + 2} className="px-4 py-1.5 text-[10.5px] font-semibold uppercase tracking-wider text-muted-foreground">
                  3. 7 Lớp thành phần mã nguồn, Prompt, Skill &amp; Tool (bấm vào tên nhóm để lọc danh sách tệp bên dưới)
                </td>
              </tr>
              {report.group_matrix.map((gr) => (
                <tr key={gr.group} className="hover:bg-accent/30">
                  <td className="px-4 py-2">
                    <button
                      type="button"
                      onClick={() => {
                        setGroupFilter(gr.group);
                        setOnlyDiffs(!gr.same);
                      }}
                      className="text-left font-medium text-foreground hover:text-blue-500 cursor-pointer"
                    >
                      {gr.label}
                    </button>
                  </td>
                  {members.map((m) => {
                    const cell = gr.members[m.id];
                    if (!cell || cell.status === 'unloaded') {
                      return (
                        <td key={m.id} className="px-3 py-2 text-muted-foreground">
                          —
                        </td>
                      );
                    }
                    const isOk = cell.status === 'match';
                    return (
                      <td key={m.id} className="px-3 py-2 tabular-nums">
                        <div className="flex flex-col gap-0.5">
                          <span
                            className={cn(
                              'font-medium',
                              isOk
                                ? 'text-emerald-600 dark:text-emerald-400'
                                : 'text-red-600 dark:text-red-400',
                            )}
                          >
                            {isOk ? `Khớp (${cell.count})` : `Lệch ${cell.diff_files} tệp`}
                          </span>
                          {cell.short && (
                            <span className="font-mono text-[10px] text-muted-foreground">{cell.short}</span>
                          )}
                        </div>
                      </td>
                    );
                  })}
                  <td className="px-4 py-2 text-right">
                    <Badge tone={gr.same ? 'good' : 'bad'}>{gr.same ? 'Đồng nhất' : 'Có lệch'}</Badge>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>

      {/* File-level comparison & line-by-line diff trigger */}
      <Card className="overflow-hidden">
        <div className="px-4 py-3 border-b border-border flex flex-wrap items-center justify-between gap-2 bg-muted/25">
          <div className="flex items-center gap-2">
            <FileCode2 className="h-4 w-4 text-muted-foreground" />
            <span className="text-sm font-semibold text-foreground">
              Chi tiết tệp Harness ({visibleFiles.length} / {report.all_files_count})
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <div className="inline-flex rounded-lg border border-border bg-background p-0.5 text-xs">
              <button
                type="button"
                onClick={() => setOnlyDiffs(true)}
                className={cn(
                  'rounded-md px-2.5 py-1 cursor-pointer transition-colors',
                  onlyDiffs ? 'bg-blue-500/15 text-blue-600 dark:text-blue-400 font-semibold' : 'text-muted-foreground',
                )}
              >
                Chỉ tệp lệch ({report.diff_files.length})
              </button>
              <button
                type="button"
                onClick={() => setOnlyDiffs(false)}
                className={cn(
                  'rounded-md px-2.5 py-1 cursor-pointer transition-colors',
                  !onlyDiffs ? 'bg-blue-500/15 text-blue-600 dark:text-blue-400 font-semibold' : 'text-muted-foreground',
                )}
              >
                Tất cả ({report.all_files_count})
              </button>
            </div>

            <select
              value={groupFilter}
              onChange={(e) => setGroupFilter(e.target.value)}
              className="h-8 rounded-lg border border-border bg-background px-2 text-xs text-foreground outline-none focus:border-blue-500"
            >
              <option value="all">Mọi nhóm</option>
              {report.group_matrix.map((g) => (
                <option key={g.group} value={g.group}>
                  {g.group}
                </option>
              ))}
            </select>

            <div className="relative">
              <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
              <input
                type="search"
                value={fileQuery}
                onChange={(e) => setFileQuery(e.target.value)}
                placeholder="Lọc đường dẫn tệp…"
                className="h-8 w-48 rounded-lg border border-border bg-background pl-8 pr-2.5 text-xs outline-none focus:border-blue-500"
              />
            </div>
          </div>
        </div>

        {visibleFiles.length === 0 ? (
          <div className="p-8 text-center text-xs text-muted-foreground">
            {onlyDiffs && report.diff_files.length === 0 ? (
              <div className="flex flex-col items-center gap-2">
                <CheckCircle2 className="h-6 w-6 text-emerald-500" />
                <div className="font-medium text-foreground">
                  Không có tệp nào khác nhau giữa các thành viên đã nạp.
                </div>
                <Button variant="secondary" size="sm" onClick={() => setOnlyDiffs(false)}>
                  Xem toàn bộ {report.all_files_count} tệp trong gói harness
                </Button>
              </div>
            ) : (
              'Không khớp tệp nào với bộ lọc hiện tại.'
            )}
          </div>
        ) : (
          <div className="max-h-[420px] overflow-auto">
            <table className="w-full text-xs border-collapse">
              <thead className="sticky top-0 bg-card border-b border-border z-10">
                <tr className="text-left text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
                  <th className="px-4 py-2">Tệp</th>
                  <th className="px-3 py-2">Nhóm</th>
                  {members.map((m) => (
                    <th key={m.id} className="px-2.5 py-2">
                      {m.name}
                    </th>
                  ))}
                  <th className="px-4 py-2 text-right">Soi Diff</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border/60">
                {visibleFiles.slice(0, 200).map((row) => (
                  <tr key={row.path} className="hover:bg-accent/30">
                    <td className="px-4 py-1.5 font-mono text-foreground">{row.path}</td>
                    <td className="px-3 py-1.5">
                      <Badge tone="outline" className="text-[10px]">
                        {row.group}
                      </Badge>
                    </td>
                    {members.map((m) => {
                      const c = row.members[m.id];
                      if (!c || c.status === 'unloaded') {
                        return (
                          <td key={m.id} className="px-2.5 py-1.5 text-muted-foreground">
                            —
                          </td>
                        );
                      }
                      const tone =
                        c.status === 'match'
                          ? 'text-emerald-600 dark:text-emerald-400'
                          : c.status === 'missing'
                            ? 'text-red-600 dark:text-red-400 font-semibold'
                            : 'text-amber-600 dark:text-amber-400 font-semibold';
                      return (
                        <td key={m.id} className={cn('px-2.5 py-1.5 font-mono text-[11px]', tone)}>
                          {c.status === 'missing' ? 'thiếu' : c.short || 'ok'}
                        </td>
                      );
                    })}
                    <td className="px-4 py-1.5 text-right">
                      <Button variant="ghost" size="sm" onClick={() => openFileDiff(row)}>
                        <GitCompare className="h-3.5 w-3.5" /> Diff
                      </Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      {/* Teammate / AI Agent Quick Setup Card */}
      <Card className="p-4 flex flex-col gap-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Terminal className="h-4 w-4 text-blue-500" />
            <span className="text-sm font-semibold text-foreground">
              Lệnh nhanh cho các thành viên (hoặc AI Agent của đồng đội)
            </span>
          </div>
          <Badge tone="outline">Đọc thêm: AGENT_SETUP.md</Badge>
        </div>
        <p className="text-xs text-muted-foreground leading-5">
          Mỗi thành viên giữ toàn bộ dữ liệu lượt chạy (<code>results/</code>, <code>grader/</code>, <code>api-trace/</code>, <code>profiles/</code>) ở <strong>máy cá nhân</strong>. Khi muốn kiểm tra đồng nhất harness 5 người, chỉ chạy 2 lệnh dưới để xuất <strong>gói harness sạch</strong> vào <code>team-harnesses/&lt;tên&gt;/</code> (đã tự chặn API key, secrets và không đụng kết quả thi):
        </p>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
          {[
            {
              title: '1. Xuất gói harness sạch của bạn (đổi tv2 thành mã của bạn trong members.json)',
              cmd: 'python3 team_harness.py export --member tv2 --note "Bản harness hiện tại"',
            },
            {
              title: '2. Kiểm tra đồng nhất 5 người ngay trên terminal (exit 0 = đồng nhất 5/5)',
              cmd: 'python3 team_harness.py check',
            },
          ].map((item) => (
            <div key={item.title} className="rounded-lg border border-border bg-muted/30 p-3 flex flex-col gap-1.5">
              <div className="text-[11px] font-medium text-muted-foreground">{item.title}</div>
              <div className="flex items-center justify-between gap-2 rounded bg-[var(--code-bg)] px-2.5 py-1.5">
                <code className="font-mono text-[11.5px] text-foreground break-all">{item.cmd}</code>
                <Button variant="ghost" size="icon" onClick={() => copyCmd(item.cmd)} title="Chép lệnh">
                  <Copy className="h-3.5 w-3.5" />
                </Button>
              </div>
            </div>
          ))}
        </div>
      </Card>

      {/* Export Modal */}
      <Modal open={exportOpen} onClose={() => setExportOpen(false)} title="Xuất gói Harness sạch của máy này">
        <div className="flex flex-col gap-3.5 text-xs">
          <p className="text-muted-foreground leading-5">
            Hệ thống sẽ chỉ trích xuất các tệp cấu hình/mã nguồn harness sạch (<code>submission.yaml</code>, lõi <code>hermes-harness/</code>, <code>prompts/</code>, <code>skills/</code>, <code>plugins/</code>, <code>toolkit/</code>, <code>engtools/</code>), chuẩn hóa xuống dòng LF và tự chặn API key/secret. <strong>Tuyệt đối không lấy</strong> <code>results/</code>, <code>grader/</code> hay đề thi.
          </p>
          <label className="flex flex-col gap-1">
            <span className="font-medium text-foreground">Ghi vào ngăn của thành viên</span>
            <select
              value={exportMember}
              onChange={(e) => setExportMember(e.target.value)}
              className="h-9 rounded-lg border border-border bg-background px-2.5 text-xs text-foreground outline-none focus:border-blue-500"
            >
              {members.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name} ({m.id})
                </option>
              ))}
            </select>
          </label>
          <label className="flex flex-col gap-1">
            <span className="font-medium text-foreground">Ghi chú phiên bản</span>
            <input
              type="text"
              value={exportNote}
              onChange={(e) => setExportNote(e.target.value)}
              placeholder="vd: Bản chuẩn TEAM_SKILLS=tools sau khi đồng bộ v2"
              className="h-9 rounded-lg border border-border bg-background px-3 text-xs text-foreground outline-none focus:border-blue-500"
            />
          </label>
          {exportErr && (
            <div className="rounded-lg border border-red-500/30 bg-red-500/10 p-2.5 text-red-600 dark:text-red-400">
              {exportErr}
            </div>
          )}
          <div className="flex justify-end gap-2 pt-1">
            <Button variant="ghost" size="sm" onClick={() => setExportOpen(false)}>
              Hủy
            </Button>
            <Button variant="primary" size="sm" disabled={exportBusy} onClick={handleExport}>
              <Upload className="h-3.5 w-3.5" /> {exportBusy ? 'Đang xuất…' : 'Xuất gói sạch'}
            </Button>
          </div>
        </div>
      </Modal>

      {/* Line-by-line File Diff Modal */}
      <Modal
        open={Boolean(diffPath)}
        onClose={() => setDiffPath(null)}
        title={`So sánh tệp: ${diffPath || ''}`}
      >
        <div className="flex flex-col gap-3 text-xs">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-muted-foreground">So giữa:</span>
            <select
              value={diffA}
              onChange={(e) => {
                setDiffA(e.target.value);
                if (diffPath) loadDiff(diffPath, e.target.value, diffB);
              }}
              className="h-8 rounded-lg border border-border bg-background px-2 text-xs text-foreground"
            >
              {members.filter((m) => m.uploaded).map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name}
                </option>
              ))}
              {report.local && <option value="local">Máy hiện tại</option>}
            </select>
            <span className="text-muted-foreground">và</span>
            <select
              value={diffB}
              onChange={(e) => {
                setDiffB(e.target.value);
                if (diffPath) loadDiff(diffPath, diffA, e.target.value);
              }}
              className="h-8 rounded-lg border border-border bg-background px-2 text-xs text-foreground"
            >
              {members.filter((m) => m.uploaded).map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name}
                </option>
              ))}
              {report.local && <option value="local">Máy hiện tại</option>}
            </select>

            {diffData && (
              <div className="ml-auto flex items-center gap-2 font-mono text-[11px]">
                {diffData.identical ? (
                  <Badge tone="good">Giống hệt 100%</Badge>
                ) : (
                  <>
                    <span className="text-emerald-600 dark:text-emerald-400">+{diffData.added}</span>
                    <span className="text-red-600 dark:text-red-400">-{diffData.removed}</span>
                  </>
                )}
              </div>
            )}
          </div>

          {diffLoading ? (
            <div className="py-10 text-center text-muted-foreground">Đang tính Diff…</div>
          ) : diffErr ? (
            <div className="rounded-lg border border-red-500/30 bg-red-500/10 p-3 text-red-600 dark:text-red-400">
              {diffErr}
            </div>
          ) : diffData?.identical ? (
            <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/8 p-4 text-emerald-700 dark:text-emerald-300">
              Hai bên ({memberName(diffA)} và {memberName(diffB)}) có nội dung tệp <code>{diffPath}</code> giống hệt nhau.
            </div>
          ) : diffData ? (
            <div className="max-h-[460px] overflow-auto rounded-lg border border-border bg-[var(--code-bg)] font-mono text-[12px] leading-5">
              {diffData.hunks.map((h, hi) => (
                <div key={hi} className="border-b border-border/60 last:border-b-0">
                  <div className="bg-muted/40 px-3 py-0.5 text-[11px] text-muted-foreground">
                    @@ -{h.a_start} +{h.b_start} @@
                  </div>
                  {h.lines.map((ln, li) => (
                    <div
                      key={li}
                      className={cn(
                        'px-3 whitespace-pre-wrap break-words',
                        ln.op === '+' && 'bg-emerald-500/15 text-emerald-800 dark:text-emerald-300',
                        ln.op === '-' && 'bg-red-500/15 text-red-800 dark:text-red-300',
                        ln.op === ' ' && 'text-muted-foreground',
                      )}
                    >
                      <span className="select-none inline-block w-4 opacity-70">{ln.op}</span>
                      {ln.text}
                    </div>
                  ))}
                </div>
              ))}
            </div>
          ) : null}
        </div>
      </Modal>
    </div>
  );
}
