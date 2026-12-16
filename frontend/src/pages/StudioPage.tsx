import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  FileCode2,
  Sliders,
  History,
  Save,
  RefreshCw,
  ShieldCheck,
  ShieldAlert,
  AlertTriangle,
  Plus,
  RotateCcw,
  GitCompare,
  PencilLine,
  Check,
  Copy,
  Rocket,
  Search,
  Sparkles,
  X,
  Undo2,
  Layers,
  Eye,
} from 'lucide-react';
import type { LeakResult, StudioArchitectureData, StudioData, StudioVersionMeta } from '../types';
import { apiGet, apiPost, DRAFT_KEY, fmtDate, fmtPct, fmtScore, PATCH_KEY } from '../lib/api';
import { Badge, Button, Card, cn, Drawer, EmptyState, Modal, Tabs } from '../components/ui';

interface DraftState {
  docs: Record<string, string>;
  baseShas: Record<string, string | null>;
  env: Record<string, string | null>;
  tools: Record<string, boolean>;
  engtools: boolean;
}

interface DiffHunk {
  a_start: number;
  b_start: number;
  lines: { op: ' ' | '+' | '-'; text: string }[];
}

interface DiffDoc {
  path: string;
  status: 'changed' | 'added' | 'removed';
  added: number;
  removed: number;
  hunks: DiffHunk[];
}

interface DiffResponse {
  diff: {
    empty: boolean;
    docs: DiffDoc[];
    env: { key: string; from: string | null; to: string | null }[];
    skills_enabled: { added: string[]; removed: string[] };
    tools: { name: string; from: boolean | null; to: boolean | null }[];
    engtools: { from: boolean; to: boolean } | null;
  };
  leak: LeakResult;
  unsupported: string[];
  guard: StudioData['guard'];
  harness_problem: string | null;
}

interface ApplyPlanResponse {
  writes: {
    path: string;
    kind: 'doc' | 'env';
    from_sha: string | null;
    to_sha: string;
    keys?: { key: string; from: string | null; to: string | null }[];
  }[];
  conflicts: { path: string; reason: string }[];
  unsupported: string[];
  live_runs: string[] | null;
  leak: LeakResult;
  writable: boolean;
  guard: StudioData['guard'];
  can_apply: boolean;
  reasons: string[];
}

interface ApplyResultResponse {
  id: string;
  at: string;
  backup_dir: string;
  written: string[];
  next_steps: string[];
}

interface IncomingPatch {
  doc: string;
  op: 'append';
  text: string;
  title?: string;
  source?: string;
}

const EMPTY_DRAFT: DraftState = {
  docs: {},
  baseShas: {},
  env: {},
  tools: {},
  engtools: false,
};

function loadSavedDraft(): Partial<DraftState> | null {
  try {
    const raw = localStorage.getItem(DRAFT_KEY);
    if (!raw) return null;
    const p = JSON.parse(raw);
    return p && typeof p === 'object' ? p : null;
  } catch {
    return null;
  }
}

function saveDraftLocal(d: DraftState): void {
  try {
    localStorage.setItem(DRAFT_KEY, JSON.stringify(d));
  } catch {
    /* noop */
  }
}

function clearDraftLocal(): void {
  try {
    localStorage.removeItem(DRAFT_KEY);
  } catch {
    /* noop */
  }
}

function noteName(rel: string): string {
  const base = rel.split('/').pop() || rel;
  return base.endsWith('.md') ? base.slice(0, -3) : base;
}

