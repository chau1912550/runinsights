export interface TaskKind {
  group: string | null;
  grading: string | null;
  label: string | null;
  label_vi: string;
  role: 'design' | 'verification' | 'unknown';
  role_vi: string;
  role_source: string | null;
}

export interface IntegritySummary {
  confidence: number;
  status: 'eligible' | 'review' | 'ineligible';
  label: string;
  eligible: boolean;
  flags: number;
  doc_hits: number;
  trace_hits: number;
  top_reason: string;
}

export interface IntegrityDocFinding {
  doc: string;
  line: number;
  text: string;
  rule: string;
  rule_vi: string;
  matched: string;
  task: string | null;
  severity: 'high' | 'medium' | 'info';
  penalty: number;
  same_task?: boolean;
}

export interface IntegrityTraceFinding {
  call_i: number;
  at: number | null;
  where: 'tool' | 'thought' | 'text';
  tool_name: string | null;
  rule: string;
  rule_vi: string;
  matched: string;
  snippet: string;
  severity: 'high' | 'medium' | 'info';
  penalty: number;
}

export interface IntegrityReport extends IntegritySummary {
  scope: 'run' | 'task';
  run_id?: string;
  task: string;
  harness?: string;
  verdict_summary: string;
  breakdown: { label: string; delta: number; tone: 'good' | 'warn' | 'bad' }[];
  docs_checked: { doc: string; kind: 'prompt' | 'skill'; hits: number; high_hits: number }[];
  total_docs_scanned?: number;
  doc_findings: IntegrityDocFinding[];
  code_checked?: { doc: string; kind: 'tool' | 'hook' | 'routing'; hits: number; high_hits: number }[];
  code_findings?: IntegrityDocFinding[];
  trace_findings: IntegrityTraceFinding[];
  runs?: {
    id: string;
    run: number | null;
    date: string;
    harness: string;
    score: number | null;
    confidence: number;
    status: 'eligible' | 'review' | 'ineligible';
    label: string;
    flags: number;
    top_reason: string;
  }[];
  coverage: {
    has_api_log: boolean;
    guard_ready: boolean;
    docs_count: number;
    code_count?: number;
    profile_source: string;
  };
}

export interface StudioArchLayer {
  code: string;
  name: string;
  status: 'active' | 'upgrade';
  summary: string;
  action_tab?: string;
  target_doc?: string;
  files?: string[];
  clean: boolean;
}

export interface StudioArchitectureData {
  guard_ready: boolean;
  overall_clean: boolean;
  doc_hits: number;
  code_hits: number;
  skills_count: number;
  layers: StudioArchLayer[];
  code_files: { path: string; kind: 'tool' | 'hook' | 'routing'; lines: number; size: number; hits: number; clean: boolean }[];
  hook_proposal: { target_file: string; code: string; leak_ok: boolean; violations: LeakViolation[] };
}

export interface TaskCatalogItem {
  id: string;
  group: string | null;
  grading: string | null;
  field: string | null;
  label: string | null;
  label_vi: string;
  role: 'design' | 'verification' | 'unknown';
  role_vi: string;
  role_source: string | null;
  hermes_count: number;
  best_hermes_score: number | null;
  latest_hermes_date: string | null;
  has_live: boolean;
  integrity?: IntegritySummary;
}

export interface RunConfig {
  env: Record<string, string | null>;
  skills_mode?: string | null;
  notes_in_prompt?: string[] | null;
  notes_opened: string[] | null;
  tools_used: string[] | null;
  applied_profile?: { id: string; at: string | null } | null;
}

export interface Incident {
  kind: string;
  level: 'bad' | 'warn';
  title: string;
  detail: string;
  evidence?: string;
}

