#!/usr/bin/env python3
"""Run Insights, phase 2: profile store for the Skill & Tool page.

A profile is what the team can switch in the Hermes harness without touching its core: the note files (skills/*.md),
the two method prompts, and the env settings of hermes-harness/submission.yaml that choose notes, prompt, plugins,
engtools and audit rounds. This module reads that state, keeps every saved state as a numbered version, shows the
difference between two states, and writes a version back into a hackathon folder with a backup first.

Pure module: explicit paths and plain data in, plain dicts out; no HTTP, no globals read from the environment.
server.py passes HACKATHON_DIR and RI_PROFILES_DIR; tests pass temporary folders.

Store layout (store_dir = RI_PROFILES_DIR):
  blobs/<sha[:2]>/<sha>   one file per distinct note content (sha256 of its UTF-8 bytes): versions share unchanged notes
  versions/v<N>.json      one version: meta, env, base env, docs {path: {sha, base_sha, size}}, switches
  applied.jsonl           one line per apply: {id, at, backup_dir, written, docs {path: sha}, env} (docs and env:
                          the harness as that apply left it; only the newest line is trusted by apply_plan)

What the harness can and cannot express (hermes-harness/serve.py, read 2026-12-15):
  TEAM_SKILLS  "0"/"off"/"false"/"no": no note; "tools": only skills/tool-playbook.md; anything else or absent: every
               note installed (routing.py picks some for the prompt). With TEAM_PROMPT "lean" only
               skills/working-principles.md (none when TEAM_SKILLS is off). There is no switch per note, so any other
               set of enabled notes can be saved but not applied ("unsupported").
  TEAM_PLUGINS absent: "all" (lean: "view_image"); "none"; names joined by ":". A plugin is a folder of
               hermes-harness/plugins with a plugin.yaml whose name does not start with "_" or ".".
  TEAM_ENGTOOLS "1" installs engtools; absent or "0" does not.

Every write is atomic (temporary file in the same folder, then os.replace), so a crash leaves either the old or the
new file, never half of one. Paths are joined part by part, so Windows and POSIX paths both work.
"""
import difflib
import glob
import hashlib
import json
import os
import re
import shutil
import tempfile
import time

DOC_GLOBS = ("skills/*.md", "prompts/task-agent.md", "prompts/task-agent-lean.md")
ENV_KEYS = ("TEAM_SKILLS", "TEAM_PROMPT", "TEAM_PLUGINS", "TEAM_ENGTOOLS", "TEAM_AUDITS")
SUBMISSION = "hermes-harness/submission.yaml"
PLUGINS_DIR = "hermes-harness/plugins"
TOOL_NOTE = "tool-playbook"
LEAN_NOTE = "working-principles"
OFF = ("0", "off", "false", "no")  # serve.py: these values of TEAM_SKILLS / TEAM_ENGTOOLS mean "off"
MAX_DOC = 2_000_000  # bytes; the largest note today is ~40 KB
CONTEXT = 3  # diff context lines
DOC_PATH = re.compile(r"^(?:skills/[A-Za-z0-9][A-Za-z0-9._-]*\.md|prompts/task-agent\.md|prompts/task-agent-lean\.md)$")
VID = re.compile(r"^v([1-9][0-9]*)$")
META_KEYS = ("id", "created", "note", "parent", "source", "hash", "docs_changed", "applied_at")
ENV_HEAD = re.compile(r"^env:[ \t]*(?:#.*)?$")
ENV_ANY = re.compile(r"^env[ \t]*:")
KEY_LINE = re.compile(r"^([ \t]+)([A-Za-z_][A-Za-z0-9_]*)[ \t]*:(.*)$")


class VersionNotFound(KeyError):
  """No version with this id in the store."""


class ApplyRefused(ValueError):
  """apply() found conflicts or unsupported items; `plan` holds the apply_plan answer."""

  def __init__(self, message, plan):
    super().__init__(message)
    self.plan = plan


# ---------- small helpers ----------
def now_text():
  return time.strftime("%Y-%m-%d %H:%M:%S")


def sha_bytes(data):
  return hashlib.sha256(data).hexdigest()


def sha_text(text):
  return sha_bytes(text.encode("utf-8"))


def is_doc_path(rel):
  """True for the note and prompt files the page may read and write (DOC_GLOBS), as "skills/x.md" with "/"."""
  return isinstance(rel, str) and bool(DOC_PATH.match(rel))


def _join(root, rel):
  """root + a relative "a/b/c" path, refusing anything that could leave root."""
  if not isinstance(rel, str) or not rel or rel.startswith(("/", "\\")) or "\\" in rel or ":" in rel:
    raise ValueError(f"đường dẫn không hợp lệ: {rel!r}")
  parts = rel.split("/")
  if any(p in ("", ".", "..") for p in parts):
    raise ValueError(f"đường dẫn không hợp lệ: {rel!r}")
  return os.path.join(root, *parts)


def _check_inside(root, path):
  """The folder that will hold `path` must resolve inside `root` (a symlinked folder must not lead a write out of a
  sandbox into the real project)."""
  real_root = os.path.realpath(root)
  parent = os.path.realpath(os.path.dirname(path))
  if parent != real_root and not parent.startswith(real_root + os.sep):
    raise ValueError(f"{path} nằm ngoài {root} (qua liên kết); không ghi")


def _read_bytes(path):
  try:
    with open(path, "rb") as f:
      return f.read()
  except FileNotFoundError:
    return None


