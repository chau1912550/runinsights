#!/usr/bin/env python3
"""Run Insights, phase 1: pure helpers that server.py wires into the API.

Every function here takes plain data or explicit paths and returns plain JSON-ready data, so it can be tested without
the real runs (tests/test_run_extras.py). Nothing here writes a file, opens the network, or reads a grader folder:
server.py decides what may be read and hands the data in.

  parse_atlas / load_overrides / task_kind     which group, grading and role a task has (task-atlas.md, task-kinds.json)
  find_task_files / task_context                the statement the agent got (docs/tasks/de/<field>/<task>/DE-BAI.md)
  list_deliverables (+ preview helpers)        what a run handed in, with small read-only previews
  final_overwritten                            a final message that is only a provider error (LESSONS L92)
  bottlenecks / empty_bottlenecks              slow, costly, repeated, failed and uncached model calls
  related_calls / with_related                 calls that share distinctive words with a lost criterion (a keyword guess)
  match_run_ids / live_run                      the runs that are going on now

Missing data stays None; nothing is estimated.
"""
import csv
import email.parser
import email.policy
import glob
import io
import json
import os
import re
import stat
import unicodedata
import xml.etree.ElementTree as ET
import zipfile

# ---------- task kind ----------
GRADINGS = ("checks", "checks-judge", "rubric")
GROUP_LABEL = {
    "A": ("package", "Gói tính toán"),
    "B": ("rubric", "Hồ sơ, chấm rubric"),
    "C": ("rubric", "Hồ sơ, chấm rubric"),
    "D": ("ifc", "Mô hình 3D"),
}
ROLE_VI = {"design": "Thiết kế", "verification": "Thẩm tra", "unknown": "chưa phân loại"}
ROLES = ("design", "verification")
VERIFY_WORDS = ("verification", "verify", "check", "review", "acceptance", "validation", "correction", "audit", "witness",
                "permission", "reply")
DESIGN_WORDS = ("design", "sizing", "plan", "routing", "model", "takeoff", "strategy", "method", "specification", "shear",
                "revision", "study")
ATLAS_HEAD = re.compile(r"^##\s+Bảng\s+\d+\s+bài")
ATLAS_ROW = re.compile(r"^\|\s*([A-D])\s*\|\s*`([^`]+)`\s*\|\s*([^|]*?)\s*\|\s*([^|]*?)\s*\|")


def nfc(text):
  return unicodedata.normalize("NFC", text or "")


def parse_atlas(text):
  """{task: {group, grading, field}} from the rows of the "Bảng 29 bài" table of docs/task-atlas.md.
  Rows elsewhere in the file are ignored; a file without that table gives {}."""
  out, on = {}, False
  for raw in nfc(text).splitlines():
    line = raw.strip()
    if line.startswith("## "):
      on = bool(ATLAS_HEAD.match(line))
      continue
    m = ATLAS_ROW.match(line) if on else None
    if m:
      grading = m.group(4).strip()
      out[m.group(2).strip()] = {"group": m.group(1), "grading": grading if grading in GRADINGS else None,
                                 "field": m.group(3).strip() or None}
  return out


def load_overrides(path):
  """{task: "design"|"verification"} from task-kinds.json; keys starting with "_" and other values are ignored."""
  try:
    with open(path, encoding="utf-8") as f:
      data = json.load(f)
  except (OSError, ValueError):
    return {}
  if not isinstance(data, dict):
    return {}
  return {k: v for k, v in data.items() if isinstance(k, str) and not k.startswith("_") and v in ROLES}


def role_from_name(task):
  """"verification", "design" or None from the words of a task id (a word counts when it starts with a keyword:
  "corrections" has "correction"). Verification words are checked first: "demo-wall-design-verification" verifies."""
  tokens = [t for t in re.split(r"[^a-z0-9]+", (task or "").lower()) if t]
  for words, role in ((VERIFY_WORDS, "verification"), (DESIGN_WORDS, "design")):
    if any(t.startswith(w) for t in tokens for w in words):
      return role
  return None


def task_kind(task, atlas, overrides=None):
  row = (atlas or {}).get(task) or {}
  group = row.get("group")
  label, label_vi = GROUP_LABEL.get(group, (None, "chưa có"))
  overrides = overrides or {}
  if overrides.get(task) in ROLES:
    role, source = overrides[task], "task-kinds.json"
  else:
    role = role_from_name(task)
    source = "từ khóa tên bài" if role else None
    role = role or "unknown"
  return {"group": group, "grading": row.get("grading"), "label": label, "label_vi": label_vi,
          "role": role, "role_vi": ROLE_VI[role], "role_source": source}


# ---------- the statement of a task ----------
TASK_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
FACT_KEYS = ("Ngành", "Dạng bài", "Chấm", "Thời gian tối đa", "Ứng dụng (MCP)", "Tệp đầu vào", "Nơi nộp")
CONTEXT_CAP = 12000
OUTLINE_MAX = 40


def read_capped(path, cap=None):
  try:
    with open(path, encoding="utf-8", errors="replace") as f:
      return f.read() if cap is None else f.read(cap)
  except OSError:
    return None


def find_task_files(hack_dir, task):
  """Paths of DE-BAI.md and THONG-TIN.md of a task, or None. The task id must be a plain name (no path, no glob)."""
  if not task or not TASK_ID.match(task) or ".." in task:
    return None
  base = os.path.join(hack_dir, "docs", "tasks", "de")
  hits = sorted(glob.glob(os.path.join(glob.escape(base), "*", task, "DE-BAI.md")))
  if not hits:
    return None
  folder = os.path.dirname(hits[0])
  field = os.path.basename(os.path.dirname(folder))
  return {"de": hits[0], "info": os.path.join(folder, "THONG-TIN.md"), "folder": folder, "field": field,
          "source": f"docs/tasks/de/{field}/{task}/DE-BAI.md"}


def strip_lead_comment(text):
  """The statement without the export's leading <!-- … --> line."""
  body = (text or "").lstrip("\ufeff")
  if body.lstrip().startswith("<!--"):
    end = body.find("-->")
    body = body[end + 3:] if end >= 0 else ""
  return body.lstrip("\r\n")


def md_headings(text, levels=3):
  """(level, text) of the "#" headings outside fenced code, in order."""
  out, fence = [], None
  for line in (text or "").splitlines():
    s = line.strip()
    m = re.match(r"^(```+|~~~+)", s)
    if m:
      mark = m.group(1)[0]
      fence = None if fence == mark else (fence or mark)
      continue
    if fence:
      continue
    h = re.match(r"^(#{1,%d})\s+(.+?)\s*#*\s*$" % levels, line)
    if h:
      out.append((len(h.group(1)), h.group(2).strip()))
  return out


def parse_info(text):
  """(bold title, [{k, v}]) of THONG-TIN.md; facts keep only FACT_KEYS, in file order, without backticks."""
  title, facts = None, []
  for raw in nfc(text).splitlines():
    line = raw.strip()
    if title is None:
      m = re.match(r"^\*\*(.+?)\*\*$", line)
      if m:
        title = m.group(1).strip()
        continue
    m = re.match(r"^\|\s*([^|]+?)\s*\|\s*(.*?)\s*\|$", line)
    if m and m.group(1) in FACT_KEYS:
      facts.append({"k": m.group(1), "v": m.group(2).replace("`", "").strip()})
  return title, facts


def build_task_context(de_text, info_text, source, cap=CONTEXT_CAP):
  body = strip_lead_comment(de_text)
  heads = md_headings(body)
  first_h1 = next((t for lvl, t in heads if lvl == 1), None)
  info_title, facts = parse_info(info_text or "")
  return {"source": source, "title": first_h1 or info_title, "facts": facts,
          # each entry keeps its level as a leading "#" run ("## Deliverable"), which run.js reads back
          "outline": ["#" * lvl + " " + t for lvl, t in heads[:OUTLINE_MAX]], "text": body[:cap],
          "chars_total": len(body), "truncated": len(body) > cap}


def task_context(hack_dir, task, files=None):
  """The statement of a task as the agent got it, or None when docs/tasks/de has no folder for it."""
  files = files or find_task_files(hack_dir, task)
  if not files:
    return None
  de = read_capped(files["de"])
  if de is None:
    return None
  return build_task_context(de, read_capped(files["info"]) or "", files["source"])


# ---------- deliverables ----------
MAX_FILES = 60
TEXT_CAP = 6000          # bytes of a text, csv or json file
MEMBER_CAP = 4000        # bytes of a text member of a zip
ZIP_MEMBERS = 200
ZIP_TEXT_PREVIEWS = 8
ZIP_OFFICE_PREVIEWS = 8
CSV_ROWS, CSV_COLS = 20, 12
DOCX_CHARS = 6000
DOCX_XML_CAP = 20 * 1024 * 1024    # word/document.xml larger than this is not parsed
WORKBOOK_CAP = 5 * 1024 * 1024
NESTED_CAP = 30 * 1024 * 1024      # a docx or xlsx inside a zip larger than this is not opened
SHEETS_MAX = 100
TEXT_EXT = {".csv", ".tsv", ".md", ".txt", ".json", ".xml", ".py", ".yaml", ".yml", ".dxf", ".ifc", ".log"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".svg", ".tif", ".tiff"}
NONE = {"type": "none", "truncated": False}
W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def ext_of(name):
  return os.path.splitext(str(name).lower())[1]