export interface RunSummary {
  id: string;
  task: string;
  run: number | null;
  folder: string | null;
  date: string;
  harness: string;
  family: 'hermes' | 'agy' | 'other';
  model: string;
  judge: string;
  score: number | null;
  measured: boolean;
  status: string;
  ok: boolean;
  official: boolean;
  counts: boolean;
  minutes: number | null;
  deliverables: boolean;
  route: 'api' | 'plan' | null;
  label: string | null;
  usd: number | null;
  cap: number | null;
  model_calls: number | null;
  model_min: number | null;
  tool_calls: number | null;
  tools: Record<string, number> | null;
  kinds: Record<string, number> | null;
  notes: string[] | null;
  variant: string;
  calc: number | null;
  calc_formula: number | null;
  errors: number | null;
  blocked: number | null;
  cache_share: number | null;
  live: boolean;
  tokens: { prompt: number; cached: number; output: number; thoughts: number } | null;
  convs: number | null;
  task_kind: TaskKind;
  grader_allowed: boolean;
  has_grader: boolean;
  lost: string;
  has_notes: boolean;
  incidents?: Incident[];
  config?: RunConfig;
  integrity?: IntegritySummary;
}

export interface LiveRun {
  id: string;
  label: string;
  task: string;
  harness: string;
  variant: string;
  started: string;
  minutes: number;
  usd: number | null;
  cap: number | null;
  model_calls: number;
  tool_calls: number;
  errors: number;
  current_call_i: number | null;
  last_call_ago_s: number | null;
  last_tool: { name: string; kind: string; brief: string } | null;
  last_thought: string;
}

export interface InsightItem {
  task: string;
  runs?: number[];
  overview?: boolean;
  text: string;
  meaning?: string;
  source?: string;
}

export interface OverviewData {
  updated: string;
  sources: { results: boolean; api: boolean; plan: boolean };
  index_updated: string | null;
  kinds: { id: string; name: string }[];
  tasks?: TaskCatalogItem[];
  runs: RunSummary[];
  live: LiveRun[];
  insights: { headline: { text: string; source: string } | null; items: InsightItem[] };
  allow: { harness_prefixes?: string[]; runs?: string[]; decided?: string };
}

export interface StepRowTag {
  id: string;
  label: string;
  tone: 'default' | 'primary' | 'good' | 'warn' | 'bad' | 'outline' | 'mono';
}

export interface StepVerdict {
  status: 'ok' | 'warn' | 'issue';
  label: string;
  reasons: string[];
}

export interface StepLossLink {
  label: string;
  detail: string;
  words: string[];
}

export interface StepSummary {
  total: number;
  ok: number;
  warn: number;
  issue: number;
  with_skill: number;
  with_tool_error: number;
  with_loss_link: number;
}

export interface ModelCallTool {
  name: string;
  kind: string;
  brief: string;
  failed?: boolean;
  result_brief?: string;
}

export interface ModelCall {
  i: number;
  at: number;
  secs: number;
  fb: number | null;
  tok: { p: number; c: number; o: number; t: number };
  usd: number;
  usd_total: number | null;
  tools: ModelCallTool[];
  turns: number | null;
  conv: boolean;
  judge: boolean;
  blocked: boolean;
  status: number | null;
  error: string;
  finish: string | null;
  thoughts: string;
  text: string;
  thought_title?: string;
  action_summary?: string;
  skills_touched?: string[];
  tool_error_count?: number;
  related_losses?: StepLossLink[];
  row_tags?: StepRowTag[];
  verdict?: StepVerdict;
}

export interface DeepCallTool {
  index: number;
  name: string;
  kind: string;
  brief: string;
  args: string;
  failed: boolean;
  has_result: boolean;
  result: string;
  skill_name: string | null;
  skill_doc: string | null;
  plugin: string | null;
  core: boolean;
}

export interface DeepCallDetail {
  run_id: string;
  i: number;
  at: number;
  secs: number;
  fb: number | null;
  status: number | null;
  error: string;
  finish: string | null;
  usd: number;
  usd_total: number | null;
  tok: { p: number; c: number; o: number; t: number };
  thoughts: string;
  text: string;
  prompt_text: string;
  tools: DeepCallTool[];
}

export interface SkillContextEntry {
  name: string;
  doc: string;
  exists: boolean;
  size: number | null;
  views?: number;
  steps?: number[];
}

