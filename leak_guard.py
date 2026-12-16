#!/usr/bin/env python3
"""Leak guard: does a text meant for the harness (a skill note, a prompt) carry something of a grader or of one task?

The project rule (hackathon CLAUDE.md, "Luật không được vi phạm"): notes, prompts and tools hold only general knowledge
(formulas, standard constants, methods). Nothing from a grader, an answer, a rubric, or one task's own words may enter
them. This module checks a text against a corpus built from what the machine already has:

  statements   docs/tasks/de/<field>/<task>/DE-BAI.md        the statement each agent got (task id = folder name)
  criteria     <run>/grader/task.json verifiers[].config_input.criteria, any <run>/grader/*.json rubrics[].name
  codes        <run>/grader/metrics.json scenario ids, failed / unregistered check ids, register.*_families

Only the grader folders the caller passes are opened; server.py passes the ones grader_allowed() lets it read. The
corpus stays in memory: a violation quotes the USER's line and the words of it that matched, the rule and the task id,
never the grader text.

Five rules (RULES, in report order):
  grader-path   a mention of grader/, grade.json, metrics.json, paper_score, reward.txt, reward.delivered.txt,
                client_metrics, verifier.log (and the grader's other outputs reward.json, grade.log, test-stdout.txt),
                a tests/ folder, artifacts/ as a path; grader, tests and artifacts also count as the last segment of a
                path written without the final slash ("run-01/grader", "/tests", "copy /artifacts"). The bare words
                ("the grader decides", "the tests were done") pass. A generic "pytest tests/" is flagged on purpose:
                tests/ is where a task's checks live, so a note names the method, not the folder.
  grader-code   a scenario or check code of the corpus as a whole token, case-sensitive ("Z07", "K3_LOAD_MATCH";
                not inside "XZ07" or "K3_LOAD_MATCH_2"); codes shorter than MIN_CODE_LEN or all digits are dropped
                (they would flag every "1" or "F" of a note)
  rubric-quote  7 or more consecutive words (lowercase, punctuation removed) shared with one criterion text; a 7-word
                window that is 70 % or more stopwords does not count
  task-name     a dev task id or a task folder name (/filesystem/<folder> in a statement) as a whole token, with "-"
                and "_" runs equal ("pump_curve_check" and "alpha-pump--blind" are the names "pump-curve-check" and
                "alpha_pump__blind"); a letter or digit next to the name makes it part of a longer word
  task-phrase   8 or more consecutive words that occur in exactly one task statement (a phrase of that one task);
                a phrase two statements share is wording of the contest, not of a task. No stopword limit by default
                (PHRASE_STOP_SHARE = None); set it to 0.7 to use the rubric-quote limit here too if function-word
                phrases ever flood real notes (on 2026-12-15 the 51 notes and both prompts had no hit at all)

Word windows run across line breaks (notes are hard-wrapped), and a hit is reported on every line it touches.
With base_text, a hit on a line that already was in base_text is a warning (new: false) and a hit on an added or
changed line is a violation (new: true); without base_text every hit is a violation. ok = no violations.

Standard library only; pure (no HTTP, no globals read at import). build_corpus pre-indexes every shingle in a dict, so a
scan is one dict lookup per word window: a 30 KB note against 30 statements x 10 KB takes a few tens of ms.
"""
import glob
import json
import os
import re
import unicodedata

RULES = ("grader-path", "grader-code", "rubric-quote", "task-name", "task-phrase")
RULE_VI = {
    "grader-path": "Nhắc tới tệp hay thư mục của bộ chấm",
    "grader-code": "Có mã kịch bản hay mã phép kiểm của bộ chấm",
    "rubric-quote": "Trùng từ 7 từ liền nhau trở lên với một tiêu chí chấm",
    "task-name": "Có tên bài hay tên thư mục riêng của một bài",
    "task-phrase": "Trùng từ 8 từ liền nhau trở lên với đề của đúng một bài",
}
QUOTE_WORDS = 7          # rubric-quote: shortest shared run of words
PHRASE_WORDS = 8         # task-phrase: shortest run of words unique to one statement
STOP_SHARE = 0.7         # a rubric window with this share of stopwords or more does not count
PHRASE_STOP_SHARE = None  # the same limit for task-phrase windows when set (e.g. 0.7); None: every window counts
MIN_CODE_LEN = 3         # grader-code: shorter codes (and all-digit codes) are not indexed
LINE_CAP = 300           # characters of the user's line returned in a hit
FILE_CAP = 20 * 1024 * 1024  # a grader JSON larger than this is not parsed