def file_kind(name):
  e = ext_of(name)
  if e == ".zip":
    return "zip"
  if e in (".docx", ".docm"):
    return "docx"
  if e in (".xlsx", ".xlsm"):
    return "xlsx"
  if e == ".pdf":
    return "pdf"
  if e == ".eml":
    return "eml"
  if e in TEXT_EXT:
    return "text"
  if e in IMAGE_EXT:
    return "image"
  return "other"


def cut_bytes(text, cap):
  data = text.encode("utf-8")
  return text if len(data) <= cap else data[:cap].decode("utf-8", errors="ignore")


def text_preview(name, data, cap, total=None):
  """Preview of the first bytes of a text-like file: csv rows, pretty json, or plain text. Binary gives "none"."""
  truncated = len(data) > cap or (total is not None and total > cap)
  data = data[:cap]
  if b"\x00" in data[:4096]:
    return dict(NONE)
  text = data.decode("utf-8", errors="replace").lstrip("\ufeff")
  if truncated:
    text = text.rstrip("\ufffd")
  e = ext_of(name)
  if e in (".csv", ".tsv"):
    body = text[:text.rfind("\n")] if truncated and "\n" in text else text
    try:
      rows, more = [], False
      for row in csv.reader(io.StringIO(body), delimiter="\t" if e == ".tsv" else ","):
        if not row:
          continue
        if len(rows) == CSV_ROWS:
          more = True
          break
        if len(row) > CSV_COLS:
          more = True
        rows.append([str(c) for c in row[:CSV_COLS]])
      return {"type": "csv", "rows": rows, "truncated": truncated or more}
    except csv.Error:
      pass
  if e == ".json":
    if not truncated:
      try:
        pretty = json.dumps(json.loads(text), ensure_ascii=False, indent=2)
        short = cut_bytes(pretty, cap)
        return {"type": "json", "text": short, "truncated": len(short) < len(pretty)}
      except ValueError:
        pass
    return {"type": "json", "text": text, "truncated": truncated}
  return {"type": "text", "text": text, "truncated": truncated}


def read_member(z, info, cap):
  """Bytes of a zip member, or None when it is larger than cap (the header size is not trusted: reads cap + 1)."""
  with z.open(info) as f:
    data = f.read(cap + 1)
  return None if len(data) > cap else data


def docx_preview(z):
  """Plain text of the paragraphs of word/document.xml of an open docx (a zipfile.ZipFile)."""
  try:
    info = z.getinfo("word/document.xml")
  except KeyError:
    return dict(NONE)
  data = read_member(z, info, DOCX_XML_CAP)
  if data is None:
    return dict(NONE)
  root = ET.fromstring(data)
  paras, size, truncated = [], 0, False
  for p in root.iter(W_NS + "p"):
    parts = []
    for el in p.iter():
      if el.tag == W_NS + "t" and el.text:
        parts.append(el.text)
      elif el.tag == W_NS + "tab":
        parts.append("\t")
      elif el.tag in (W_NS + "br", W_NS + "cr"):
        parts.append("\n")
    line = "".join(parts).strip()
    if line:
      paras.append(line)
      size += len(line) + 1
      if size > DOCX_CHARS:
        truncated = True
        break
  text = "\n".join(paras)
  if len(text) > DOCX_CHARS:
    text, truncated = text[:DOCX_CHARS], True
  return {"type": "docx-text", "text": text, "truncated": truncated}


def xlsx_preview(z):
  """Sheet names from xl/workbook.xml of an open xlsx."""
  try:
    info = z.getinfo("xl/workbook.xml")
  except KeyError:
    return dict(NONE)
  data = read_member(z, info, WORKBOOK_CAP)
  if data is None:
    return dict(NONE)
  root = ET.fromstring(data)
  names = [el.get("name") or "" for el in root.iter() if el.tag == "sheet" or el.tag.endswith("}sheet")]
  return {"type": "sheets", "sheets": names[:SHEETS_MAX], "truncated": len(names) > SHEETS_MAX}


def zip_preview(path_or_file):
  """Members of a zip (at most ZIP_MEMBERS), with previews of a few text, docx and xlsx members. Nothing is extracted."""
  with zipfile.ZipFile(path_or_file) as z:
    infos = [i for i in z.infolist() if not i.is_dir()]
    members, text_left, office_left = [], ZIP_TEXT_PREVIEWS, ZIP_OFFICE_PREVIEWS
    for info in infos[:ZIP_MEMBERS]:
      m = {"name": info.filename, "size": info.file_size}
      kind = file_kind(info.filename)
      try:
        if kind == "text" and text_left > 0:
          text_left -= 1
          with z.open(info) as f:
            data = f.read(MEMBER_CAP + 1)
          m["preview"] = text_preview(info.filename, data, MEMBER_CAP, info.file_size)
        elif kind in ("docx", "xlsx") and office_left > 0:
          office_left -= 1
          data = read_member(z, info, NESTED_CAP) if info.file_size <= NESTED_CAP else None
          if data is None:
            m["preview"] = dict(NONE)
          else:
            with zipfile.ZipFile(io.BytesIO(data)) as inner:
              m["preview"] = docx_preview(inner) if kind == "docx" else xlsx_preview(inner)
      except Exception:  # noqa: BLE001  an encrypted or broken member must not hide the others
        m["preview"] = dict(NONE)
      members.append(m)
  return {"type": "members", "members": members, "truncated": len(infos) > ZIP_MEMBERS}


def file_preview(path, kind, size=None):
  """Preview of one deliverable; any failure (bad zip, bad xml, unreadable file) gives type "none"."""
  try:
    if kind == "zip":
      return zip_preview(path)
    if kind in ("docx", "xlsx"):
      with zipfile.ZipFile(path) as z:
        return docx_preview(z) if kind == "docx" else xlsx_preview(z)
    if kind == "text":
      with open(path, "rb") as f:
        data = f.read(TEXT_CAP + 1)
      return text_preview(path, data, TEXT_CAP, size)
  except Exception:  # noqa: BLE001
    pass
  return dict(NONE)


def clean_name(name):
  """A file name safe to send as UTF-8 JSON: on Linux os.walk gives undecodable bytes as lone surrogates
  ("surrogateescape"); those become U+FFFD. Only the shown path changes; files are still opened by their real path."""
  try:
    name.encode("utf-8")
    return name
  except UnicodeEncodeError:
    pass
  try:
    return name.encode("utf-8", "surrogateescape").decode("utf-8", "replace")
  except UnicodeEncodeError:  # a surrogate that is not an escaped byte (possible in Windows names)
    return name.encode("utf-8", "replace").decode("utf-8")


def list_deliverables(run_dir, max_files=MAX_FILES):
  """Files under <run_dir>/deliverables, sorted by path; symlinks are skipped and nothing outside run_dir is read."""
  if not run_dir:
    return None
  root = os.path.join(run_dir, "deliverables")
  if os.path.islink(root) or not os.path.isdir(root):
    return None
  base = os.path.realpath(run_dir)
  found = []
  for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
    dirnames[:] = sorted(d for d in dirnames if not os.path.islink(os.path.join(dirpath, d)))
    for name in filenames:
      full = os.path.join(dirpath, name)
      try:
        st = os.lstat(full)
      except OSError:
        continue
      if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
        continue
      if not os.path.realpath(full).startswith(base + os.sep):
        continue
      found.append((clean_name(os.path.relpath(full, root).replace(os.sep, "/")), full, st.st_size))
  found.sort()
  files = []
  for rel, full, size in found[:max_files]:
    kind = file_kind(rel)
    files.append({"path": rel, "size": size, "kind": kind, "preview": file_preview(full, kind, size)})
  return {"root": "deliverables", "files": files, "total_files": len(found),
          "total_bytes": sum(f[2] for f in found), "listed": len(files)}