export interface ToolMetaEntry {
  kind: string;
  core: boolean;
  plugin: string | null;
  calls: number;
  seen: number;
  errors: number;
  error_rate: number | null;
}

export interface SkillsContext {
  prompt_doc: string;
  prompt_exists: boolean;
  in_prompt: SkillContextEntry[];
  opened: SkillContextEntry[];
  tools_meta: Record<string, ToolMetaEntry>;
}

export type RelatedCallRef = number | { i: number; words?: string[] };

export interface RubricItem {
  i: number;
  w: number;
  passed: boolean;
  got: number;
  lost: number;
  criterion: string;
  type: string;
  severity: string;
  primary: boolean;
  reason: string;
  evidence: string;
  related?: RelatedCallRef[];
}

export interface PackageScenario {
  id: string;
  p: number | null;
  failed: string[];
  hard_failed?: string[];
  unregistered: string[];
  hard_ok: boolean | null;
  part_p: number | null;
  part_o: number | null;
  score: number | null;
  failed_related?: Record<string, RelatedCallRef[]>;
}

export interface GraderData {
  kind: 'rubric' | 'package' | 'denied' | 'none' | 'raw' | 'failed';
  shape?: 'items';
  exec_status?: string;
  empty?: boolean;
  short_families?: { name: string; frac: number }[];
  judge?: string;
  family?: string;
  points?: number;
  possible?: number;
  score?: number;
  lost_points?: number;
  lost_items?: number;
  items?: RubricItem[];
  rule?: string;
  note?: string;
  gate?: string;
  clean_scenarios?: number;
  reward?: number | null;
  grader_reward?: number | null;
  mean_p?: number | null;
  hard_rate?: number | null;
  objective_raw?: number | null;
  scenarios?: PackageScenario[];
  rebuilt?: number | null;
  rebuilt_ok?: boolean;
  register?: {
    rows_filed?: number;
    rows_judged?: number;
    wrong_rows?: number;
    neutral_rows?: number;
    recall_hard?: number;
    recall_all?: number;
    precision?: number;
    missing_hard?: number;
  };
  missing_families?: string[];
  facts?: { k: string; v: number }[];
  files?: string[];
}

export interface DeliverableFile {
  path: string;
  name: string;
  size: number;
  kind: string;
  preview?: {
    kind: string;
    text?: string;
    truncated?: boolean;
    headers?: string[];
    rows?: string[][];
    total_rows?: number;
    members?: { name: string; size: number }[];
    note?: string;
  } | null;
}

export interface Bottlenecks {
  slowest: { i: number; secs: number }[];
  costliest: { i: number; usd: number }[];
  streaks: { name: string; count: number; from_i: number; to_i: number }[];
  errors: { http_429: number; http_other: number; blocked: number; calls: number[] };
  cache_misses: { i: number; share?: number; prompt?: number; cached?: number }[];
  markers: { i: number; kind: string; label: string }[] | Record<string, string[]>;
  final_overwritten?: { flag: boolean; reason?: string; match?: string };
}

export interface RunDetail extends Omit<RunSummary, 'deliverables'> {
  notes_md: string;
  final_message: string;
  calls: ModelCall[] | null;
  step_summary?: StepSummary | null;
  skills_context?: SkillsContext | null;
  rounds: { n: number; at: number; minutes: number; status: string; answered: boolean; stalled: boolean; error: string; tools: number }[] | null;
  trace?: { minutes?: number; model_min?: number; other_min?: number; judge_calls?: number; calc_steps?: number; started?: string; effort?: string };
  grader: GraderData;
  task_context: {
    source: string;
    title: string;
    facts: { k: string; v: string }[];
    outline: { level: number; text: string }[];
    text: string;
    chars_total: number;
    truncated: boolean;
  } | null;
  deliverables: { total_files: number; total_bytes?: number; files: DeliverableFile[]; note?: string } | null;
  bottlenecks: Bottlenecks | null;
  siblings: { id: string; run: number | null; date: string; harness: string; score: number | null; ok: boolean; counts: boolean }[];
  insights: InsightItem[];
}