# English function words, plus the Vietnamese ones a team note uses most (Vietnamese words are split per syllable).
STOPWORDS = frozenset("""
a about above after again against all also am an and any are as at be because been before being below between both
but by can could did do does doing done down during each either else etc even ever every few for from further had has
have having he her here hers herself him himself his how i if in into is it its itself just least less let like may
me might more most much must my myself neither no nor not now of off on once one only onto or other others our ours
ourselves out over own per rather same shall she should since so some such than that the their theirs them themselves
then there these they this those though through thus to too under until up upon us very via was we were what when
where whether which while who whom whose why will with within without would yet you your yours yourself yourselves
s t d ll m re ve
của và là các những một cho với trong không có được để này khi thì từ theo đã sẽ đang ra vào lên xuống nếu thế
mà nhưng hay hoặc cũng vẫn rồi lại nào gì ở bằng như về do vì nên phải đó đây ấy rằng bị tại trên dưới sau trước
""".split())

GRADER_PATH = re.compile(
    r"(?<![A-Za-z0-9_-])grader[/\\]"
    r"|(?<![A-Za-z0-9_-])(?:grade|metrics|reward)\.json\b"
    r"|(?<![A-Za-z0-9_-])paper_score\b"
    r"|(?<![A-Za-z0-9_-])reward(?:\.delivered)?\.txt\b"
    r"|(?<![A-Za-z0-9_-])client_metrics\b"
    r"|(?<![A-Za-z0-9_-])verifier\.log\b"
    r"|(?<![A-Za-z0-9_-])grade\.log\b"
    r"|(?<![A-Za-z0-9_-])test-stdout\.txt\b"
    r"|(?<![A-Za-z0-9_.-])tests[/\\]"
    r"|(?<![A-Za-z0-9_.-])artifacts[/\\]"
    # the last segment of a path written without the final slash: run-01/grader, /tests, build\artifacts
    r"|(?<=[/\\])(?:grader|tests|artifacts)(?![A-Za-z0-9_-])",
    re.I)
NAME_SEP = re.compile(r"[-_]+")
CODE_TOKEN = re.compile(r"[A-Za-z0-9_]+")
PLAIN_CODE = re.compile(r"^[A-Za-z0-9_]+$")
WORD = re.compile(r"[^\W_]+")
# a word of the raw line, with combining marks (a decomposed "ả" is "a" + U+0309, which \w does not match)
RAW_WORD = re.compile(r"(?:[^\W_]|[\u0300-\u036f\u1ab0-\u1aff\u1dc0-\u1dff\u20d0-\u20ff\ufe20-\ufe2f])+")
FS_FOLDER = re.compile(r"/filesystem/([A-Za-z0-9][A-Za-z0-9_.-]*)")
FILE_EXT = re.compile(r"\.[A-Za-z0-9]{1,5}$")
NAME_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")


# ---------- text ----------
def norm(text):
  """NFKC (so a decomposed Vietnamese letter equals the composed one), case folded."""
  return unicodedata.normalize("NFKC", text or "").casefold()


def words(text):
  """The normalised words of a text: lowercase, punctuation and underscores removed, letters with their marks kept."""
  return WORD.findall(norm(text))


def strip_lead_comment(text):
  """The statement without the export's leading <!-- … --> line (it names the task in Vietnamese, not the agent's text)."""
  body = (text or "").lstrip("﻿")
  if body.lstrip().startswith("<!--"):
    end = body.find("-->")
    body = body[end + 3:] if end >= 0 else ""
  return body


def stop_heavy(ws, share):
  return share is not None and sum(1 for w in ws if w in STOPWORDS) >= share * len(ws)


def shingles(ws, n):
  return {" ".join(ws[i:i + n]) for i in range(len(ws) - n + 1)}


def name_key(name):
  """A task name with case folded and every run of "-" or "_" made one "-" (so the spellings of one name meet)."""
  return NAME_SEP.sub("-", str(name or "").strip().lower()).strip("-")


def code_ok(code):
  return len(code) >= MIN_CODE_LEN and not code.isdigit()


def as_list(x):
  """Only a JSON list is walked; any other shape of a grader field counts as empty."""
  return x if isinstance(x, list) else []