# ---------- a final message that is only a provider error (LESSONS L92) ----------
FINAL_SHORT = 1500
# Only the wording a provider or client library uses, so a short engineering message ("429 plf", "flow rate limit",
# "the beam is overloaded", "quota of panels") is not flagged: 429 needs HTTP/status/code/error context, a rate
# limit needs the error form, overload needs a model/server subject, a traceback needs Python's header line.
PROVIDER_ERROR = re.compile(
    r"every one of \d+ attempts|resource[_ ]exhausted"
    r"|\b(?:http|status|code|error)\W{0,12}429\b|\b429\W{0,3}(?:too many requests|resource[_ ]exhausted)"
    r"|\brate[- _]?limited\b|\brate[- _]?limit(?:ed)?[- _]?(?:exceeded|reached|error)\b|\bratelimiterror\b|\btoo many requests\b"
    r"|\bquota[- _](?:exceeded|exhausted)\b|\bexceeded (?:your |the )?(?:current )?quota\b|\binsufficient[_ ]quota\b"
    r"|internal server error|\b(?:model|server|service|api|engine|backend)\W+(?:is\W+)?(?:currently\W+)?overloaded\b"
    r"|\boverloaded[_ ]error\b|\btraceback \(most recent call last\)", re.I)


def final_overwritten(text):
  """flag when the final message is short and reads like a provider error: the real final answer may have been
  overwritten by the error text (LESSONS L92: "custom rate-limited every one of 3 attempts … 429 RESOURCE_EXHAUSTED")."""
  body = (text or "").strip()
  m = PROVIDER_ERROR.search(body) if body and len(body) < FINAL_SHORT else None
  if not m:
    return {"flag": False, "reason": None, "match": None}
  start = body.rfind("\n", 0, m.start()) + 1
  end = body.find("\n", m.end())
  line = body[start:end if end >= 0 else len(body)].strip()
  return {"flag": True,
          "reason": f"Lời kết chỉ có {len(body)} ký tự và mang chữ báo lỗi của nhà cung cấp model, nên lời kết thật "
                    "của lượt có thể đã bị chữ báo lỗi đè lên (LESSONS L92).",
          "match": line if len(line) <= 200 else line[:199] + "…"}


# ---------- bottlenecks of the model calls ----------
TOP = 3
STREAK_MIN, STREAK_MAX = 5, 5
CACHE_PROMPT, CACHE_SHARE, CACHE_MAX = 100000, 0.10, 5
RATE_ERROR = re.compile(r"(?<![\d.,])429(?![\d]|[.,]\d)|resource[_ ]exhausted|rate[- _]?limit", re.I)
MARK_ORDER = {"error": 0, "slow": 1, "cost": 2, "cache": 3, "streak": 4}


def vn_num(v, dp=0):
  """12345.6 -> "12.345,6" (Vietnamese separators)."""
  s = f"{v:,.{dp}f}"
  return s.replace(",", "\x00").replace(".", ",").replace("\x00", ".")


def vn_secs(v):
  return f"{vn_num(v / 60, 1)} phút" if v >= 90 else f"{vn_num(v)} giây"


def vn_tok(v):
  if v >= 1e6:
    return f"{vn_num(v / 1e6, 2)} triệu"
  if v >= 1e3:
    return f"{vn_num(v / 1e3, 1)} nghìn"
  return vn_num(v)


def num(v):
  return v if isinstance(v, (int, float)) and not isinstance(v, bool) else 0


def error_kind(c):
  """"blocked", "429", "other" or None for one call record (the shape server.build_api_trace gives)."""
  if c.get("blocked"):
    return "blocked"
  status = c.get("status")
  err = str(c.get("error") or "")
  if status == 429 or RATE_ERROR.search(err):
    return "429"
  if (isinstance(status, int) and status >= 400) or err:
    return "other"
  return None


def empty_bottlenecks(final_text=""):
  """The shape for a run without per-call logs (plan runs, results-only runs): only the final-message check."""
  return {"slowest": [], "costliest": [], "streaks": [], "errors": {"http_429": 0, "http_other": 0, "blocked": 0, "calls": []},
          "cache_misses": [], "final_overwritten": final_overwritten(final_text), "markers": []}


def bottlenecks(calls, final_text=""):
  """What slowed or cost a run, from its call records (judge calls are left out). Each finding has a marker for the
  call chart; labels are Vietnamese."""
  agent = [c for c in calls or [] if not c.get("judge")]
  idx = lambda c: num(c.get("i"))  # noqa: E731
  out = empty_bottlenecks(final_text)
  markers = []

  slow = sorted((c for c in agent if num(c.get("secs")) > 0), key=lambda c: (-num(c.get("secs")), idx(c)))[:TOP]
  out["slowest"] = [{"i": c.get("i"), "secs": c.get("secs"), "at": c.get("at")} for c in slow]
  for rank, c in enumerate(slow, 1):
    markers.append({"i": c.get("i"), "kind": "slow", "label": f"Chậm thứ {rank}: {vn_secs(num(c.get('secs')))}"})

  cost = sorted((c for c in agent if num(c.get("usd")) > 0), key=lambda c: (-num(c.get("usd")), idx(c)))[:TOP]
  out["costliest"] = [{"i": c.get("i"), "usd": c.get("usd")} for c in cost]
  for rank, c in enumerate(cost, 1):
    markers.append({"i": c.get("i"), "kind": "cost", "label": f"Tốn tiền thứ {rank}: {vn_num(num(c.get('usd')), 2)} USD"})

  # the same tool called again and again, reading the tools of consecutive calls as one sequence
  seq = [(c.get("i"), t.get("name")) for c in agent if not c.get("blocked") for t in (c.get("tools") or [])]
  streaks, j = [], 0
  while j < len(seq):
    k = j
    while k + 1 < len(seq) and seq[k + 1][1] == seq[j][1]:
      k += 1
    if seq[j][1] and k - j + 1 >= STREAK_MIN:
      streaks.append({"name": seq[j][1], "count": k - j + 1, "from_i": seq[j][0], "to_i": seq[k][0]})
    j = k + 1
  streaks.sort(key=lambda s: (-s["count"], num(s["from_i"])))
  out["streaks"] = streaks[:STREAK_MAX]
  for s in out["streaks"]:
    span = f"lời gọi {s['from_i']}" if s["from_i"] == s["to_i"] else f"lời gọi {s['from_i']}–{s['to_i']}"
    markers.append({"i": s["from_i"], "kind": "streak", "label": f"{s['name']} gọi {s['count']} lần liền ({span})"})

  errors = out["errors"]
  for c in agent:
    kind = error_kind(c)
    if not kind:
      continue
    errors["calls"].append(c.get("i"))
    if kind == "blocked":
      errors["blocked"] += 1
      label = "Bị proxy chặn"
    elif kind == "429":
      errors["http_429"] += 1
      label = "Lỗi 429: nhà cung cấp hết hạn mức (RESOURCE_EXHAUSTED)"
    else:
      errors["http_other"] += 1
      status = c.get("status")
      label = f"Lỗi HTTP {status}" if isinstance(status, int) and status >= 400 else "Lỗi của lời gọi"
    markers.append({"i": c.get("i"), "kind": "error", "label": label})
  errors["calls"].sort(key=num)

  misses = []
  for c in agent:
    tok = c.get("tok") or {}
    p, cached = num(tok.get("p")), num(tok.get("c"))
    if p >= CACHE_PROMPT and cached / p < CACHE_SHARE:
      misses.append({"i": c.get("i"), "prompt": p, "cached": cached})
  misses.sort(key=lambda m: (-m["prompt"], num(m["i"])))
  out["cache_misses"] = misses[:CACHE_MAX]
  for m in out["cache_misses"]:
    share = vn_num(100 * m["cached"] / m["prompt"])
    markers.append({"i": m["i"], "kind": "cache",
                    "label": f"Cache trượt: gửi {vn_tok(m['prompt'])} token, chỉ {share} % đọc từ cache"})

  markers.sort(key=lambda m: (num(m["i"]), MARK_ORDER[m["kind"]]))
  out["markers"] = markers
  return out


# ---------- calls that may relate to a lost criterion (a keyword guess) ----------
STOP = frozenset("""
about above across after again against along already also although always among another anyone anything around
because before behind being below beneath beside besides between beyond both cannot could didn doesn doing during
either else enough especially every everyone everything except first following former further given having hence here
however include included includes including indeed instead itself later latter least less likely made make makes
making many maybe might more moreover most mostly much must neither never nevertheless next nobody none nothing often
once only other others otherwise ought ourselves over perhaps please quite rather really same several shall should
since some something sometimes somewhere still such than that their theirs them themselves then there thereby
therefore these they thing things this those though through throughout thus together toward towards under unless
until upon used uses using usually various very want what whatever when whenever where whereas wherever whether which
while whom whose will with within without would yours yourself yourselves
state states stated statement identifies identify identified explains explain explained describes describe described
provides provide provided mentions mention mentioned notes noted response respond responds answer answers correct
correctly clearly explicitly specific specifically appropriate appropriately require requires required requirement
requirements ensure ensures ensuring important information relevant currently current approach carefully detail
details check checks checking checked write writes writing written output looks seems great right going think
thinking start starting started files needs needed found focus focusing let's okay
""".split())