export interface CompareData {
  runs: (RunSummary & { grader_kind: string })[];
  common:
    | {
        kind: 'rubric';
        all: { i: number; w: number; criterion: string }[];
        all_points: number;
        own: Record<string, { i: number; w: number; lost: number; criterion: string }[]>;
        own_points: Record<string, number>;
      }
    | {
        kind: 'package';
        all: string[];
        own: Record<string, string[]>;
        parts: Record<string, { mean_p: number | null; hard_rate: number | null; objective_raw: number | null; reward: number | null; wrong_rows: number | null; rows_judged: number | null; missing_families: string[] }>;
      }
    | null;
}

export interface LeakViolation {
  line: number;
  text: string;
  rule: string;
  rule_vi: string;
  matched: string;
  task?: string;
  doc?: string;
  where?: string;
  new?: boolean;
}

export interface LeakResult {
  ok: boolean;
  violations: LeakViolation[];
  warnings?: LeakViolation[];
  rules?: string[];
  error?: string;
}

export interface SuggestionPatch {
  doc: string;
  op: 'append';
  text: string;
  title?: string;
  source?: string;
}

export interface SuggestionCard {
  id: string;
  category: 'score' | 'speed' | 'knowledge' | 'output';
  severity: 'high' | 'medium' | 'low';
  title: string;
  evidence: { text: string; runs: string[] }[];
  rationale?: string;
  action: string;
  expected_impact: string;
  target_skill_or_tool: string;
  scope?: { tasks: string[]; harnesses: string[] };
  role?: string;
  patch: SuggestionPatch | null;
  source: 'tier1' | 'ai';
}

export interface AIStatus {
  configured: boolean;
  provider: string;
  model: string;
  reason: string;
}

export interface SuggestionsResponse {
  updated: string;
  scope: { task: string; harness: string; run: string; runs: string[] };
  runs_scanned: number;
  counts: Record<string, number>;
  cards: SuggestionCard[];
  ai: AIStatus;
}

export interface AIPreviewResponse {
  payload: unknown;
  leak: LeakResult;
  cache_key: string;
  cached: boolean;
  ai: AIStatus;
}

export interface AIResultResponse {
  cached: boolean;
  cache_key: string;
  provider: string;
  model: string;
  created: string;
  usage?: { input_tokens?: number | null; output_tokens?: number | null };
  suggestions: SuggestionCard[];
  rejected: { title: string; doc?: string | null; leak?: LeakResult }[];
}

export interface StudioVersionMeta {
  id: string;
  created: string;
  note: string;
  parent: string | null;
  source: string;
  hash: string;
  docs_changed?: number;
  applied_at?: string | null;
}

export interface StudioSnapshot {
  env: Record<string, string | null>;
  docs: Record<string, { sha: string; size: number }>;
  plugins_available: string[];
  skills_available: string[];
  skills_enabled: string[];
  tools: Record<string, boolean>;
  engtools: boolean;
  unsupported: string[];
}

export interface StudioData {
  updated: string;
  writable: boolean;
  live_runs: string[] | null;
  live_runs_problem: string | null;
  harness_problem: string | null;
  current: StudioSnapshot;
  versions: StudioVersionMeta[];
  applied: { id: string; at: string; backup_dir?: string; written?: string[] }[];
  stats: {
    runs_used: number;
    skills: Record<string, { skill_view: number; runs_opened: number; runs_in_prompt: number; mean_with: number | null; n_with: number; mean_without: number | null; n_without: number }>;
    tools: Record<string, { calls: number; runs: number; results_seen: number; errors: number; kind: string; core: boolean; plugin: string | null; error_rate: number | null }>;
    calculator: { calls: number; steps: number; formula_steps: number; runs: number; formula_ratio: number | null };
  };
  guard: { statements: number; criteria: number; codes: number; grader_runs: number; names: number; ready: boolean; problem: string | null };
}

export interface TaskBundleFile {
  path: string;
  name: string;
  folder: string;
  size: number;
  ext: string;
  kind: 'pdf' | 'xlsx' | 'docx' | 'eml' | 'image' | 'text' | 'zip' | 'other';
  previewable: boolean;
}