def _write_atomic(path, data):
  """Writes bytes so that a reader sees the old file or the new one, never a part: temp file in the same folder,
  flushed to disk, then os.replace (atomic on POSIX and on Windows NTFS)."""
  folder = os.path.dirname(path) or "."
  os.makedirs(folder, exist_ok=True)
  fd, tmp = tempfile.mkstemp(dir=folder, prefix="." + os.path.basename(path) + ".", suffix=".tmp")
  try:
    with os.fdopen(fd, "wb") as f:
      f.write(data)
      f.flush()
      os.fsync(f.fileno())
    if os.path.exists(path):
      try:
        shutil.copymode(path, tmp)
      except OSError:
        pass
    os.replace(tmp, path)
  except BaseException:
    try:
      os.remove(tmp)
    except OSError:
      pass
    raise


def _write_json(path, data):
  _write_atomic(path, (json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True) + "\n").encode("utf-8"))


def _lines(text):
  """Lines with their "\\n" kept, split on "\\n" only (str.splitlines also splits on rarer separators, which would
  shift line numbers against an editor)."""
  return re.findall(r"[^\n]*\n|[^\n]+$", text or "")


def _plain(line):
  return line[:-1].rstrip("\r") if line.endswith("\n") else line


def _doc_sha(d):
  if not d:
    return None
  return d.get("sha") or sha_text(d.get("content") or "")


# ---------- submission.yaml env block ----------
def _parse_value(rest):
  """(value, trailing comment) of the part after "KEY:". Quoted or plain; an empty or null value is None."""
  s = rest.strip()
  lead = rest[:len(rest) - len(rest.lstrip())]
  if not s or s.startswith("#"):
    return None, (lead + s if s else "")
  if s[0] == '"':
    out, i = [], 1
    esc = {"n": "\n", "t": "\t", '"': '"', "\\": "\\", "/": "/", "r": "\r", "0": "\0"}
    while i < len(s):
      ch = s[i]
      if ch == "\\" and i + 1 < len(s):
        out.append(esc.get(s[i + 1], "\\" + s[i + 1]))
        i += 2
        continue
      if ch == '"':
        return "".join(out), s[i + 1:]
      out.append(ch)
      i += 1
    return s[1:], ""
  if s[0] == "'":
    out, i = [], 1
    while i < len(s):
      if s[i] == "'":
        if i + 1 < len(s) and s[i + 1] == "'":
          out.append("'")
          i += 2
          continue
        return "".join(out), s[i + 1:]
      out.append(s[i])
      i += 1
    return s[1:], ""
  m = re.search(r"\s+#", s)
  value, comment = (s[:m.start()], s[m.start():]) if m else (s, "")
  value = value.strip()
  return (None if value in ("~", "null", "Null", "NULL", "") else value), comment


def _quote(value):
  return '"' + str(value).replace("\\", "\\\\").replace('"', '\\"') + '"'


def _env_block(plain_lines):
  """(index of the "env:" line, end of its block) or (None, None). The block is the indented and blank lines after
  it. A comment at column 0 belongs to the block when an indented line follows it (YAML allows a comment at any
  column inside a mapping); any other line at column 0 ends the block."""
  n = len(plain_lines)

  def inside(line):
    return not line.strip() or line[0] in " \t"
  for i, line in enumerate(plain_lines):
    if ENV_HEAD.match(line):
      j = i + 1
      while j < n:
        if inside(plain_lines[j]):
          j += 1
          continue
        if plain_lines[j].startswith("#"):
          k = j
          while k < n and (not plain_lines[k].strip() or plain_lines[k].startswith("#")):
            k += 1
          if k < n and plain_lines[k][0] in " \t":
            j = k
            continue
        break
      return i, j
  return None, None


def env_inline(text):
  """True when submission.yaml has an env written on one line ("env: {...}"): the page edits block form only."""
  return any(ENV_ANY.match(line) and not ENV_HEAD.match(line) for line in (text or "").splitlines())


def parse_env(text):
  """{KEY: value} of every key in the env block of a submission.yaml text (values unquoted; None for empty/null)."""
  plain = [_plain(x) for x in _lines(text)]
  head, end = _env_block(plain)
  out = {}
  if head is None:
    return out
  for line in plain[head + 1:end]:
    m = KEY_LINE.match(line)
    if m:
      out[m.group(2)] = _parse_value(m.group(3))[0]
  return out


def set_env(text, target):
  """The submission.yaml text with only the env lines of the keys in `target` changed: a value replaces the value of
  its line (indent and trailing comment kept), None removes the line, a missing key is added after the last key of the
  block. Comments, other keys, other lines and the line endings ("\\r\\n" or "\\n") stay as they are."""
  if env_inline(text):
    raise ValueError("submission.yaml có env viết trên một dòng; chỉ sửa được khối env nhiều dòng")
  nl = "\r\n" if "\r\n" in text else "\n"
  lines = _lines(text)
  plain = [_plain(x) for x in lines]
  head, end = _env_block(plain)
  order = [k for k in ENV_KEYS if k in target] + sorted(k for k in target if k not in ENV_KEYS)
  if head is None:
    adds = [k for k in order if target[k] is not None]
    if not adds:
      return text
    out = text if not text or text.endswith("\n") else text + nl
    return out + "env:" + nl + "".join(f"  {k}: {_quote(target[k])}{nl}" for k in adds)
  key_idx = [j for j in range(head + 1, end) if KEY_LINE.match(plain[j])]
  indent = KEY_LINE.match(plain[key_idx[0]]).group(1) if key_idx else "  "
  out_lines, drop, seen = list(lines), set(), set()
  for j in key_idx:
    m = KEY_LINE.match(plain[j])
    key = m.group(2)
    if key not in target:
      continue
    seen.add(key)
    want = target[key]
    if want is None:
      drop.add(j)
      continue
    cur, comment = _parse_value(m.group(3))
    if cur == want:
      continue
    eol = lines[j][len(plain[j]):]
    out_lines[j] = f"{m.group(1)}{key}: {_quote(want)}{comment}{eol}"
  adds = [f"{indent}{k}: {_quote(target[k])}{nl}" for k in order if target[k] is not None and k not in seen]
  after = key_idx[-1] if key_idx else head
  result = []
  for j in range(len(lines)):
    if j not in drop:
      result.append(out_lines[j])
    if j == after and adds:
      if result and not result[-1].endswith("\n"):
        result[-1] += nl
      result.extend(adds)
  return "".join(result)


