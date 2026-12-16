#!/usr/bin/env python3
"""Run Insights — Team Harness Sync (pure core + CLI).

Manages clean, leak-free harness snapshots for the 5 team members (ids and names in team-harnesses/members.json)
and compares them on a single consistency table to verify whether everyone can share one unified harness.

Pure module: explicit paths in, plain dicts out; no HTTP, no global state.
Hardcoded safety:
  - Whitelist ONLY harness code/config/prompts/skills (never touches results/, grader/, docs/tasks/, api-trace/, .env).
  - Blocks export if any API key, token, private key, or personal secret is detected.
  - Normalizes CRLF -> LF before hashing/saving so Windows and WSL/Linux/macOS produce identical SHA-256 hashes.
"""
import argparse
import difflib
import glob
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import time

import profiles_store as ps

SCHEMA_VERSION = 1

# used when team-harnesses/members.json is missing; each team writes its own ids and names there (kept off git)
DEFAULT_MEMBERS = [{"id": f"tv{i}", "name": f"Thành viên {i}"} for i in range(1, 6)]

GROUPS = (
    ("config", "Cấu hình nộp bài (submission.yaml)"),
    ("core", "Lõi chạy & điều phối (serve/routing/patch)"),
    ("prompts", "Prompt hệ thống"),
    ("skills", "Kho Skill Notes"),
    ("plugins", "Tool & Hook (plugins)"),
    ("toolkit", "Bộ tiện ích (/tmp/team toolkit)"),
    ("engtools", "Thư viện tính toán (engtools)"),
)
GROUP_ORDER = [g[0] for g in GROUPS]
GROUP_LABELS = dict(GROUPS)

CORE_ENV_KEYS = (
    "TEAM_GEMINI_NATIVE",
    "TEAM_SKILLS",
    "TEAM_PROMPT",
    "TEAM_PLUGINS",
    "TEAM_ENGTOOLS",
    "TEAM_AUDITS",
)

SECRET_KEY_RE = re.compile(r"(?:SECRET|TOKEN|API_?KEY|PASSWORD|PASSWD|PRIVATE_KEY|CREDENTIAL|AUTH)", re.I)