# ---------- corpus ----------
def build_corpus(statements, criteria, codes, extra_names=()):
  """statements {task: text}; criteria [{task, text}]; codes [{task, code}]; extra_names [str or {name, task}].

  Returns a plain dict: the indexes scan() uses, and "stats" (statements, criteria, codes, names, grader_runs; the
  caller may set grader_runs). Task names are the statement keys, the /filesystem/<folder> names found in a statement
  (mapped to that task) and extra_names."""
  statements = {str(k): v or "" for k, v in (statements or {}).items()}
  # task-phrase: an 8-word shingle -> the one task whose statement has it, or None when two or more do
  phrase = {}
  for task, text in statements.items():
    for sh in shingles(words(text), PHRASE_WORDS):
      if sh in phrase and phrase[sh] != task:
        phrase[sh] = None
      else:
        phrase[sh] = task
  phrase = {sh: t for sh, t in phrase.items() if t is not None}

  # rubric-quote: a 7-word shingle -> the tasks of the criteria that have it
  quote, crit_seen = {}, set()
  for c in criteria or []:
    task, text = (c.get("task"), c.get("text")) if isinstance(c, dict) else (None, c)
    if not isinstance(text, str) or not text.strip() or (task, text) in crit_seen:
      continue
    crit_seen.add((task, text))
    for sh in shingles(words(text), QUOTE_WORDS):
      quote.setdefault(sh, set()).add(task)

  # grader-code: case-sensitive, whole token
  code_tasks = {}
  for c in codes or []:
    task, code = (c.get("task"), c.get("code")) if isinstance(c, dict) else (None, c)
    code = str(code or "").strip()
    if code_ok(code):
      code_tasks.setdefault(code, set()).add(task)
  plain = {c: t for c, t in code_tasks.items() if PLAIN_CODE.match(c)}
  odd = sorted((c for c in code_tasks if c not in plain), key=len, reverse=True)
  odd_re = (re.compile(r"(?<![A-Za-z0-9_])(?:%s)(?![A-Za-z0-9_])" % "|".join(map(re.escape, odd))) if odd else None)

  # task-name: task ids, folder names, extra names; case-insensitive, "-" and "_" runs equal, whole token (a letter or
  # digit next to it makes a longer word; "-", "_" and punctuation do not), the longest name wins
  names = {}

  def add_name(name, task):
    key = name_key(name)
    if key:
      names.setdefault(key, set()).add(task)
  for task in statements:
    add_name(task, task)
  for task, text in statements.items():
    for m in FS_FOLDER.finditer(text):
      folder = m.group(1).rstrip(".")
      if folder.lower() != "filesystem" and not FILE_EXT.search(folder):
        add_name(folder, task)
  for item in extra_names or ():
    name, task = (item.get("name"), item.get("task")) if isinstance(item, dict) else (item, None)
    add_name(name, task)
  name_re = None
  if names:
    alts = "|".join("[-_]+".join(map(re.escape, k.split("-"))) for k in sorted(names, key=len, reverse=True))
    name_re = re.compile(r"(?<![^\W_])(?:%s)(?![^\W_])" % alts, re.I)

  return {
      "phrase": phrase, "quote": quote, "codes": plain, "odd_codes": {c: code_tasks[c] for c in odd},
      "odd_re": odd_re, "names": names, "name_re": name_re,
      "stats": {"statements": len(statements), "criteria": len(crit_seen), "codes": len(code_tasks),
                "names": len(names), "grader_runs": 0},
  }


def task_of_grader_dir(path):
  """results/<task>/run-…/grader -> <task>."""
  p = os.path.normpath(str(path))
  return os.path.basename(os.path.dirname(os.path.dirname(p)))


def read_json(path):
  try:
    if os.path.getsize(path) > FILE_CAP:
      return None
    with open(path, encoding="utf-8") as f:
      return json.load(f)
  except (OSError, ValueError, RecursionError):
    return None