# ---------- what the env means ----------
def _lean(env):
  return (env.get("TEAM_PROMPT") or "full").strip().lower() == "lean"


def skills_enabled_for(env, skills_available):
  """The notes a run gets with this env (serve.py's rule): see the module docstring."""
  avail = sorted(skills_available)
  mode = (env.get("TEAM_SKILLS") or "1").strip().lower()
  if _lean(env):
    return [LEAN_NOTE] if LEAN_NOTE in avail and mode not in OFF else []
  if mode in OFF:
    return []
  if mode == "tools":
    return [TOOL_NOTE] if TOOL_NOTE in avail else []
  return avail


def plugins_on(env, plugins_available):
  """{plugin: installed?} with this env (serve.py: TEAM_PLUGINS split on , : + or space; absent = "all", lean:
  "view_image")."""
  raw = env.get("TEAM_PLUGINS") or ("view_image" if _lean(env) else "all")
  wanted = [p for p in re.split(r"[,:+\s]+", raw.strip().lower()) if p]
  return {n: ("all" in wanted or n.lower() in wanted) for n in sorted(plugins_available)}


def engtools_on(env):
  return (env.get("TEAM_ENGTOOLS") or "0").strip().lower() not in OFF


def _skills_value(want, avail, lean):
  """The TEAM_SKILLS value that gives exactly the set `want`, or None when the harness cannot express it."""
  if not want:
    return "0"
  if lean:
    return "1" if want == {LEAN_NOTE} else None
  if want == {TOOL_NOTE}:
    return "tools"
  if want == avail:
    return "1"
  return None


def _skills_reason(want, avail, lean):
  names = sorted(want)
  shown = ", ".join(names[:6]) + (f" và {len(names) - 6} note khác" if len(names) > 6 else "")
  why = (f"Bộ note đang bật ({len(names)}/{len(avail)} note: {shown}) không đặt được vào harness: harness không có "
         "công tắc cho từng note. TEAM_SKILLS chỉ cho bốn cách: không note nào (\"0\"), chỉ tool-playbook (\"tools\"), "
         "mọi note (\"1\"), hoặc chỉ working-principles khi TEAM_PROMPT là \"lean\".")
  if lean:
    why += " Đang ở prompt lean: chỉ bật được working-principles hoặc không note nào."
  elif want == {LEAN_NOTE}:
    why += " Muốn chỉ working-principles thì đổi TEAM_PROMPT sang \"lean\"."
  return why


def env_for(env, skills_enabled, tools, engtools, plugins_available, skills_available, new_plugins=()):
  """(env, unsupported): `env` changed so that the harness gives the wanted notes, plugins and engtools. An argument
  that is None leaves its setting as the env says. A value that already gives the wanted set is kept as written.
  `unsupported` lists, in Vietnamese, what no env value can give.

  `new_plugins`: plugins on disk that did not exist when `tools` was chosen (apply_plan passes the plugin folders
  added after the version was saved). `tools` says nothing about them, so they are left out of the comparison: when
  the env as written gives the wanted switches for the other plugins it is kept as written (a new plugin then
  follows that value, e.g. TEAM_PLUGINS absent = every plugin); when TEAM_PLUGINS would have to be rewritten, the
  page cannot guess whether a new plugin should be on, so it is reported in `unsupported` and the value is kept."""
  env = {k: env.get(k) for k in set(ENV_KEYS) | set(env)}
  unsupported = []
  lean = _lean(env)
  avail = set(skills_available)
  if skills_enabled is not None:
    want = set(skills_enabled)
    missing = sorted(want - avail)
    if missing:
      unsupported.append("Note không có trong skills/: " + ", ".join(missing) + ".")
    elif want != set(skills_enabled_for(env, avail)):
      value = _skills_value(want, avail, lean)
      if value is None:
        unsupported.append(_skills_reason(want, avail, lean))
      else:
        env["TEAM_SKILLS"] = value
  if tools is not None:
    extra = sorted(n for n, on in tools.items() if on and n not in plugins_available)
    if extra:
      unsupported.append("Plugin không có trong hermes-harness/plugins (thiếu thư mục hoặc plugin.yaml): "
                         + ", ".join(extra) + ".")
    fresh = set(new_plugins) & set(plugins_available)
    known = set(plugins_available) - fresh
    want_on = {n for n in known if tools.get(n)}
    cur_on = {n for n, on in plugins_on(env, plugins_available).items() if on and n in known}
    if want_on != cur_on and fresh:
      unsupported.append("Plugin mới có trên đĩa nhưng chưa có trong phiên bản này: " + ", ".join(sorted(fresh))
                         + ". Phiên bản không nói bật hay tắt plugin đó, nên trang không tự viết lại TEAM_PLUGINS; "
                         "hãy lưu một phiên bản mới từ harness hiện tại rồi chọn bật hay tắt.")
    elif want_on != cur_on:
      if want_on == set(plugins_available):
        env["TEAM_PLUGINS"] = "all" if lean else None  # absent means "all" except in the lean mode
      elif not want_on:
        env["TEAM_PLUGINS"] = "none"
      else:
        env["TEAM_PLUGINS"] = ":".join(sorted(want_on))
  if engtools is not None and bool(engtools) != engtools_on(env):
    env["TEAM_ENGTOOLS"] = "1" if engtools else None
  prompt = env.get("TEAM_PROMPT")
  if prompt is not None and prompt.strip().lower() not in ("full", "lean"):
    unsupported.append(f"TEAM_PROMPT là {prompt!r}: harness chỉ hiểu \"full\" hoặc \"lean\" (giá trị khác chạy như full).")
  audits = env.get("TEAM_AUDITS")
  if audits is not None and not re.fullmatch(r"\s*[0-9]+\s*", audits):
    unsupported.append(f"TEAM_AUDITS là {audits!r}: phải là số nguyên từ 0 (giá trị khác bị harness bỏ qua).")
  return env, unsupported