def distinctive(text):
  """Distinctive words of a text, in order, each once: lowercase, letters only, 5 or more, not a stopword.
  Words joined by "_" are split; tokens with digits (ids, hashes) are dropped."""
  out, seen = [], set()
  for w in re.findall(r"[^\W_]+", str(text or "").lower()):
    if len(w) >= 5 and w.isalpha() and w not in STOP and w not in seen:
      seen.add(w)
      out.append(w)
  return out


def call_index(calls):
  """[(i, set of distinctive words)] of the agent's calls: its thoughts, its text and the briefs of its tool calls."""
  out = []
  for c in calls or []:
    if c.get("judge") or c.get("blocked"):
      continue
    text = " ".join([str(c.get("thoughts") or ""), str(c.get("text") or "")]
                    + [str(t.get("brief") or "") for t in c.get("tools") or []])
    out.append((c.get("i"), set(distinctive(text))))
  return out


def related_calls(text, calls=None, index=None, limit=3, min_shared=2, prefer=None):
  """At most `limit` calls that share the most distinctive words with `text` (at least `min_shared`).
  Calls sharing more of the `prefer` words (the check id's own words) rank first; they are not required."""
  want = distinctive(text)
  if index is None:
    index = call_index(calls)
  pref = set(prefer or ())
  hits = []
  for i, words in index:
    shared = [w for w in want if w in words]
    if len(shared) < min_shared:
      continue
    own = sum(1 for w in shared if w in pref)
    hits.append(((-own, -len(shared), num(i)), i, shared))
  hits.sort(key=lambda h: h[0])
  return [{"i": i, "words": shared[:8]} for _, i, shared in hits[:limit]]


def with_related(grader, calls):
  """A copy of a grader view where each lost rubric item gains `related`, and each package scenario gains
  `failed_related` {check id: [{i, words}]}. The cached grader is never changed."""
  if not isinstance(grader, dict) or not calls:
    return grader
  index = call_index(calls)
  g = dict(grader)
  if g.get("kind") == "rubric":
    g["items"] = [dict(x, related=related_calls(x.get("criterion"), index=index)) if num(x.get("lost")) > 0 else dict(x)
                  for x in g.get("items") or []]
  elif g.get("kind") == "package":
    scen = []
    for s in g.get("scenarios") or []:
      other = " ".join([str(s.get("id") or "")] + [str(u) for u in s.get("unregistered") or []])
      rel = {}
      for check in s.get("failed") or []:
        # contract: the words of the check id (split on "_") plus the scenario's other text, same >= 2 shared-word rule;
        # an id whose words are all short ("F4_PIER_BASE") can still link through the scenario text
        own = distinctive(str(check))
        rel[str(check)] = related_calls(" ".join(own) + " " + other, index=index, prefer=own)
      scen.append(dict(s, failed_related=rel))
    g["scenarios"] = scen
  return g


# ---------- live runs ----------
THOUGHT_MAX = 240


def match_run_ids(results, traces, match_sec):
  """{label: run id}: each log takes the results run of the same task and harness that started nearest, within
  match_sec, and not taken by an earlier log (logs in the given order). The rule of server.build_all_runs."""
  taken, out = set(), {}
  for t in traces:
    best, gap = None, match_sec + 1
    for r in results:
      if r.get("task") != t.get("task") or r.get("harness") != t.get("harness") or r.get("id") in taken \
          or r.get("t0") is None:
        continue
      g = abs(r["t0"] - (t.get("t0") or 0))
      if g < gap:
        best, gap = r, g
    if best is not None:
      taken.add(best["id"])
      out[t["label"]] = best["id"]
    else:
      out[t["label"]] = f"{t.get('task')}/log:{t['label']}"
  return out


def clip(text, cap):
  text = str(text or "").strip()
  return text if len(text) <= cap else text[:cap - 1] + "…"


def live_run(trace, run_id, now):
  """One LiveRun from an API trace (server.build_api_trace's dict) at time `now` (epoch seconds)."""
  calls = [c for c in trace.get("calls") or [] if not c.get("judge")]
  last = calls[-1] if calls else None
  t0 = trace.get("t0") or 0
  last_tool = last_thought = None
  for c in reversed(calls):
    if last_tool is None and c.get("tools"):
      x = c["tools"][-1]
      last_tool = {"name": x.get("name"), "brief": x.get("brief")}
    if last_thought is None and str(c.get("thoughts") or "").strip():
      last_thought = clip(c["thoughts"], THOUGHT_MAX)
    if last_tool is not None and last_thought is not None:
      break
  end = t0 + num(last.get("at")) + num(last.get("secs")) if last and t0 else None
  return {"id": run_id, "label": trace.get("label"), "task": trace.get("task"), "harness": trace.get("harness"),
          "variant": trace.get("variant") or None, "started": trace.get("started") or None,
          "minutes": round((now - t0) / 60, 1) if t0 else None, "usd": trace.get("usd"), "cap": trace.get("cap"),
          "calls": trace.get("model_calls"), "current_call_i": last.get("i") if last else None,
          "last_call_ago_s": max(0, int(round(now - end))) if end else None,
          "last_tool": last_tool, "last_thought": last_thought, "errors": trace.get("errors")}


# ---------- step-level classification & row tags ----------
KIND_LABEL_VI = {
    "read": "Đọc",
    "run": "Chạy lệnh",
    "write": "Ghi/Sửa",
    "calc": "Tính toán",
    "other": "Khác",
}
THOUGHT_BOLD_RE = re.compile(r"^\*\*([^*]{3,100})\*\*$")
SKILL_NAME_RE = re.compile(r"^[a-zA-Z0-9._-]+$")


def extract_thought_title(thoughts):
  """First short heading or opening line of a model's reasoning block."""
  for raw in str(thoughts or "").splitlines():
    line = raw.strip()
    if not line:
      continue
    m = THOUGHT_BOLD_RE.match(line)
    if m:
      return clip(m.group(1).strip(), 92)
    if line.startswith("#"):
      return clip(line.lstrip("#").strip(), 92)
    return clip(line, 92)
  return ""


def _skill_name_of_tool(tool):
  """Extract skill name from a skill_view tool call entry."""
  if (tool or {}).get("name") != "skill_view":
    return None
  brief = str(tool.get("brief") or "").strip()
  if brief and SKILL_NAME_RE.match(brief):
    return brief
  m = re.search(r'"name"\s*:\s*"([^"]+)"', brief)
  return m.group(1) if m else (brief.split()[0] if brief else None)


def summarize_step_action(tools, text="", judge=False):
  """Concise Vietnamese one-liner describing what the agent did in this call."""
  if judge:
    return "Gọi model thẩm định (judge)"
  if not tools:
    if str(text or "").strip():
      return "Trả lời tổng hợp: " + clip(str(text).splitlines()[0], 72)
    return "Không gọi tool"
  counts = {}
  order = []
  for t in tools:
    nm = str(t.get("name") or "tool")
    if nm not in counts:
      order.append(nm)
    counts[nm] = counts.get(nm, 0) + 1
  parts = [f"{nm} ×{counts[nm]}" if counts[nm] > 1 else nm for nm in order[:4]]
  if len(order) > 4:
    parts.append(f"+{len(order) - 4} tool")
  return ", ".join(parts)


def related_losses_by_call(grader):
  """Map call index i -> list of {label, detail, words} from grader with_related annotations."""
  out = {}
  if not isinstance(grader, dict):
    return out
  kind = grader.get("kind")
  if kind == "rubric":
    for item in grader.get("items") or []:
      if num(item.get("lost")) <= 0:
        continue
      for rel in item.get("related") or []:
        ci = rel.get("i") if isinstance(rel, dict) else rel
        if ci is None:
          continue
        words = rel.get("words") if isinstance(rel, dict) else []
        out.setdefault(ci, []).append({
            "label": f"Tiêu chí #{item.get('i')} (−{round(num(item.get('lost')), 1)})",
            "detail": clip(item.get("criterion") or item.get("reason") or "", 140),
            "words": list(words or []),
        })
  elif kind == "package":
    for sc in grader.get("scenarios") or []:
      sid = sc.get("id") or ""
      fr = sc.get("failed_related") or {}
      for check_id, rels in fr.items():
        for rel in rels or []:
          ci = rel.get("i") if isinstance(rel, dict) else rel
          if ci is None:
            continue
          words = rel.get("words") if isinstance(rel, dict) else []
          out.setdefault(ci, []).append({
              "label": f"{sid}: {check_id}",
              "detail": f"Kịch bản {sid} trượt phép kiểm {check_id}",
              "words": list(words or []),
          })
  return out