SECRET_CONTENT_PATTERNS = (
    ("google-api-key", "Khóa API Google/Gemini", re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b")),
    ("openai-anthropic-key", "Khóa API OpenAI/Anthropic", re.compile(r"\bsk-(?:ant-)?[A-Za-z0-9_-]{20,}\b")),
    ("github-token", "Token GitHub", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b")),
    ("private-key", "Khóa bí mật Private Key", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")),
    ("inline-secret-assign", "Gán trực tiếp khóa bí mật", re.compile(
        r"""(?:ANTHROPIC_API_KEY|GEMINI_API_KEY|GOOGLE_API_KEY|OPENAI_API_KEY)\s*[:=]\s*['"]?[A-Za-z0-9_.-]{16,}"""
    )),
)

PERSONAL_PATH_RE = re.compile(
    r"(?:[A-Za-z]:[/\\]Users[/\\][A-Za-z0-9_.-]+|/mnt/[a-z]/Users/[A-Za-z0-9_.-]+|"
    r"[A-Za-z]:[/\\]Local[/\\]Projects|/mnt/[a-z]/Local/Projects)",
    re.I,
)

MEMBER_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
ALLOWED_TEXT_EXTS = {".py", ".md", ".yaml", ".yml", ".json", ".txt"}
MAX_FILE_BYTES = 2_000_000


def _now_iso():
  return time.strftime("%Y-%m-%d %H:%M:%S")


def _norm_text(raw_bytes):
  text = raw_bytes.decode("utf-8", "replace")
  # Normalize Windows CRLF / lone CR to LF so cross-OS comparisons match byte-for-byte
  return text.replace("\r\n", "\n").replace("\r", "\n")


def _sha_text(text):
  return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _write_atomic(path, data):
  folder = os.path.dirname(path) or "."
  os.makedirs(folder, exist_ok=True)
  fd, tmp = tempfile.mkstemp(dir=folder, prefix="." + os.path.basename(path) + ".", suffix=".tmp")
  try:
    with os.fdopen(fd, "wb") as f:
      f.write(data)
      f.flush()
      os.fsync(f.fileno())
    os.replace(tmp, path)
  except BaseException:
    try:
      os.remove(tmp)
    except OSError:
      pass
    raise


def _write_json(path, obj):
  data = (json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
  _write_atomic(path, data)


def _safe_rel(rel):
  if not isinstance(rel, str) or not rel or rel.startswith(("/", "\\")) or "\\" in rel or ":" in rel:
    return False
  parts = rel.split("/")
  return not any(p in ("", ".", "..") for p in parts)


def _parse_submission_meta(text):
  """Extract non-secret top-level fields (name, model_api, serve) and sanitized env block from submission.yaml."""
  meta = {}
  for ln in (text or "").splitlines():
    m = re.match(r"^(name|model_api|serve)\s*:\s*(.+?)\s*$", ln)
    if m:
      val = m.group(2).strip().strip('"').strip("'")
      meta[m.group(1)] = val
  raw_env = ps.parse_env(text or "")
  env = {}
  for k, v in raw_env.items():
    if SECRET_KEY_RE.search(k):
      continue
    env[k] = v
  for k in CORE_ENV_KEYS:
    env.setdefault(k, None)
  return meta, dict(sorted(env.items()))


def scan_text_safety(rel, text):
  """Check one harness file for hardcoded secrets (blocking) and personal machine paths (warning)."""
  secrets = []
  personal_paths = []
  for lineno, line in enumerate((text or "").splitlines(), 1):
    for code, label, rx in SECRET_CONTENT_PATTERNS:
      m = rx.search(line)
      if m:
        secrets.append({"path": rel, "line": lineno, "rule": code, "label": label})
    pm = PERSONAL_PATH_RE.search(line)
    if pm:
      personal_paths.append({"path": rel, "line": lineno, "matched": pm.group(0)})
  return secrets, personal_paths


def _iter_whitelisted_files(hackathon_dir):
  """Yield (rel_path, group, abs_path) strictly for clean harness source/config/prompt/skill files."""
  root = os.path.realpath(hackathon_dir)
  seen = set()

  def add_file(rel, group):
    rel = rel.replace("\\", "/")
    if rel in seen or not _safe_rel(rel):
      return None
    abs_p = os.path.join(root, *rel.split("/"))
    if not os.path.isfile(abs_p):
      return None
    real_p = os.path.realpath(abs_p)
    if real_p != root and not real_p.startswith(root + os.sep):
      return None
    ext = os.path.splitext(rel)[1].lower()
    if ext not in ALLOWED_TEXT_EXTS:
      return None
    if os.path.getsize(abs_p) > MAX_FILE_BYTES:
      return None
    seen.add(rel)
    return (rel, group, abs_p)

  items = []

  # 1. Config: hermes-harness/submission.yaml
  it = add_file("hermes-harness/submission.yaml", "config")
  if it:
    items.append(it)

  # 2. Core harness scripts & task_env
  hh_dir = os.path.join(root, "hermes-harness")
  if os.path.isdir(hh_dir):
    for name in sorted(os.listdir(hh_dir)):
      if name.endswith(".py") and not name.startswith("."):
        it = add_file(f"hermes-harness/{name}", "core")
        if it:
          items.append(it)
    te_dir = os.path.join(hh_dir, "task_env")
    if os.path.isdir(te_dir):
      for name in sorted(os.listdir(te_dir)):
        if not name.startswith(".") and name != "__pycache__":
          it = add_file(f"hermes-harness/task_env/{name}", "core")
          if it:
            items.append(it)

  # 3. Prompts (prefer top-level prompts/ source of truth; fallback to hermes-harness/prompt*.md)
  prompt_found = False
  for rel in ("prompts/task-agent.md", "prompts/task-agent-lean.md"):
    it = add_file(rel, "prompts")
    if it:
      items.append(it)
      prompt_found = True
  if not prompt_found:
    for rel in ("hermes-harness/prompt.md", "hermes-harness/prompt-lean.md"):
      it = add_file(rel, "prompts")
      if it:
        items.append(it)

  # 4. Skills (prefer top-level skills/*.md source of truth; fallback to hermes-harness/skills/**/SKILL.md)
  skills_dir = os.path.join(root, "skills")
  skills_found = False
  if os.path.isdir(skills_dir):
    for p in sorted(glob.glob(os.path.join(glob.escape(skills_dir), "*.md"))):
      rel = "skills/" + os.path.basename(p)
      it = add_file(rel, "skills")
      if it:
        items.append(it)
        skills_found = True
  if not skills_found:
    hh_skills = os.path.join(hh_dir, "skills")
    if os.path.isdir(hh_skills):
      for dirpath, dirnames, filenames in os.walk(hh_skills):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith(".") and d != "__pycache__")
        for fn in sorted(filenames):
          if fn.endswith(".md"):
            full = os.path.join(dirpath, fn)
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            it = add_file(rel, "skills")
            if it:
              items.append(it)

  # 5. Plugins (skip _example* / hidden folders / __pycache__)
  plug_dir = os.path.join(hh_dir, "plugins")
  if os.path.isdir(plug_dir):
    for pname in sorted(os.listdir(plug_dir)):
      if pname.startswith(("_", ".")):
        continue
      pfull = os.path.join(plug_dir, pname)
      if not os.path.isdir(pfull):
        continue
      for dirpath, dirnames, filenames in os.walk(pfull):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith(".") and d != "__pycache__")
        for fn in sorted(filenames):
          if fn.startswith("."):
            continue
          full = os.path.join(dirpath, fn)
          rel = os.path.relpath(full, root).replace(os.sep, "/")
          it = add_file(rel, "plugins")
          if it:
            items.append(it)

  # 6. Toolkit (/tmp/team helpers)
  tk_dir = os.path.join(hh_dir, "toolkit")
  if os.path.isdir(tk_dir):
    for fn in sorted(os.listdir(tk_dir)):
      if fn.endswith(".py") and not fn.startswith("."):
        it = add_file(f"hermes-harness/toolkit/{fn}", "toolkit")
        if it:
          items.append(it)

  # 7. Engtools library
  et_dir = os.path.join(hh_dir, "engtools")
  if os.path.isdir(et_dir):
    for dirpath, dirnames, filenames in os.walk(et_dir):
      dirnames[:] = sorted(d for d in dirnames if not d.startswith(".") and d != "__pycache__")
      for fn in sorted(filenames):
        if fn.endswith(".py") and not fn.startswith("."):
          full = os.path.join(dirpath, fn)
          rel = os.path.relpath(full, root).replace(os.sep, "/")
          it = add_file(rel, "engtools")
          if it:
            items.append(it)

  items.sort(key=lambda x: x[0])
  return items


def _canonical_hash(pairs):
  """Deterministic SHA-256 over sorted [(rel_path, file_sha256), ...]."""
  if not pairs:
    return None
  payload = "\n".join(f"{rel}\t{sha}" for rel, sha in sorted(pairs)) + "\n"
  return _sha_text(payload)


def collect_harness(hackathon_dir, leak_scanner=None):
  """Collect a complete, normalized, sanitized snapshot of a hackathon folder's harness."""
  if not hackathon_dir or not os.path.isdir(hackathon_dir):
    raise FileNotFoundError(f"Không tìm thấy thư mục harness: {hackathon_dir!r}")

  items = _iter_whitelisted_files(hackathon_dir)
  files = {}
  by_group = {g: [] for g in GROUP_ORDER}
  secret_hits = []
  personal_path_hits = []
  sub_text = ""

  for rel, group, abs_p in items:
    with open(abs_p, "rb") as f:
      raw = f.read()
    text = _norm_text(raw)
    sha = _sha_text(text)
    lines = text.count("\n") + (1 if text and not text.endswith("\n") else 0)
    sec, ppaths = scan_text_safety(rel, text)
    secret_hits.extend(sec)
    personal_path_hits.extend(ppaths)
    if rel == "hermes-harness/submission.yaml":
      sub_text = text
    files[rel] = {
        "group": group,
        "sha256": sha,
        "size": len(text.encode("utf-8")),
        "lines": lines,
        "content": text,
    }
    by_group[group].append((rel, sha))

  meta, env = _parse_submission_meta(sub_text)
  plugins_available = sorted({
      rel.split("/")[2]
      for rel in files
      if rel.startswith("hermes-harness/plugins/") and len(rel.split("/")) >= 4
  })
  plugins_enabled = ps.plugins_on(env, plugins_available) if plugins_available else {}

  group_hashes = {g: _canonical_hash(by_group[g]) for g in GROUP_ORDER}
  group_counts = {g: len(by_group[g]) for g in GROUP_ORDER}
  overall_sha = _canonical_hash([(rel, d["sha256"]) for rel, d in files.items()])

  leak_info = {"checked": False, "clean": True, "hits": 0, "files_with_hits": []}
  if callable(leak_scanner):
    hit_total = 0
    hit_files = []
    for rel, d in sorted(files.items()):
      if d["group"] in ("prompts", "skills", "plugins") or rel == "hermes-harness/routing.py":
        res = leak_scanner(rel, d["content"]) or []
        if res:
          hit_total += len(res)
          hit_files.append({"path": rel, "hits": len(res)})
    leak_info = {
        "checked": True,
        "clean": hit_total == 0,
        "hits": hit_total,
        "files_with_hits": hit_files,
    }

  return {
      "schema_version": SCHEMA_VERSION,
      "overall_sha256": overall_sha,
      "group_hashes": group_hashes,
      "group_counts": group_counts,
      "meta": meta,
      "env": env,
      "plugins_available": plugins_available,
      "plugins_enabled": plugins_enabled,
      "skills_count": group_counts["skills"],
      "files_count": len(files),
      "files": files,
      "secret_hits": secret_hits,
      "personal_path_hits": personal_path_hits,
      "leak_check": leak_info,
  }


def load_members(team_dir):
  """Read team member roster from team-harnesses/members.json, or fallback to DEFAULT_MEMBERS."""
  path = os.path.join(team_dir, "members.json")
  if os.path.isfile(path):
    try:
      with open(path, encoding="utf-8") as f:
        data = json.load(f)
      items = data.get("members") if isinstance(data, dict) else data
      if isinstance(items, list) and items:
        out = []
        for it in items:
          if isinstance(it, dict) and MEMBER_ID_RE.match(str(it.get("id") or "")):
            out.append({"id": str(it["id"]), "name": str(it.get("name") or it["id"])})
        if out:
          return out
    except (OSError, ValueError):
      pass
  return [dict(m) for m in DEFAULT_MEMBERS]


def ensure_team_skeleton(team_dir):
  """Ensure team-harnesses/members.json and empty member directories exist."""
  os.makedirs(team_dir, exist_ok=True)
  mpath = os.path.join(team_dir, "members.json")
  members = load_members(team_dir)
  if not os.path.isfile(mpath):
    _write_json(mpath, {
        "schema_version": SCHEMA_VERSION,
        "note": "Danh sách thành viên chia sẻ và đối chiếu đồng nhất harness PLE. Chỉ lưu gói harness sạch (không lưu results/, grader/, api-trace/, secrets).",
        "members": members,
    })
  for m in members:
    os.makedirs(os.path.join(team_dir, m["id"]), exist_ok=True)
  return members


def export_member_harness(hackathon_dir, team_dir, member_id, note="", leak_scanner=None, include_bundle=True):
  """Export a clean harness snapshot for one team member into team-harnesses/<member_id>/."""
  if not isinstance(member_id, str) or not MEMBER_ID_RE.match(member_id):
    raise ValueError(f"Mã thành viên không hợp lệ: {member_id!r}")
  members = ensure_team_skeleton(team_dir)
  known = {m["id"]: m["name"] for m in members}
  if member_id not in known:
    raise ValueError(f"Không có thành viên {member_id!r} trong danh sách đội ({', '.join(known)})")

  snap = collect_harness(hackathon_dir, leak_scanner=leak_scanner)
  if snap["files_count"] == 0:
    raise ValueError(f"Không tìm thấy tệp harness nào trong {hackathon_dir!r} (thiếu hermes-harness/ và skills/?)")
  if snap["secret_hits"]:
    first = snap["secret_hits"][0]
    raise ValueError(
        f"Từ chối xuất gói: phát hiện khóa bí mật/token trong {first['path']}:{first['line']} ({first['label']}). "
        "Xóa khóa bí mật trước khi chia sẻ cho đội."
    )

  member_dir = os.path.join(team_dir, member_id)
  bundle_dir = os.path.join(member_dir, "bundle")

  if include_bundle:
    # Build new bundle in a staging dir, then swap cleanly so stale removed files disappear
    tmp_bundle = os.path.join(member_dir, ".bundle_tmp_" + str(os.getpid()))
    if os.path.exists(tmp_bundle):
      shutil.rmtree(tmp_bundle)
    os.makedirs(tmp_bundle, exist_ok=True)
    try:
      for rel, d in sorted(snap["files"].items()):
        dst = os.path.join(tmp_bundle, *rel.split("/"))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(dst, "wb") as f:
          f.write(d["content"].encode("utf-8"))
      if os.path.exists(bundle_dir):
        shutil.rmtree(bundle_dir)
      os.replace(tmp_bundle, bundle_dir)
    except BaseException:
      if os.path.exists(tmp_bundle):
        shutil.rmtree(tmp_bundle, ignore_errors=True)
      raise

  # Public manifest omits file contents & any local machine path
  manifest_files = {
      rel: {k: d[k] for k in ("group", "sha256", "size", "lines")}
      for rel, d in sorted(snap["files"].items())
  }
  manifest = {
      "schema_version": SCHEMA_VERSION,
      "member": member_id,
      "display_name": known[member_id],
      "exported_at": _now_iso(),
      "note": str(note or "").strip()[:500],
      "overall_sha256": snap["overall_sha256"],
      "group_hashes": snap["group_hashes"],
      "group_counts": snap["group_counts"],
      "meta": snap["meta"],
      "env": snap["env"],
      "plugins_available": snap["plugins_available"],
      "plugins_enabled": snap["plugins_enabled"],
      "skills_count": snap["skills_count"],
      "files_count": snap["files_count"],
      "has_bundle": bool(include_bundle),
      "personal_path_warnings": len(snap["personal_path_hits"]),
      "leak_check": snap["leak_check"],
      "files": manifest_files,
  }
  _write_json(os.path.join(member_dir, "manifest.json"), manifest)
  return manifest


def read_member_manifest(team_dir, member_id):
  path = os.path.join(team_dir, member_id, "manifest.json")
  if not os.path.isfile(path):
    return None
  try:
    with open(path, encoding="utf-8") as f:
      data = json.load(f)
    return data if isinstance(data, dict) else None
  except (OSError, ValueError):
    return None


def _read_member_file_text(team_dir, member_id, rel_path, local_hackathon_dir=None):
  if not _safe_rel(rel_path):
    raise ValueError(f"Đường dẫn tệp không hợp lệ: {rel_path!r}")
  if member_id == "local":
    if not local_hackathon_dir:
      return None
    snap = collect_harness(local_hackathon_dir)
    entry = snap["files"].get(rel_path)
    return entry["content"] if entry else None
  if not MEMBER_ID_RE.match(str(member_id or "")):
    raise ValueError(f"Mã thành viên không hợp lệ: {member_id!r}")
  bpath = os.path.join(team_dir, member_id, "bundle", *rel_path.split("/"))
  if not os.path.isfile(bpath):
    return None
  root = os.path.realpath(os.path.join(team_dir, member_id, "bundle"))
  real_p = os.path.realpath(bpath)
  if real_p != root and not real_p.startswith(root + os.sep):
    raise ValueError("Đường dẫn nằm ngoài thư mục bundle")
  with open(real_p, "rb") as f:
    return _norm_text(f.read())


def _manifest_from_local(local_hackathon_dir, leak_scanner=None):
  if not local_hackathon_dir or not os.path.isdir(local_hackathon_dir):
    return None
  try:
    snap = collect_harness(local_hackathon_dir, leak_scanner=leak_scanner)
  except OSError:
    return None
  if snap["files_count"] == 0:
    return None
  return {
      "schema_version": SCHEMA_VERSION,
      "member": "local",
      "display_name": "Máy hiện tại",
      "exported_at": _now_iso(),
      "note": "Trạng thái thực tế đang có trong thư mục hackathon trên máy này",
      "overall_sha256": snap["overall_sha256"],
      "group_hashes": snap["group_hashes"],
      "group_counts": snap["group_counts"],
      "meta": snap["meta"],
      "env": snap["env"],
      "plugins_available": snap["plugins_available"],
      "plugins_enabled": snap["plugins_enabled"],
      "skills_count": snap["skills_count"],
      "files_count": snap["files_count"],
      "has_bundle": True,
      "personal_path_warnings": len(snap["personal_path_hits"]),
      "leak_check": snap["leak_check"],
      "files": {
          rel: {k: d[k] for k in ("group", "sha256", "size", "lines")}
          for rel, d in sorted(snap["files"].items())
      },
  }


def compare_team_harnesses(team_dir, baseline=None, local_hackathon_dir=None, leak_scanner=None):
  """Compare all 5 team members' harnesses on one unified consistency matrix."""
  roster = load_members(team_dir)
  manifests = {}
  for m in roster:
    manifests[m["id"]] = read_member_manifest(team_dir, m["id"])

  local_manifest = _manifest_from_local(local_hackathon_dir, leak_scanner=leak_scanner) if local_hackathon_dir else None

  uploaded_ids = [m["id"] for m in roster if manifests.get(m["id"]) is not None]
  missing_ids = [m["id"] for m in roster if manifests.get(m["id"]) is None]

  # Pick baseline: explicit requested member (if uploaded or 'local'), else first uploaded member, else first roster member
  if baseline == "local" and local_manifest is not None:
    base_id = "local"
    base_m = local_manifest
  elif baseline and baseline in manifests and manifests[baseline] is not None:
    base_id = baseline
    base_m = manifests[baseline]
  elif uploaded_ids:
    base_id = uploaded_ids[0]
    base_m = manifests[base_id]
  elif local_manifest is not None:
    base_id = "local"
    base_m = local_manifest
  else:
    base_id = roster[0]["id"] if roster else DEFAULT_MEMBERS[0]["id"]
    base_m = None

  # Collect union of all file paths across uploaded members (and local if baseline is local)
  all_paths = {}
  source_manifests = [manifests[mid] for mid in uploaded_ids]
  if base_id == "local" and local_manifest:
    source_manifests.append(local_manifest)
  for mf in source_manifests:
    for rel, info in (mf.get("files") or {}).items():
      if rel not in all_paths:
        all_paths[rel] = info.get("group") or "core"

  base_files = (base_m.get("files") or {}) if base_m else {}

  # Build per-file comparison rows
  file_rows = []
  member_diff_counts = {m["id"]: 0 for m in roster}
  member_group_diffs = {m["id"]: {g: 0 for g in GROUP_ORDER} for m in roster}

  for rel in sorted(all_paths):
    grp = all_paths[rel]
    base_sha = (base_files.get(rel) or {}).get("sha256")
    per_member = {}
    uploaded_shas = set()
    for m in roster:
      mid = m["id"]
      mf = manifests.get(mid)
      if mf is None:
        per_member[mid] = {"status": "unloaded", "sha256": None, "short": None, "lines": None}
        continue
      finfo = (mf.get("files") or {}).get(rel)
      fsha = finfo.get("sha256") if finfo else None
      uploaded_shas.add(fsha)
      if base_m is None:
        st = "present" if fsha else "missing"
      elif fsha == base_sha:
        st = "match"
      elif fsha is None:
        st = "missing"
      elif base_sha is None:
        st = "extra"
      else:
        st = "diff"
      if st in ("missing", "extra", "diff"):
        member_diff_counts[mid] += 1
        if grp in member_group_diffs[mid]:
          member_group_diffs[mid][grp] += 1
      per_member[mid] = {
          "status": st,
          "sha256": fsha,
          "short": fsha[:8] if fsha else None,
          "lines": finfo.get("lines") if finfo else None,
          "size": finfo.get("size") if finfo else None,
      }
    same_across_uploaded = len(uploaded_shas) <= 1
    file_rows.append({
        "path": rel,
        "group": grp,
        "group_label": GROUP_LABELS.get(grp, grp),
        "baseline_short": base_sha[:8] if base_sha else None,
        "same": same_across_uploaded,
        "members": per_member,
    })

  diff_files = [r for r in file_rows if not r["same"]]

  # Build Meta & Env rows (submission.yaml)
  meta_keys = ("name", "model_api")
  meta_matrix = []
  for key in meta_keys:
    vals = {}
    uniq = set()
    for m in roster:
      mid = m["id"]
      mf = manifests.get(mid)
      if mf is None:
        vals[mid] = None
      else:
        v = (mf.get("meta") or {}).get(key)
        vals[mid] = v
        uniq.add(v)
    meta_matrix.append({"key": key, "values": vals, "same": len(uniq) <= 1})

  env_keys_union = list(CORE_ENV_KEYS)
  for mid in uploaded_ids:
    for k in sorted((manifests[mid].get("env") or {}).keys()):
      if k not in env_keys_union and not SECRET_KEY_RE.search(k):
        env_keys_union.append(k)

  env_matrix = []
  for key in env_keys_union:
    vals = {}
    uniq = set()
    for m in roster:
      mid = m["id"]
      mf = manifests.get(mid)
      if mf is None:
        vals[mid] = {"uploaded": False, "value": None}
      else:
        v = (mf.get("env") or {}).get(key)
        vals[mid] = {"uploaded": True, "value": v}
        uniq.add(v)
    env_matrix.append({"key": key, "members": vals, "same": len(uniq) <= 1})

  # Build 7-group matrix across all 5 members
  group_matrix = []
  for g, label in GROUPS:
    base_ghash = (base_m.get("group_hashes") or {}).get(g) if base_m else None
    per_m = {}
    uniq = set()
    for m in roster:
      mid = m["id"]
      mf = manifests.get(mid)
      if mf is None:
        per_m[mid] = {"status": "unloaded", "short": None, "count": 0, "diff_files": 0}
        continue
      gh = (mf.get("group_hashes") or {}).get(g)
      gc = (mf.get("group_counts") or {}).get(g, 0)
      dc = member_group_diffs[mid][g]
      uniq.add(gh)
      st = "match" if (base_m is not None and gh == base_ghash) else ("diff" if base_m is not None else "present")
      per_m[mid] = {"status": st, "short": gh[:8] if gh else None, "count": gc, "diff_files": dc}
    group_matrix.append({
        "group": g,
        "label": label,
        "same": len(uniq) <= 1,
        "members": per_m,
    })

  # Build member summary cards
  member_summaries = []
  overall_hashes = set()
  for m in roster:
    mid = m["id"]
    mf = manifests.get(mid)
    if mf is None:
      member_summaries.append({
          "id": mid,
          "name": m["name"],
          "uploaded": False,
          "exported_at": None,
          "note": "",
          "overall_sha256": None,
          "short_hash": None,
          "files_count": 0,
          "skills_count": 0,
          "plugins_count": 0,
          "env": {},
          "leak_check": None,
          "matches_baseline": False,
          "diff_count": 0,
          "has_bundle": False,
      })
      continue
    oh = mf.get("overall_sha256")
    overall_hashes.add(oh)
    member_summaries.append({
        "id": mid,
        "name": m["name"],
        "uploaded": True,
        "exported_at": mf.get("exported_at"),
        "note": mf.get("note") or "",
        "overall_sha256": oh,
        "short_hash": oh[:10] if oh else None,
        "files_count": mf.get("files_count", 0),
        "skills_count": mf.get("skills_count", 0),
        "plugins_count": len(mf.get("plugins_available") or []),
        "env": mf.get("env") or {},
        "meta": mf.get("meta") or {},
        "leak_check": mf.get("leak_check"),
        "matches_baseline": bool(base_m is not None and oh == base_m.get("overall_sha256")),
        "diff_count": member_diff_counts[mid],
        "has_bundle": bool(mf.get("has_bundle")),
    })

  # Local vs uploaded status (so current user sees whether their machine matches their exported snapshot)
  local_summary = None
  if local_manifest is not None:
    matched_members = [
        m["id"] for m in roster
        if manifests.get(m["id"]) and manifests[m["id"]].get("overall_sha256") == local_manifest["overall_sha256"]
    ]
    local_summary = {
        "overall_sha256": local_manifest["overall_sha256"],
        "short_hash": (local_manifest["overall_sha256"] or "")[:10],
        "files_count": local_manifest["files_count"],
        "skills_count": local_manifest["skills_count"],
        "plugins_count": len(local_manifest.get("plugins_available") or []),
        "env": local_manifest["env"],
        "matched_members": matched_members,
        "leak_check": local_manifest["leak_check"],
    }

  # Final verdict: can all 5 share one unified harness?
  all_uploaded = len(uploaded_ids) == len(roster) and len(roster) > 0
  uploaded_identical = len(overall_hashes) <= 1 and len(uploaded_ids) > 0
  missing_names = [m["name"] for m in roster if m["id"] in missing_ids]

  if all_uploaded and uploaded_identical:
    status = "ready"
    summary_vi = f"Đồng nhất 100% ({len(roster)}/{len(roster)} thành viên cùng 1 mã harness) — cả đội có thể dùng chung một harness."
  elif len(uploaded_ids) == 0:
    status = "incomplete"
    summary_vi = "Chưa có thành viên nào nạp gói harness vào team-harnesses/. Hãy xuất gói máy hiện tại trước."
  elif not uploaded_identical:
    status = "diverged"
    summary_vi = (
        f"Chưa đồng nhất: phát hiện {len(diff_files)} tệp khác nhau giữa {len(uploaded_ids)}/{len(roster)} thành viên đã nạp"
        + (f" (còn thiếu: {', '.join(missing_names)})" if missing_names else "")
        + " — cần hợp nhất trước khi dùng chung 1 harness."
    )
  else:
    status = "partial_match"
    summary_vi = (
        f"Đã nạp {len(uploaded_ids)}/{len(roster)} thành viên (khớp 100% với nhau); "
        f"đang chờ nạp gói của: {', '.join(missing_names)} để xác nhận đồng nhất cả 5 người."
    )

  return {
      "schema_version": SCHEMA_VERSION,
      "baseline": base_id,
      "verdict": {
          "status": status,
          "all_uploaded": all_uploaded,
          "uploaded_count": len(uploaded_ids),
          "total_members": len(roster),
          "unified_all_five": bool(all_uploaded and uploaded_identical),
          "uploaded_identical": bool(uploaded_identical),
          "diff_files_count": len(diff_files),
          "missing_members": missing_names,
          "summary_vi": summary_vi,
      },
      "members": member_summaries,
      "local": local_summary,
      "meta_matrix": meta_matrix,
      "env_matrix": env_matrix,
      "group_matrix": group_matrix,
      "diff_files": diff_files,
      "all_files_count": len(file_rows),
      "all_files": file_rows,
  }


def diff_member_file(team_dir, rel_path, member_a, member_b, local_hackathon_dir=None):
  """Unified line-by-line diff hunks for one harness file between two members (or 'local')."""
  a_text = _read_member_file_text(team_dir, member_a, rel_path, local_hackathon_dir=local_hackathon_dir)
  b_text = _read_member_file_text(team_dir, member_b, rel_path, local_hackathon_dir=local_hackathon_dir)
  if a_text is None and b_text is None:
    raise FileNotFoundError(f"Cả {member_a} và {member_b} đều không có tệp {rel_path}")
  a_lines = (a_text or "").splitlines(keepends=True)
  b_lines = (b_text or "").splitlines(keepends=True)
  sm = difflib.SequenceMatcher(None, a_lines, b_lines, autojunk=False)
  hunks = []
  added = 0
  removed = 0
  for group in sm.get_grouped_opcodes(3):
    lines = []
    for tag, i1, i2, j1, j2 in group:
      if tag == "equal":
        lines.extend({"op": " ", "text": x.rstrip("\n")} for x in a_lines[i1:i2])
      else:
        if tag in ("replace", "delete"):
          lines.extend({"op": "-", "text": x.rstrip("\n")} for x in a_lines[i1:i2])
          removed += i2 - i1
        if tag in ("replace", "insert"):
          lines.extend({"op": "+", "text": x.rstrip("\n")} for x in b_lines[j1:j2])
          added += j2 - j1
    if any(x["op"] != " " for x in lines):
      hunks.append({"a_start": group[0][1] + 1, "b_start": group[0][3] + 1, "lines": lines})
  return {
      "path": rel_path,
      "member_a": member_a,
      "member_b": member_b,
      "a_present": a_text is not None,
      "b_present": b_text is not None,
      "identical": a_text == b_text,
      "added": added,
      "removed": removed,
      "hunks": hunks,
  }


def format_terminal_table(report):
  """Render a clean plain-text 5-member comparison table for terminal / AI agent CLI checks."""
  lines = []
  v = report["verdict"]
  lines.append(f"=== KIỂM TRA ĐỒNG NHẤT HARNESS ĐỘI ({v['uploaded_count']}/{v['total_members']} đã nạp · mốc: {report['baseline']}) ===")
  lines.append(f"Kết luận: {v['summary_vi']}")
  lines.append("")
  members = report["members"]
  header = f"{'Mục đối chiếu':<36} " + " ".join(f"{m['name']:<12}" for m in members) + " Trạng thái"
  lines.append(header)
  lines.append("-" * len(header))

  # Overall hash row
  hcells = [f"{(m['short_hash'] or 'chưa nạp'):<12}" for m in members]
  lines.append(f"{'Mã hash tổng':<36} " + " ".join(hcells) + f" {'ĐỒNG NHẤT' if v['uploaded_identical'] else 'LỆCH'}")

  # Env rows
  for er in report["env_matrix"]:
    cells = []
    for m in members:
      cell = er["members"][m["id"]]
      txt = "chưa nạp" if not cell["uploaded"] else (cell["value"] if cell["value"] is not None else "∅")
      cells.append(f"{txt[:11]:<12}")
    lines.append(f"{('env ' + er['key']):<36} " + " ".join(cells) + f" {'Khớp' if er['same'] else 'LỆCH'}")

  # Group rows
  for gr in report["group_matrix"]:
    cells = []
    for m in members:
      cell = gr["members"][m["id"]]
      if cell["status"] == "unloaded":
        txt = "chưa nạp"
      elif cell["status"] == "match":
        txt = f"khớp ({cell['count']})"
      else:
        txt = f"lệch {cell['diff_files']}"
      cells.append(f"{txt[:11]:<12}")
    lines.append(f"{('nhóm ' + gr['group']):<36} " + " ".join(cells) + f" {'Khớp' if gr['same'] else 'LỆCH'}")

  if report["diff_files"]:
    lines.append("")
    lines.append(f"Tệp khác nhau ({len(report['diff_files'])}):")
    for df in report["diff_files"][:30]:
      lines.append(f"  - [{df['group']}] {df['path']}")
    if len(report["diff_files"]) > 30:
      lines.append(f"  ... còn {len(report['diff_files']) - 30} tệp nữa")
  return "\n".join(lines)


def _default_dirs():
  here = os.path.dirname(os.path.abspath(__file__))
  team_dir = os.environ.get("RI_TEAM_DIR", os.path.join(here, "team-harnesses"))
  hack_dir = os.environ.get("HACKATHON_DIR", os.path.join(os.path.dirname(here), "hackathon"))
  return team_dir, hack_dir


def main(argv=None):
  team_default, hack_default = _default_dirs()
  p = argparse.ArgumentParser(description="Xuất và kiểm tra đồng nhất harness của 5 thành viên đội PLE.")
  sub = p.add_subparsers(dest="cmd", required=True)

  p_exp = sub.add_parser("export", help="Xuất gói harness sạch của máy hiện tại vào team-harnesses/<member>/")
  p_exp.add_argument("--member", required=True, help="Mã thành viên, như trong team-harnesses/members.json (mặc định tv1 … tv5)")
  p_exp.add_argument("--hackathon", default=hack_default, help="Đường dẫn thư mục hackathon")
  p_exp.add_argument("--team-dir", default=team_default, help="Thư mục team-harnesses")
  p_exp.add_argument("--note", default="", help="Ghi chú ngắn cho bản harness này")

  p_chk = sub.add_parser("check", help="Kiểm tra đồng nhất harness của 5 người trên 1 bảng")
  p_chk.add_argument("--team-dir", default=team_default, help="Thư mục team-harnesses")
  p_chk.add_argument("--baseline", default=None, help="Thành viên mốc so sánh (mặc định: người đầu tiên trong members.json)")
  p_chk.add_argument("--json", action="store_true", help="In kết quả dạng JSON")

  args = p.parse_args(argv)
  if args.cmd == "export":
    mf = export_member_harness(args.hackathon, args.team_dir, args.member, note=args.note)
    print(f"Đã xuất harness của {mf['display_name']} ({mf['member']}): {mf['files_count']} tệp, hash={mf['overall_sha256'][:12]}")
    return 0

  rep = compare_team_harnesses(args.team_dir, baseline=args.baseline)
  if args.json:
    print(json.dumps(rep, ensure_ascii=False, indent=2))
  else:
    print(format_terminal_table(rep))
  return 0 if rep["verdict"]["unified_all_five"] else 1


if __name__ == "__main__":
  sys.exit(main())