# ---------- the harness as it is ----------
def _plugins_available(hackathon_dir):
  root = _join(hackathon_dir, PLUGINS_DIR)
  try:
    names = os.listdir(root)
  except OSError:
    return []
  return sorted(n for n in names if n[:1] not in ("_", ".") and os.path.isdir(os.path.join(root, n))
                and os.path.isfile(os.path.join(root, n, "plugin.yaml")))


def _skills_available(docs):
  return sorted(rel[len("skills/"):-len(".md")] for rel in docs if rel.startswith("skills/"))


def read_harness(hackathon_dir):
  """Snapshot of the harness settings this page manages, read from a hackathon folder (never written here)."""
  docs = {}
  for pattern in DOC_GLOBS:
    for p in sorted(glob.glob(os.path.join(glob.escape(hackathon_dir), *pattern.split("/")))):
      rel = os.path.relpath(p, hackathon_dir).replace(os.sep, "/")
      if not is_doc_path(rel) or not os.path.isfile(p):
        continue
      data = _read_bytes(p)
      if data is None:
        continue
      try:
        docs[rel] = {"sha": sha_bytes(data), "size": len(data), "content": data.decode("utf-8")}
      except UnicodeDecodeError:  # shown and stored as the replaced text, so its sha is that text's sha
        content = data.decode("utf-8", "replace")
        docs[rel] = {"sha": sha_text(content), "size": len(data), "content": content, "lossy": True}
  sub = _read_bytes(_join(hackathon_dir, SUBMISSION))
  text = sub.decode("utf-8", "replace") if sub is not None else ""
  env_all = parse_env(text)
  env = {k: env_all.get(k) for k in ENV_KEYS}
  plugins = _plugins_available(hackathon_dir)
  skills = _skills_available(docs)
  return {"env": env, "docs": docs, "plugins_available": plugins, "skills_available": skills,
          "skills_enabled": skills_enabled_for(env, skills), "tools": plugins_on(env, plugins),
          "engtools": engtools_on(env), "submission_sha": sha_bytes(sub) if sub is not None else None,
          "unsupported": []}


def public_snapshot(snap):
  """A snapshot or version without note contents (sha and size only) and without private keys."""
  out = {k: v for k, v in snap.items() if not k.startswith("_") and k != "docs"}
  out["docs"] = {rel: {k: v for k, v in d.items() if k != "content"} for rel, d in (snap.get("docs") or {}).items()}
  return out


def draft_to_snapshot(base_snapshot, draft):
  """The snapshot a draft describes: the base (a harness snapshot or a loaded version, both with contents) with the
  draft's edited docs and settings. The base stays reachable as "_base" (save_version records it as v1 on an empty
  store). Raises ValueError for a path outside DOC_GLOBS, a non-text note, or an env key this page does not manage."""
  draft = draft or {}
  docs = {}
  for rel, d in (base_snapshot.get("docs") or {}).items():
    if "content" not in d:
      raise ValueError(f"ảnh gốc thiếu nội dung của {rel}")
    docs[rel] = {"sha": _doc_sha(d), "size": d.get("size", len(d["content"].encode("utf-8"))), "content": d["content"]}
  for rel, content in (draft.get("docs") or {}).items():
    if not is_doc_path(rel):
      raise ValueError(f"không sửa được {rel!r}: chỉ skills/*.md, prompts/task-agent.md, prompts/task-agent-lean.md")
    if not isinstance(content, str):
      raise ValueError(f"nội dung của {rel} phải là chữ")
    data = content.encode("utf-8")
    if len(data) > MAX_DOC:
      raise ValueError(f"{rel} dài {len(data)} byte, quá giới hạn {MAX_DOC}")
    docs[rel] = {"sha": sha_bytes(data), "size": len(data), "content": content}
  env = {k: (base_snapshot.get("env") or {}).get(k) for k in ENV_KEYS}
  for k, v in (draft.get("env") or {}).items():
    if k not in ENV_KEYS:
      raise ValueError(f"khóa env {k!r} không do trang này quản lý (chỉ {', '.join(ENV_KEYS)})")
    env[k] = None if v is None or str(v).strip() == "" else str(v).strip()
  plugins = list(base_snapshot.get("plugins_available") or sorted((base_snapshot.get("tools") or {}).keys()))
  skills = _skills_available(docs)
  want_skills = draft.get("skills_enabled")
  want_tools = draft.get("tools")
  want_eng = draft.get("engtools")
  env, unsupported = env_for(env, want_skills, want_tools, want_eng, plugins, skills)
  env = {k: env.get(k) for k in ENV_KEYS}
  tools = plugins_on(env, plugins)  # what the env gives (env_for has set it to the wanted switches when it can)
  for n, on in (want_tools or {}).items():
    if n not in tools:  # a plugin with no folder: kept as asked so the version shows why it cannot be applied
      tools[n] = bool(on)
  tools = dict(sorted(tools.items()))
  return {"env": env, "docs": docs, "plugins_available": plugins, "skills_available": skills,
          "skills_enabled": sorted(set(want_skills)) if want_skills is not None else skills_enabled_for(env, skills),
          "tools": tools, "engtools": bool(want_eng) if want_eng is not None else engtools_on(env),
          "submission_sha": base_snapshot.get("submission_sha"), "unsupported": unsupported, "_base": base_snapshot}