def annotate_steps(calls, bottlenecks=None, grader=None):
  """Return (annotated_calls, summary) with per-step row tags, thought title, action summary and verdict.
  Pure function: never mutates the input calls list or dicts."""
  if not calls:
    return [], {"total": 0, "ok": 0, "warn": 0, "issue": 0, "with_skill": 0, "with_tool_error": 0, "with_loss_link": 0}
  bn = bottlenecks or {}
  raw_markers = bn.get("markers") or []
  marker_kinds = {}
  if isinstance(raw_markers, dict):
    for k, vals in raw_markers.items():
      marker_kinds[str(k)] = list(vals or [])
  elif isinstance(raw_markers, list):
    for m in raw_markers:
      if isinstance(m, dict) and m.get("i") is not None:
        marker_kinds.setdefault(str(m.get("i")), []).append(str(m.get("kind") or ""))
  slow_map = {x.get("i"): x.get("secs") for x in bn.get("slowest") or []}
  cost_map = {x.get("i"): x.get("usd") for x in bn.get("costliest") or []}
  miss_map = {x.get("i"): x for x in bn.get("cache_misses") or []}
  streak_map = {}
  for st in bn.get("streaks") or []:
    for ci in range(int(st.get("from_i") or 0), int(st.get("to_i") or 0) + 1):
      streak_map[ci] = st
  losses_map = related_losses_by_call(grader)

  annotated = []
  counts = {"total": 0, "ok": 0, "warn": 0, "issue": 0, "with_skill": 0, "with_tool_error": 0, "with_loss_link": 0}

  for c in calls:
    ci = c.get("i")
    tools = list(c.get("tools") or [])
    mtags = list(marker_kinds.get(str(ci)) or [])
    skills_touched = []
    for t in tools:
      sn = _skill_name_of_tool(t)
      if sn and sn not in skills_touched:
        skills_touched.append(sn)
    failed_tools = [t for t in tools if t.get("failed")]
    rel_losses = losses_map.get(ci) or []

    # Build row tags
    row_tags = []
    seen_tags = set()

    def add_tag(tid, label, tone="default"):
      if tid in seen_tags:
        return
      seen_tags.add(tid)
      row_tags.append({"id": tid, "label": label, "tone": tone})

    if c.get("judge"):
      add_tag("judge", "Judge", "mono")
    if skills_touched:
      add_tag("skill", f"Skill: {', '.join(skills_touched[:2])}", "primary")
    kind_counts = {}
    for t in tools:
      k = t.get("kind") or "other"
      kind_counts[k] = kind_counts.get(k, 0) + 1
    for k in ("read", "run", "write", "calc", "other"):
      if kind_counts.get(k):
        lbl = KIND_LABEL_VI.get(k, k)
        add_tag(f"kind-{k}", f"{lbl} ×{kind_counts[k]}" if kind_counts[k] > 1 else lbl, "outline")
    if not tools and str(c.get("text") or "").strip():
      add_tag("reply", "Trả lời", "outline")

    # Determine verdict & diagnostic reasons strictly from observed trace + grader evidence
    issues = []
    warns = []
    http_status = c.get("status")
    if c.get("blocked"):
      issues.append("Lời gọi bị proxy chặn (vượt trần ngân sách hoặc bộ lọc).")
      add_tag("blocked", "Bị chặn", "bad")
    if (isinstance(http_status, int) and http_status >= 400) or c.get("error"):
      code_txt = f"HTTP {http_status}" if http_status else "Lỗi gọi model"
      issues.append(f"{code_txt}: {clip(c.get('error') or 'lời gọi model thất bại', 120)}")
      add_tag("http-err", code_txt, "bad")
    if failed_tools:
      names = ", ".join(dict.fromkeys(str(t.get("name")) for t in failed_tools))
      issues.append(f"{len(failed_tools)} tool trả lỗi ở bước này ({names}).")
      add_tag("tool-err", f"Lỗi tool ×{len(failed_tools)}", "bad")
    if rel_losses:
      lbls = ", ".join(x["label"] for x in rel_losses[:2])
      warns.append(f"Trùng từ khóa với mục mất điểm ({lbls}) — cần đối chiếu trực tiếp.")
      add_tag("loss-link", f"Liên quan mất điểm ({len(rel_losses)})", "warn")
    if "slow" in mtags or ci in slow_map:
      warns.append(f"Nằm trong nhóm bước chậm nhất ({round(num(c.get('secs')), 1)}s).")
      add_tag("slow", "Chậm", "warn")
    if "costly" in mtags or "cost" in mtags or ci in cost_map:
      warns.append(f"Chi phí bước này cao (${round(num(c.get('usd')), 2)}).")
      add_tag("costly", "Tốn tiền", "warn")
    if "cache_miss" in mtags or "cache" in mtags or ci in miss_map:
      warns.append("Tỉ lệ cache prompt thấp ở bước này (đọc lại nhiều ngữ cảnh).")
      add_tag("cache-miss", "Mất cache", "warn")
    if "streak" in mtags or ci in streak_map:
      st = streak_map.get(ci)
      if st:
        span = f"trong bước #{st.get('from_i')}" if st.get("from_i") == st.get("to_i") else f"qua bước #{st.get('from_i')}–#{st.get('to_i')}"
        warns.append(f"Gọi {st.get('name')} liên tiếp {st.get('count')} lần {span}.")
      add_tag("streak", "Lặp tool", "warn")

    if issues:
      verdict = {"status": "issue", "label": "Có vấn đề", "reasons": issues + warns}
    elif warns:
      verdict = {"status": "warn", "label": "Cần chú ý", "reasons": warns}
    else:
      ok_reason = (
          f"HTTP {http_status or 200}, chạy sạch {len(tools)} tool không lỗi."
          if tools else f"HTTP {http_status or 200}, phản hồi sạch không lỗi."
      )
      verdict = {"status": "ok", "label": "Đúng", "reasons": [ok_reason]}

    counts["total"] += 1
    counts[verdict["status"]] += 1
    if skills_touched:
      counts["with_skill"] += 1
    if failed_tools:
      counts["with_tool_error"] += 1
    if rel_losses:
      counts["with_loss_link"] += 1

    item = dict(c)
    item.update({
        "thought_title": extract_thought_title(c.get("thoughts")),
        "action_summary": summarize_step_action(tools, c.get("text"), bool(c.get("judge"))),
        "skills_touched": skills_touched,
        "tool_error_count": len(failed_tools),
        "related_losses": rel_losses,
        "row_tags": row_tags,
        "verdict": verdict,
    })
    annotated.append(item)

  return annotated, counts


# ---------- task bundle listing, safe resolver & rich file preview (Quick View / Quick Location) ----------
BUNDLE_MAX_FILES = 300
BUNDLE_TEXT_CAP = 24000
BUNDLE_CSV_ROWS, BUNDLE_CSV_COLS = 80, 20
XLSX_SHEETS_DETAIL = 15
XLSX_ROWS_MAX, XLSX_COLS_MAX = 80, 20
XLSX_SHEET_XML_CAP = 10 * 1024 * 1024
DOCX_DETAIL_CHARS = 24000
EML_BODY_CAP = 24000
PREVIEWABLE_KINDS = {"pdf", "image", "xlsx", "docx", "eml", "text", "zip"}
SOURCE_URL_RE = re.compile(r"^\|\s*Link gốc\s*\|\s*(https?://[^\s|]+)\s*\|", re.MULTILINE)
CELL_COL_RE = re.compile(r"^([A-Z]+)")


def parse_source_url(info_text):
  m = SOURCE_URL_RE.search(nfc(info_text or ""))
  return m.group(1).strip() if m else None


def win_path_of(p):
  """Convert a WSL /mnt/<drive>/... path to Windows <DRIVE>:\\... path; keep native paths normalized."""
  s = str(p or "")
  m = re.match(r"^/mnt/([a-zA-Z])/(.*)$", s)
  if m:
    return f"{m.group(1).upper()}:\\" + m.group(2).replace("/", "\\")
  if re.match(r"^[a-zA-Z]:[\\/]", s):
    return s.replace("/", "\\")
  return s


def resolve_task_file(hack_dir, task, rel_path):
  """Safely resolve `rel_path` strictly inside docs/tasks/de/<field>/<task>/. Returns abs path or None."""
  files = find_task_files(hack_dir, task)
  if not files:
    return None
  root = os.path.realpath(files["folder"])
  rel = str(rel_path or "").strip()
  if not rel or rel.startswith(("/", "\\")) or "\\" in rel:
    return None
  parts = [seg for seg in rel.split("/") if seg]
  if not parts or any(seg in (".", "..") for seg in parts):
    return None
  cand = os.path.join(root, *parts)
  try:
    st = os.lstat(cand)
  except OSError:
    return None
  if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
    return None
  real = os.path.realpath(cand)
  if not (real == root or real.startswith(root + os.sep)):
    return None
  return real