export interface TaskBundleData {
  task: string;
  field: string;
  folder_rel: string;
  folder_win: string;
  folder_wsl: string | null;
  source_url: string | null;
  context: {
    source: string;
    title: string | null;
    facts: { k: string; v: string }[];
    outline: string[];
    text: string;
    chars_total: number;
    truncated: boolean;
  };
  total_files: number;
  listed: number;
  truncated: boolean;
  total_bytes: number;
  by_kind: Record<string, number>;
  folders: string[];
  files: TaskBundleFile[];
}

export interface TaskFilePreviewPayload {
  type: 'pdf' | 'image' | 'xlsx-sheets' | 'docx-text' | 'eml' | 'csv' | 'text' | 'json' | 'members' | 'binary' | 'none';
  truncated?: boolean;
  size?: number;
  text?: string;
  note?: string;
  rows?: string[][];
  sheets?: { name: string; rows: string[][]; total_rows: number; truncated: boolean }[];
  total_sheets?: number;
  headers?: { from: string; to: string; cc: string; date: string; subject: string };
  body?: string;
  attachments?: { name: string; content_type: string; size: number }[];
  members?: { name: string; size: number; preview?: { type: string; text?: string } }[];
}

export interface TaskFileDetail {
  task: string;
  path: string;
  name: string;
  size: number;
  kind: string;
  win_path: string;
  raw_url: string;
  download_url: string;
  preview: TaskFilePreviewPayload;
}

export interface TeamLeakCheck {
  checked: boolean;
  clean: boolean;
  hits: number;
  files_with_hits: { path: string; hits: number }[];
}

export interface TeamMemberSummary {
  id: string;
  name: string;
  uploaded: boolean;
  exported_at: string | null;
  note: string;
  overall_sha256: string | null;
  short_hash: string | null;
  files_count: number;
  skills_count: number;
  plugins_count: number;
  env: Record<string, string | null>;
  meta?: Record<string, string>;
  leak_check: TeamLeakCheck | null;
  matches_baseline: boolean;
  diff_count: number;
  has_bundle: boolean;
}

export interface TeamFileCell {
  status: 'unloaded' | 'match' | 'diff' | 'missing' | 'extra' | 'present';
  sha256: string | null;
  short: string | null;
  lines: number | null;
  size?: number | null;
}

export interface TeamFileRow {
  path: string;
  group: string;
  group_label: string;
  baseline_short: string | null;
  same: boolean;
  members: Record<string, TeamFileCell>;
}

export interface TeamHarnessReport {
  schema_version: number;
  baseline: string;
  verdict: {
    status: 'ready' | 'partial_match' | 'diverged' | 'incomplete';
    all_uploaded: boolean;
    uploaded_count: number;
    total_members: number;
    unified_all_five: boolean;
    uploaded_identical: boolean;
    diff_files_count: number;
    missing_members: string[];
    summary_vi: string;
  };
  members: TeamMemberSummary[];
  local: {
    overall_sha256: string;
    short_hash: string;
    files_count: number;
    skills_count: number;
    plugins_count: number;
    env: Record<string, string | null>;
    matched_members: string[];
    leak_check: TeamLeakCheck | null;
  } | null;
  meta_matrix: { key: string; values: Record<string, string | null>; same: boolean }[];
  env_matrix: { key: string; members: Record<string, { uploaded: boolean; value: string | null }>; same: boolean }[];
  group_matrix: {
    group: string;
    label: string;
    same: boolean;
    members: Record<string, { status: string; short: string | null; count: number; diff_files: number }>;
  }[];
  diff_files: TeamFileRow[];
  all_files_count: number;
  all_files: TeamFileRow[];
}

export interface TeamFileDiffResponse {
  path: string;
  member_a: string;
  member_b: string;
  a_present: boolean;
  b_present: boolean;
  identical: boolean;
  added: number;
  removed: number;
  hunks: { a_start: number; b_start: number; lines: { op: ' ' | '+' | '-'; text: string }[] }[];
}