def _file_items(p, d, task):
  """(criteria, codes, names) of one parsed grader JSON. Fields of an unexpected shape are skipped (as_list): a string
  where a list of codes belongs must not become one code per character."""
  criteria, codes, names = [], [], []
  for v in as_list(d.get("verifiers")):
    ci = v.get("config_input") if isinstance(v, dict) else None
    crit = ci.get("criteria") if isinstance(ci, dict) else None
    for text in ([crit] if isinstance(crit, str) else as_list(crit)):
      if isinstance(text, str):
        criteria.append({"task": task, "text": text})
  rubric = False
  for r in as_list(d.get("rubrics")):
    if isinstance(r, dict) and isinstance(r.get("name"), str):
      criteria.append({"task": task, "text": r["name"]})
      rubric = True
  if rubric:  # the grader's own slug of the task: <slug>.json
    names.append({"name": os.path.splitext(os.path.basename(p))[0], "task": task})
  tname = d.get("task_name")
  if isinstance(tname, str) and len(tname) >= 8 and NAME_ID.match(tname):
    names.append({"name": tname, "task": task})
  if os.path.basename(p) == "metrics.json":
    scen = d.get("scenarios")
    if isinstance(scen, dict):
      pairs = list(scen.items())
    else:  # a list of scenario objects carrying their own id
      pairs = [(s.get("id", s.get("scenario_id")), s) for s in as_list(scen) if isinstance(s, dict)]
    for sid, s in pairs:
      if isinstance(sid, str):
        codes.append({"task": task, "code": sid})
      if isinstance(s, dict):
        for k in ("failed", "unregistered"):
          codes += [{"task": task, "code": x} for x in as_list(s.get(k)) if isinstance(x, str)]
    reg = d.get("register")
    if isinstance(reg, dict):
      for k in ("registered_families", "touched_families"):
        codes += [{"task": task, "code": x} for x in as_list(reg.get(k)) if isinstance(x, str)]
  return criteria, codes, names


def grader_items(gdir, task):
  """(criteria, codes, names) of one grader folder; a file that cannot be read or walked is skipped, never fatal."""
  criteria, codes, names = [], [], []
  for p in sorted(glob.glob(os.path.join(glob.escape(str(gdir)), "*.json"))):
    d = read_json(p)
    if not isinstance(d, dict):
      continue
    try:
      c, k, n = _file_items(p, d, task)
    except Exception:  # noqa: BLE001 - one odd grader file must not stop every save
      continue
    criteria += c
    codes += k
    names += n
  return criteria, codes, names


def load_corpus(hackathon_dir, grader_dirs=()):
  """The corpus from the statements under docs/tasks/de and the grader folders given (only allowed ones: the caller
  decides). A grader dir may be a path (task read from results/<task>/run-…/grader) or a (task, path) pair."""
  base = os.path.join(str(hackathon_dir), "docs", "tasks", "de")
  statements = {}
  for p in sorted(glob.glob(os.path.join(glob.escape(base), "*", "*", "DE-BAI.md"))):
    try:
      with open(p, encoding="utf-8", errors="replace") as f:
        statements[os.path.basename(os.path.dirname(p))] = strip_lead_comment(f.read())
    except OSError:
      continue
  criteria, codes, names, runs = [], [], [], 0
  for g in grader_dirs or ():
    task, path = (g[0], g[1]) if isinstance(g, (tuple, list)) else (task_of_grader_dir(g), g)
    if not os.path.isdir(path):
      continue
    runs += 1
    c, k, n = grader_items(path, task)
    criteria += c
    codes += k
    names += n
  corpus = build_corpus(statements, criteria, codes, names)
  corpus["stats"]["grader_runs"] = runs
  return corpus


# ---------- scan ----------
def _clip_line(line, start, end):
  """The user's line, at most LINE_CAP characters, keeping the matched part in view."""
  if len(line) <= LINE_CAP:
    return line
  lo = max(0, min(start - 60, len(line) - LINE_CAP + 1))
  hi = lo + LINE_CAP - 2
  return ("…" if lo else "") + line[lo:hi] + ("…" if hi < len(line) else "")


def _one_task(tasks):
  ts = sorted(t for t in tasks if t)
  return (ts[0] if ts else None), ts