def list_task_bundle(hack_dir, task, max_files=BUNDLE_MAX_FILES):
  """Complete spec + input files bundle for one PLE task (DE-BAI.md, THONG-TIN.md, ho-so/**/*)."""
  files = find_task_files(hack_dir, task)
  if not files:
    return None
  folder = files["folder"]
  field = files["field"]
  info_text = read_capped(files["info"]) or ""
  de_text = read_capped(files["de"]) or ""
  ctx = build_task_context(de_text, info_text, files["source"], cap=24000)

  entries = []
  total_bytes = 0
  by_kind = {}
  subfolders = set()

  def walk_dir(cur, rel_prefix=""):
    nonlocal total_bytes
    try:
      names = sorted(os.listdir(cur))
    except OSError:
      return
    for name in names:
      if name.startswith("."):
        continue
      full = os.path.join(cur, name)
      try:
        st = os.lstat(full)
      except OSError:
        continue
      if stat.S_ISLNK(st.st_mode):
        continue
      rel = f"{rel_prefix}/{name}" if rel_prefix else name
      if stat.S_ISDIR(st.st_mode):
        walk_dir(full, rel)
      elif stat.S_ISREG(st.st_mode):
        kind = file_kind(name)
        sz = st.st_size
        total_bytes += sz
        by_kind[kind] = by_kind.get(kind, 0) + 1
        parent = rel_prefix or ""
        if parent:
          subfolders.add(parent)
        entries.append({
            "path": clean_name(rel),
            "name": clean_name(name),
            "folder": clean_name(parent),
            "size": sz,
            "ext": ext_of(name),
            "kind": kind,
            "previewable": kind in PREVIEWABLE_KINDS,
        })

  walk_dir(folder)

  # Sort: DE-BAI.md, THONG-TIN.md first, then ho-so files alphabetically by path
  def sort_key(it):
    if it["path"] == "DE-BAI.md":
      return (0, "")
    if it["path"] == "THONG-TIN.md":
      return (1, "")
    return (2, it["path"].lower())

  entries.sort(key=sort_key)
  total_files = len(entries)
  return {
      "task": task,
      "field": field,
      "folder_rel": f"docs/tasks/de/{field}/{task}",
      "folder_win": win_path_of(os.path.abspath(folder)),
      "folder_wsl": folder if folder.startswith("/") else None,
      "source_url": parse_source_url(info_text),
      "context": ctx,
      "total_files": total_files,
      "listed": min(total_files, max_files),
      "truncated": total_files > max_files,
      "total_bytes": total_bytes,
      "by_kind": by_kind,
      "folders": sorted(subfolders),
      "files": entries[:max_files],
  }


def _col_index(cell_ref):
  """'A1' -> 0, 'B5' -> 1, 'AA2' -> 26."""
  m = CELL_COL_RE.match(cell_ref or "")
  if not m:
    return None
  idx = 0
  for ch in m.group(1):
    idx = idx * 26 + (ord(ch) - ord("A") + 1)
  return idx - 1


def _xlsx_shared_strings(z):
  try:
    info = z.getinfo("xl/sharedStrings.xml")
  except KeyError:
    return []
  data = read_member(z, info, XLSX_SHEET_XML_CAP)
  if data is None:
    return []
  try:
    root = ET.fromstring(data)
  except ET.ParseError:
    return []
  out = []
  for si in root:
    if si.tag == "si" or si.tag.endswith("}si"):
      parts = [el.text for el in si.iter() if (el.tag == "t" or el.tag.endswith("}t")) and el.text]
      out.append("".join(parts))
  return out


def _xlsx_sheet_targets(z):
  """[(sheet_name, zip_member_path)] from workbook.xml and workbook.xml.rels."""
  try:
    wb_data = read_member(z, z.getinfo("xl/workbook.xml"), WORKBOOK_CAP)
  except KeyError:
    return []
  if wb_data is None:
    return []
  rels_map = {}
  try:
    rels_data = read_member(z, z.getinfo("xl/_rels/workbook.xml.rels"), WORKBOOK_CAP)
    if rels_data:
      rroot = ET.fromstring(rels_data)
      for el in rroot.iter():
        if el.tag == "Relationship" or el.tag.endswith("}Relationship"):
          rid, tgt = el.get("Id"), el.get("Target")
          if rid and tgt:
            tgt = tgt.lstrip("/")
            if not tgt.startswith("xl/"):
              tgt = "xl/" + tgt
            rels_map[rid] = tgt
  except (KeyError, ET.ParseError):
    pass
  try:
    wroot = ET.fromstring(wb_data)
  except ET.ParseError:
    return []
  sheets = []
  idx = 0
  for el in wroot.iter():
    if el.tag == "sheet" or el.tag.endswith("}sheet"):
      idx += 1
      name = el.get("name") or f"Sheet{idx}"
      rid = None
      for k, v in el.attrib.items():
        if k.endswith("}id") or k == "r:id":
          rid = v
          break
      target = rels_map.get(rid) if rid else f"xl/worksheets/sheet{idx}.xml"
      sheets.append((name, target))
  return sheets


def xlsx_detail_preview(z):
  """Read sheet names and up to XLSX_ROWS_MAX × XLSX_COLS_MAX cells per sheet using stdlib only."""
  targets = _xlsx_sheet_targets(z)
  if not targets:
    return dict(NONE)
  sst = _xlsx_shared_strings(z)
  sheets_out = []
  for name, member in targets[:XLSX_SHEETS_DETAIL]:
    rows_out = []
    truncated = False
    total_rows = 0
    try:
      info = z.getinfo(member)
    except KeyError:
      sheets_out.append({"name": name, "rows": [], "total_rows": 0, "truncated": False})
      continue
    data = read_member(z, info, XLSX_SHEET_XML_CAP)
    if data is None:
      sheets_out.append({"name": name, "rows": [], "total_rows": 0, "truncated": True})
      continue
    try:
      sroot = ET.fromstring(data)
    except ET.ParseError:
      sheets_out.append({"name": name, "rows": [], "total_rows": 0, "truncated": True})
      continue
    for row_el in sroot.iter():
      if not (row_el.tag == "row" or row_el.tag.endswith("}row")):
        continue
      total_rows += 1
      if len(rows_out) >= XLSX_ROWS_MAX:
        truncated = True
        continue
      cells = {}
      max_c = -1
      for c_el in row_el:
        if not (c_el.tag == "c" or c_el.tag.endswith("}c")):
          continue
        ci = _col_index(c_el.get("r"))
        if ci is None:
          ci = max_c + 1
        if ci >= XLSX_COLS_MAX:
          truncated = True
          continue
        ctype = c_el.get("t") or ""
        val = ""
        if ctype == "inlineStr":
          val = "".join(el.text for el in c_el.iter() if (el.tag == "t" or el.tag.endswith("}t")) and el.text)
        else:
          v_el = next((ch for ch in c_el if ch.tag == "v" or ch.tag.endswith("}v")), None)
          if v_el is not None and v_el.text is not None:
            raw_v = v_el.text
            if ctype == "s":
              try:
                val = sst[int(raw_v)]
              except (ValueError, IndexError):
                val = raw_v
            elif ctype == "b":
              val = "TRUE" if raw_v == "1" else "FALSE"
            else:
              val = raw_v
        if val != "":
          cells[ci] = val
          if ci > max_c:
            max_c = ci
      if max_c >= 0:
        rows_out.append([cells.get(k, "") for k in range(max_c + 1)])
    sheets_out.append({"name": name, "rows": rows_out, "total_rows": total_rows, "truncated": truncated})
  return {
      "type": "xlsx-sheets",
      "sheets": sheets_out,
      "total_sheets": len(targets),
      "truncated": len(targets) > XLSX_SHEETS_DETAIL,
  }


def docx_detail_preview(z):
  """Rich plain text + table rows of word/document.xml (up to DOCX_DETAIL_CHARS)."""
  try:
    info = z.getinfo("word/document.xml")
  except KeyError:
    return dict(NONE)
  data = read_member(z, info, DOCX_XML_CAP)
  if data is None:
    return dict(NONE)
  try:
    root = ET.fromstring(data)
  except ET.ParseError:
    return dict(NONE)
  body = root.find(W_NS + "body")
  if body is None:
    return docx_preview(z)

  def para_text(p_el):
    parts = []
    for el in p_el.iter():
      if el.tag == W_NS + "t" and el.text:
        parts.append(el.text)
      elif el.tag == W_NS + "tab":
        parts.append("\t")
      elif el.tag in (W_NS + "br", W_NS + "cr"):
        parts.append("\n")
    return "".join(parts).strip()

  lines, size, truncated = [], 0, False
  for child in body:
    if child.tag == W_NS + "p":
      t = para_text(child)
      if t:
        lines.append(t)
        size += len(t) + 1
    elif child.tag == W_NS + "tbl":
      for tr in child.findall(W_NS + "tr"):
        row_cells = []
        for tc in tr.findall(W_NS + "tc"):
          cell_txt = " ".join(x for x in (para_text(p) for p in tc.findall(W_NS + "p")) if x)
          row_cells.append(cell_txt)
        if any(row_cells):
          row_line = " | ".join(row_cells)
          lines.append("| " + row_line + " |")
          size += len(row_line) + 5
          if size > DOCX_DETAIL_CHARS:
            truncated = True
            break
    if size > DOCX_DETAIL_CHARS:
      truncated = True
      break
  text = "\n".join(lines)
  if len(text) > DOCX_DETAIL_CHARS:
    text, truncated = text[:DOCX_DETAIL_CHARS], True
  return {"type": "docx-text", "text": text, "truncated": truncated}