export function StudioPage({
  queryDoc,
  queryMode,
  queryTab,
  queryTool,
  onToast,
  onOverviewRefresh,
}: {
  queryDoc: string;
  queryMode: string;
  queryTab?: string;
  queryTool?: string;
  onToast: (m: string) => void;
  onOverviewRefresh: () => void;
}) {
  const [studio, setStudio] = useState<StudioData | null>(null);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState('');

  // Loaded base contents from harness for docs we opened
  const [baseDocs, setBaseDocs] = useState<Record<string, { content: string; sha: string }>>({});
  const [draft, setDraft] = useState<DraftState>(EMPTY_DRAFT);
  const [draftReady, setDraftReady] = useState(false);

  const [railTab, setRailTab] = useState<'files' | 'tools' | 'arch'>(
    queryTab === 'tools' ? 'tools' : queryTab === 'arch' ? 'arch' : 'files',
  );
  const [fileFilter, setFileFilter] = useState('');
  const [selectedDoc, setSelectedDoc] = useState<string>(queryDoc || '');
  const [mode, setMode] = useState<'edit' | 'diff'>(queryMode === 'diff' ? 'diff' : 'edit');
  const [docLoading, setDocLoading] = useState(false);

  // Architecture A1-B6 & read-only code viewer
  const [arch, setArch] = useState<StudioArchitectureData | null>(null);
  const [codeView, setCodeView] = useState<{
    path: string;
    content: string;
    lines: number;
    clean: boolean;
    hits: { line: number; rule: string; rule_vi: string; matched: string; text: string }[];
  } | null>(null);
  const [codeBusy, setCodeBusy] = useState(false);
  const [bundleBusy, setBundleBusy] = useState(false);

  // Sync deep-link query params when arriving from RunDetailPage (Soi / Sửa Skill hoặc Tool)
  useEffect(() => {
    if (queryTab === 'tools') setRailTab('tools');
    else if (queryTab === 'arch') setRailTab('arch');
    if (queryDoc) {
      setSelectedDoc(queryDoc);
      setCodeView(null);
      if (queryTab !== 'tools') setRailTab('files');
    } else if (queryTool && studio?.current.docs?.['skills/tool-playbook.md']) {
      setSelectedDoc('skills/tool-playbook.md');
    }
    if (queryMode === 'diff') setMode('diff');
    else if (queryMode === 'edit') setMode('edit');
  }, [queryDoc, queryMode, queryTab, queryTool, studio]);

  useEffect(() => {
    apiGet<StudioArchitectureData>('/api/studio/architecture')
      .then(setArch)
      .catch(() => {
        /* non-critical */
      });
  }, [studio?.updated]);

  const openCodeFile = async (rel: string) => {
    setCodeBusy(true);
    try {
      const res = await apiGet<{
        path: string;
        content: string;
        lines: number;
        clean: boolean;
        hits: { line: number; rule: string; rule_vi: string; matched: string; text: string }[];
      }>(`/api/studio/code?path=${encodeURIComponent(rel)}`);
      setCodeView(res);
    } catch (e) {
      onToast(e instanceof Error ? e.message : String(e));
    } finally {
      setCodeBusy(false);
    }
  };

  const loadVersionIntoDraft = async (vid: string) => {
    setBundleBusy(true);
    try {
      const b = await apiGet<{
        id: string;
        note: string;
        env: Record<string, string | null>;
        tools: Record<string, boolean>;
        engtools: boolean;
        changed_docs: string[];
        docs: Record<string, string>;
      }>(`/api/profiles/${encodeURIComponent(vid)}/bundle`);
      const nextDocs: Record<string, string> = {};
      const nextShas: Record<string, string | null> = {};
      const existingOnHarness = studio?.current.docs || {};
      await Promise.all(
        b.changed_docs.map(async (rel) => {
          if (typeof b.docs[rel] !== 'string') return;
          nextDocs[rel] = b.docs[rel];
          if (rel in existingOnHarness) {
            const base = await ensureBaseDoc(rel);
            nextShas[rel] = base?.sha ?? existingOnHarness[rel]?.sha ?? null;
          } else {
            nextShas[rel] = null;
          }
        }),
      );
      setDraft({
        docs: nextDocs,
        baseShas: nextShas,
        env: { ...(studio?.current.env || {}), ...b.env },
        tools: { ...(studio?.current.tools || {}), ...b.tools },
        engtools: b.engtools,
      });
      setCodeView(null);
      if (b.changed_docs[0]) setSelectedDoc(b.changed_docs[0]);
      setMode('diff');
      setHistoryOpen(false);
      setPatchBanner({
        doc: b.changed_docs[0] || 'prompts/task-agent-lean.md',
        op: 'append',
        text: '',
        title: `Phiên bản ${b.id} (${b.changed_docs.length} tệp): ${b.note}`,
      });
      onToast(`Đã nạp ${b.id} vào bản nháp — xem Diff hoặc chuyển Sửa để tùy chỉnh`);
    } catch (e) {
      onToast(e instanceof Error ? e.message : String(e));
    } finally {
      setBundleBusy(false);
    }
  };

  // Add new skill note UI
  const [addingNote, setAddingNote] = useState(false);
  const [newNoteSlug, setNewNoteSlug] = useState('');

  // Incoming AI / Tier 1 patch banner
  const [patchBanner, setPatchBanner] = useState<IncomingPatch | null>(null);

  // Live leak check for active doc in edit mode
  const [docLeak, setDocLeak] = useState<LeakResult | null>(null);
  const [leakBusy, setLeakBusy] = useState(false);

  // Diff state
  const [diffData, setDiffData] = useState<DiffResponse | null>(null);
  const [diffLoading, setDiffLoading] = useState(false);
  const [diffErr, setDiffErr] = useState('');

  // Modals & Drawers
  const [saveOpen, setSaveOpen] = useState(false);
  const [saveNote, setSaveNote] = useState('');
  const [saveBusy, setSaveBusy] = useState(false);
  const [saveErr, setSaveErr] = useState('');

  const [historyOpen, setHistoryOpen] = useState(false);
  const [rollbackId, setRollbackId] = useState<string | null>(null);
  const [rollbackNote, setRollbackNote] = useState('');
  const [rollbackBusy, setRollbackBusy] = useState(false);

  const [applyVid, setApplyVid] = useState<string | null>(null);
  const [applyPlan, setApplyPlan] = useState<ApplyPlanResponse | null>(null);
  const [applyPlanBusy, setApplyPlanBusy] = useState(false);
  const [applyConfirm, setApplyConfirm] = useState('');
  const [applyBusy, setApplyBusy] = useState(false);
  const [applyRes, setApplyRes] = useState<ApplyResultResponse | null>(null);
  const [applyErr, setApplyErr] = useState('');
  const [copiedCmd, setCopiedCmd] = useState<number | null>(null);

  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const baseDocsRef = useRef(baseDocs);
  baseDocsRef.current = baseDocs;

  // Build initial draft merged with localStorage
  const initDraftFromStudio = useCallback((s: StudioData, resetLocal = false) => {
    const saved = resetLocal ? null : loadSavedDraft();
    const env: Record<string, string | null> = { ...s.current.env };
    if (saved?.env) {
      for (const [k, v] of Object.entries(saved.env)) {
        if (k in env || ['TEAM_SKILLS', 'TEAM_PROMPT', 'TEAM_PLUGINS', 'TEAM_ENGTOOLS', 'TEAM_AUDITS'].includes(k)) {
          env[k] = v ?? null;
        }
      }
    }
    const tools: Record<string, boolean> = { ...s.current.tools };
    if (saved?.tools) {
      for (const [k, v] of Object.entries(saved.tools)) {
        if (k in tools && typeof v === 'boolean') tools[k] = v;
      }
    }
    const engtools = typeof saved?.engtools === 'boolean' ? saved.engtools : Boolean(s.current.engtools);
    const docs: Record<string, string> = {};
    if (saved?.docs) {
      for (const [k, v] of Object.entries(saved.docs)) {
        if (typeof v === 'string') docs[k] = v;
      }
    }
    const baseShas: Record<string, string | null> = {};
    if (saved?.baseShas) {
      for (const [k, v] of Object.entries(saved.baseShas)) {
        baseShas[k] = typeof v === 'string' ? v : null;
      }
    }
    setDraft({ docs, baseShas, env, tools, engtools });
    setDraftReady(true);
  }, []);

  const fetchStudio = useCallback(
    async (resetDraft = false) => {
      setLoading(true);
      setErr('');
      try {
        const s = await apiGet<StudioData>('/api/studio');
        setStudio(s);
        initDraftFromStudio(s, resetDraft);
        const docList = Object.keys(s.current.docs || {}).sort();
        setSelectedDoc((prev) => {
          if (queryDoc && (queryDoc in (s.current.docs || {}) || queryDoc.startsWith('skills/'))) return queryDoc;
          if (queryTool && 'skills/tool-playbook.md' in (s.current.docs || {})) return 'skills/tool-playbook.md';
          if (prev && (prev in (s.current.docs || {}) || prev.startsWith('skills/'))) return prev;
          if ('prompts/task-agent.md' in (s.current.docs || {})) return 'prompts/task-agent.md';
          return docList.find((d) => d.startsWith('prompts/')) || docList[0] || '';
        });
      } catch (e) {
        setErr(e instanceof Error ? e.message : String(e));
      } finally {
        setLoading(false);
      }
    },
    [initDraftFromStudio, queryDoc, queryTool],
  );

  useEffect(() => {
    fetchStudio(false);
  }, [fetchStudio]);

  // Persist draft whenever it changes
  useEffect(() => {
    if (!draftReady) return;
    saveDraftLocal(draft);
  }, [draft, draftReady]);

  // Load doc content from harness on demand
  const ensureBaseDoc = useCallback(async (rel: string): Promise<{ content: string; sha: string } | null> => {
    if (!rel) return null;
    if (baseDocsRef.current[rel]) return baseDocsRef.current[rel];
    try {
      const res = await apiGet<{ path: string; sha: string; content: string }>(
        `/api/studio/doc?path=${encodeURIComponent(rel)}`,
      );
      const entry = { content: res.content, sha: res.sha };
      setBaseDocs((prev) => ({ ...prev, [rel]: entry }));
      return entry;
    } catch {
      return null;
    }
  }, []);

  useEffect(() => {
    if (!selectedDoc || !studio) return;
    if (!(selectedDoc in (studio.current.docs || {}))) return;
    if (baseDocs[selectedDoc]) return;
    let alive = true;
    setDocLoading(true);
    ensureBaseDoc(selectedDoc).finally(() => {
      if (alive) setDocLoading(false);
    });
    return () => {
      alive = false;
    };
  }, [selectedDoc, studio, baseDocs, ensureBaseDoc]);

  // Consume incoming patch from sessionStorage (handoff from AI Gợi ý / TopSuggestionsBar)
  useEffect(() => {
    if (!studio || !draftReady) return;
    let raw: string | null = null;
    try {
      raw = sessionStorage.getItem(PATCH_KEY);
    } catch {
      return;
    }
    if (!raw) return;
    let patch: IncomingPatch | null = null;
    try {
      patch = JSON.parse(raw);
      sessionStorage.removeItem(PATCH_KEY);
    } catch {
      try {
        sessionStorage.removeItem(PATCH_KEY);
      } catch {
        /* noop */
      }
      return;
    }
    if (!patch || !patch.doc || !patch.text) return;

    const p = patch;
    (async () => {
      const base = await ensureBaseDoc(p.doc);
      setDraft((prev) => {
        const currentText = prev.docs[p.doc] ?? base?.content ?? '';
        const sep = currentText && !currentText.endsWith('\n\n') ? (currentText.endsWith('\n') ? '\n' : '\n\n') : '';
        const nextText = currentText.includes(p.text.trim()) ? currentText : `${currentText}${sep}${p.text.trim()}\n`;
        return {
          ...prev,
          docs: { ...prev.docs, [p.doc]: nextText },
          baseShas: { ...prev.baseShas, [p.doc]: base?.sha ?? null },
        };
      });
      setSelectedDoc(p.doc);
      setMode('diff');
      setPatchBanner(p);
      onToast(`Đã nạp bản vá vào ${p.doc}`);
    })();
  }, [studio, draftReady, queryDoc, queryMode, ensureBaseDoc, onToast]);

  // Build payload shape expected by /api/profiles/diff and /api/profiles
  const buildDraftPayload = useCallback(() => {
    const editedDocs: Record<string, string> = {};
    const baseShas: Record<string, string | null> = {};
    for (const [rel, text] of Object.entries(draft.docs)) {
      const base = baseDocs[rel];
      if (!base || base.content !== text) {
        editedDocs[rel] = text;
        baseShas[rel] = draft.baseShas[rel] ?? base?.sha ?? null;
      }
    }
    return {
      base: 'harness' as const,
      docs: editedDocs,
      env: draft.env,
      tools: draft.tools,
      engtools: draft.engtools,
      base_shas: baseShas,
    };
  }, [draft, baseDocs]);

  // All docs visible in explorer (harness docs + newly added draft docs)
  const allDocPaths = useMemo(() => {
    const set = new Set<string>([...Object.keys(studio?.current.docs || {}), ...Object.keys(draft.docs)]);
    return [...set].sort();
  }, [studio, draft.docs]);

  const dirtyDocSet = useMemo(() => {
    const set = new Set<string>();
    for (const [rel, text] of Object.entries(draft.docs)) {
      const base = baseDocs[rel];
      if (!studio?.current.docs?.[rel]) {
        set.add(rel);
      } else if (base && base.content !== text) {
        set.add(rel);
      } else if (!base) {
        set.add(rel);
      }
    }
    return set;
  }, [draft.docs, baseDocs, studio]);

  const envChangesCount = useMemo(() => {
    if (!studio) return 0;
    let n = 0;
    for (const k of ['TEAM_SKILLS', 'TEAM_PROMPT', 'TEAM_AUDITS']) {
      if ((draft.env[k] ?? null) !== (studio.current.env[k] ?? null)) n += 1;
    }
    if (Boolean(draft.engtools) !== Boolean(studio.current.engtools)) n += 1;
    for (const [k, v] of Object.entries(draft.tools)) {
      if (Boolean(v) !== Boolean(studio.current.tools[k])) n += 1;
    }
    return n;
  }, [studio, draft]);

  const totalDirtyCount = dirtyDocSet.size + envChangesCount;

  const activeText = selectedDoc
    ? draft.docs[selectedDoc] ?? baseDocs[selectedDoc]?.content ?? ''
    : '';
  const activeBaseText = selectedDoc ? baseDocs[selectedDoc]?.content : undefined;

  // Debounced Leak Guard check for active document while editing
  useEffect(() => {
    if (!selectedDoc || mode !== 'edit' || !studio) {
      setDocLeak(null);
      return;
    }
    if (!activeText) {
      setDocLeak(null);
      return;
    }
    const timer = window.setTimeout(async () => {
      setLeakBusy(true);
      try {
        const res = await apiPost<LeakResult>('/api/leak-check', {
          text: activeText,
          base_text: activeBaseText ?? null,
        });
        if (res.ok) setDocLeak(res.data);
      } catch {
        /* ignore transient */
      } finally {
        setLeakBusy(false);
      }
    }, 320);
    return () => window.clearTimeout(timer);
  }, [selectedDoc, activeText, activeBaseText, mode, studio]);

  // Fetch diff whenever in Diff mode or when Save modal opens
  const refreshDiff = useCallback(async () => {
    if (!studio) return;
    setDiffLoading(true);
    setDiffErr('');
    try {
      const res = await apiPost<DiffResponse>('/api/profiles/diff', { draft: buildDraftPayload() });
      if (!res.ok) {
        setDiffErr(res.data.error || `HTTP ${res.status}`);
      } else {
        setDiffData(res.data);
      }
    } catch (e) {
      setDiffErr(e instanceof Error ? e.message : String(e));
    } finally {
      setDiffLoading(false);
    }
  }, [studio, buildDraftPayload]);

  useEffect(() => {
    if ((mode === 'diff' || saveOpen) && studio && draftReady) {
      refreshDiff();
    }
  }, [mode, saveOpen, studio, draftReady, refreshDiff]);

  const updateDocText = (rel: string, next: string) => {
    const base = baseDocs[rel];
    setDraft((prev) => {
      const nextDocs = { ...prev.docs };
      const nextShas = { ...prev.baseShas };
      if (base && next === base.content) {
        delete nextDocs[rel];
      } else {
        nextDocs[rel] = next;
        nextShas[rel] = base?.sha ?? null;
      }
      return { ...prev, docs: nextDocs, baseShas: nextShas };
    });
  };

  const revertSelectedDoc = () => {
    if (!selectedDoc) return;
    setDraft((prev) => {
      const nextDocs = { ...prev.docs };
      const nextShas = { ...prev.baseShas };
      delete nextDocs[selectedDoc];
      delete nextShas[selectedDoc];
      return { ...prev, docs: nextDocs, baseShas: nextShas };
    });
    if (!studio?.current.docs?.[selectedDoc]) {
      const fallback = Object.keys(studio?.current.docs || {}).sort()[0] || '';
      setSelectedDoc(fallback);
    }
    onToast('Đã hoàn tác tệp về bản harness');
  };

  const createNewNote = () => {
    const slug = newNoteSlug
      .trim()
      .toLowerCase()
      .replace(/\.md$/, '')
      .replace(/[^a-z0-9-_]/g, '-')
      .replace(/-+/g, '-')
      .replace(/^-|-$/g, '');
    if (!slug) {
      onToast('Tên note chỉ gồm chữ thường, số, gạch ngang (-)');
      return;
    }
    const rel = `skills/${slug}.md`;
    if (allDocPaths.includes(rel)) {
      setSelectedDoc(rel);
      setAddingNote(false);
      setNewNoteSlug('');
      return;
    }
    const starter = `# ${slug}\n\n- Nguyên tắc tổng quát:\n`;
    setDraft((prev) => ({
      ...prev,
      docs: { ...prev.docs, [rel]: starter },
      baseShas: { ...prev.baseShas, [rel]: null },
    }));
    setSelectedDoc(rel);
    setMode('edit');
    setAddingNote(false);
    setNewNoteSlug('');
    onToast(`Đã tạo bản nháp ${rel}`);
  };

  const jumpToLine = (lineNum: number) => {
    const el = textareaRef.current;
    if (!el) return;
    const lines = el.value.split('\n');
    let offset = 0;
    for (let i = 0; i < Math.min(lineNum - 1, lines.length); i++) {
      offset += lines[i].length + 1;
    }
    const end = offset + (lines[lineNum - 1]?.length || 0);
    el.focus();
    el.setSelectionRange(offset, end);
  };

  const handleSaveProfile = async () => {
    if (saveNote.trim().length < 8) {
      setSaveErr('Ghi chú cần tối thiểu 8 ký tự để nêu rõ lý do thay đổi.');
      return;
    }
    setSaveBusy(true);
    setSaveErr('');
    try {
      const res = await apiPost<{ version: StudioVersionMeta; leak?: LeakResult }>('/api/profiles', {
        note: saveNote.trim(),
        draft: buildDraftPayload(),
      });
      if (!res.ok) {
        setSaveErr(res.data.error || `HTTP ${res.status}`);
        return;
      }
      clearDraftLocal();
      setSaveOpen(false);
      setSaveNote('');
      setPatchBanner(null);
      onToast(`Đã lưu phiên bản ${res.data.version.id}`);
      await fetchStudio(true);
      onOverviewRefresh();
      setHistoryOpen(true);
    } catch (e) {
      setSaveErr(e instanceof Error ? e.message : String(e));
    } finally {
      setSaveBusy(false);
    }
  };

  const handleRollback = async (vid: string) => {
    if (rollbackNote.trim().length < 8) {
      onToast('Ghi chú khôi phục cần tối thiểu 8 ký tự');
      return;
    }
    setRollbackBusy(true);
    try {
      const res = await apiPost<{ version: StudioVersionMeta }>(`/api/profiles/${encodeURIComponent(vid)}/rollback`, {
        note: rollbackNote.trim(),
      });
      if (!res.ok) {
        onToast(res.data.error || `HTTP ${res.status}`);
        return;
      }
      setRollbackId(null);
      setRollbackNote('');
      onToast(`Đã tạo bản khôi phục ${res.data.version.id} từ ${vid}`);
      await fetchStudio(false);
    } catch (e) {
      onToast(e instanceof Error ? e.message : String(e));
    } finally {
      setRollbackBusy(false);
    }
  };

  const openApplyPlan = async (vid: string) => {
    setApplyVid(vid);
    setApplyPlan(null);
    setApplyRes(null);
    setApplyErr('');
    setApplyConfirm('');
    setApplyPlanBusy(true);
    try {
      const plan = await apiGet<ApplyPlanResponse>(`/api/profiles/${encodeURIComponent(vid)}/apply-plan`);
      setApplyPlan(plan);
    } catch (e) {
      setApplyErr(e instanceof Error ? e.message : String(e));
    } finally {
      setApplyPlanBusy(false);
    }
  };

  const handleApplyConfirm = async () => {
    if (!applyVid || applyConfirm.trim() !== applyVid) return;
    setApplyBusy(true);
    setApplyErr('');
    try {
      const res = await apiPost<ApplyResultResponse>(`/api/profiles/${encodeURIComponent(applyVid)}/apply`, {
        confirm: applyVid,
      });
      if (!res.ok) {
        setApplyErr(res.data.error || `HTTP ${res.status}`);
        return;
      }
      setApplyRes(res.data);
      clearDraftLocal();
      setBaseDocs({});
      onToast(`Đã áp dụng ${applyVid} vào harness (đã sao lưu tự động)`);
      await fetchStudio(true);
      onOverviewRefresh();
    } catch (e) {
      setApplyErr(e instanceof Error ? e.message : String(e));
    } finally {
      setApplyBusy(false);
    }
  };

  const copyCommand = async (text: string, idx: number) => {
    const match = /`([^`]+)`/.exec(text);
    const cmd = match ? match[1] : text;
    try {
      await navigator.clipboard.writeText(cmd);
      setCopiedCmd(idx);
      onToast('Đã sao chép lệnh');
      window.setTimeout(() => setCopiedCmd(null), 1600);
    } catch {
      onToast('Không sao chép được vào clipboard');
    }
  };

  // Explorer filtered docs
  const promptDocs = useMemo(
    () =>
      allDocPaths.filter(
        (p) => p.startsWith('prompts/') && (!fileFilter.trim() || p.toLowerCase().includes(fileFilter.toLowerCase())),
      ),
    [allDocPaths, fileFilter],
  );
  const skillDocs = useMemo(
    () =>
      allDocPaths.filter(
        (p) => p.startsWith('skills/') && (!fileFilter.trim() || p.toLowerCase().includes(fileFilter.toLowerCase())),
      ),
    [allDocPaths, fileFilter],
  );

  if (loading && !studio) {
    return (
      <Card className="p-8 text-center text-sm text-muted-foreground">
        Đang đọc cấu hình Skill & Tool từ harness…
      </Card>
    );
  }

  if (err && !studio) {
    return (
      <EmptyState
        icon={<AlertTriangle className="h-5 w-5 text-red-500" />}
        title="Không đọc được Skill & Tool Studio"
        desc={err}
        action={<Button onClick={() => fetchStudio(false)}>Thử lại</Button>}
      />
    );
  }

  const guard = studio?.guard;
  const liveRuns = studio?.live_runs;
  const skillsMode = draft.env.TEAM_SKILLS ?? '1';
  const promptMode = draft.env.TEAM_PROMPT ?? 'full';
  const auditsVal = draft.env.TEAM_AUDITS ?? '';

  const lineCount = activeText ? activeText.split('\n').length : 0;

  return (
    <div className="flex flex-col gap-4">
      {/* Studio Top Bar */}
      <Card className="px-4 py-3 flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center gap-1.5 rounded-lg border border-border bg-muted/60 p-0.5 text-xs">
            <span className="px-2 text-[11px] font-medium text-muted-foreground">Skills</span>
            {[
              { v: '1', label: 'Đủ' },
              { v: 'tools', label: 'Tools' },
              { v: '0', label: 'Tắt' },
            ].map((opt) => (
              <button
                key={opt.v}
                type="button"
                onClick={() => setDraft((p) => ({ ...p, env: { ...p.env, TEAM_SKILLS: opt.v } }))}
                className={cn(
                  'rounded-md px-2.5 py-1 text-xs font-medium transition-colors cursor-pointer',
                  skillsMode === opt.v
                    ? 'bg-card text-foreground shadow-xs ring-1 ring-border'
                    : 'text-muted-foreground hover:text-foreground',
                )}
              >
                {opt.label}
              </button>
            ))}
          </div>

          <div className="flex items-center gap-1.5 rounded-lg border border-border bg-muted/60 p-0.5 text-xs">
            <span className="px-2 text-[11px] font-medium text-muted-foreground">Prompt</span>
            {[
              { v: 'full', label: 'Full' },
              { v: 'lean', label: 'Lean' },
            ].map((opt) => (
              <button
                key={opt.v}
                type="button"
                onClick={() => setDraft((p) => ({ ...p, env: { ...p.env, TEAM_PROMPT: opt.v } }))}
                className={cn(
                  'rounded-md px-2.5 py-1 text-xs font-medium transition-colors cursor-pointer',
                  promptMode === opt.v
                    ? 'bg-card text-foreground shadow-xs ring-1 ring-border'
                    : 'text-muted-foreground hover:text-foreground',
                )}
              >
                {opt.label}
              </button>
            ))}
          </div>

          {guard?.ready ? (
            <Badge tone="good" dot>
              Leak Guard · {guard.statements} đề
            </Badge>
          ) : (
            <Badge tone="warn" dot>
              Leak Guard chưa đủ đề
            </Badge>
          )}

          {liveRuns && liveRuns.length > 0 && (
            <Badge tone="warn" dot>
              {liveRuns.length} lượt đang chạy (khóa Apply)
            </Badge>
          )}
          {!studio?.writable && <Badge tone="outline">Chỉ đọc (RI_READONLY)</Badge>}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {totalDirtyCount > 0 && (
            <Button
              variant="ghost"
              size="sm"
              onClick={() => {
                clearDraftLocal();
                if (studio) initDraftFromStudio(studio, true);
                setPatchBanner(null);
                onToast('Đã bỏ toàn bộ bản nháp');
              }}
            >
              <Undo2 className="h-3.5 w-3.5" /> Bỏ nháp ({totalDirtyCount})
            </Button>
          )}

          <Button variant="secondary" size="sm" onClick={() => setHistoryOpen(true)}>
            <History className="h-3.5 w-3.5" />
            <span>Lịch sử</span>
            <span className="rounded-full bg-muted px-1.5 py-0.2 text-[10.5px] tabular-nums">
              {studio?.versions.length || 0}
            </span>
          </Button>

          <Button variant="secondary" size="sm" onClick={() => fetchStudio(false)} title="Đọc lại harness">
            <RefreshCw className={cn('h-3.5 w-3.5', loading && 'animate-spin')} />
          </Button>

          <Button
            variant="primary"
            size="sm"
            disabled={totalDirtyCount === 0}
            onClick={() => {
              setSaveErr('');
              setSaveOpen(true);
            }}
          >
            <Save className="h-3.5 w-3.5" />
            <span>Lưu hồ sơ{totalDirtyCount > 0 ? ` (${totalDirtyCount})` : ''}</span>
          </Button>
        </div>
      </Card>

      {/* Alerts: harness problem or incoming suggestion patch */}
      {studio?.harness_problem && (
        <div className="flex items-start gap-2.5 rounded-xl border border-amber-500/35 bg-amber-500/10 px-4 py-3 text-xs text-amber-800 dark:text-amber-300">
          <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5" />
          <div>{studio.harness_problem}</div>
        </div>
      )}

      {patchBanner && (
        <div className="flex items-center justify-between gap-3 rounded-xl border border-blue-500/35 bg-blue-500/10 px-4 py-2.5 text-xs">
          <div className="flex items-center gap-2 min-w-0">
            <Sparkles className="h-4 w-4 text-blue-600 dark:text-blue-400 shrink-0" />
            <span className="text-foreground truncate">
              Đang xem nháp: <strong className="font-semibold">{patchBanner.title || patchBanner.doc}</strong> — xem Diff hoặc bấm <strong>Sửa</strong> để tùy chỉnh từng dòng rồi lưu/áp dụng.
            </span>
          </div>
          <Button variant="ghost" size="icon" onClick={() => setPatchBanner(null)} aria-label="Đóng thông báo">
            <X className="h-3.5 w-3.5" />
          </Button>
        </div>
      )}

      {!patchBanner && studio?.versions?.[0] && studio.versions[0].source === 'edit' && !studio.versions[0].applied_at && totalDirtyCount === 0 && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-emerald-500/35 bg-emerald-500/8 px-4 py-2.5 text-xs">
          <div className="flex items-center gap-2 min-w-0">
            <ShieldCheck className="h-4 w-4 text-emerald-500 shrink-0" />
            <span className="text-foreground truncate">
              Có bản đề xuất chưa áp dụng <code className="font-mono font-semibold">{studio.versions[0].id}</code>:{' '}
              <strong>{studio.versions[0].note}</strong> ({studio.versions[0].docs_changed ?? 0} tệp · Leak Guard sạch)
            </span>
          </div>
          <div className="flex items-center gap-1.5 shrink-0">
            <Button
              size="sm"
              variant="secondary"
              disabled={bundleBusy}
              onClick={() => loadVersionIntoDraft(studio.versions[0].id)}
            >
              <GitCompare className="h-3.5 w-3.5" /> {bundleBusy ? 'Đang nạp…' : `Xem Diff & Sửa ${studio.versions[0].id}`}
            </Button>
            <Button size="sm" variant="primary" onClick={() => openApplyPlan(studio.versions[0].id)}>
              <Rocket className="h-3.5 w-3.5" /> Áp vào harness
            </Button>
          </div>
        </div>
      )}

      {/* Main Split-Pane IDE Workbench */}
      <div className="grid grid-cols-1 lg:grid-cols-[312px_minmax(0,1fr)] gap-4 items-start">
        {/* Left Explorer Rail */}
        <Card className="overflow-hidden">
          <div className="p-2 border-b border-border">
            <Tabs
              className="w-full grid grid-cols-3"
              value={railTab}
              onChange={setRailTab}
              items={[
                { id: 'files', label: 'Skills', count: allDocPaths.length, icon: <FileCode2 className="h-3.5 w-3.5" /> },
                { id: 'tools', label: 'Tools', icon: <Sliders className="h-3.5 w-3.5" /> },
                { id: 'arch', label: 'A1–B6', icon: <Layers className="h-3.5 w-3.5" /> },
              ]}
            />
          </div>

          {railTab === 'files' ? (
            <div className="flex flex-col">
              <div className="flex items-center gap-1.5 border-b border-border px-2.5 py-2">
                <div className="relative flex-1">
                  <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
                  <input
                    type="search"
                    value={fileFilter}
                    onChange={(e) => setFileFilter(e.target.value)}
                    placeholder="Lọc skill / prompt…"
                    className="h-8 w-full rounded-lg border border-border bg-background pl-8 pr-2.5 text-xs outline-none focus:border-blue-500"
                  />
                </div>
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() => setAddingNote((v) => !v)}
                  title="Tạo note mới trong skills/"
                >
                  <Plus className="h-3.5 w-3.5" />
                </Button>
              </div>

              {addingNote && (
                <div className="border-b border-border bg-muted/40 p-2.5 flex flex-col gap-2">
                  <div className="text-[11px] font-medium text-muted-foreground">Tên tệp mới (`skills/&lt;tên&gt;.md`)</div>
                  <div className="flex gap-1.5">
                    <input
                      autoFocus
                      type="text"
                      value={newNoteSlug}
                      onChange={(e) => setNewNoteSlug(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') createNewNote();
                        if (e.key === 'Escape') setAddingNote(false);
                      }}
                      placeholder="vd: unit-check"
                      className="h-8 flex-1 rounded-lg border border-border bg-background px-2.5 font-mono text-xs outline-none focus:border-blue-500"
                    />
                    <Button variant="primary" size="sm" onClick={createNewNote}>
                      Tạo
                    </Button>
                  </div>
                </div>
              )}

              <div className="max-h-[540px] overflow-y-auto p-2 flex flex-col gap-3">
                {promptDocs.length > 0 && (
                  <div>
                    <div className="px-2 pb-1 text-[10.5px] font-semibold uppercase tracking-wider text-muted-foreground">
                      Prompt hệ thống ({promptDocs.length})
                    </div>
                    <div className="flex flex-col gap-0.5">
                      {promptDocs.map((rel) => {
                        const active = selectedDoc === rel;
                        const dirty = dirtyDocSet.has(rel);
                        return (
                          <button
                            key={rel}
                            type="button"
                            onClick={() => {
                            setCodeView(null);
                            setSelectedDoc(rel);
                          }}
                            className={cn(
                              'flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-left text-xs transition-colors cursor-pointer',
                              active
                                ? 'bg-blue-500/12 text-blue-600 dark:text-blue-400 font-semibold'
                                : 'text-foreground hover:bg-accent',
                            )}
                          >
                            <span className="truncate font-mono">{rel.replace(/^prompts\//, '')}</span>
                            {dirty && <span className="h-2 w-2 rounded-full bg-blue-500 shrink-0" title="Đã chỉnh sửa" />}
                          </button>
                        );
                      })}
                    </div>
                  </div>
                )}

                <div>
                  <div className="px-2 pb-1 text-[10.5px] font-semibold uppercase tracking-wider text-muted-foreground">
                    Skill Notes ({skillDocs.length})
                  </div>
                  <div className="flex flex-col gap-0.5">
                    {skillDocs.map((rel) => {
                      const active = selectedDoc === rel;
                      const dirty = dirtyDocSet.has(rel);
                      const nm = noteName(rel);
                      const st = studio?.stats.skills?.[nm];
                      const enabled = studio?.current.skills_enabled?.includes(nm);
                      return (
                        <button
                          key={rel}
                          type="button"
                          onClick={() => {
                            setCodeView(null);
                            setSelectedDoc(rel);
                          }}
                          className={cn(
                            'flex w-full flex-col gap-0.5 rounded-lg px-2.5 py-2 text-left transition-colors cursor-pointer',
                            active
                              ? 'bg-blue-500/12 text-blue-600 dark:text-blue-400'
                              : 'text-foreground hover:bg-accent',
                          )}
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span className={cn('truncate font-mono text-xs', active && 'font-semibold')}>{nm}</span>
                            <div className="flex items-center gap-1.5 shrink-0">
                              {!enabled && <span className="text-[10px] text-muted-foreground">tắt</span>}
                              {dirty && <span className="h-2 w-2 rounded-full bg-blue-500" title="Đã chỉnh sửa" />}
                            </div>
                          </div>
                          {st && (st.skill_view > 0 || st.n_with > 0) && (
                            <div className="flex items-center justify-between text-[10.5px] text-muted-foreground tabular-nums">
                              <span>{st.skill_view} lần mở</span>
                              {st.mean_with !== null && <span>TB {fmtScore(st.mean_with)}</span>}
                            </div>
                          )}
                        </button>
                      );
                    })}
                    {skillDocs.length === 0 && (
                      <div className="px-2.5 py-4 text-center text-xs text-muted-foreground">Không khớp skill nào.</div>
                    )}
                  </div>
                </div>
              </div>
            </div>
          ) : railTab === 'tools' ? (
            /* Tools & Env Controls */
            <div className="max-h-[580px] overflow-y-auto p-3.5 flex flex-col gap-4 text-xs">
              {queryTool && (
                <div className="rounded-lg border border-blue-500/35 bg-blue-500/10 p-2.5 text-[11.5px] text-foreground space-y-1">
                  <div>
                    Đang xem tool <code className="font-mono font-semibold text-blue-600 dark:text-blue-400">{queryTool}</code>
                  </div>
                  <div className="text-muted-foreground">
                    Bật/tắt plugin hoặc chỉnh hướng dẫn dùng tool ở khung phải.
                  </div>
                </div>
              )}
              <div className="flex flex-col gap-2">
                <div className="text-[10.5px] font-semibold uppercase tracking-wider text-muted-foreground">
                  Biến môi trường harness
                </div>
                <label className="flex items-center justify-between gap-2 rounded-lg border border-border bg-muted/30 px-3 py-2">
                  <div>
                    <div className="font-medium text-foreground">TEAM_ENGTOOLS</div>
                    <div className="text-[11px] text-muted-foreground">Bật bộ tool kỹ thuật chuyên dụng</div>
                  </div>
                  <input
                    type="checkbox"
                    checked={draft.engtools}
                    onChange={(e) => setDraft((p) => ({ ...p, engtools: e.target.checked }))}
                    className="h-4 w-4 accent-blue-600 cursor-pointer"
                  />
                </label>

                <label className="flex items-center justify-between gap-2 rounded-lg border border-border bg-muted/30 px-3 py-2">
                  <div>
                    <div className="font-medium text-foreground">TEAM_AUDITS</div>
                    <div className="text-[11px] text-muted-foreground">Số lượt tự kiểm trước khi nộp</div>
                  </div>
                  <input
                    type="text"
                    value={auditsVal}
                    onChange={(e) =>
                      setDraft((p) => ({
                        ...p,
                        env: { ...p.env, TEAM_AUDITS: e.target.value.trim() ? e.target.value.trim() : null },
                      }))
                    }
                    placeholder="mặc định"
                    className="h-7 w-20 rounded-md border border-border bg-background px-2 text-right font-mono text-xs outline-none focus:border-blue-500"
                  />
                </label>
              </div>

              <div className="flex flex-col gap-2">
                <div className="text-[10.5px] font-semibold uppercase tracking-wider text-muted-foreground">
                  Plugins ({studio?.current.plugins_available.length || 0})
                </div>
                {(studio?.current.plugins_available || []).map((pl) => {
                  const on = Boolean(draft.tools[pl]);
                  const isFocused = Boolean(
                    queryTool &&
                      (pl.toLowerCase() === queryTool.toLowerCase() ||
                        studio?.stats.tools?.[queryTool]?.plugin?.toLowerCase() === pl.toLowerCase()),
                  );
                  return (
                    <label
                      key={pl}
                      className={cn(
                        'flex items-center justify-between gap-2 rounded-lg border px-3 py-2 cursor-pointer transition-colors',
                        isFocused
                          ? 'border-blue-500 bg-blue-500/10'
                          : 'border-border bg-background hover:bg-accent/50',
                      )}
                    >
                      <span className="font-mono text-xs text-foreground truncate">{pl}</span>
                      <input
                        type="checkbox"
                        checked={on}
                        onChange={(e) =>
                          setDraft((p) => ({
                            ...p,
                            tools: { ...p.tools, [pl]: e.target.checked },
                          }))
                        }
                        className="h-4 w-4 accent-blue-600 cursor-pointer"
                      />
                    </label>
                  );
                })}
                {!(studio?.current.plugins_available || []).length && (
                  <div className="text-muted-foreground">Không thấy thư mục plugin nào trong harness.</div>
                )}
              </div>

              {studio?.stats.calculator && studio.stats.calculator.calls > 0 && (
                <div className="rounded-lg border border-border bg-muted/30 p-3 flex flex-col gap-1">
                  <div className="text-[10.5px] font-semibold uppercase tracking-wider text-muted-foreground">
                    Máy tính ({studio.stats.runs_used} lượt Hermes)
                  </div>
                  <div className="flex justify-between tabular-nums">
                    <span className="text-muted-foreground">Tổng lượt gọi</span>
                    <span className="font-mono font-semibold">{studio.stats.calculator.calls}</span>
                  </div>
                  <div className="flex justify-between tabular-nums">
                    <span className="text-muted-foreground">Tỉ lệ bước công thức</span>
                    <span className="font-mono font-semibold">{fmtPct(studio.stats.calculator.formula_ratio, 0)}</span>
                  </div>
                </div>
              )}

              {studio && Object.keys(studio.stats.tools || {}).length > 0 && (
                <div className="flex flex-col gap-1.5">
                  <div className="text-[10.5px] font-semibold uppercase tracking-wider text-muted-foreground">
                    Top Tool (tỉ lệ lỗi)
                  </div>
                  {Object.entries(studio.stats.tools)
                    .sort((a, b) => b[1].calls - a[1].calls)
                    .slice(0, 8)
                    .map(([name, st]) => (
                      <div key={name} className="flex items-center justify-between gap-2 text-[11.5px] tabular-nums">
                        <span className="font-mono truncate text-foreground">{name}</span>
                        <span className="shrink-0 text-muted-foreground">
                          {st.calls}
                          {st.error_rate !== null && st.error_rate > 0 && (
                            <span className="ml-1 text-red-500">({fmtPct(st.error_rate, 0)} lỗi)</span>
                          )}
                        </span>
                      </div>
                    ))}
                </div>
              )}
            </div>
          ) : (
            /* A1-B6 Architecture Blueprint + Harness Code & Hook Anti-Leak Inspector */
            <div className="max-h-[600px] overflow-y-auto p-3 flex flex-col gap-3.5 text-xs">
              {!arch ? (
                <div className="py-8 text-center text-muted-foreground">Đang đọc kiến trúc harness…</div>
              ) : (
                <>
                  <div className="rounded-lg border border-border bg-muted/35 p-2.5 flex items-center justify-between gap-2">
                    <span className="font-semibold text-foreground">Độ sạch Harness</span>
                    {arch.overall_clean ? (
                      <Badge tone="good" dot>
                        100% Sạch · 0 rò đề
                      </Badge>
                    ) : (
                      <Badge tone="bad" dot>
                        {arch.doc_hits + arch.code_hits} dòng nghi vấn
                      </Badge>
                    )}
                  </div>

                  <div className="flex flex-col gap-2">
                    <div className="text-[10.5px] font-semibold uppercase tracking-wider text-muted-foreground">
                      6 Lớp kiến trúc (A1–B6)
                    </div>
                    {arch.layers.map((ly) => (
                      <div key={ly.code} className="rounded-lg border border-border bg-background p-2.5 space-y-1.5">
                        <div className="flex items-center justify-between gap-1.5">
                          <div className="flex items-center gap-1.5 min-w-0">
                            <Badge tone="primary" className="font-mono text-[10px]">
                              {ly.code}
                            </Badge>
                            <span className="font-semibold text-foreground truncate">{ly.name}</span>
                          </div>
                          <Badge tone={ly.clean ? 'good' : 'bad'} className="text-[10px] py-0">
                            {ly.clean ? 'Sạch' : 'Rò đề'}
                          </Badge>
                        </div>
                        <p className="text-[11px] text-muted-foreground leading-4">{ly.summary}</p>
                        <div className="flex flex-wrap gap-1.5 pt-0.5">
                          {ly.target_doc && (
                            <Button
                              size="sm"
                              variant="secondary"
                              onClick={() => {
                                setCodeView(null);
                                setSelectedDoc(ly.target_doc!);
                                setMode('edit');
                              }}
                            >
                              <PencilLine className="h-3 w-3" /> Sửa {ly.target_doc.split('/').pop()}
                            </Button>
                          )}
                          {ly.files && ly.files[0] && (
                            <Button size="sm" variant="ghost" onClick={() => openCodeFile(ly.files![0])}>
                              <Eye className="h-3 w-3" /> Soi code
                            </Button>
                          )}
                        </div>
                      </div>
                    ))}
                  </div>

                  <div className="flex flex-col gap-1.5">
                    <div className="text-[10.5px] font-semibold uppercase tracking-wider text-muted-foreground">
                      Mã nguồn Tool, Hook & Routing ({arch.code_files.length})
                    </div>
                    {arch.code_files.map((cf) => (
                      <button
                        key={cf.path}
                        type="button"
                        onClick={() => openCodeFile(cf.path)}
                        className={cn(
                          'flex w-full items-center justify-between gap-2 rounded-lg border px-2.5 py-2 text-left transition-colors cursor-pointer',
                          codeView?.path === cf.path
                            ? 'border-blue-500 bg-blue-500/12 text-blue-600 dark:text-blue-400'
                            : 'border-border bg-background hover:bg-accent/50',
                        )}
                      >
                        <span className="font-mono text-[11px] truncate">{cf.path.replace(/^hermes-harness\//, '')}</span>
                        <Badge tone={cf.clean ? 'good' : 'bad'} className="text-[10px] py-0 shrink-0">
                          {cf.clean ? 'Sạch' : `${cf.hits} lỗi`}
                        </Badge>
                      </button>
                    ))}
                  </div>

                  <div className="rounded-lg border border-blue-500/30 bg-blue-500/8 p-2.5 space-y-2">
                    <div className="flex items-center justify-between gap-1.5">
                      <span className="font-semibold text-foreground">Mẫu Hook A3/B6 mở rộng</span>
                      <Badge tone={arch.hook_proposal.leak_ok ? 'good' : 'bad'} dot>
                        {arch.hook_proposal.leak_ok ? '100% Sạch' : 'Cần sửa'}
                      </Badge>
                    </div>
                    <p className="text-[11px] text-muted-foreground">
                      Nhắc mở `skill_view` theo đuôi `.ifc`/`.dxf`/`.eml` (tổng quát, 0 tên bài) cho `plugins/tool_hints/__init__.py`.
                    </p>
                    <Button
                      size="sm"
                      variant="primary"
                      onClick={() =>
                        setCodeView({
                          path: `[Đề xuất A3/B6] ${arch.hook_proposal.target_file}`,
                          content: arch.hook_proposal.code,
                          lines: arch.hook_proposal.code.split('\n').length,
                          clean: arch.hook_proposal.leak_ok,
                          hits: arch.hook_proposal.violations.map((v) => ({
                            line: v.line,
                            rule: v.rule,
                            rule_vi: v.rule_vi,
                            matched: v.matched,
                            text: v.text,
                          })),
                        })
                      }
                    >
                      <Eye className="h-3.5 w-3.5" /> Xem mã mẫu Hook A3/B6
                    </Button>
                  </div>
                </>
              )}
            </div>
          )}
        </Card>

        {/* Right Workspace: Read-only Code Inspector OR Editor / Diff */}
        <Card className="overflow-hidden flex flex-col min-w-0">
          {codeView ? (
            <div className="flex flex-col">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-2.5 bg-muted/30">
                <div className="flex items-center gap-2 min-w-0">
                  <FileCode2 className="h-4 w-4 text-blue-500 shrink-0" />
                  <span className="font-mono text-xs font-semibold text-foreground truncate">{codeView.path}</span>
                  <Badge tone="outline">Chỉ đọc</Badge>
                  <Badge tone={codeView.clean ? 'good' : 'bad'} dot>
                    {codeView.clean ? 'Confidence 100% · Không rò đề' : `${codeView.hits.length} dòng nghi rò đề`}
                  </Badge>
                </div>
                <div className="flex items-center gap-1.5">
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => {
                      navigator.clipboard?.writeText(codeView.content);
                      onToast('Đã chép nội dung mã nguồn');
                    }}
                  >
                    <Copy className="h-3.5 w-3.5" /> Chép
                  </Button>
                  <Button size="sm" variant="ghost" onClick={() => setCodeView(null)}>
                    <X className="h-3.5 w-3.5" /> Về trình sửa Skill
                  </Button>
                </div>
              </div>
              {codeBusy ? (
                <div className="p-10 text-center text-xs text-muted-foreground">Đang đọc mã nguồn…</div>
              ) : (
                <pre className="max-h-[560px] overflow-auto bg-[var(--code-bg)] p-4 font-mono text-[12px] leading-5 whitespace-pre-wrap break-words text-foreground">
                  {codeView.content}
                </pre>
              )}
            </div>
          ) : (
            <>
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-2.5 bg-muted/30">
            <div className="flex items-center gap-2 min-w-0">
              <FileCode2 className="h-4 w-4 text-muted-foreground shrink-0" />
              <span className="font-mono text-xs font-semibold text-foreground truncate">
                {selectedDoc || 'Chưa chọn tệp'}
              </span>
              {selectedDoc && dirtyDocSet.has(selectedDoc) && <Badge tone="primary">Đã sửa</Badge>}
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {mode === 'edit' && docLeak && (
                docLeak.ok ? (
                  <Badge tone="good" dot>
                    <ShieldCheck className="h-3 w-3" /> Sạch
                    {docLeak.warnings && docLeak.warnings.length > 0 ? ` (${docLeak.warnings.length} cảnh báo cũ)` : ''}
                  </Badge>
                ) : (
                  <Badge tone="bad" dot>
                    <ShieldAlert className="h-3 w-3" /> Chặn {docLeak.violations.length} dòng
                  </Badge>
                )
              )}
              {mode === 'edit' && leakBusy && (
                <span className="text-[11px] text-muted-foreground">Đang quét…</span>
              )}

              {selectedDoc && dirtyDocSet.has(selectedDoc) && (
                <Button variant="ghost" size="sm" onClick={revertSelectedDoc} title="Hoàn tác tệp này về harness">
                  <RotateCcw className="h-3.5 w-3.5" /> Hoàn tác
                </Button>
              )}

              <Tabs
                value={mode}
                onChange={setMode}
                items={[
                  { id: 'edit', label: 'Sửa', icon: <PencilLine className="h-3.5 w-3.5" /> },
                  { id: 'diff', label: 'Xem Diff', count: totalDirtyCount || undefined, icon: <GitCompare className="h-3.5 w-3.5" /> },
                ]}
              />
            </div>
          </div>

          {mode === 'edit' ? (
            !selectedDoc ? (
              <div className="p-8">
                <EmptyState title="Chọn một tệp ở thanh bên trái" desc="Mở prompt hệ thống hoặc skill note để xem và chỉnh sửa." />
              </div>
            ) : docLoading ? (
              <div className="p-10 text-center text-xs text-muted-foreground">Đang đọc {selectedDoc}…</div>
            ) : (
              <div className="flex flex-col">
                <textarea
                  ref={textareaRef}
                  value={activeText}
                  onChange={(e) => updateDocText(selectedDoc, e.target.value)}
                  spellCheck={false}
                  className="min-h-[480px] w-full resize-y bg-background p-4 font-mono text-[13px] leading-6 text-foreground outline-none"
                  placeholder="Nội dung kiến thức kỹ thuật tổng quát…"
                />

                {/* Inline Leak Guard feedback for this doc */}
                {docLeak && (!docLeak.ok || (docLeak.warnings && docLeak.warnings.length > 0)) && (
                  <div className="border-t border-border bg-muted/30 p-3.5 flex flex-col gap-2">
                    {!docLeak.ok && (
                      <div className="rounded-lg border border-red-500/30 bg-red-500/10 p-3 flex flex-col gap-2">
                        <div className="flex items-center gap-1.5 text-xs font-semibold text-red-600 dark:text-red-400">
                          <ShieldAlert className="h-4 w-4" /> Leak Guard chặn lưu ({docLeak.violations.length} chỗ)
                        </div>
                        <div className="flex flex-col gap-1.5">
                          {docLeak.violations.map((v, i) => (
                            <button
                              key={i}
                              type="button"
                              onClick={() => jumpToLine(v.line)}
                              className="flex items-start justify-between gap-2 rounded-md border border-red-500/20 bg-background/80 px-2.5 py-1.5 text-left text-xs hover:bg-background cursor-pointer"
                            >
                              <div className="min-w-0">
                                <span className="font-mono font-semibold text-red-600 dark:text-red-400">
                                  Dòng {v.line}
                                </span>{' '}
                                <span className="text-muted-foreground">· {v.rule_vi}</span>
                                <div className="font-mono text-[11px] text-foreground truncate mt-0.5">{v.text}</div>
                              </div>
                              <Badge tone="bad" className="shrink-0">
                                {v.matched}
                              </Badge>
                            </button>
                          ))}
                        </div>
                      </div>
                    )}

                    {docLeak.warnings && docLeak.warnings.length > 0 && (
                      <div className="text-[11.5px] text-amber-700 dark:text-amber-400">
                        Cảnh báo có sẵn từ bản gốc: {docLeak.warnings.length} dòng (không chặn lưu, nhưng nên rà lại).
                      </div>
                    )}
                  </div>
                )}

                <div className="flex items-center justify-between border-t border-border px-4 py-2 text-[11px] text-muted-foreground tabular-nums bg-muted/20">
                  <span>{selectedDoc}</span>
                  <span>
                    {lineCount} dòng · {activeText.length.toLocaleString('vi-VN')} ký tự
                  </span>
                </div>
              </div>
            )
          ) : (
            /* Diff Mode */
            <div className="p-4 flex flex-col gap-4">
              {diffLoading ? (
                <div className="py-12 text-center text-xs text-muted-foreground">Đang tính Diff và quét Leak Guard…</div>
              ) : diffErr ? (
                <div className="rounded-lg border border-red-500/30 bg-red-500/10 p-3 text-xs text-red-600 dark:text-red-400">
                  {diffErr}
                </div>
              ) : !diffData || diffData.diff.empty ? (
                <EmptyState
                  icon={<GitCompare className="h-5 w-5" />}
                  title="Chưa có thay đổi nào so với harness"
                  desc="Chỉnh sửa một skill/prompt hoặc bật/tắt env/plugin ở cột trái để xem Diff tại đây."
                  action={
                    <Button variant="secondary" size="sm" onClick={() => setMode('edit')}>
                      Quay lại chỉnh sửa
                    </Button>
                  }
                />
              ) : (
                <>
                  {/* Leak Guard Verdict */}
                  {diffData.leak.ok ? (
                    <div className="flex items-center justify-between gap-3 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-3.5 py-2.5 text-xs text-emerald-700 dark:text-emerald-400">
                      <span className="inline-flex items-center gap-2 font-medium">
                        <ShieldCheck className="h-4 w-4" /> Leak Guard sạch — không chứa mã chấm, tiêu chí hay cụm riêng của bài thi.
                      </span>
                      <Button variant="primary" size="sm" onClick={() => setSaveOpen(true)}>
                        <Save className="h-3.5 w-3.5" /> Lưu hồ sơ
                      </Button>
                    </div>
                  ) : (
                    <div className="rounded-lg border border-red-500/30 bg-red-500/10 p-3.5 flex flex-col gap-2 text-xs">
                      <div className="font-semibold text-red-600 dark:text-red-400 flex items-center gap-1.5">
                        <ShieldAlert className="h-4 w-4" /> Leak Guard chặn ({diffData.leak.violations.length} vi phạm)
                      </div>
                      {diffData.leak.violations.map((v, i) => (
                        <div key={i} className="rounded border border-red-500/20 bg-background/80 px-2.5 py-1.5">
                          <span className="font-mono font-semibold text-red-600 dark:text-red-400">
                            {v.doc || selectedDoc}:{v.line}
                          </span>{' '}
                          — {v.rule_vi} (<code className="font-mono">{v.matched}</code>)
                        </div>
                      ))}
                    </div>
                  )}

                  {diffData.unsupported.length > 0 && (
                    <div className="rounded-lg border border-amber-500/35 bg-amber-500/10 p-3 text-xs text-amber-800 dark:text-amber-300">
                      <div className="font-semibold mb-1">Mục harness chưa hỗ trợ tự đặt:</div>
                      <ul className="list-disc pl-4 space-y-0.5">
                        {diffData.unsupported.map((u, i) => (
                          <li key={i}>{u}</li>
                        ))}
                      </ul>
                    </div>
                  )}

                  {/* Env / Plugin / Engtools diff */}
                  {(diffData.diff.env.length > 0 || diffData.diff.tools.length > 0 || diffData.diff.engtools) && (
                    <div className="rounded-lg border border-border bg-muted/30 p-3.5 flex flex-col gap-2 text-xs">
                      <div className="font-semibold text-foreground">Thay đổi cấu hình Env & Tool</div>
                      <div className="flex flex-wrap gap-2">
                        {diffData.diff.env.map((e) => (
                          <Badge key={e.key} tone="primary" className="font-mono">
                            {e.key}: {e.from ?? '∅'} → {e.to ?? '∅'}
                          </Badge>
                        ))}
                        {diffData.diff.engtools && (
                          <Badge tone="primary" className="font-mono">
                            TEAM_ENGTOOLS: {String(diffData.diff.engtools.from)} → {String(diffData.diff.engtools.to)}
                          </Badge>
                        )}
                        {diffData.diff.tools.map((t) => (
                          <Badge key={t.name} tone="primary" className="font-mono">
                            plugin {t.name}: {t.from ? 'bật' : 'tắt'} → {t.to ? 'bật' : 'tắt'}
                          </Badge>
                        ))}
                      </div>
                    </div>
                  )}

                  {/* Document hunks */}
                  {diffData.diff.docs.map((doc) => (
                    <div key={doc.path} className="overflow-hidden rounded-lg border border-border">
                      <div className="flex items-center justify-between gap-2 border-b border-border bg-muted/40 px-3.5 py-2 text-xs">
                        <button
                          type="button"
                          onClick={() => {
                            setSelectedDoc(doc.path);
                            setMode('edit');
                          }}
                          className="font-mono font-semibold text-foreground hover:text-blue-500 cursor-pointer"
                        >
                          {doc.path}
                        </button>
                        <div className="flex items-center gap-2 tabular-nums font-mono text-[11px]">
                          <Badge tone={doc.status === 'added' ? 'good' : 'primary'}>{doc.status}</Badge>
                          <span className="text-emerald-600 dark:text-emerald-400">+{doc.added}</span>
                          <span className="text-red-600 dark:text-red-400">-{doc.removed}</span>
                        </div>
                      </div>
                      <div className="overflow-x-auto bg-background font-mono text-[12px] leading-5">
                        {doc.hunks.map((h, hi) => (
                          <div key={hi} className="border-b border-border/60 last:border-b-0">
                            <div className="bg-muted/30 px-3 py-0.5 text-[11px] text-muted-foreground">
                              @@ -{h.a_start} +{h.b_start} @@
                            </div>
                            {h.lines.map((ln, li) => (
                              <div
                                key={li}
                                className={cn(
                                  'px-3 whitespace-pre-wrap break-words',
                                  ln.op === '+' && 'bg-emerald-500/12 text-emerald-800 dark:text-emerald-300',
                                  ln.op === '-' && 'bg-red-500/12 text-red-800 dark:text-red-300',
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
                    </div>
                  ))}
                </>
              )}
            </div>
          )}
            </>
          )}
        </Card>
      </div>

      {/* Save Profile Modal */}
      <Modal open={saveOpen} onClose={() => setSaveOpen(false)} title="Lưu phiên bản hồ sơ nội bộ">
        <div className="flex flex-col gap-4 text-xs">
          <p className="text-muted-foreground">
            Lưu toàn bộ thay đổi hiện tại thành một phiên bản mới trong kho nội bộ (chưa ghi vào thư mục{' '}
            <code className="font-mono text-foreground">hackathon/</code> cho tới khi bạn bấm <strong>Áp dụng</strong>).
          </p>

          {diffData && !diffData.leak.ok && (
            <div className="rounded-lg border border-red-500/30 bg-red-500/10 p-3 text-red-600 dark:text-red-400">
              Leak Guard đang chặn {diffData.leak.violations.length} dòng. Hãy sửa ở chế độ Diff/Sửa trước khi lưu.
            </div>
          )}

          <div className="flex flex-col gap-1.5">
            <label className="font-medium text-foreground">Ghi chú thay đổi (tối thiểu 8 ký tự)</label>
            <input
              autoFocus
              type="text"
              value={saveNote}
              onChange={(e) => setSaveNote(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !saveBusy) handleSaveProfile();
              }}
              placeholder="vd: Thêm checklist kiểm chứng đơn vị vào calculation-verify"
              className="h-9 rounded-lg border border-border bg-background px-3 text-sm text-foreground outline-none focus:border-blue-500"
            />
          </div>

          {saveErr && (
            <div className="rounded-lg border border-red-500/30 bg-red-500/10 px-3 py-2 text-red-600 dark:text-red-400">
              {saveErr}
            </div>
          )}

          <div className="flex justify-end gap-2 pt-2 border-t border-border">
            <Button variant="secondary" onClick={() => setSaveOpen(false)}>
              Hủy
            </Button>
            <Button
              variant="primary"
              disabled={saveBusy || saveNote.trim().length < 8 || (diffData ? !diffData.leak.ok : false)}
              onClick={handleSaveProfile}
            >
              <Save className="h-3.5 w-3.5" />
              {saveBusy ? 'Đang lưu…' : 'Lưu phiên bản'}
            </Button>
          </div>
        </div>
      </Modal>

      {/* Version History Drawer */}
      <Drawer
        open={historyOpen}
        onClose={() => {
          setHistoryOpen(false);
          setRollbackId(null);
        }}
        title="Lịch sử phiên bản hồ sơ"
        subtitle={`${studio?.versions.length || 0} phiên bản đã lưu nội bộ`}
      >
        {!studio?.versions.length ? (
          <EmptyState
            icon={<History className="h-5 w-5" />}
            title="Chưa có phiên bản nào"
            desc="Chỉnh sửa một skill hoặc cấu hình rồi bấm Lưu hồ sơ để tạo v1 / v2."
          />
        ) : (
          <div className="flex flex-col gap-3">
            {studio.versions.map((v) => (
              <div key={v.id} className="rounded-xl border border-border bg-background p-3.5 flex flex-col gap-2.5">
                <div className="flex items-start justify-between gap-2">
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className="font-mono text-sm font-semibold text-foreground">{v.id}</span>
                    <Badge tone={v.source === 'harness' ? 'outline' : v.source === 'rollback' ? 'warn' : 'primary'}>
                      {v.source}
                    </Badge>
                    {v.applied_at && (
                      <Badge tone="good" dot>
                        Đã áp {fmtDate(v.applied_at)}
                      </Badge>
                    )}
                  </div>
                  <span className="text-[11px] text-muted-foreground tabular-nums">{fmtDate(v.created)}</span>
                </div>

                <div className="text-xs text-foreground">{v.note}</div>

                <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                  <span className="font-mono text-[11px] text-muted-foreground">
                    {v.parent ? `từ ${v.parent}` : 'gốc'} · {v.docs_changed ?? 0} tệp đổi
                  </span>
                  <div className="flex flex-wrap items-center gap-1.5">
                    {v.source !== 'harness' && (
                      <Button
                        variant="secondary"
                        size="sm"
                        disabled={bundleBusy}
                        onClick={() => loadVersionIntoDraft(v.id)}
                      >
                        <GitCompare className="h-3.5 w-3.5" /> Nạp vào nháp
                      </Button>
                    )}
                    <Button
                      variant="secondary"
                      size="sm"
                      onClick={() => {
                        setRollbackId(rollbackId === v.id ? null : v.id);
                        setRollbackNote(`Khôi phục lại cấu hình ${v.id}`);
                      }}
                    >
                      <RotateCcw className="h-3.5 w-3.5" /> Khôi phục
                    </Button>
                    <Button variant="primary" size="sm" onClick={() => openApplyPlan(v.id)}>
                      <Rocket className="h-3.5 w-3.5" /> Áp vào harness
                    </Button>
                  </div>
                </div>

                {rollbackId === v.id && (
                  <div className="mt-1 flex flex-col gap-2 rounded-lg border border-border bg-muted/40 p-2.5 text-xs">
                    <div className="font-medium text-foreground">Tạo bản mới có nội dung giống {v.id}</div>
                    <input
                      type="text"
                      value={rollbackNote}
                      onChange={(e) => setRollbackNote(e.target.value)}
                      className="h-8 rounded-md border border-border bg-background px-2.5 text-xs outline-none focus:border-blue-500"
                    />
                    <div className="flex justify-end gap-1.5">
                      <Button variant="ghost" size="sm" onClick={() => setRollbackId(null)}>
                        Hủy
                      </Button>
                      <Button
                        variant="primary"
                        size="sm"
                        disabled={rollbackBusy || rollbackNote.trim().length < 8}
                        onClick={() => handleRollback(v.id)}
                      >
                        {rollbackBusy ? 'Đang tạo…' : 'Xác nhận khôi phục'}
                      </Button>
                    </div>
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </Drawer>

      {/* Apply Plan & Confirmation Modal */}
      <Modal
        open={Boolean(applyVid)}
        onClose={() => {
          setApplyVid(null);
          setApplyPlan(null);
          setApplyRes(null);
        }}
        title={`Áp dụng ${applyVid || ''} vào thư mục harness`}
      >
        {applyPlanBusy ? (
          <div className="py-10 text-center text-xs text-muted-foreground">Đang kiểm tra xung đột, Leak Guard và lượt chạy trực tiếp…</div>
        ) : applyRes ? (
          <div className="flex flex-col gap-4 text-xs">
            <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-3.5 text-emerald-700 dark:text-emerald-400">
              <div className="font-semibold flex items-center gap-1.5 mb-1">
                <Check className="h-4 w-4" /> Đã ghi {applyRes.written.length} tệp vào harness ({applyRes.id})
              </div>
              <div className="font-mono text-[11px] break-all">Sao lưu tại: {applyRes.backup_dir}</div>
            </div>

            <div className="flex flex-col gap-2">
              <div className="font-semibold text-foreground">Bước tiếp theo để đồng bộ Hermes</div>
              {applyRes.next_steps.map((step, i) => (
                <div
                  key={i}
                  className="flex items-start justify-between gap-2 rounded-lg border border-border bg-muted/40 p-3"
                >
                  <div className="font-mono text-[11.5px] break-all text-foreground">{step}</div>
                  <Button variant="secondary" size="sm" onClick={() => copyCommand(step, i)}>
                    {copiedCmd === i ? <Check className="h-3.5 w-3.5 text-emerald-500" /> : <Copy className="h-3.5 w-3.5" />}
                  </Button>
                </div>
              ))}
            </div>

            <div className="flex justify-end">
              <Button variant="primary" onClick={() => setApplyVid(null)}>
                Đóng
              </Button>
            </div>
          </div>
        ) : (
          <div className="flex flex-col gap-4 text-xs">
            {applyErr && (
              <div className="rounded-lg border border-red-500/30 bg-red-500/10 p-3 text-red-600 dark:text-red-400">
                {applyErr}
              </div>
            )}

            {applyPlan && (
              <>
                {applyPlan.reasons.length > 0 && (
                  <div className="rounded-lg border border-red-500/30 bg-red-500/10 p-3.5 flex flex-col gap-1.5 text-red-700 dark:text-red-300">
                    <div className="font-semibold">Chưa thể áp dụng vì:</div>
                    <ul className="list-disc pl-4 space-y-1">
                      {applyPlan.reasons.map((r, i) => (
                        <li key={i}>{r}</li>
                      ))}
                    </ul>
                  </div>
                )}

                {applyPlan.conflicts.length > 0 && (
                  <div className="rounded-lg border border-amber-500/35 bg-amber-500/10 p-3 flex flex-col gap-1">
                    <div className="font-semibold text-amber-800 dark:text-amber-300">Xung đột tệp</div>
                    {applyPlan.conflicts.map((c, i) => (
                      <div key={i}>
                        <code className="font-mono font-semibold">{c.path}</code>: {c.reason}
                      </div>
                    ))}
                  </div>
                )}

                <div className="flex flex-col gap-1.5">
                  <div className="font-semibold text-foreground">
                    Danh sách tệp sẽ ghi ({applyPlan.writes.length})
                  </div>
                  {applyPlan.writes.length === 0 ? (
                    <div className="text-muted-foreground">Không có tệp nào cần ghi.</div>
                  ) : (
                    <div className="flex flex-col gap-1.5">
                      {applyPlan.writes.map((w, i) => (
                        <div key={i} className="rounded-lg border border-border bg-muted/30 px-3 py-2">
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-mono font-semibold text-foreground">{w.path}</span>
                            <Badge tone={w.kind === 'env' ? 'warn' : 'primary'}>{w.kind}</Badge>
                          </div>
                          {w.keys && w.keys.length > 0 && (
                            <div className="mt-1.5 flex flex-wrap gap-1.5">
                              {w.keys.map((k) => (
                                <Badge key={k.key} tone="mono">
                                  {k.key}: {k.from ?? '∅'} → {k.to ?? '∅'}
                                </Badge>
                              ))}
                            </div>
                          )}
                        </div>
                      ))}
                    </div>
                  )}
                </div>

                {applyPlan.can_apply && (
                  <div className="rounded-lg border border-blue-500/30 bg-blue-500/8 p-3.5 flex flex-col gap-2.5">
                    <div className="text-foreground">
                      Hệ thống sẽ tự động sao lưu mọi tệp bị chạm trước khi ghi đè. Gõ chính xác{' '}
                      <code className="font-mono font-semibold text-blue-600 dark:text-blue-400">{applyVid}</code> để xác nhận:
                    </div>
                    <div className="flex gap-2">
                      <input
                        type="text"
                        value={applyConfirm}
                        onChange={(e) => setApplyConfirm(e.target.value)}
                        placeholder={applyVid || ''}
                        className="h-9 flex-1 rounded-lg border border-border bg-background px-3 font-mono text-sm outline-none focus:border-blue-500"
                      />
                      <Button
                        variant="primary"
                        disabled={applyBusy || applyConfirm.trim() !== applyVid}
                        onClick={handleApplyConfirm}
                      >
                        <Rocket className="h-3.5 w-3.5" />
                        {applyBusy ? 'Đang ghi…' : 'Áp dụng ngay'}
                      </Button>
                    </div>
                  </div>
                )}
              </>
            )}
          </div>
        )}
      </Modal>
    </div>
  );
}