# ---------- diff ----------
def _doc_hunks(a_text, b_text):
  a, b = _lines(a_text), _lines(b_text)
  sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
  hunks, added, removed = [], 0, 0
  for group in sm.get_grouped_opcodes(CONTEXT):
    lines = []
    for tag, i1, i2, j1, j2 in group:
      if tag == "equal":
        lines += [{"op": " ", "text": _plain(x)} for x in a[i1:i2]]
        continue
      if tag in ("replace", "delete"):
        lines += [{"op": "-", "text": _plain(x)} for x in a[i1:i2]]
        removed += i2 - i1
      if tag in ("replace", "insert"):
        lines += [{"op": "+", "text": _plain(x)} for x in b[j1:j2]]
        added += j2 - j1
    if any(x["op"] != " " for x in lines):
      hunks.append({"a_start": group[0][1] + 1, "b_start": group[0][3] + 1, "lines": lines})
  return hunks, added, removed


def diff(a, b):
  """What changes from a to b (snapshots or loaded versions, with contents): notes, env, enabled notes, plugins,
  engtools; `empty` when nothing does."""
  da, db = a.get("docs") or {}, b.get("docs") or {}
  docs = []
  for rel in sorted(set(da) | set(db)):
    x, y = da.get(rel), db.get(rel)
    if x and y and _doc_sha(x) == _doc_sha(y):
      continue
    status = "changed" if x and y else ("added" if y else "removed")
    hunks, added, removed = _doc_hunks((x or {}).get("content") or "", (y or {}).get("content") or "")
    docs.append({"path": rel, "status": status, "added": added, "removed": removed, "hunks": hunks})
  ea, eb = a.get("env") or {}, b.get("env") or {}
  keys = list(ENV_KEYS) + sorted((set(ea) | set(eb)) - set(ENV_KEYS))
  env = [{"key": k, "from": ea.get(k), "to": eb.get(k)} for k in keys if ea.get(k) != eb.get(k)]
  sa, sb = set(a.get("skills_enabled") or []), set(b.get("skills_enabled") or [])
  skills = {"added": sorted(sb - sa), "removed": sorted(sa - sb)}
  ta, tb = a.get("tools") or {}, b.get("tools") or {}
  tools = [{"name": n, "from": ta.get(n), "to": tb.get(n)} for n in sorted(set(ta) | set(tb))
           if (None if ta.get(n) is None else bool(ta.get(n))) != (None if tb.get(n) is None else bool(tb.get(n)))]
  eng = None
  if bool(a.get("engtools")) != bool(b.get("engtools")):
    eng = {"from": bool(a.get("engtools")), "to": bool(b.get("engtools"))}
  empty = not docs and not env and not skills["added"] and not skills["removed"] and not tools and eng is None
  return {"docs": docs, "env": env, "skills_enabled": skills, "tools": tools, "engtools": eng, "empty": empty}


# ---------- the store ----------
def _canonical(snap):
  return {"env": {k: (snap.get("env") or {}).get(k) for k in ENV_KEYS},
          "docs": {rel: _doc_sha(d) for rel, d in sorted((snap.get("docs") or {}).items())},
          "skills_enabled": sorted(set(snap.get("skills_enabled") or [])),
          "tools": {n: bool(v) for n, v in sorted((snap.get("tools") or {}).items())},
          "engtools": bool(snap.get("engtools"))}