def eml_preview(abs_path):
  """Headers, plain-text body (falling back to stripped HTML) and attachment list of an .eml file."""
  try:
    with open(abs_path, "rb") as f:
      msg = email.parser.BytesParser(policy=email.policy.default).parse(f)
  except Exception:  # noqa: BLE001
    return dict(NONE)
  headers = {
      "from": str(msg.get("From") or ""),
      "to": str(msg.get("To") or ""),
      "cc": str(msg.get("Cc") or ""),
      "date": str(msg.get("Date") or ""),
      "subject": str(msg.get("Subject") or ""),
  }
  plain_parts, html_parts, attachments = [], [], []
  if msg.is_multipart():
    for part in msg.walk():
      if part.is_multipart():
        continue
      disp = str(part.get_content_disposition() or "").lower()
      fname = part.get_filename()
      ctype = part.get_content_type()
      payload = part.get_payload(decode=True) or b""
      if disp == "attachment" or fname:
        attachments.append({"name": clean_name(fname or "attachment"), "content_type": ctype, "size": len(payload)})
      elif ctype == "text/plain":
        plain_parts.append(payload.decode(part.get_content_charset() or "utf-8", errors="replace"))
      elif ctype == "text/html":
        html_parts.append(payload.decode(part.get_content_charset() or "utf-8", errors="replace"))
  else:
    payload = msg.get_payload(decode=True) or b""
    text = payload.decode(msg.get_content_charset() or "utf-8", errors="replace")
    if msg.get_content_type() == "text/html":
      html_parts.append(text)
    else:
      plain_parts.append(text)
  body = "\n\n".join(p.strip() for p in plain_parts if p.strip())
  if not body and html_parts:
    raw_html = "\n".join(html_parts)
    body = re.sub(r"<[^>]+>", " ", raw_html)
    body = re.sub(r"[ \t]+", " ", body)
    body = re.sub(r"\n{3,}", "\n\n", body).strip()
  truncated = len(body) > EML_BODY_CAP
  return {
      "type": "eml",
      "headers": headers,
      "body": body[:EML_BODY_CAP],
      "attachments": attachments,
      "truncated": truncated,
  }


def preview_task_file(abs_path, rel_path):
  """Rich read-only preview of any file inside a task's docs/tasks/de/<field>/<task>/ folder."""
  kind = file_kind(rel_path)
  size = os.path.getsize(abs_path)
  if kind == "pdf":
    return {"type": "pdf", "size": size, "truncated": False}
  if kind == "image":
    return {"type": "image", "size": size, "truncated": False}
  if kind == "eml":
    return eml_preview(abs_path)
  if kind == "xlsx":
    try:
      with zipfile.ZipFile(abs_path) as z:
        return xlsx_detail_preview(z)
    except (OSError, zipfile.BadZipFile, ET.ParseError):
      return dict(NONE)
  if kind == "docx":
    try:
      with zipfile.ZipFile(abs_path) as z:
        return docx_detail_preview(z)
    except (OSError, zipfile.BadZipFile, ET.ParseError):
      return dict(NONE)
  if kind == "zip":
    try:
      return zip_preview(abs_path)
    except (OSError, zipfile.BadZipFile):
      return dict(NONE)
  if kind == "text":
    e = ext_of(rel_path)
    try:
      with open(abs_path, "rb") as f:
        data = f.read(BUNDLE_TEXT_CAP + 1)
    except OSError:
      return dict(NONE)
    if e in (".csv", ".tsv"):
      truncated = len(data) > BUNDLE_TEXT_CAP or size > BUNDLE_TEXT_CAP
      text = data[:BUNDLE_TEXT_CAP].decode("utf-8", errors="replace").lstrip("\ufeff")
      body = text[:text.rfind("\n")] if truncated and "\n" in text else text
      try:
        rows, more = [], False
        for row in csv.reader(io.StringIO(body), delimiter="\t" if e == ".tsv" else ","):
          if not row:
            continue
          if len(rows) == BUNDLE_CSV_ROWS:
            more = True
            break
          if len(row) > BUNDLE_CSV_COLS:
            more = True
          rows.append([str(c) for c in row[:BUNDLE_CSV_COLS]])
        return {"type": "csv", "rows": rows, "truncated": truncated or more}
      except csv.Error:
        pass
    return text_preview(rel_path, data, BUNDLE_TEXT_CAP, size)
  return {"type": "binary", "size": size, "truncated": False,
          "note": "Tệp nhị phân — bấm Mở thư mục (Explorer) hoặc Tải về để xem bằng ứng dụng chuyên dụng."}


# ---------- package graders that list their graded items in per_item ----------
# Some graders write metrics.json with a "scenarios" dict; others write "per_item" (a dict id -> item,
# or a list of items with an "item" key), with the hard gate per item in "G" and the checks as a "failed" list or as a
# "families" dict ({name: bool} or {name: {ok, tag}}). Some put all of it inside grade.json (metrics + artifacts).

def _n(v):
  return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def item_fails(item):
  """(every failed check, the ones the grader tags hard) of one graded item."""
  failed = [str(x) for x in (item.get("failed") or []) if x is not None]
  hard = []
  fam = item.get("families")
  if isinstance(fam, dict):
    for name, f in fam.items():
      ok, tag = (f.get("ok"), str(f.get("tag") or "")) if isinstance(f, dict) else (f, "")
      if ok is False:
        if name not in failed:
          failed.append(name)
        if tag == "hard":
          hard.append(name)
  return failed, hard


def per_item_pairs(per_item):
  if isinstance(per_item, dict):
    return [(str(k), v) for k, v in per_item.items() if isinstance(v, dict)]
  if isinstance(per_item, list):
    return [(str(x.get("item") or x.get("id") or i + 1), x) for i, x in enumerate(per_item) if isinstance(x, dict)]
  return []


def package_from_items(metrics, per_item, paper=None, reward=None):
  """The 'package' grader summary (same shape the scenarios reader gives) for a per_item grader."""
  paper = paper if isinstance(paper, dict) else {}
  scen = []
  for sid, s in per_item_pairs(per_item):
    failed, hard = item_fails(s)
    p, score, g = _n(s.get("p")), _n(s.get("score")), s.get("G")
    part_p = 0.4 * p if p is not None else None
    scen.append({"id": sid, "p": p, "failed": failed, "hard_failed": hard,
                 "unregistered": [str(x) for x in (s.get("register_missing") or s.get("unregistered") or [])],
                 "hard_ok": None if g is None else bool(g), "part_p": part_p,
                 "part_o": (score - part_p) if score is not None and part_p is not None else None, "score": score})
  mean_p = _n(metrics.get("mean_p"))
  hard_rate = _n(metrics.get("hard_pass_rate", metrics.get("hard_rate")))
  o_raw = _n(metrics.get("objective_raw"))
  if o_raw is None:  # a package-wide O' repeated on the items (an item that failed may carry its own)
    vals = [round(_n(s.get("O_prime")), 6) for _, s in per_item_pairs(per_item) if _n(s.get("O_prime")) is not None]
    top = max(set(vals), key=vals.count) if vals else None
    o_raw = top if top is not None and vals.count(top) * 2 > len(vals) else _n(metrics.get("mean_objective_prime"))
  rebuilt = 0.4 * mean_p + 0.6 * hard_rate * o_raw if None not in (mean_p, hard_rate, o_raw) else None
  if reward is None:
    reward = _n(paper.get("reward"))
  missing = metrics.get("register_missing_hard")
  reg = {"rows_filed": _n(metrics.get("register_rows_filed", metrics.get("register_rows", metrics.get("register_found")))),
         "wrong_rows": _n(metrics.get("register_wrong_rows", metrics.get("register_bad_rows"))),
         "recall_hard": _n(metrics.get("register_recall_hard")), "recall_all": _n(metrics.get("register_recall_all")),
         "precision": _n(metrics.get("register_precision")),
         "missing_hard": len(missing) if isinstance(missing, list) else None}
  fam = metrics.get("families_satisfied")
  short = sorted(([str(k), v] for k, v in fam.items() if _n(v) is not None and v < 1), key=lambda x: x[1]) \
      if isinstance(fam, dict) else []
  rule = re.sub(r"^final scoring rule:\s*", "", str(paper.get("scoring") or ""))
  return {"kind": "package", "shape": "items", "rule": rule, "note": str(paper.get("note") or ""),
          "gate": "by_item", "clean_scenarios": sum(1 for s in scen if not s["failed"]),
          "reward": reward, "grader_reward": _n(paper.get("grader_reward", metrics.get("combined_score"))),
          "mean_p": mean_p, "hard_rate": hard_rate, "objective_raw": o_raw,
          "feasible_all": None, "scenarios": scen, "rebuilt": rebuilt,
          "rebuilt_ok": rebuilt is not None and reward is not None and abs(rebuilt - reward) < 0.002,
          "register": {k: v for k, v in reg.items() if v is not None}, "matched": 0,
          "missing_families": [], "short_families": [{"name": k, "frac": v} for k, v in short], "facts": []}