def scan(text, corpus, base_text=None):
  """{ok, violations, warnings, checked_lines, rules}; see the module docstring for the rules."""
  text = text or ""
  lines = [ln[:-1] if ln.endswith("\r") else ln for ln in text.split("\n")]
  old = None
  if base_text is not None:
    old = {ln.rstrip() for ln in base_text.replace("\r\n", "\n").split("\n")}
  corpus = corpus or {}
  hits = {}  # (line, rule, task) -> {"spans": [(start, end)], "tasks": set}

  def add(li, rule, start, end, tasks):
    task, all_tasks = _one_task(tasks or ())
    h = hits.setdefault((li, rule, task), {"spans": [], "tasks": set()})
    h["spans"].append((start, end))
    h["tasks"].update(all_tasks)

  plain_codes, odd_re = corpus.get("codes") or {}, corpus.get("odd_re")
  odd_codes, name_re, names = corpus.get("odd_codes") or {}, corpus.get("name_re"), corpus.get("names") or {}
  toks = []  # (word, line index, start, end) over the whole text, for the word-window rules
  for li, line in enumerate(lines):
    if not line.strip():
      continue
    for m in GRADER_PATH.finditer(line):
      add(li, "grader-path", m.start(), m.end(), ())
    for m in CODE_TOKEN.finditer(line):
      if m.group(0) in plain_codes:
        add(li, "grader-code", m.start(), m.end(), plain_codes[m.group(0)])
    if odd_re:
      for m in odd_re.finditer(line):
        add(li, "grader-code", m.start(), m.end(), odd_codes.get(m.group(0), ()))
    if name_re:
      for m in name_re.finditer(line):
        add(li, "task-name", m.start(), m.end(), names.get(name_key(m.group(0)), ()))
    # words with their place in the original line (NFKC can change lengths, so normalise word by word)
    for m in RAW_WORD.finditer(line):
      for w in WORD.findall(norm(m.group(0))):
        toks.append((w, li, m.start(), m.end()))

  ws = [t[0] for t in toks]
  for rule, n, index, share in (("rubric-quote", QUOTE_WORDS, corpus.get("quote") or {}, STOP_SHARE),
                                ("task-phrase", PHRASE_WORDS, corpus.get("phrase") or {}, PHRASE_STOP_SHARE)):
    if not index:
      continue
    spans = []  # [first token, last token, tasks] of hit windows; windows that overlap or touch are one span
    for i in range(len(ws) - n + 1):
      window = ws[i:i + n]
      got = index.get(" ".join(window))
      if got is None or stop_heavy(window, share):
        continue
      tasks = got if isinstance(got, set) else {got}
      if spans and spans[-1][1] >= i - 1:
        spans[-1][1] = i + n - 1
        spans[-1][2] |= tasks
      else:
        spans.append([i, i + n - 1, set(tasks)])
    for a, b, tasks in spans:
      by_line = {}
      for t in toks[a:b + 1]:
        lo, hi = by_line.get(t[1], (t[2], t[3]))
        by_line[t[1]] = (min(lo, t[2]), max(hi, t[3]))
      for li, (lo, hi) in by_line.items():
        add(li, rule, lo, hi, tasks)

  violations, warnings = [], []
  order = {r: i for i, r in enumerate(RULES)}
  for (li, rule, task), h in sorted(hits.items(), key=lambda kv: (kv[0][0], order[kv[0][1]], kv[0][2] or "")):
    line = lines[li]
    spans = sorted(set(h["spans"]))
    merged = []
    for s, e in spans:
      if merged and s <= merged[-1][1]:
        merged[-1][1] = max(merged[-1][1], e)
      else:
        merged.append([s, e])
    parts = []
    for s, e in merged:
      piece = line[s:e]
      if piece not in parts:
        parts.append(piece)
    is_new = old is None or line.rstrip() not in old
    v = {"line": li + 1, "text": _clip_line(line, merged[0][0], merged[0][1]), "rule": rule, "rule_vi": RULE_VI[rule],
         "matched": " … ".join(parts)[:LINE_CAP], "task": task, "new": is_new}
    if len(h["tasks"]) > 1:
      v["tasks"] = sorted(h["tasks"])
    (violations if is_new else warnings).append(v)

  rules = ["grader-path"]
  if plain_codes or odd_codes:
    rules.append("grader-code")
  if corpus.get("quote"):
    rules.append("rubric-quote")
  if names:
    rules.append("task-name")
  if corpus.get("phrase"):
    rules.append("task-phrase")
  return {"ok": not violations, "violations": violations, "warnings": warnings,
          "checked_lines": len(lines) if text else 0, "rules": rules}


def counts(result):
  """{rule: number of hits} of a scan result (violations and warnings), for reports."""
  out = {r: 0 for r in RULES}
  for v in (result.get("violations") or []) + (result.get("warnings") or []):
    out[v["rule"]] = out.get(v["rule"], 0) + 1
  return out