def content_hash(snap):
  """sha256 of the canonical content (env of ENV_KEYS, doc shas, enabled notes, plugins, engtools): equal states give
  equal hashes whatever their notes or dates."""
  data = json.dumps(_canonical(snap), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
  return sha_bytes(data.encode("utf-8"))


def _blob_path(store_dir, sha):
  if not re.fullmatch(r"[0-9a-f]{64}", sha or ""):
    raise ValueError(f"sha không hợp lệ: {sha!r}")
  return os.path.join(store_dir, "blobs", sha[:2], sha)


def _put_blob(store_dir, content):
  data = content.encode("utf-8")
  sha = sha_bytes(data)
  path = _blob_path(store_dir, sha)
  if not os.path.isfile(path):
    _write_atomic(path, data)
  return sha


def _get_blob(store_dir, sha):
  data = _read_bytes(_blob_path(store_dir, sha))
  if data is None:
    raise FileNotFoundError(f"thiếu nội dung {sha} trong kho")
  if sha_bytes(data) != sha:
    raise ValueError(f"nội dung {sha} trong kho bị hỏng (sha khác)")
  return data.decode("utf-8")


def _version_path(store_dir, vid):
  if not isinstance(vid, str) or not VID.match(vid):
    raise VersionNotFound(vid)
  return os.path.join(store_dir, "versions", vid + ".json")


def _read_raw(store_dir, vid):
  path = _version_path(store_dir, vid)
  try:
    with open(path, encoding="utf-8") as f:
      return json.load(f)
  except FileNotFoundError:
    raise VersionNotFound(vid) from None


def _all_raw(store_dir):
  out = []
  for p in glob.glob(os.path.join(glob.escape(os.path.join(store_dir, "versions")), "v*.json")):
    m = VID.match(os.path.basename(p)[:-len(".json")])
    if not m:
      continue
    try:
      with open(p, encoding="utf-8") as f:
        out.append((int(m.group(1)), json.load(f)))
    except (OSError, ValueError):
      continue
  out.sort(key=lambda x: x[0], reverse=True)
  return [r for _, r in out]


def list_versions(store_dir):
  """Every version's meta, newest first."""
  return [{k: r.get(k) for k in META_KEYS} for r in _all_raw(store_dir)]


def load_version(store_dir, vid):
  """One version with note contents; raises VersionNotFound."""
  r = _read_raw(store_dir, vid)
  docs = {rel: {"sha": d["sha"], "base_sha": d.get("base_sha"), "size": d.get("size"),
                "content": _get_blob(store_dir, d["sha"])} for rel, d in sorted(r["docs"].items())}
  out = {k: r.get(k) for k in META_KEYS}
  out.update({"env": {k: (r.get("env") or {}).get(k) for k in ENV_KEYS}, "base_env": r.get("base_env") or {},
              "docs": docs, "skills_enabled": r.get("skills_enabled") or [], "tools": r.get("tools") or {},
              "engtools": bool(r.get("engtools")), "plugins_available": r.get("plugins_available") or [],
              "skills_available": _skills_available(docs), "submission_sha": r.get("submission_sha")})
  _, out["unsupported"] = env_for(out["env"], out["skills_enabled"], out["tools"], out["engtools"],
                                  out["plugins_available"], out["skills_available"])
  return out


def _next_id(store_dir):
  nums = [int(VID.match(os.path.basename(p)[:-5]).group(1))
          for p in glob.glob(os.path.join(glob.escape(os.path.join(store_dir, "versions")), "v*.json"))
          if VID.match(os.path.basename(p)[:-5])]
  return f"v{max(nums, default=0) + 1}"


def _origin_bases(origin, base_shas):
  """({path: base sha}, base env) of a version made from `origin`.

  base_sha means: the harness content this version's line of edits started from. apply_plan compares the harness
  file with it to see an edit made outside this page.
  - origin is a harness snapshot (read_harness): the shas the draft says it started from (`base_shas`, which the page
    keeps from the moment it read the harness, so an outside edit made while the draft was open is seen), or else
    the snapshot's own shas; base env = the snapshot's env.
  - origin is a stored version (it has "id", or a raw record): that version's own base_sha and base_env are
    inherited, since the version was never the harness unless it was applied (apply_plan accepts what the page last
    applied). A `base_shas` entry equal to the origin version's content sha means "started from that version" and
    maps to its base_sha; any other given sha is kept."""
  given = base_shas or {}
  odocs = (origin or {}).get("docs") or {}
  if origin is not None and "id" in origin:
    out = {}
    for rel in set(odocs) | set(given):
      od = odocs.get(rel)
      g = given.get(rel)
      out[rel] = (od.get("base_sha") if od else None) if (od and (g is None or g == od.get("sha"))) else g
    env = origin.get("base_env") or origin.get("env") or {}
    return out, {k: env.get(k) for k in ENV_KEYS}
  out = {rel: _doc_sha(d) for rel, d in odocs.items()}
  out.update({rel: sha for rel, sha in given.items() if sha})
  env = (origin or {}).get("env") or {}
  return out, {k: env.get(k) for k in ENV_KEYS}


def _record(store_dir, snap, note, parent, source, base_map, base_env):
  vid = _next_id(store_dir)
  path = _version_path(store_dir, vid)
  if os.path.exists(path):
    raise RuntimeError(f"{vid} đã có trong kho (hai lần lưu cùng lúc?)")
  parent_raw = _read_raw(store_dir, parent) if parent else None
  docs = {}
  for rel, d in sorted((snap.get("docs") or {}).items()):
    if not is_doc_path(rel):
      raise ValueError(f"không lưu được {rel!r}: ngoài DOC_GLOBS")
    sha = _put_blob(store_dir, d["content"])
    base = sha if source == "harness" else (base_map or {}).get(rel)
    docs[rel] = {"sha": sha, "base_sha": base, "size": len(d["content"].encode("utf-8"))}
  changed = 0
  if parent_raw:
    pd = parent_raw.get("docs") or {}
    changed = sum(1 for rel in set(pd) | set(docs) if (pd.get(rel) or {}).get("sha") != (docs.get(rel) or {}).get("sha"))
  env = {k: (snap.get("env") or {}).get(k) for k in ENV_KEYS}
  rec = {"id": vid, "created": now_text(), "note": str(note or ""), "parent": parent, "source": source,
         "hash": content_hash({**snap, "docs": docs}), "docs_changed": changed, "applied_at": None,
         "env": env, "base_env": {k: (env if source == "harness" or base_env is None else base_env).get(k)
                                  for k in ENV_KEYS}, "docs": docs,
         "skills_enabled": sorted(set(snap.get("skills_enabled") or [])),
         "tools": {n: bool(v) for n, v in sorted((snap.get("tools") or {}).items())},
         "engtools": bool(snap.get("engtools")), "plugins_available": list(snap.get("plugins_available") or []),
         "submission_sha": snap.get("submission_sha")}
  _write_json(path, rec)
  return {k: rec[k] for k in META_KEYS}


def save_version(store_dir, snapshot, note, parent=None, source="edit", base_shas=None, harness=None):
  """Records `snapshot` as the next version and returns its meta.

  When the snapshot comes from draft_to_snapshot on a harness snapshot (its "_base"), or `harness` is given, and the
  store holds no version equal to that harness state (always so on an empty store), that state is recorded first as
  a version of source "harness" (v1 on an empty store), so that every edit has the harness it started from as parent.
  `parent` None or "harness" means: that harness version, or else the newest version. `base_shas` {path: sha} are the
  shas the draft started from (default: the base's shas); see _origin_bases for what base_sha means."""
  os.makedirs(os.path.join(store_dir, "versions"), exist_ok=True)
  if source not in ("harness", "edit", "rollback"):
    raise ValueError(f"source không hợp lệ: {source!r}")
  versions = list_versions(store_dir)
  origin = harness if harness is not None else snapshot.get("_base")
  base = origin
  if base is not None and "id" in base:  # the draft started from a stored version, not from the harness
    if parent in (None, "harness") and any(m["id"] == base["id"] for m in versions):
      parent = base["id"]
    base = None
  if source != "harness" and base is not None and parent in (None, "harness"):
    h = content_hash(base)
    match = next((m for m in versions if m["hash"] == h), None)
    if match is None:
      note0 = ("Harness như đọc lúc lưu lần đầu" if not versions
               else "Harness như đọc lúc lưu (khác mọi phiên bản đã có)")
      match = _record(store_dir, base, note0, versions[0]["id"] if versions else None, "harness", None, None)
    parent = match["id"]
  elif parent in (None, "harness"):
    if not versions and source != "harness":
      raise ValueError("kho trống: cần ảnh harness (draft_to_snapshot trên read_harness, hoặc harness=) để ghi v1")
    parent = versions[0]["id"] if versions else None
  if source == "harness":
    return _record(store_dir, snapshot, note, parent, source, None, None)
  if origin is None and parent:
    origin = _read_raw(store_dir, parent)  # no base given: the edit starts from its parent version
  base_map, base_env = _origin_bases(origin, base_shas)
  return _record(store_dir, snapshot, note, parent, source, base_map, base_env)


def rollback(store_dir, vid, note):
  """A NEW version whose content equals `vid` (nothing is deleted). Its parent is the newest version, and it inherits
  that version's base (the harness content the line of edits started from), like an edit made from it."""
  target = load_version(store_dir, vid)
  versions = list_versions(store_dir)
  parent = versions[0]["id"]
  base_map, base_env = _origin_bases(_read_raw(store_dir, parent), None)
  return _record(store_dir, target, note, parent, "rollback", base_map, base_env)


# ---------- apply ----------
def _raw_applied(store_dir):
  """Every line of applied.jsonl as written (with the "docs" and "env" apply() records), oldest first."""
  out = []
  try:
    with open(os.path.join(store_dir, "applied.jsonl"), encoding="utf-8") as f:
      for line in f:
        try:
          d = json.loads(line)
        except ValueError:
          continue
        if isinstance(d, dict) and d.get("id"):
          out.append(d)
  except OSError:
    pass
  return out


def _last_applied(store_dir):
  """({path: sha}, {key: value} or None): the harness as this page left it at its newest apply. A successful apply
  leaves every doc equal to the version (apply_plan refuses when the harness has a doc the version lacks) and the env
  equal to the plan's env_after, which apply() records. ({}, None) when nothing was applied."""
  entries = _raw_applied(store_dir)
  if not entries:
    return {}, None
  last = entries[-1]
  docs = last.get("docs")
  if not isinstance(docs, dict):
    try:
      docs = {rel: d.get("sha") for rel, d in (_read_raw(store_dir, last["id"]).get("docs") or {}).items()}
    except (VersionNotFound, OSError, ValueError):
      docs = {}
  env = last.get("env")
  return docs, ({k: env.get(k) for k in ENV_KEYS} if isinstance(env, dict) else None)


def _new_plugins(v, cur):
  """Plugin folders on disk now that the version did not know when it was saved."""
  known = set(v.get("plugins_available") or []) | set(v.get("tools") or {})
  return sorted(set(cur["plugins_available"]) - known)


def apply_plan(store_dir, vid, hackathon_dir):
  """What apply() would write into the hackathon folder, and what stops it. Reads only.

  A doc is written when the harness file differs from the version. It is a conflict when the harness file changed
  since the version's base_sha and differs from the version's content, unless it is exactly what this page wrote at
  its newest apply (so applying another version after an apply, or a rollback, works). Any other content, even one a
  stored version holds, is an edit made outside this page and is never overwritten. Also a conflict: a file deleted
  since the base, or a note the harness has and the version does not (this page never deletes a file). Env keys
  follow the same rule against the version's base_env. TEAM_PLUGINS is recomputed from the version's plugin
  switches; plugins added on disk after the version was saved are handled as env_for says."""
  v = load_version(store_dir, vid)
  cur = read_harness(hackathon_dir)
  last_docs, last_env = _last_applied(store_dir)
  writes, conflicts = [], []
  env_after, unsupported = env_for(v["env"], v["skills_enabled"], v["tools"], v["engtools"],
                                   cur["plugins_available"], v["skills_available"], _new_plugins(v, cur))
  env_after = {k: env_after.get(k) for k in ENV_KEYS}
  for rel, d in v["docs"].items():
    c = cur["docs"].get(rel)
    if c and c["sha"] == d["sha"]:
      continue
    if c is None:
      if d.get("base_sha"):  # the file existed when the version was made: someone deleted it since
        conflicts.append({"path": rel, "reason": "Tệp đã bị xóa ở harness sau khi phiên bản này được soạn."})
      else:  # a note the version adds
        writes.append({"path": rel, "kind": "doc", "from_sha": None, "to_sha": d["sha"]})
      continue
    if c["sha"] == d.get("base_sha") or c["sha"] == last_docs.get(rel):
      # from_sha is the sha of the file's bytes (apply() checks it again before writing); for a note that is not
      # valid UTF-8, c["sha"] is the sha of the replaced text, so the bytes are hashed here.
      raw = _read_bytes(_join(hackathon_dir, rel))
      writes.append({"path": rel, "kind": "doc", "from_sha": sha_bytes(raw) if raw is not None else None,
                     "to_sha": d["sha"]})
    else:
      conflicts.append({"path": rel, "reason": "Tệp ở harness đã bị sửa ngoài trang này sau khi phiên bản được soạn "
                                               "(khác bản gốc của phiên bản, khác nội dung phiên bản và khác lần áp "
                                               "dụng gần nhất): ghi đè sẽ mất phần sửa đó."})
  for rel in sorted(set(cur["docs"]) - set(v["docs"])):
    conflicts.append({"path": rel, "reason": "Tệp có ở harness nhưng không có trong phiên bản này; trang không xóa tệp."})
  changed = []
  for k in ENV_KEYS:
    c, t = cur["env"].get(k), env_after.get(k)
    if c == t:
      continue
    if c == v["base_env"].get(k) or (last_env is not None and c == last_env.get(k)):
      changed.append({"key": k, "from": c, "to": t})
    else:
      conflicts.append({"path": f"{SUBMISSION} ({k})",
                        "reason": f"{k} ở harness là {c!r}, đã đổi sau khi phiên bản này được soạn (lúc đó "
                                  f"{v['base_env'].get(k)!r}); không ghi đè."})
  if changed:
    raw = _read_bytes(_join(hackathon_dir, SUBMISSION))
    if raw is None:
      unsupported.append(f"Không có {SUBMISSION}: không ghi được env.")
    else:
      try:
        new = set_env(raw.decode("utf-8"), {x["key"]: x["to"] for x in changed}).encode("utf-8")
      except (UnicodeDecodeError, ValueError) as e:
        unsupported.append(f"Không sửa được env của {SUBMISSION}: {e}.")
      else:
        writes.append({"path": SUBMISSION, "kind": "env", "from_sha": sha_bytes(raw), "to_sha": sha_bytes(new),
                       "keys": changed})
  return {"writes": writes, "conflicts": conflicts, "unsupported": unsupported, "env_after": env_after}


def apply(store_dir, vid, hackathon_dir, backup_root):
  """Writes version `vid` into the hackathon folder. Refuses (ApplyRefused) when apply_plan has conflicts or
  unsupported items. Order: manifest.json, then a copy of every file it will touch, into
  backup_root/<YYYYmmdd-HHMMSS>-<vid>/; then each file atomically. If a write fails, the backup is put back."""
  plan = apply_plan(store_dir, vid, hackathon_dir)
  if plan["conflicts"] or plan["unsupported"]:
    raise ApplyRefused("có xung đột hoặc mục harness không đặt được; không ghi", plan)
  v = load_version(store_dir, vid)
  at = now_text()
  stamp = time.strftime("%Y%m%d-%H%M%S")
  backup_dir = os.path.join(backup_root, f"{stamp}-{vid}")
  n = 2
  while os.path.exists(backup_dir):
    backup_dir = os.path.join(backup_root, f"{stamp}-{vid}-{n}")
    n += 1
  targets = []
  for w in plan["writes"]:
    path = _join(hackathon_dir, w["path"])
    _check_inside(hackathon_dir, path)
    old = _read_bytes(path)
    if (sha_bytes(old) if old is not None else None) != w["from_sha"]:
      raise RuntimeError(f"{w['path']} vừa đổi trong lúc lập kế hoạch; không ghi gì, thử lại")
    targets.append((w, path, old))
  manifest = {"version": vid, "at": at, "hackathon_dir": os.path.abspath(hackathon_dir),
              "files": [{"path": w["path"], "existed": old is not None, "sha": w["from_sha"]} for w, _, old in targets]}
  os.makedirs(backup_dir)
  _write_json(os.path.join(backup_dir, "manifest.json"), manifest)
  for w, _, old in targets:
    if old is not None:
      _write_atomic(_join(backup_dir, w["path"]), old)
  written = []
  try:
    for w, path, old in targets:
      if w["kind"] == "doc":
        data = v["docs"][w["path"]]["content"].encode("utf-8")
      else:
        data = set_env(old.decode("utf-8"), {x["key"]: x["to"] for x in w["keys"]}).encode("utf-8")
      if sha_bytes(data) != w["to_sha"]:
        raise RuntimeError(f"nội dung sắp ghi của {w['path']} khác kế hoạch")
      _write_atomic(path, data)
      written.append(w["path"])
  except BaseException:
    restore_backup(backup_dir, hackathon_dir)
    raise
  # "docs" and "env" are the harness as this apply leaves it: apply_plan accepts exactly that state later (and no
  # other stored content) as "not edited outside the page".
  entry = {"id": vid, "at": at, "backup_dir": os.path.abspath(backup_dir), "written": written,
           "docs": {rel: d["sha"] for rel, d in sorted(v["docs"].items())}, "env": plan["env_after"]}
  os.makedirs(store_dir, exist_ok=True)
  with open(os.path.join(store_dir, "applied.jsonl"), "a", encoding="utf-8", newline="\n") as f:
    f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    f.flush()
    os.fsync(f.fileno())
  raw = _read_raw(store_dir, vid)
  raw["applied_at"] = at
  _write_json(_version_path(store_dir, vid), raw)
  return {"written": written, "backup_dir": entry["backup_dir"], "at": at}


def restore_backup(backup_dir, hackathon_dir):
  """Puts a backup made by apply() back: files that existed get their old bytes, files apply() created are removed.
  Returns the relative paths restored."""
  with open(os.path.join(backup_dir, "manifest.json"), encoding="utf-8") as f:
    manifest = json.load(f)
  out = []
  for item in manifest.get("files") or []:
    rel = item["path"]
    path = _join(hackathon_dir, rel)
    _check_inside(hackathon_dir, path)
    if item.get("existed"):
      data = _read_bytes(_join(backup_dir, rel))
      if data is None:
        raise FileNotFoundError(f"bản sao của {rel} không có trong {backup_dir}")
      if item.get("sha") and sha_bytes(data) != item["sha"]:
        raise ValueError(f"bản sao của {rel} khác sha trong manifest")
      _write_atomic(path, data)
    elif os.path.exists(path):
      os.remove(path)
    out.append(rel)
  return out


def list_applied(store_dir):
  """The applies recorded in applied.jsonl, newest first: [{id, at, backup_dir, written}]."""
  return [{k: d.get(k) for k in ("id", "at", "backup_dir", "written")} for d in _raw_applied(store_dir)][::-1]


def applied_before(store_dir, started):
  """{id, at} of the last apply at or before `started` ("YYYY-MM-DD HH:MM[:SS]", local time), or None."""
  if not started:
    return None
  key = str(started)
  if len(key) == 16:
    key += ":00"  # a start known to the minute: an apply later in that same minute is not counted as before it
  best = None
  for a in list_applied(store_dir):
    if a.get("at") and a["at"] <= key and (best is None or a["at"] > best["at"]):
      best = {"id": a["id"], "at": a["at"]}
  return best