def grader_failure(metrics, paper=None):
  """{"kind": "failed", …} when the grader did not grade the submission (exec_status ERR_…), else None."""
  if not isinstance(metrics, dict):
    return None
  status = str(metrics.get("exec_status") or "")
  if not status.startswith("ERR"):
    return None
  paper = paper if isinstance(paper, dict) else {}
  return {"kind": "failed", "exec_status": status, "note": str(paper.get("note") or ""),
          "reward": _n(paper.get("reward", metrics.get("combined_score")))}


EXEC_STATUS_VI = {"ERR_NO_SUBMISSION": "không có tệp nộp"}


# ---------- what went wrong with the machine side of a run (not the engineering) ----------
ANSI = re.compile(r"\x1b\[[0-9;]*m")
GATEWAY_ERROR = re.compile(r"^\d\d:\d\d:\d\d - LiteLLM Proxy:ERROR", re.M)
GATEWAY_ACCESS = re.compile(r'"POST (/v1[^ ?"]*)[^"]*HTTP/1\.1" (\d{3})')


def is_side_call(row):
  """A model call a tool or the context compressor made through the OpenAI-style route, not the main agent loop."""
  return "chat/completions" in str(row.get("path") or "")


def usd2(v):
  return f"{v:.2f}".replace(".", ",") + " USD"


def gateway_counts(text):
  """Timeouts, 429s and answered side calls in a LiteLLM log."""
  text = ANSI.sub("", text or "")
  timeouts = rate = 0
  for line in text.splitlines():
    if not GATEWAY_ERROR.match(line):
      continue
    if "Timeout passed" in line:
      timeouts += 1
    elif "RateLimitError" in line or "RESOURCE_EXHAUSTED" in line:
      rate += 1
  side_ok = sum(1 for m in GATEWAY_ACCESS.finditer(text) if "chat" in m.group(1) and m.group(2) == "200")
  return {"timeouts": timeouts, "rate_limited": rate, "side_ok": side_ok}


def run_incidents(rows, proxy_text="", gateway_text="", state=None, status="", exec_status="", has_log=True):
  """Machine-side problems of one run, worst first: [{kind, level, title, detail, evidence}]. rows are the raw records
  of calls.jsonl; proxy_text and gateway_text the proxy.log and litellm-4100.log of the same log folder."""
  out = []
  state = state if isinstance(state, dict) else {}
  if exec_status:
    what = EXEC_STATUS_VI.get(exec_status, "bộ chấm không chấm được bài nộp")
    out.append({"kind": "no_submission", "level": "bad", "title": what[:1].upper() + what[1:],
                "detail": f"Bộ chấm ghi {exec_status}: điểm 0, không có điểm từng phần.",
                "evidence": "grader/metrics.json"})
  if re.search(r"CancelledError|KeyboardInterrupt|SIGINT|SIGTERM", status or ""):
    out.append({"kind": "interrupted", "level": "bad", "title": "Lượt bị ngắt giữa chừng",
                "detail": f"Trạng thái \u201c{status}\u201d: lượt không chạy hết nên không có điểm thật.",
                "evidence": "summary.json"})
  if not has_log:
    return out
  rows = [r for r in rows or [] if isinstance(r, dict)]
  real = [r for r in rows if not r.get("blocked") and not r.get("judge")]
  spent, cap = _n(state.get("spent_usd")), _n(state.get("cap_usd"))
  blocked = sum(1 for r in rows if r.get("blocked"))
  if blocked:
    out.append({"kind": "cap_hit", "level": "bad", "title": "Hết trần tiền",
                "detail": f"Đã tiêu {usd2(spent or 0)} trên trần {usd2(cap or 0)}; {blocked} lần gọi model bị proxy chặn, "
                          "model không được trả lời từ đó.", "evidence": "state.json, calls.jsonl"})
  elif spent is not None and cap:
    left = cap - spent
    if left <= 0:
      out.append({"kind": "cap_hit", "level": "warn", "title": "Chạm trần tiền",
                  "detail": f"Đã tiêu {usd2(spent)} trên trần {usd2(cap)}, xong đúng lúc chạm trần (0 lần bị chặn).",
                  "evidence": "state.json"})
    elif left < max(0.5, 0.03 * cap):
      out.append({"kind": "cap_near", "level": "warn", "title": "Sát trần tiền",
                  "detail": f"Còn {usd2(left)} dưới trần {usd2(cap)}: thêm một lần gọi lớn là bị chặn.",
                  "evidence": "state.json"})
  hung = (proxy_text or "").count("TimeoutError: timed out")
  if hung:
    out.append({"kind": "hung", "level": "bad", "title": f"{hung} yêu cầu không có trả lời",
                "detail": "Proxy đếm tiền chờ cổng model quá hạn rồi bỏ. Các yêu cầu này không có trong sổ tiền "
                          "(calls.jsonl); chưa biết Vertex có tính tiền chúng hay không.", "evidence": "proxy.log"})
  errs = [r for r in real if r.get("error") or (_n(r.get("status")) or 200) >= 400]
  if errs:
    parts = []
    for r in errs[:3]:
      why = str(r.get("error") or f"HTTP {r.get('status')}")[:80]
      parts.append(f"#{r.get('i')}: {why}" + (f" sau {round(_n(r.get('secs')) or 0)} giây" if _n(r.get("secs")) else ""))
    out.append({"kind": "call_error", "level": "warn", "title": f"{len(errs)} lời gọi model lỗi",
                "detail": "; ".join(parts) + ("…" if len(errs) > 3 else "") + ".", "evidence": "calls.jsonl"})
  side = [r for r in real if is_side_call(r)]
  seen, dup_n, dup_usd, dup_q = {}, 0, 0.0, set()
  for r in side:
    key = json.dumps(r.get("sent"), sort_keys=True, ensure_ascii=False)
    if key in seen:
      dup_n += 1
      dup_usd += _n(r.get("usd")) or 0
      dup_q.add(key)
    seen[key] = True
  if dup_n:
    out.append({"kind": "duplicate_side", "level": "warn",
                "title": f"{len(dup_q)} câu hỏi phụ được trả lời nhiều lần",
                "detail": f"{dup_n} câu trả lời thừa, {usd2(dup_usd)}: cùng một nội dung gửi qua tuyến phụ "
                          "(xem ảnh, nén ngữ cảnh) được trả lời hơn một lần, thường do tool gửi bản sao khi chờ lâu.",
                "evidence": "calls.jsonl"})
  total = sum(_n(r.get("usd")) or 0 for r in real)
  side_usd = sum(_n(r.get("usd")) or 0 for r in side)
  if len(side) >= 3 and total > 0 and side_usd / total >= 0.5:
    main = [r for r in real if not is_side_call(r)]
    out.append({"kind": "side_cost", "level": "warn", "title": f"Lời gọi phụ chiếm {round(100 * side_usd / total)}% tiền",
                "detail": f"{len(side)} lời gọi phụ (tool tự gọi model: xem ảnh, nén ngữ cảnh) tốn {usd2(side_usd)}; "
                          f"vòng chính {len(main)} lời gọi tốn {usd2(total - side_usd)}.", "evidence": "calls.jsonl"})
  if gateway_text:
    g = gateway_counts(gateway_text)
    extra = max(0, g["side_ok"] - sum(1 for r in side if _n(r.get("status")) == 200))
    if g["timeouts"] or g["rate_limited"] or extra:
      bits = [f"{g['timeouts']} lần hết giờ" if g["timeouts"] else "",
              f"{g['rate_limited']} lần bị 429" if g["rate_limited"] else "",
              f"{extra} câu trả lời không có trong sổ" if extra else ""]
      out.append({"kind": "gateway_offbook", "level": "bad",
                  "title": "Cổng model: " + ", ".join(b for b in bits if b),
                  "detail": "LiteLLM (cổng 4100) ghi các yêu cầu này nhưng sổ tiền calls.jsonl không có. Có thể là yêu "
                            "cầu treo của một lượt trước được gửi lại (LiteLLM tự gửi lại 3 lần, mỗi lần chờ 1.800 giây).",
                  "evidence": "litellm-4100.log"})
  order = {"bad": 0, "warn": 1}
  return sorted(out, key=lambda x: order.get(x["level"], 2))
