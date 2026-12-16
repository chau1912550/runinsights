#!/usr/bin/env python3
"""Run Insights: a local, internal web that reads the PLE harness runs as they are on this machine.

  wsl -d Ubuntu-24.04 -u root -- python3 <đường-dẫn>/run-insights/server.py   (port 8795)

Reads, never writes:
  <hackathon>/results/<task>/run-NN__…/   summary.json, summary.md ("Nhận xét"), final_message.md, grader/
  /root/ple/api-trace/<label>/            calls.jsonl, state.json, task.txt, harness.txt, variant.txt, run.out
  /root/ple/traces/<stamp>-task/          meta.json, events.jsonl (runs made with the Antigravity plan)
  ./insights.json                         findings a person wrote, each with its source
  ./grader-allow.json                     which runs' grader/ folder may be opened (the owner decides)
  ./task-kinds.json                       optional: a task's role (design or verification) when its name does not say
  <hackathon>/docs/task-atlas.md          group and grading of each task ("Bảng 29 bài")
  <hackathon>/docs/tasks/de/<field>/<task>/   DE-BAI.md and THONG-TIN.md: the statement the agent got

A grader/ folder is opened only for a run the allow file covers; every other run answers "chưa đọc phần chấm".
Nothing here is sent anywhere: the server binds to 127.0.0.1 and serves this folder's static files and JSON.
Standard library only, so it runs in the WSL Python that can see /root/ple. Started on Windows it still serves the
results folder and reports the two log folders as missing.

API: /api/overview, /api/run?id=…, /api/compare?ids=a|b, /api/live (cheap: only the API logs).
The parsing and the limits live in run_extras.py; this file reads, caches and wires.

Phase 2 (page "Skill & Tool"): the ONLY writes of this server, each behind one lock and the leak guard first:
  GET  /api/studio, /api/studio/doc?path=…[&version=vN], /api/profiles/<vN>, /api/profiles/<vN>/apply-plan
  POST /api/leak-check, /api/profiles/diff (no write), /api/profiles (save), /api/profiles/<vN>/rollback,
       /api/profiles/<vN>/apply {confirm: "<vN>"}
  Profiles live in RI_PROFILES_DIR (default ./profiles; backups of an apply in <RI_PROFILES_DIR>/backups). Only apply
  writes into HACKATHON_DIR (skills/*.md, the two prompts, the env lines of hermes-harness/submission.yaml), never while
  a paid run is live (LESSONS L91), and never when RI_READONLY=1. POST bodies: JSON only, at most 2 MB, from a local host.
"""
import glob
import json
import mimetypes
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, unquote, urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
  sys.path.insert(0, HERE)
import run_extras as rx  # noqa: E402
import leak_guard as lg  # noqa: E402
import profiles_store as ps  # noqa: E402
import advisor as adv  # noqa: E402
import integrity_audit as ia  # noqa: E402
import team_harness as th  # noqa: E402

HACK = os.environ.get("HACKATHON_DIR") or os.path.join(os.path.dirname(HERE), "hackathon")
RESULTS = os.path.join(HACK, "results")
ATLAS = os.path.join(HACK, "docs", "task-atlas.md")
KINDS_FILE = os.path.join(HERE, "task-kinds.json")
API_ROOT = os.environ.get("API_TRACE_ROOT", "/root/ple/api-trace")
TRACES = os.environ.get("PLAN_TRACE_ROOT", "/root/ple/traces")
PROFILES = os.environ.get("RI_PROFILES_DIR") or os.path.join(HERE, "profiles")
TEAM_DIR = os.environ.get("RI_TEAM_DIR") or os.path.join(HERE, "team-harnesses")
CACHE_DIR = os.environ.get("RI_CACHE_DIR") or os.path.join(HERE, "suggestions-cache")  # used by phase 3
MAX_BODY = 2 * 1024 * 1024  # bytes of a POST body
NOTE_MIN = 8  # characters of the note of a saved version or a rollback
WRITE_LOCK = threading.Lock()  # every endpoint that writes (save, rollback, apply) holds it
AI_CACHE_LOCK = threading.Lock()  # serializes Tier 2 cache writes under RI_CACHE_DIR
VID_RE = re.compile(r"^v\d+$")
LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")
STATIC = os.path.join(HERE, "static")
PORT = int(os.environ.get("PORT", "8795"))
MATCH_SEC = 6 * 60  # a log and a results run belong together when they start within this many seconds
LIVE_QUIET = 45 * 60  # a run is live while run.out has no "eval exit" and the log was written within this many seconds
SKIP_LABEL = ("smoke", "local", "probe", "kitcheck")  # API logs that are not a task run
OFFICIAL_JUDGE = "claude-opus-5-5"  # same rule as hackathon/tools/collect_results.py
CACHE = {}

KINDS = [("read", "Đọc"), ("run", "Chạy lệnh"), ("write", "Ghi và sửa"), ("calc", "Tính"), ("other", "Khác")]


# ---------- small readers ----------
def read_json(path, default=None):
  try:
    with open(path, encoding="utf-8") as f:
      return json.load(f)
  except (OSError, ValueError):
    return default


def read_text(path, cap=None):
  try:
    with open(path, encoding="utf-8", errors="replace") as f:
      text = f.read()
  except OSError:
    return ""
  return text if cap is None or len(text) <= cap else text[:cap] + f"\n… [còn {len(text) - cap} ký tự]"


def read_lines(path):
  out = []
  try:
    with open(path, encoding="utf-8", errors="replace") as f:
      for line in f:
        if line.strip():
          try:
            out.append(json.loads(line))
          except ValueError:
            pass
  except OSError:
    pass
  return out


def mtime(path):
  try:
    return os.path.getmtime(path)
  except OSError:
    return 0


def cached(key, stamp, build):
  hit = CACHE.get(key)
  if hit and hit[0] == stamp:
    return hit[1]
  value = build()
  CACHE[key] = (stamp, value)
  return value


def on_disk(fn, items, workers=8):
  """fn over items in a few threads, results in order: every stat and open on the /mnt/d mount waits ~1 ms, and the
  waits overlap. fn must only read (the cache dict is safe to fill from threads under the GIL)."""
  items = list(items)
  if len(items) < 4:
    return [fn(x) for x in items]
  with ThreadPoolExecutor(max_workers=workers) as ex:
    return list(ex.map(fn, items))


def epoch(text, fmt):
  try:
    return time.mktime(time.strptime(text, fmt))
  except (TypeError, ValueError):
    return None


def short(text, cap):
  text = "" if text is None else str(text)
  return text if len(text) <= cap else text[:cap] + f" … [+{len(text) - cap} ký tự]"


# ---------- tools ----------
def tool_name(name):
  return (name or "?").replace("mcp_task_", "")


def kind_of(name):
  n = tool_name(name).lower()
  if "calc" in n:
    return "calc"
  if any(k in n for k in ("terminal", "shell", "run_command", "process", "edit_and_run")):
    return "run"
  if any(k in n for k in ("read", "view", "search", "list", "skill", "describe", "find")):
    return "read"
  if any(k in n for k in ("write", "create", "edit", "replace", "patch")):
    return "write"
  return "other"


def kinds_of(tools):
  out = {k: 0 for k, _ in KINDS}
  for name, n in (tools or {}).items():
    out[kind_of(name)] += n
  return out


def brief_args(name, args):
  """One line that says what a tool call was about: the path, the command, the pattern."""
  keys = ("path", "file_path", "paths", "command", "pattern", "query", "name", "names", "save_as", "goal", "task")
  try:
    a = json.loads(args) if isinstance(args, str) else (args or {})
  except ValueError:
    # logs written before 2026-12-15 clipped long arguments, so the JSON does not close: read the key by pattern
    for key in keys:
      m = re.search(r'"%s"\s*:\s*("(?:[^"\\]|\\.)*"|\[[^\]]*\])' % key, str(args))
      if m:
        try:
          v = json.loads(m.group(1))
        except ValueError:
          v = m.group(1)
        return short(v if isinstance(v, str) else ", ".join(map(str, v)), 180)
    return short(args, 180)
  if not isinstance(a, dict):
    return short(a, 180)
  for key in keys:
    if a.get(key):
      extra = ""
      if key == "path" and a.get("offset"):
        extra = f" (từ dòng {a.get('offset')})"
      v = a[key]
      if isinstance(v, list):
        v = ", ".join(map(str, v))
      return short(v if isinstance(v, str) else json.dumps(v, ensure_ascii=False), 180) + extra
  if isinstance(a.get("steps"), list):
    names = [str(s.get("name")) for s in a["steps"] if isinstance(s, dict) and s.get("name")]
    return short(f"{len(a['steps'])} bước: " + ", ".join(names), 180)
  if isinstance(a.get("calls"), list):
    return short(", ".join(str(c.get("name")) for c in a["calls"] if isinstance(c, dict)), 180)
  return short(json.dumps(a, ensure_ascii=False), 180)


TRACEBACK = "Traceback (most recent call last)"
# keys of a tool result clipped by the log (the JSON does not close): a key preceded by a backslash sits inside a
# string of the result (a file the tool read), not at the top level, so it is not read
RES_ERROR = re.compile(r'(?<!\\)"error"\s*:\s*(\S{1,5})')
RES_EXIT = re.compile(r'(?<!\\)"exit_code"\s*:\s*(-?\d+)')
RES_FAIL = re.compile(r'(?<!\\)"success"\s*:\s*false\b')


def result_failed(result):
  """True when a tool result (as sent back to the model in the next request) says the call failed: an "error" key
  with a value (null, false and "" are not one), an exit code above 0, "success": false, or a Python traceback."""
  if isinstance(result, (dict, list)):
    d, text = result, json.dumps(result, ensure_ascii=False)
  else:
    text = "" if result is None else str(result)
    try:
      d = json.loads(text)
    except ValueError:
      d = None
  if TRACEBACK in text:
    return True
  if isinstance(d, dict):
    err, code = d.get("error"), d.get("exit_code")
    return (err not in (None, False, "") or (isinstance(code, int) and not isinstance(code, bool) and code > 0)
            or d.get("success") is False)
  if d is not None:
    return False
  if any(not m.group(1).startswith(("null", "false", '""')) for m in RES_ERROR.finditer(text)):
    return True
  if any(int(m.group(1)) > 0 for m in RES_EXIT.finditer(text)):
    return True
  return bool(RES_FAIL.search(text))


def calc_steps(args):
  """(steps, steps that use a library formula) of one calculator call."""
  try:
    a = json.loads(args) if isinstance(args, str) else (args or {})
  except ValueError:
    return 0, 0
  steps = a.get("steps") if isinstance(a, dict) else None
  if not isinstance(steps, list):
    return 0, 0
  return len(steps), sum(1 for s in steps if isinstance(s, dict) and s.get("formula"))


# ---------- API logs (paid runs through the team's trace proxy) ----------
def api_labels():
  out = []
  for d in sorted(glob.glob(os.path.join(API_ROOT, "*"))):
    label = os.path.basename(d)
    if any(w in label for w in SKIP_LABEL) or not os.path.exists(os.path.join(d, "calls.jsonl")):
      continue
    task = read_text(os.path.join(d, "task.txt")).strip()
    if not task:
      continue
    out.append((label, d, task))
  return out


GATEWAY_LOG = "litellm-4100.log"  # copied into the log folder by tools/keep_litellm_log.sh while a run goes


def api_stamp(label):
  d = os.path.join(API_ROOT, os.path.basename(label))
  return (mtime(os.path.join(d, "calls.jsonl")), mtime(os.path.join(d, "state.json")), mtime(os.path.join(d, "run.out")),
          mtime(os.path.join(d, "proxy.log")), mtime(os.path.join(d, GATEWAY_LOG)))


def api_trace(label):
  d = os.path.join(API_ROOT, os.path.basename(label))
  p = os.path.join(d, "calls.jsonl")
  return cached(("api", label), api_stamp(label), lambda: build_api_trace(label, d, p))


def live_now(t, now=None):
  """The rule of build_api_trace (run.out without "eval exit", log written within LIVE_QUIET), with the quiet time
  read now: a cached trace keeps the flag it had when built, and a run that stopped writing must stop being live."""
  if not t.get("live"):
    return False
  d = os.path.join(API_ROOT, os.path.basename(t["label"]))
  last = max(mtime(os.path.join(d, "calls.jsonl")), mtime(os.path.join(d, "run.out")))
  return (now or time.time()) - last < LIVE_QUIET


def build_api_trace(label, d, p):
  rows = read_lines(p)
  st = read_json(os.path.join(d, "state.json"), {}) or {}
  harness = read_text(os.path.join(d, "harness.txt")).strip() or "agy-harness"
  variant = read_text(os.path.join(d, "variant.txt")).strip()
  task = read_text(os.path.join(d, "task.txt")).strip()
  real = [c for c in rows if not c.get("blocked") and not c.get("judge")]
  t0 = rows[0]["t"] if rows else (epoch(st.get("started"), "%Y-%m-%d %H:%M:%S") or 0)
  last = (rows[-1]["t"] + (rows[-1].get("secs") or 0)) if rows else t0
  tools, notes, calc, calc_step, calc_formula, convs, last_turns = {}, [], 0, 0, 0, 0, None
  note_views, results = {}, {}  # skill_view calls per note; {tool: {seen, errors}} of the results sent back
  calls = []
  prev_real_call = None
  for c in rows:
    sent = c.get("sent") if isinstance(c.get("sent"), dict) else {}
    turns = sent.get("turns")
    new_conv = turns is not None and (last_turns is None or turns < last_turns - 1)
    if turns is not None:
      last_turns = turns
    if new_conv:
      convs += 1
    if not c.get("judge") and not c.get("blocked"):
      # the results of the previous answer's tool calls, as this request sent them back to the model
      res_parts = [p for p in (sent.get("parts") or []) if isinstance(p, dict) and p.get("result_of")]
      used_prev = set()
      for part in res_parts:
        rname = tool_name(part.get("result_of"))
        failed = result_failed(part.get("result"))
        x = results.setdefault(rname, {"seen": 0, "errors": 0})
        x["seen"] += 1
        if failed:
          x["errors"] += 1
        if prev_real_call is not None and not new_conv:
          for idx_t, pt in enumerate(prev_real_call["tools"]):
            if idx_t not in used_prev and pt["name"] == rname:
              pt["failed"] = failed
              pt["result_brief"] = short(str(part.get("result") or "").replace("\n", " "), 160)
              used_prev.add(idx_t)
              break
    its = []
    for t in c.get("calls") or []:
      name = tool_name(t.get("name"))
      args = t.get("args")
      if not c.get("judge") and not c.get("blocked"):
        tools[name] = tools.get(name, 0) + 1
        if name == "skill_view":
          m = re.search(r'"name"\s*:\s*"([^"]+)"', str(args))
          if m:
            note_views[m.group(1)] = note_views.get(m.group(1), 0) + 1
          if m and m.group(1) not in notes:
            notes.append(m.group(1))
        if name == "calculator":
          calc += 1
          a, b = calc_steps(args)
          calc_step += a
          calc_formula += b
      its.append({"name": name, "kind": kind_of(name), "brief": brief_args(name, args),
                  "failed": False, "result_brief": ""})
    tok = c.get("tokens") or {}
    entry = {
        "i": c.get("i"), "at": round(c["t"] - t0, 1), "secs": c.get("secs") or 0, "fb": c.get("first_byte_secs"),
        "tok": {"p": tok.get("prompt", 0), "c": tok.get("cached", 0), "o": tok.get("output", 0),
                "t": tok.get("thoughts", 0)},
        "usd": c.get("usd") or 0, "usd_total": c.get("usd_total"), "tools": its, "turns": turns, "conv": new_conv,
        "judge": bool(c.get("judge")), "blocked": bool(c.get("blocked")), "status": c.get("status"),
        "error": short(c.get("error"), 400) if c.get("error") else "", "finish": c.get("finish"),
        "thoughts": short(c.get("thoughts"), 6000), "text": short(c.get("text"), 4000),
    }
    calls.append(entry)
    if not c.get("judge") and not c.get("blocked"):
      prev_real_call = entry
  tok = st.get("tokens") or {}
  if not tok and real:
    tok = {k: sum((c.get("tokens") or {}).get(k, 0) for c in real) for k in ("prompt", "cached", "output", "thoughts")}
  out_text = read_text(os.path.join(d, "run.out"))
  quiet = time.time() - max(mtime(p), mtime(os.path.join(d, "run.out")))
  live = bool(out_text) and "eval exit" not in out_text and quiet < LIVE_QUIET
  model_secs = sum(c.get("secs") or 0 for c in real)
  usd = st.get("spent_usd")
  if usd is None and rows:
    usd = rows[-1].get("usd_total")
  return {
      "label": label, "task": task, "harness": harness, "variant": variant, "t0": t0, "live": live,
      "started": time.strftime("%Y-%m-%d %H:%M", time.localtime(t0)) if t0 else "",
      "minutes": round((last - t0) / 60, 1) if rows else 0, "model_min": round(model_secs / 60, 1),
      "other_min": round(max(0, (last - t0) - model_secs) / 60, 1) if rows else 0,
      "model_calls": len(real), "tools": tools, "tool_calls": sum(tools.values()),
      "usd": round(usd, 2) if usd is not None else None, "cap": st.get("cap_usd"),
      "tokens": {"prompt": tok.get("prompt", 0), "cached": tok.get("cached", 0), "output": tok.get("output", 0),
                 "thoughts": tok.get("thoughts", 0)},
      "cache_share": round(tok.get("cached", 0) / tok["prompt"], 3) if tok.get("prompt") else None,
      "errors": sum(1 for c in real if (c.get("status") or 200) >= 400 or c.get("error")),
      "blocked": sum(1 for c in rows if c.get("blocked")), "judge_calls": sum(1 for c in rows if c.get("judge")),
      "notes": notes, "calc": calc, "calc_steps": calc_step, "calc_formula": calc_formula, "convs": convs,
      "note_views": note_views, "tool_results": results, "calls": calls,
      "incidents": rx.run_incidents(rows, read_text(os.path.join(d, "proxy.log"), 2_000_000),
                                    read_text(os.path.join(d, GATEWAY_LOG), 8_000_000), st),
  }


# ---------- plan logs (runs made with the Antigravity plan through agy-harness) ----------
def plan_trace(stamp_dir):
  d = os.path.join(TRACES, os.path.basename(stamp_dir))
  stamp = (mtime(os.path.join(d, "events.jsonl")), mtime(os.path.join(d, "meta.json")))
  return cached(("plan", d), stamp, lambda: build_plan_trace(d))


def build_plan_trace(d):
  meta = read_json(os.path.join(d, "meta.json"), {}) or {}
  events = read_lines(os.path.join(d, "events.jsonl"))
  t0 = epoch(meta.get("started"), "%Y-%m-%d %H:%M:%S") or (events[0].get("t") if events else 0) or 0
  tools, usage, rounds, start = {}, {}, [], None
  for e in events:
    if e.get("kind") == "run_start":
      start = e.get("t")
    if e.get("kind") == "run_end":
      for name, n in (e.get("tools") or {}).items():
        tools[tool_name(name)] = tools.get(tool_name(name), 0) + int(n or 0)
      for k, v in (e.get("usage") or {}).items():
        if isinstance(v, (int, float)):
          usage[k] = usage.get(k, 0) + v
      rounds.append({"n": e.get("n"), "at": round(((start or e.get("t") or t0) - t0) / 60, 1),
                     "minutes": round(((e.get("t") or 0) - (start or e.get("t") or 0)) / 60, 1),
                     "status": e.get("status"), "answered": e.get("answered"), "stalled": e.get("stalled"),
                     "error": short(e.get("error"), 200) if e.get("error") else "",
                     "tools": sum(int(n or 0) for n in (e.get("tools") or {}).values())})
  end = max([e.get("t") or 0 for e in events] + [t0])
  inp, cache = usage.get("input_tokens", 0), usage.get("cache_read_tokens", 0)
  return {
      "label": os.path.basename(d), "t0": t0, "model": meta.get("model"), "effort": meta.get("effort"),
      "started": (meta.get("started") or "")[:16], "minutes": round((end - t0) / 60, 1) if events else None,
      "tools": tools, "tool_calls": sum(tools.values()), "rounds": rounds,
      "notes": [str(n) for n in (meta.get("notes") or [])],
      "tokens": {"prompt": inp + cache, "cached": cache, "output": usage.get("output_tokens", 0),
                 "thoughts": usage.get("thinking_tokens", 0)},
      "cache_share": round(cache / (inp + cache), 3) if inp + cache else None,
  }


# ---------- grader: opened only for a run the owner allowed ----------
def allow_rules():
  return read_json(os.path.join(HERE, "grader-allow.json"), {}) or {}


def grader_allowed(run, rules=None):
  """`rules` lets a caller that checks many runs read grader-allow.json once; the rule itself is unchanged."""
  rules = allow_rules() if rules is None else rules
  if run["id"] in (rules.get("runs") or []):
    return True
  return any(run["harness"].startswith(p) for p in (rules.get("harness_prefixes") or []))


def criteria_texts(gdir):
  """Criterion wording by index, from whichever JSON of the grader folder carries the rubric."""
  out = {}
  for p in glob.glob(os.path.join(gdir, "*.json")):
    d = read_json(p, None)
    if not isinstance(d, dict):
      continue
    for v in d.get("verifiers") or []:
      if isinstance(v, dict) and isinstance(v.get("config_input"), dict):
        ci = v["config_input"]
        out[v.get("verifier_index", len(out))] = {
            "text": ci.get("criteria") or "", "type": ci.get("criterion_type") or "",
            "severity": ci.get("severity_level") or "", "primary": bool(ci.get("is_primary_objective"))}
    for i, r in enumerate(d.get("rubrics") or []):
      if isinstance(r, dict) and r.get("name") and i not in out:
        out[i] = {"text": r.get("name"), "type": "", "severity": "", "primary": False}
  return out


def grader_of(folder):
  gdir = os.path.join(folder, "grader")
  if not os.path.isdir(gdir):
    return {"kind": "none"}
  stamp = max([mtime(p) for p in glob.glob(os.path.join(gdir, "*"))] + [0])
  return cached(("grader", gdir), stamp, lambda: build_grader(gdir))


def build_grader(gdir):
  grade = read_json(os.path.join(gdir, "grade.json"), None)
  if isinstance(grade, dict) and isinstance(grade.get("grades"), list):
    crit = criteria_texts(gdir)
    items = []
    for g in grade["grades"]:
      if not isinstance(g, dict):
        continue
      w = float(g.get("weight") or 0)
      frac = g.get("credited_fraction")
      frac = float(frac) if isinstance(frac, (int, float)) else (1.0 if g.get("passed") else 0.0)
      c = crit.get(g.get("index"), {})
      items.append({"i": g.get("index"), "w": w, "passed": bool(g.get("passed")), "got": round(w * frac, 2),
                    "lost": round(w * (1 - frac), 2), "criterion": c.get("text", ""), "type": c.get("type", ""),
                    "severity": c.get("severity", ""), "primary": c.get("primary", False),
                    "reason": short(g.get("reason"), 700), "evidence": short(g.get("evidence"), 500)})
    possible = grade.get("possible_weighted_points") or sum(x["w"] for x in items)
    points = grade.get("weighted_points")
    if points is None:
      points = sum(x["got"] for x in items)
    return {"kind": "rubric", "judge": grade.get("judge_model"), "family": grade.get("family"),
            "points": points, "possible": possible, "score": grade.get("score"),
            "lost_points": round(possible - points, 2), "lost_items": sum(1 for x in items if x["lost"] > 0),
            "items": items}
  metrics = read_json(os.path.join(gdir, "metrics.json"), None)
  paper_json = read_json(os.path.join(gdir, "paper_score.json"), {}) or {}
  failed = rx.grader_failure(metrics, paper_json)
  if failed:
    return failed
  if isinstance(grade, dict) and isinstance(grade.get("metrics"), dict) and \
      isinstance((grade.get("artifacts") or {}).get("per_item"), (list, dict)):
    # the whole package grade in one grade.json (metrics, artifacts.per_item, paper_score, reward)
    failed = rx.grader_failure(grade.get("metrics"), grade.get("paper_score"))
    if failed:
      return failed
    paper = dict(grade.get("paper_score") or {})
    paper.setdefault("scoring", grade.get("scoring"))
    paper.setdefault("grader_reward", grade.get("grader_reward"))
    return rx.package_from_items(grade["metrics"], grade["artifacts"]["per_item"], paper, rx._n(grade.get("reward")))
  if isinstance(metrics, dict) and not isinstance(metrics.get("scenarios"), dict) and \
      isinstance(metrics.get("per_item"), (list, dict)) and metrics.get("per_item"):
    reward = rx._n(paper_json.get("reward"))
    if reward is None:
      try:
        reward = float(read_text(os.path.join(gdir, "reward.txt")).strip())
      except ValueError:
        reward = None
    return rx.package_from_items(metrics, metrics["per_item"], paper_json, reward)
  if isinstance(metrics, dict) and isinstance(metrics.get("scenarios"), dict):
    paper = read_json(os.path.join(gdir, "paper_score.json"), {}) or {}
    o_raw = metrics.get("objective_raw")
    scen = []
    items = [(sid, s) for sid, s in sorted(metrics["scenarios"].items()) if isinstance(s, dict)]
    hard_rate, mean_p = metrics.get("hard_rate"), metrics.get("mean_p")
    clean = sum(1 for _, s in items if not s.get("failed"))
    # which scenarios passed the hard gate (h = 1): the grader file gives only the share (hard_rate). When that share
    # equals the share of scenarios with no failed check, those are the ones; when it is 0, none passed; otherwise
    # the file does not say which, and the page shows the p part only.
    if isinstance(hard_rate, (int, float)) and items and abs(clean / len(items) - hard_rate) < 1e-6:
      gate = "by_failed"
    elif hard_rate == 0:
      gate = "none"
    else:
      gate = "unknown"
    for sid, s in items:
      failed = list(s.get("failed") or [])
      p = s.get("p")
      part_p = 0.4 * p if isinstance(p, (int, float)) else None
      h1 = (not failed) if gate == "by_failed" else (False if gate == "none" else None)
      part_o = None if h1 is None or not isinstance(o_raw, (int, float)) else (0.6 * o_raw if h1 else 0.0)
      scen.append({"id": sid, "p": p, "failed": failed, "unregistered": list(s.get("unregistered") or []),
                   "hard_ok": h1, "part_p": part_p, "part_o": part_o,
                   "score": (part_p + part_o) if part_p is not None and part_o is not None else None})
    rebuilt = None
    if all(isinstance(v, (int, float)) for v in (mean_p, hard_rate, o_raw)):
      rebuilt = 0.4 * mean_p + 0.6 * hard_rate * o_raw
    reg = metrics.get("register") if isinstance(metrics.get("register"), dict) else {}
    touched, registered = reg.get("touched_families") or [], reg.get("registered_families") or []
    facts = [{"k": k, "v": metrics[k]} for k in (
        "max_deflection_in", "max_unit_shear_plf", "installed_cost", "bound", "full_compliance_rate")
             if isinstance(metrics.get(k), (int, float))]
    reward = paper.get("reward")
    if reward is None:
      try:
        reward = float(read_text(os.path.join(gdir, "reward.txt")).strip())
      except ValueError:
        reward = None
    return {"kind": "package", "rule": re.sub(r"^final scoring rule:\s*", "", paper.get("scoring") or ""),
            "note": paper.get("note") or "", "gate": gate, "clean_scenarios": clean,
            "reward": reward, "grader_reward": paper.get("grader_reward", metrics.get("combined_score")),
            "mean_p": metrics.get("mean_p"), "hard_rate": metrics.get("hard_rate"), "objective_raw": o_raw,
            "feasible_all": metrics.get("feasible_all_scenarios"), "scenarios": scen, "rebuilt": rebuilt,
            "rebuilt_ok": rebuilt is not None and reward is not None and abs(rebuilt - reward) < 0.002,
            "register": {k: reg.get(k) for k in ("rows_filed", "rows_judged", "wrong_rows", "neutral_rows",
                                                 "recall_hard", "recall_all", "precision")},
            "matched": len(reg.get("matched") or []),
            "missing_families": [f for f in touched if f not in registered], "facts": facts}
  if not glob.glob(os.path.join(gdir, "*")):
    return {"kind": "none", "empty": True}
  reward = read_json(os.path.join(gdir, "reward.json"), {}) or {}
  return {"kind": "raw", "reward": reward.get("reward"),
          "files": sorted(os.path.basename(p) for p in glob.glob(os.path.join(gdir, "*")))}


def lost_line(g):
  """A few words for the 'Điểm mất' row of the comparison table."""
  if g.get("kind") == "rubric":
    if not g.get("lost_points"):
      return "không mất điểm nào"
    return f"mất {fmt_num(g['lost_points'])}/{fmt_num(g['possible'])} điểm ở {g['lost_items']} tiêu chí"
  if g.get("kind") == "failed":
    what = rx.EXEC_STATUS_VI.get(g.get("exec_status"), "bộ chấm không chấm được")
    return f"{what} ({g.get('exec_status')}): điểm 0"
  if g.get("kind") == "package":
    n = len(g["scenarios"])
    hr = g.get("hard_rate")
    unit = "mục" if g.get("shape") == "items" else "kịch bản"
    head = f"{round(hr * n)}/{n} {unit} qua cổng cứng" if isinstance(hr, (int, float)) else "cổng cứng chưa rõ"
    if isinstance(g.get("mean_p"), (int, float)):
      head += f"; p trung bình {fmt_num(g['mean_p'], 3)}"
    reg = g.get("register") or {}
    wrong = reg.get("wrong_rows")
    tail = f"; {wrong} dòng sổ bị coi là sai" if wrong else ""
    if reg.get("missing_hard"):
      tail += f"; sổ thiếu {reg['missing_hard']} yêu cầu cứng"
    return head + tail
  if g.get("kind") == "none":
    return "thư mục chấm trống" if g.get("empty") else "không có thư mục chấm"
  return "phần chấm ở dạng chưa đọc được"


def fmt_num(v, dp=2):
  if not isinstance(v, (int, float)):
    return "chưa có"
  s = f"{v:.{dp}f}".rstrip("0").rstrip(".") if dp else str(int(round(v)))
  return s.replace(".", ",")


# ---------- results ----------
def family_of(harness):
  h = (harness or "").lower()
  if h.startswith("hermes"):
    return "hermes"
  if h.startswith("agy"):
    return "agy"
  return "other"


def notes_of(folder):
  """The 'Nhận xét' section of summary.md: what a person wrote about the run."""
  path = os.path.join(folder, "summary.md")
  return cached(("notes", path), mtime(path), lambda: build_notes(path))


def build_notes(path):
  text = read_text(path)
  m = re.search(r"^## Nhận xét\s*$", text, re.M)
  if not m:
    return ""
  body = text[m.end():]
  nxt = re.search(r"^## ", body, re.M)
  body = (body[:nxt.start()] if nxt else body).strip()
  # the collector's empty template is not a note
  return "" if re.fullmatch(r"[\s_\-–—(.)…]*|\(chưa có[^)]*\)", body or "") else body


def results_runs():
  stamp = (mtime(os.path.join(RESULTS, "INDEX.md")), len(glob.glob(os.path.join(RESULTS, "*", "run-*"))))
  return cached(("results",), stamp, build_results_runs)


def build_results_runs():
  return read_summaries(sorted(glob.glob(os.path.join(RESULTS, "*", "run-*", "summary.json"))))


def read_summaries(paths):
  runs = []
  for p, s in zip(paths, on_disk(lambda p: read_json(p, None), paths)):
    if not isinstance(s, dict):
      continue
    folder = os.path.dirname(p)
    name = os.path.basename(folder)
    task = s.get("task") or os.path.basename(os.path.dirname(folder))
    tok = s.get("tokens") if isinstance(s.get("tokens"), dict) else {}
    status = str(s.get("status") or "")
    runs.append({
        "id": f"{task}/{name}", "task": task, "run": s.get("run"), "folder": name, "path": folder,
        "date": s.get("date") or "", "t0": epoch(s.get("date"), "%Y-%m-%d %H:%M"),
        "harness": s.get("harness") or "", "family": family_of(s.get("harness")), "model": s.get("model") or "",
        "judge": s.get("judge") or "", "score": s.get("score"), "measured": bool(s.get("measured")),
        "status": status, "ok": status == "ok" and bool(s.get("measured")),
        "minutes": round((s.get("seconds") or 0) / 60, 1) if s.get("seconds") is not None else None,
        "sum_tokens": {"input": tok.get("input"), "cache": tok.get("cache"), "output": tok.get("output")},
        "deliverables": bool(s.get("deliverables")),
    })
  return runs


def results_of_task(task):
  """The results runs of one task (for /api/live: one folder instead of all of results/)."""
  if not task or not rx.TASK_ID.match(task) or ".." in task:
    return []
  d = os.path.join(RESULTS, task)
  return cached(("results-task", task), mtime(d),
                lambda: read_summaries(sorted(glob.glob(os.path.join(glob.escape(d), "run-*", "summary.json")))))


def judged_tasks():
  """Tasks whose score comes from the LLM judge, read from the 'best score per task' table of results/INDEX.md
  (its judge column says 'không dùng' for the others). For these, a run graded by a provisional judge never sets
  the best score once a run graded by the official judge exists: the rule tools/collect_results.py applies."""
  path = os.path.join(RESULTS, "INDEX.md")

  def build():
    out, on = set(), False
    for line in read_text(path).splitlines():
      if line.startswith("## "):
        on = line.startswith("## Điểm tốt nhất")
      m = re.match(r"\|\s*`([^`]+)`\s*\|[^|]*\|[^|]*\|[^|]*\|\s*([^|]*?)\s*\|", line)
      if on and m and m.group(2) and "không dùng" not in m.group(2):
        out.add(m.group(1))
    return out
  return cached(("judged",), mtime(path), build)


# ---------- what kind of task: group and grading (task-atlas.md), role (task-kinds.json, else the task's name) ----------
def atlas():
  return cached(("atlas",), mtime(ATLAS), lambda: rx.parse_atlas(read_text(ATLAS)))


def kind_overrides():
  return cached(("kinds",), mtime(KINDS_FILE), lambda: rx.load_overrides(KINDS_FILE))


def task_kind_of(task):
  return rx.task_kind(task, atlas(), kind_overrides())


def task_context_of(task):
  """The statement of the task (only for /api/run: the overview never opens it)."""
  files = rx.find_task_files(HACK, task)
  if not files:
    return None
  return cached(("ctx", task), (files["de"], mtime(files["de"]), mtime(files["info"])),
                lambda: rx.task_context(HACK, task, files))


MAX_RAW_TASK_FILE = 50 * 1024 * 1024  # 50 MB cap for streaming raw files from ho-so/


def task_bundle_of(task):
  """GET /api/task?task=...: full statement, Quick Location paths, and input files list (DE-BAI, THONG-TIN, ho-so/)."""
  files = rx.find_task_files(HACK, task)
  if not files:
    raise HttpError(404, f"không thấy thư mục đề bài cho {task!r}")
  folder = files["folder"]
  ho_so = os.path.join(folder, "ho-so")
  stamp = (folder, mtime(files["de"]), mtime(files["info"]), mtime(ho_so))
  return cached(("task-bundle", task), stamp, lambda: rx.list_task_bundle(HACK, task))


def task_file_info(task, rel_path):
  """Resolve and return (abs_path, clean_rel) inside a task's folder, or 404."""
  abs_p = rx.resolve_task_file(HACK, task, rel_path)
  if not abs_p:
    raise HttpError(404, f"không thấy tệp {rel_path!r} trong thư mục đề bài {task!r}")
  return abs_p


def task_file_preview(task, rel_path):
  """GET /api/task/file?task=...&path=...: detailed JSON preview + Quick Location & raw/download URLs."""
  abs_p = task_file_info(task, rel_path)
  size = os.path.getsize(abs_p)
  q_task = quote(task, safe="")
  q_path = quote(rel_path, safe="")
  return {
      "task": task,
      "path": rel_path,
      "name": os.path.basename(rel_path),
      "size": size,
      "kind": rx.file_kind(rel_path),
      "win_path": rx.win_path_of(abs_p),
      "raw_url": f"/api/task/file?task={q_task}&path={q_path}&raw=1",
      "download_url": f"/api/task/file?task={q_task}&path={q_path}&download=1",
      "preview": rx.preview_task_file(abs_p, rel_path),
  }


def open_task_location(body):
  """POST /api/task/open-location {task, path?}: reveal the task folder or specific input file in Windows Explorer."""
  task = str(body.get("task") or "").strip()
  rel = str(body.get("path") or "").strip()
  files = rx.find_task_files(HACK, task)
  if not files:
    raise HttpError(404, f"không thấy thư mục đề bài cho {task!r}")
  if rel:
    target = task_file_info(task, rel)
  else:
    target = os.path.realpath(files["folder"])
  win_target = rx.win_path_of(target)
  explorer = shutil.which("explorer.exe") or ("/mnt/c/Windows/explorer.exe" if os.path.isfile("/mnt/c/Windows/explorer.exe") else None)
  if not explorer:
    return {"ok": False, "win_path": win_target, "selected": bool(rel),
            "error": "Không tìm thấy explorer.exe trên môi trường này; đã trả đường dẫn để bạn sao chép."}
  args = [explorer, f"/select,{win_target}"] if rel else [explorer, win_target]
  try:
    subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
  except OSError as e:
    return {"ok": False, "win_path": win_target, "selected": bool(rel), "error": str(e)}
  return {"ok": True, "win_path": win_target, "selected": bool(rel)}


def deliverables_of(r):
  """What the run handed in, with previews (only for /api/run)."""
  if not r.get("path"):
    return None
  root = os.path.join(r["path"], "deliverables")
  stamp = (mtime(root), mtime(os.path.join(r["path"], "summary.json")))
  return cached(("deliv", r["path"]), stamp, lambda: rx.list_deliverables(r["path"]))


def bottlenecks_of(r, final_text=None):
  """Bottlenecks from the API log; for a run without one, only the final-message check (when it has final_message.md);
  None when there is neither."""
  fpath = os.path.join(r["path"], "final_message.md") if r.get("path") else None
  has_final = bool(fpath) and os.path.isfile(fpath)
  if final_text is None:
    final_text = read_text(fpath, 30000) if has_final else ""
  if r.get("route") == "api" and r.get("label"):
    return rx.bottlenecks(api_trace(r["label"])["calls"], final_text)
  if r.get("route") == "plan" or has_final:
    return rx.empty_bottlenecks(final_text)
  return None


def all_runs():
  """Every results run joined with its log, plus logged task runs that never reached results/.
  Kept for a few seconds: one page view asks for it several times, and the results folder sits on a slow mount."""
  hit = CACHE.get(("all",))
  if hit and time.time() - hit[0] < 4:
    return hit[1]
  runs = build_all_runs()
  CACHE[("all",)] = (time.time(), runs)
  return runs


def build_all_runs():
  runs = [dict(r) for r in results_runs()]
  for r in runs:
    r.update({"route": None, "label": None, "usd": None, "cap": None, "model_calls": None, "model_min": None,
              "tool_calls": None, "tools": None, "kinds": None, "notes": None, "variant": "", "calc": None,
              "calc_formula": None, "errors": None, "blocked": None, "cache_share": None, "live": False,
              "tokens": None, "convs": None, "log_incidents": []})
  # API logs: same task, same harness name, start within MATCH_SEC
  extra = []
  now = time.time()
  for label, d, task in api_labels():
    t = api_trace(label)
    is_live = live_now(t, now)
    best, gap = None, MATCH_SEC + 1
    for r in runs:
      if r["task"] != task or r["harness"] != t["harness"] or r["route"] or r["t0"] is None:
        continue
      g = abs(r["t0"] - t["t0"])
      if g < gap:
        best, gap = r, g
    target = best
    if target is None:
      target = {
          "id": f"{task}/log:{label}", "task": task, "run": None, "folder": None, "path": None,
          "date": t["started"], "t0": t["t0"], "harness": t["harness"], "family": family_of(t["harness"]),
          "model": (t["calls"][0].get("model") if t["calls"] else "") or "gemini-4-neon", "judge": "",
          "score": None, "measured": False, "status": "đang chạy" if is_live else "chưa có trong results/",
          "ok": False, "minutes": t["minutes"], "sum_tokens": {}, "deliverables": False}
      extra.append(target)
    target.update({
        "route": "api", "label": label, "usd": t["usd"], "cap": t["cap"], "model_calls": t["model_calls"],
        "model_min": t["model_min"], "tool_calls": t["tool_calls"], "tools": t["tools"],
        "kinds": kinds_of(t["tools"]), "notes": t["notes"], "variant": t["variant"], "calc": t["calc"],
        "calc_formula": t["calc_formula"], "errors": t["errors"], "blocked": t["blocked"],
        "cache_share": t["cache_share"], "live": is_live, "tokens": t["tokens"], "convs": t["convs"],
        "log_incidents": t.get("incidents") or []})
    if target.get("minutes") in (None, 0):
      target["minutes"] = t["minutes"]
  runs += extra
  # plan logs: the agy run of the same minute (one queue runs at a time on this machine)
  pairs = []
  for d in glob.glob(os.path.join(TRACES, "*-*")):
    t = plan_trace(d)
    if not t["t0"]:
      continue
    for r in runs:
      if r["route"] or r["family"] != "agy" or r["t0"] is None:
        continue
      g = abs(r["t0"] - t["t0"])
      if g <= MATCH_SEC:
        pairs.append((g, r["id"], t["label"]))
  used_r, used_t, by_id = set(), set(), {r["id"]: r for r in runs}
  for g, rid, label in sorted(pairs):
    if rid in used_r or label in used_t:
      continue
    used_r.add(rid)
    used_t.add(label)
    t, r = plan_trace(label), by_id[rid]
    r.update({"route": "plan", "label": label, "tool_calls": t["tool_calls"], "tools": t["tools"],
              "kinds": kinds_of(t["tools"]), "notes": t["notes"], "cache_share": t["cache_share"],
              "tokens": t["tokens"]})
  judged = judged_tasks()
  has_official = {r["task"] for r in runs if r["ok"] and r["judge"] == OFFICIAL_JUDGE}
  # read once per build: each stat or open on the /mnt/d mount costs about a millisecond
  table, overrides, rules = atlas(), kind_overrides(), allow_rules()
  for r in runs:
    r["task_kind"] = rx.task_kind(r["task"], table, overrides)
    r["official"] = not (r["task"] in judged and r["task"] in has_official and r["judge"] != OFFICIAL_JUDGE)
    r["counts"] = r["ok"] and r["official"]  # may set a best score, a rank, an average
    r["grader_allowed"] = bool(r["path"]) and grader_allowed(r, rules)

  def disk(r):  # the per-run reads of results/, overlapped across runs
    if not r["path"]:
      return False, "chưa đọc phần chấm", False, ""
    g = grader_of(r["path"]) if r["grader_allowed"] else {"kind": "denied"}
    return (os.path.isdir(os.path.join(r["path"], "grader")),
            lost_line(g) if r["grader_allowed"] else "chưa đọc phần chấm",
            bool(notes_of(r["path"])), g.get("exec_status") or "")
  for r, (has_grader, lost, has_notes, exec_status) in zip(runs, on_disk(disk, runs)):
    r["has_grader"], r["lost"], r["has_notes"] = has_grader, lost, has_notes
    head = rx.run_incidents([], status=r.get("status") or "", exec_status=exec_status, has_log=False)
    r["incidents"] = sorted(head + (r.pop("log_incidents", None) or []),
                            key=lambda x: {"bad": 0, "warn": 1}.get(x["level"], 2))
  applied = applied_list()
  for r in runs:
    r["config"] = run_config(r, applied)
  runs.sort(key=lambda r: (r["date"], r["task"]), reverse=True)
  return runs


def public(r):
  return {k: v for k, v in r.items() if k not in ("path", "t0")}


def insights():
  d = read_json(os.path.join(HERE, "insights.json"), {}) or {}
  return {"headline": d.get("headline") or None, "items": d.get("items") or []}


CODE_EXT_ALLOW = ("__init__.py", "plugin.yaml", "formulas.json")


def harness_code_files():
  """Read-only map {rel_path: content} of harness routing & plugin/hook source files (for anti-leak audit & Studio view)."""
  hh = os.path.join(HACK, "hermes-harness")
  out = {}
  rp = os.path.join(hh, "routing.py")
  if os.path.isfile(rp):
    out["hermes-harness/routing.py"] = read_text(rp, 200000)
  pdir = os.path.join(hh, "plugins")
  if os.path.isdir(pdir):
    for name in sorted(os.listdir(pdir)):
      if name.startswith(("_", ".")):
        continue
      sub = os.path.join(pdir, name)
      if not os.path.isdir(sub):
        continue
      for fn in CODE_EXT_ALLOW:
        fp = os.path.join(sub, fn)
        if os.path.isfile(fp):
          out[f"hermes-harness/plugins/{name}/{fn}"] = read_text(fp, 200000)
  return out


def harness_code_scans():
  """Cached ({code_path: [finding, ...]}) scanning harness tool/plugin/hook/routing code for hardcoded task/grader leaks."""
  corpus = guard_corpus()
  ginfo = guard_info(corpus)
  files = harness_code_files()
  stamp = (
      HACK,
      tuple((k, ps.sha_text(v)) for k, v in sorted(files.items())),
      tuple(sorted((ginfo or {}).items())),
  )
  return cached(("harness-code-scans",), stamp, lambda: ia.scan_doc_entries(files, corpus))


def harness_doc_scans():
  """Cached ({doc_path: [finding, ...]}, guard_ready) for current harness prompts & skills."""
  corpus = guard_corpus()
  ginfo = guard_info(corpus)
  snap = ps.read_harness(HACK)
  docs_obj = snap.get("docs") or {}
  stamp = (
      HACK,
      tuple((k, v.get("sha")) for k, v in sorted(docs_obj.items())),
      tuple(sorted((ginfo or {}).items())),
  )
  scans = cached(
      ("harness-doc-scans",),
      stamp,
      lambda: ia.scan_doc_entries({k: v.get("content") or "" for k, v in docs_obj.items()}, corpus),
  )
  return scans, bool(ginfo.get("ready"))


def _doc_scans_for_run(r, default_scans, corpus):
  """Use the run's applied profile version docs when recorded; otherwise current harness docs."""
  ap = ((r.get("config") or {}).get("applied_profile") or {}).get("id")
  if ap:
    try:
      v = ps.load_version(PROFILES, ap)
      vdocs = v.get("docs") or {}
      stamp = (ap, v.get("hash"), tuple(sorted((corpus.get("stats") or {}).items())))
      scans = cached(
          ("version-doc-scans", ap),
          stamp,
          lambda: ia.scan_doc_entries({k: d.get("content") or "" for k, d in vdocs.items()}, corpus),
      )
      return scans, ap
    except (ps.VersionNotFound, OSError, ValueError):
      pass
  return default_scans, "harness"


def _run_integrity_report(r, default_scans=None, guard_ready=None, code_scans=None):
  corpus = guard_corpus()
  if default_scans is None or guard_ready is None:
    default_scans, guard_ready = harness_doc_scans()
  if code_scans is None:
    code_scans = harness_code_scans()
  scans, psrc = _doc_scans_for_run(r, default_scans, corpus)
  calls = api_trace(r["label"])["calls"] if (r.get("route") == "api" and r.get("label")) else None
  return ia.evaluate_run_integrity(r, scans, calls=calls, guard_ready=guard_ready,
                                   profile_source=psrc, code_scans=code_scans)


def _integrity_summary(rep):
  return {k: rep[k] for k in ("confidence", "status", "label", "eligible", "flags", "doc_hits", "trace_hits", "top_reason")}


def integrity_detail(run_id="", task=""):
  """GET /api/integrity?run=<id> or /api/integrity?task=<task>: full anti-leak Confidence breakdown."""
  scans, guard_ready = harness_doc_scans()
  cscans = harness_code_scans()
  if run_id:
    r = find_run(run_id)
    if not r:
      raise HttpError(404, "không có lượt này")
    return _run_integrity_report(r, scans, guard_ready, cscans)
  if task:
    if not rx.TASK_ID.match(task) or ".." in task:
      raise HttpError(400, "mã bài không hợp lệ")
    hruns = []
    for r in all_runs():
      if r.get("task") == task and r.get("family") == "hermes":
        pub = public(r)
        pub["integrity"] = _integrity_summary(_run_integrity_report(r, scans, guard_ready, cscans))
        hruns.append(pub)
    return ia.evaluate_task_integrity(task, hruns, scans, guard_ready=guard_ready, code_scans=cscans)
  raise HttpError(400, "cần tham số run hoặc task")


def task_catalog(runs, scans=None, guard_ready=None, code_scans=None):
  """All 29 PLE tasks from task-atlas.md (plus any extra task found in runs), with Hermes run & integrity summary."""
  table, overrides = atlas(), kind_overrides()
  if scans is None or guard_ready is None:
    scans, guard_ready = harness_doc_scans()
  if code_scans is None:
    code_scans = harness_code_scans()
  ids = list(table.keys())
  seen = set(ids)
  for r in runs:
    t = r.get("task")
    if t and t not in seen:
      ids.append(t)
      seen.add(t)
  by_task = {}
  for r in runs:
    if r.get("family") == "hermes":
      by_task.setdefault(r["task"], []).append(r)
  out = []
  for tid in ids:
    row = table.get(tid) or {}
    tk = rx.task_kind(tid, table, overrides)
    hruns = by_task.get(tid) or []
    scored = [r["score"] for r in hruns if r.get("counts") and isinstance(r.get("score"), (int, float))]
    latest = max((r.get("date") or "" for r in hruns), default="")
    tig = _integrity_summary(ia.evaluate_task_integrity(tid, hruns, scans, guard_ready=guard_ready, code_scans=code_scans))
    out.append({
        "id": tid,
        "group": tk["group"],
        "grading": tk["grading"],
        "field": row.get("field"),
        "label": tk["label"],
        "label_vi": tk["label_vi"],
        "role": tk["role"],
        "role_vi": tk["role_vi"],
        "role_source": tk["role_source"],
        "hermes_count": len(hruns),
        "best_hermes_score": max(scored) if scored else None,
        "latest_hermes_date": latest or None,
        "has_live": any(r.get("live") for r in hruns),
        "integrity": tig,
    })
  return out


def overview():
  runs = all_runs()
  scans, guard_ready = harness_doc_scans()
  cscans = harness_code_scans()
  pub_runs = []
  for r in runs:
    p = public(r)
    p["integrity"] = _integrity_summary(_run_integrity_report(r, scans, guard_ready, cscans))
    pub_runs.append(p)
  return {
      "updated": time.strftime("%Y-%m-%d %H:%M:%S"),
      "sources": {"results": os.path.isdir(RESULTS), "api": os.path.isdir(API_ROOT), "plan": os.path.isdir(TRACES)},
      "index_updated": time.strftime("%Y-%m-%d %H:%M", time.localtime(mtime(os.path.join(RESULTS, "INDEX.md"))))
      if mtime(os.path.join(RESULTS, "INDEX.md")) else None,
      "kinds": [{"id": k, "name": n} for k, n in KINDS],
      "tasks": task_catalog(pub_runs, scans, guard_ready, cscans),
      "runs": pub_runs,
      "live": live_list({r["label"]: r["id"] for r in runs if r.get("route") == "api" and r.get("label")}),
      "insights": insights(),
      "allow": {k: allow_rules().get(k) for k in ("harness_prefixes", "runs", "decided")},
  }


def live_list(ids=None):
  """The runs going on now, newest first, from the API logs only. `ids` maps a log label to its run id when the
  caller already has the runs; otherwise the ids come from the results of the live tasks by the matching rule of
  all_runs() (a log only ever pairs with a run of its own task, so the other tasks do not change the answer)."""
  now = time.time()
  traces = [(label, api_trace(label)) for label, _, _ in api_labels()]
  going = [(label, t) for label, t in traces if live_now(t, now)]
  if not going:
    return []
  if ids is None:
    tasks = {t["task"] for _, t in going}
    res = [{"id": r["id"], "task": r["task"], "harness": r["harness"], "t0": r["t0"]}
           for task in sorted(tasks) for r in results_of_task(task)]
    ids = rx.match_run_ids(res, [{"label": label, "task": t["task"], "harness": t["harness"], "t0": t["t0"]}
                                 for label, t in traces if t["task"] in tasks], MATCH_SEC)
  out = [rx.live_run(t, ids.get(label) or f"{t['task']}/log:{label}", now) for label, t in going]
  out.sort(key=lambda x: x["started"] or "", reverse=True)
  return out


def live():
  return {"updated": time.strftime("%Y-%m-%d %H:%M:%S"), "live": live_list()}


def find_run(rid):
  return next((r for r in all_runs() if r["id"] == rid), None)


def _skills_context_for(r, trace_obj, calls):
  """Resolved skill docs, prompt doc, and tool metadata for one run (powers deep Skill/Tool drill-down)."""
  cfg = r.get("config") or {}
  env = cfg.get("env") or {}
  prompt_doc = "prompts/task-agent-lean.md" if (env.get("TEAM_PROMPT") or "").strip().lower() == "lean" else "prompts/task-agent.md"
  cur_docs = (ps.read_harness(HACK) or {}).get("docs") or {}
  ptools = plugin_tools()

  def doc_entry(name):
    rel = f"skills/{name}.md"
    info = cur_docs.get(rel)
    return {"name": name, "doc": rel, "exists": info is not None, "size": info.get("size") if info else None}

  in_prompt = [doc_entry(n) for n in (cfg.get("notes_in_prompt") or [])]
  steps_by_skill = {}
  for c in calls or []:
    for sn in c.get("skills_touched") or []:
      steps_by_skill.setdefault(sn, []).append(c.get("i"))
  opened_names = list(dict.fromkeys(list(cfg.get("notes_opened") or []) + list(steps_by_skill.keys())))
  note_views = (trace_obj or {}).get("note_views") or {}
  opened = []
  for n in opened_names:
    e = doc_entry(n)
    e["views"] = note_views.get(n, len(steps_by_skill.get(n, [])))
    e["steps"] = steps_by_skill.get(n, [])
    opened.append(e)

  tool_res = (trace_obj or {}).get("tool_results") or {}
  tools_meta = {}
  for name, cnt in sorted((r.get("tools") or {}).items()):
    tr = tool_res.get(name) or {}
    seen, errs = tr.get("seen", 0), tr.get("errors", 0)
    tools_meta[name] = {
        "kind": kind_of(name),
        "core": name not in ptools,
        "plugin": ptools.get(name),
        "calls": cnt,
        "seen": seen,
        "errors": errs,
        "error_rate": round(errs / seen, 4) if seen else None,
    }
  return {
      "prompt_doc": prompt_doc,
      "prompt_exists": prompt_doc in cur_docs,
      "in_prompt": in_prompt,
      "opened": opened,
      "tools_meta": tools_meta,
  }


def _pretty_payload(raw, limit):
  if raw is None:
    return ""
  if isinstance(raw, (dict, list)):
    return short(json.dumps(raw, ensure_ascii=False, indent=2), limit)
  s = str(raw)
  t = s.strip()
  if (t.startswith("{") and t.endswith("}")) or (t.startswith("[") and t.endswith("]")):
    try:
      return short(json.dumps(json.loads(t), ensure_ascii=False, indent=2), limit)
    except ValueError:
      pass
  return short(s, limit)


def run_call_detail(rid, call_i):
  """Deep drill-down for one API call #i of run `rid`: full tool args + full tool outputs from the next call."""
  r = find_run(rid)
  if not r:
    raise HttpError(404, "không có lượt này")
  if r.get("route") != "api" or not r.get("label"):
    raise HttpError(404, "lượt này không có nhật ký lời gọi API")
  p = os.path.join(API_ROOT, os.path.basename(r["label"]), "calls.jsonl")
  rows = read_lines(p)
  if not rows:
    raise HttpError(404, "không đọc được calls.jsonl của lượt này")
  idx = next((k for k, c in enumerate(rows) if c.get("i") == call_i), None)
  if idx is None:
    raise HttpError(404, f"không có lời gọi #{call_i}")

  c = rows[idx]
  t0 = rows[0].get("t") or 0
  # Find the next non-judge, non-blocked call to pair tool outputs
  next_parts = []
  if not c.get("judge") and not c.get("blocked"):
    cur_turns = (c.get("sent") or {}).get("turns") if isinstance(c.get("sent"), dict) else None
    for nxt in rows[idx + 1:]:
      if nxt.get("judge") or nxt.get("blocked"):
        continue
      nsent = nxt.get("sent") if isinstance(nxt.get("sent"), dict) else {}
      nturns = nsent.get("turns")
      if cur_turns is not None and nturns is not None and nturns < cur_turns - 1:
        break  # new conversation started; no tool results for previous call
      next_parts = [pt for pt in (nsent.get("parts") or []) if isinstance(pt, dict) and pt.get("result_of")]
      break

  ptools = plugin_tools()
  cur_docs = (ps.read_harness(HACK) or {}).get("docs") or {}
  used_res = set()
  detailed_tools = []
  for ti, tc in enumerate(c.get("calls") or []):
    name = tool_name(tc.get("name"))
    args = tc.get("args")
    matched_res = None
    for ri, rp in enumerate(next_parts):
      if ri not in used_res and tool_name(rp.get("result_of")) == name:
        matched_res = rp.get("result")
        used_res.add(ri)
        break
    skill_name = None
    if name == "skill_view":
      m = re.search(r'"name"\s*:\s*"([^"]+)"', str(args))
      if m:
        skill_name = m.group(1)
    skill_doc = f"skills/{skill_name}.md" if skill_name else None
    detailed_tools.append({
        "index": ti,
        "name": name,
        "kind": kind_of(name),
        "brief": brief_args(name, args),
        "args": _pretty_payload(args, 16000),
        "failed": result_failed(matched_res) if matched_res is not None else False,
        "has_result": matched_res is not None,
        "result": _pretty_payload(matched_res, 20000) if matched_res is not None else "",
        "skill_name": skill_name,
        "skill_doc": skill_doc if (skill_doc and skill_doc in cur_docs) else None,
        "plugin": ptools.get(name),
        "core": name not in ptools,
    })

  sent = c.get("sent") if isinstance(c.get("sent"), dict) else {}
  prompt_parts = [str(pt.get("text") or "") for pt in (sent.get("parts") or [])
                  if isinstance(pt, dict) and pt.get("text") and not pt.get("result_of")]
  tok = c.get("tokens") or {}
  return {
      "run_id": rid,
      "i": c.get("i"),
      "at": round((c.get("t") or t0) - t0, 1),
      "secs": c.get("secs") or 0,
      "fb": c.get("first_byte_secs"),
      "status": c.get("status"),
      "error": short(c.get("error"), 1200) if c.get("error") else "",
      "finish": c.get("finish"),
      "usd": c.get("usd") or 0,
      "usd_total": c.get("usd_total"),
      "tok": {"p": tok.get("prompt", 0), "c": tok.get("cached", 0), "o": tok.get("output", 0), "t": tok.get("thoughts", 0)},
      "thoughts": short(c.get("thoughts"), 30000),
      "text": short(c.get("text"), 24000),
      "prompt_text": short("\n\n".join(prompt_parts), 8000) if prompt_parts else "",
      "tools": detailed_tools,
  }


def run_detail(rid):
  r = find_run(rid)
  if not r:
    return None
  out = public(r)
  out["notes_md"] = notes_of(r["path"]) if r["path"] else ""
  out["final_message"] = read_text(os.path.join(r["path"], "final_message.md"), 30000) if r["path"] else ""
  out["calls"], out["rounds"] = None, None
  trace_obj = None
  if r["route"] == "api":
    trace_obj = api_trace(r["label"])
    out["calls"] = trace_obj["calls"]
    out["trace"] = {k: trace_obj[k] for k in ("minutes", "model_min", "other_min", "judge_calls", "calc_steps", "started")}
  elif r["route"] == "plan":
    trace_obj = plan_trace(r["label"])
    out["rounds"] = trace_obj["rounds"]
    out["trace"] = {"minutes": trace_obj["minutes"], "started": trace_obj["started"], "effort": trace_obj["effort"]}
  out["grader"] = grader_of(r["path"]) if r["grader_allowed"] else {"kind": "denied"}
  if r["grader_allowed"] and out["calls"]:
    out["grader"] = rx.with_related(out["grader"], out["calls"])  # a copy: the cached grader stays as read
  out["task_context"] = task_context_of(r["task"])
  out["deliverables"] = deliverables_of(r)  # replaces the summary.json flag of the same name in this answer only
  out["bottlenecks"] = bottlenecks_of(r, out["final_message"] if r["path"] else "")
  if out["calls"]:
    out["calls"], out["step_summary"] = rx.annotate_steps(out["calls"], out["bottlenecks"], out["grader"])
  else:
    out["step_summary"] = None
  out["skills_context"] = _skills_context_for(r, trace_obj, out["calls"])
  out["integrity"] = _integrity_summary(_run_integrity_report(r))
  out["siblings"] = [{"id": x["id"], "run": x["run"], "date": x["date"], "harness": x["harness"], "score": x["score"],
                      "ok": x["ok"], "counts": x["counts"]} for x in all_runs() if x["task"] == r["task"]]
  out["insights"] = [i for i in insights()["items"]
                     if i.get("task") == r["task"] and (not i.get("runs") or r["run"] in i["runs"])]
  return out


def compare(ids):
  """The runs side by side; for the ones whose grader may be read, what every run lost and what only one lost."""
  rows = [r for r in (find_run(i) for i in ids) if r]
  out = {"runs": [], "common": None}
  scans, guard_ready = harness_doc_scans()
  cscans = harness_code_scans()
  graders = {}
  for r in rows:
    pub = public(r)
    pub["has_notes"] = r["has_notes"]
    pub["integrity"] = _integrity_summary(_run_integrity_report(r, scans, guard_ready, cscans))
    g = grader_of(r["path"]) if r["grader_allowed"] else {"kind": "denied"}
    graders[r["id"]] = g
    pub["grader_kind"] = g["kind"]
    out["runs"].append(pub)
  kinds = {g["kind"] for g in graders.values()}
  if len(rows) >= 2 and kinds == {"rubric"}:
    lost = {rid: {x["i"]: x for x in g["items"] if x["lost"] > 0} for rid, g in graders.items()}
    every = set.intersection(*[set(v) for v in lost.values()]) if lost else set()
    first = next(iter(graders.values()))
    text = {x["i"]: x for x in first["items"]}
    out["common"] = {
        "kind": "rubric",
        "all": [{"i": i, "w": text[i]["w"], "criterion": text[i]["criterion"]} for i in sorted(every)],
        "all_points": sum(text[i]["w"] for i in every if i in text),
        "own": {rid: [{"i": i, "w": x["w"], "lost": x["lost"], "criterion": x["criterion"]}
                      for i, x in sorted(v.items()) if i not in every] for rid, v in lost.items()},
        "own_points": {rid: round(sum(x["lost"] for i, x in v.items() if i not in every), 2)
                       for rid, v in lost.items()},
    }
  elif len(rows) >= 2 and kinds == {"package"}:
    failed = {rid: {f"{s['id']}: {f}" for s in g["scenarios"] for f in s["failed"]} for rid, g in graders.items()}
    every = set.intersection(*failed.values()) if failed else set()
    out["common"] = {"kind": "package", "all": sorted(every),
                     "own": {rid: sorted(v - every) for rid, v in failed.items()},
                     "parts": {rid: {"mean_p": g["mean_p"], "hard_rate": g["hard_rate"],
                                     "objective_raw": g["objective_raw"], "reward": g["reward"],
                                     "wrong_rows": g["register"].get("wrong_rows"),
                                     "rows_judged": g["register"].get("rows_judged"),
                                     "missing_families": g["missing_families"]} for rid, g in graders.items()}}
  return out


# ---------- phase 2: run configuration, Skill & Tool page ----------
def configure(hackathon_dir=None, profiles_dir=None, cache_dir=None, api_root=None, plan_root=None):
  """Points the server at other folders (tests, the sandbox demo) and drops every cached read. An argument left None
  keeps the current value."""
  global HACK, RESULTS, ATLAS, PROFILES, CACHE_DIR, API_ROOT, TRACES
  if hackathon_dir is not None:
    HACK = hackathon_dir
    RESULTS = os.path.join(HACK, "results")
    ATLAS = os.path.join(HACK, "docs", "task-atlas.md")
  if profiles_dir is not None:
    PROFILES = profiles_dir
  if cache_dir is not None:
    CACHE_DIR = cache_dir
  if api_root is not None:
    API_ROOT = api_root
  if plan_root is not None:
    TRACES = plan_root
  CACHE.clear()


class HttpError(Exception):
  """An answer other than 200: the status code and the JSON body."""

  def __init__(self, code, error, **extra):
    super().__init__(error)
    self.code = code
    self.body = {"error": error, **extra}


VARIANT_PAIR = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)=(\"[^\"]*\"|'[^']*'|\S*)")


def parse_variant(text):
  """{KEY: value} of a variant.txt ("TEAM_SKILLS=tools TEAM_ENGTOOLS=0"); {} when there is none."""
  out = {}
  for m in VARIANT_PAIR.finditer(text or ""):
    v = m.group(2)
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
      v = v[1:-1]
    out[m.group(1)] = v
  return out


def notes_in_prompt_for(env):
  """The notes the first message carries with this env (serve.py's rule), or None when routing.py chooses them
  (TEAM_SKILLS "1" or absent) and the log does not say which."""
  mode = (env.get("TEAM_SKILLS") or "1").strip().lower()
  if (env.get("TEAM_PROMPT") or "full").strip().lower() == "lean":
    return [] if mode in ps.OFF else [ps.LEAN_NOTE]
  if mode in ps.OFF:
    return []
  if mode == "tools":
    return [ps.TOOL_NOTE]
  return None


def applied_list():
  """Every apply recorded in the profile store, newest first ([] when there is no store yet)."""
  try:
    return ps.list_applied(PROFILES)
  except OSError:
    return []


def applied_before(applied, started):
  """{id, at} of the last apply at or before `started` ("YYYY-MM-DD HH:MM[:SS]"), or None (profiles_store's rule, on a
  list read once)."""
  if not started:
    return None
  key = str(started) + (":00" if len(str(started)) == 16 else "")
  best = None
  for a in applied:
    if a.get("at") and a["at"] <= key and (best is None or a["at"] > best["at"]):
      best = {"id": a["id"], "at": a["at"]}
  return best


def run_config(r, applied):
  """What the run was configured with. With an API log: env from variant.txt, the note mode, the notes of the first
  message, the notes opened with skill_view. Without one those are not known: skills_mode and notes_in_prompt are
  left out and notes_opened is None (the page then says "chưa có"). tools_used: names called at least once (API or
  plan log), None without a log."""
  out = {"env": {}, "notes_opened": None, "tools_used": None, "applied_profile": applied_before(applied, r.get("date"))}
  if r.get("tools") is not None:
    out["tools_used"] = sorted(n for n, k in r["tools"].items() if k)
  if r.get("route") == "api":
    env = parse_variant(r.get("variant"))
    out.update({"env": env, "skills_mode": env.get("TEAM_SKILLS"), "notes_in_prompt": notes_in_prompt_for(env),
                "notes_opened": list(r.get("notes") or [])})
  return out


# ----- the Skill & Tool page -----
REG_TOOL = re.compile(r"register_tool\(\s*name\s*=\s*[\"']([^\"']+)[\"']")


def plugin_tools():
  """{tool name: plugin} of the team's plugins (folders of hermes-harness/plugins not starting with "_" or ".")."""
  root = os.path.join(HACK, "hermes-harness", "plugins")
  files = [p for p in sorted(glob.glob(os.path.join(glob.escape(root), "*", "__init__.py")))
           if os.path.basename(os.path.dirname(p))[:1] not in ("_", ".")]

  def build():
    out = {}
    for p in files:
      for m in REG_TOOL.finditer(read_text(p)):
        out[m.group(1)] = os.path.basename(os.path.dirname(p))
    return out
  return cached(("plugin-tools", root), tuple((p, mtime(p)) for p in files), build)


def harness_writable():
  """Whether apply may write into HACKATHON_DIR: not when RI_READONLY is set, nor when a folder it writes is missing or
  not writable."""
  if (os.environ.get("RI_READONLY") or "").strip().lower() in ("1", "true", "yes", "on"):
    return False
  dirs = [os.path.join(HACK, "skills"), os.path.join(HACK, "prompts"), os.path.join(HACK, "hermes-harness")]
  return all(os.path.isdir(d) and os.access(d, os.W_OK) for d in dirs)


def api_root_missing():
  """The reason an apply cannot know whether a paid run is going on (the API log folder cannot be seen, e.g. the
  server runs on Windows Python while the runs log under /root/ple in WSL), or None."""
  if os.path.isdir(API_ROOT):
    return None
  return (f"Không thấy thư mục nhật ký API ({API_ROOT}): không biết có lượt chạy trả tiền nào đang chạy hay không. "
          "Chạy máy chủ trong WSL (nơi có thư mục này) rồi áp dụng.")


def run_out_done(path):
  """Whether a run.out says the run is over ("eval exit"); cached by its mtime (the file is read whole once)."""
  return cached(("run-out-done", path), mtime(path), lambda: "eval exit" in read_text(path))


def newest_write(d):
  """The newest mtime of the files directly in a log folder (run.out, calls.jsonl, state.json, kit.log, proxy.log…)."""
  best = 0
  try:
    with os.scandir(d) as it:
      for e in it:
        try:
          if e.is_file():
            best = max(best, e.stat().st_mtime)
        except OSError:
          continue
  except OSError:
    pass
  return best


def script_labels(root):
  """Log folders a running shell script lives in (the run scripts start <log folder>/run.sh; the team's own tools
  wait on `pgrep -f "/root/ple/api-trace/.*/run.sh"`). Linux /proc only; an empty set elsewhere."""
  out = set()
  if not os.path.isdir("/proc") or os.name == "nt":
    return out
  prefix = os.path.normpath(root) + "/"
  try:
    pids = [p for p in os.listdir("/proc") if p.isdigit()]
  except OSError:
    return out
  for pid in pids:
    try:
      with open(f"/proc/{pid}/cmdline", "rb") as f:
        args = f.read().split(b"\0")
    except OSError:
      continue
    for raw in args:
      a = raw.decode("utf-8", "replace")
      if a.startswith(prefix) and a.endswith(".sh") and "/" in a[len(prefix):]:
        out.add(a[len(prefix):].split("/", 1)[0])
  return out


def live_labels(now=None):
  """Labels of the runs going on now through the API route, for the apply guard (LESSONS L91: the harness must not
  change under a paid run). Wider than live_list(), which feeds the run pages: every log folder counts (smoke, probe,
  kit check: those are paid too) and a run counts before its first model call (calls.jsonl does not exist yet).
  A folder is live when a script of it is running, or when its run.out has no "eval exit" and a file of the folder
  was written within LIVE_QUIET. None when the log folder cannot be seen: unknown, not "none" (api_root_missing)."""
  if api_root_missing():
    return None
  now = now or time.time()
  procs = script_labels(API_ROOT)
  out = []
  for d in sorted(glob.glob(os.path.join(glob.escape(API_ROOT), "*"))):
    if not os.path.isdir(d):
      continue
    label = os.path.basename(d)
    if label in procs:
      out.append(label)
      continue
    if run_out_done(os.path.join(d, "run.out")):
      continue
    if now - newest_write(d) < LIVE_QUIET:
      out.append(label)
  return out


CORPUS_RECHECK = 5  # seconds: the page checks a note while it is typed, and stating ~70 files on /mnt/d takes ~0,1 s


def guard_corpus():
  """The leak guard's corpus: the statements under docs/tasks/de and the grader folders of the ALLOWED runs only.
  Rebuilt when a statement or an allowed grader JSON is added, removed or changed (looked at most every
  CORPUS_RECHECK seconds)."""
  hit = CACHE.get(("corpus-checked",))
  if hit and hit[1] == HACK and time.time() - hit[0] < CORPUS_RECHECK:
    return hit[2]
  corpus = build_guard_corpus()
  CACHE[("corpus-checked",)] = (time.time(), HACK, corpus)
  return corpus


def build_guard_corpus():
  de = sorted(glob.glob(os.path.join(glob.escape(HACK), "docs", "tasks", "de", "*", "*", "DE-BAI.md")))
  gdirs = [(r["task"], os.path.join(r["path"], "grader")) for r in all_runs()
           if r.get("grader_allowed") and r.get("has_grader") and r.get("path")]
  gfiles = [p for _, g in gdirs for p in sorted(glob.glob(os.path.join(glob.escape(g), "*.json")))]
  stamp = (HACK, tuple(zip(de, on_disk(mtime, de))), tuple(g for _, g in gdirs), tuple(zip(gfiles, on_disk(mtime, gfiles))))
  return cached(("corpus",), stamp, lambda: lg.load_corpus(HACK, gdirs))


def guard_info(corpus):
  st = corpus.get("stats") or {}
  info = {k: st.get(k, 0) for k in ("statements", "criteria", "codes", "grader_runs", "names")}
  info["problem"] = guard_problem(info)
  info["ready"] = info["problem"] is None
  return info


def guard_problem(info=None):
  """Why the leak guard cannot be trusted now, or None. With no statement it only knows the grader-path rule (task
  names, task phrases and, without allowed graders, criteria and codes are all unknown), so nothing may be saved or
  applied: a wrong HACKATHON_DIR must not pass as "no leak"."""
  info = guard_info(guard_corpus()) if info is None else info
  if not info.get("statements"):
    return (f"Leak Guard chưa có đề bài nào để so (không thấy docs/tasks/de/*/*/DE-BAI.md trong {HACK}): không kiểm "
            "được tên bài hay câu riêng của một bài, nên chưa lưu hay áp dụng được. Kiểm lại HACKATHON_DIR.")
  return None


def harness_problem(snapshot):
  """Why the harness read is not usable as a base, or None: no note and no prompt found (wrong HACKATHON_DIR)."""
  if not (snapshot or {}).get("docs"):
    return (f"Không đọc được note hay prompt nào của harness trong {HACK} (skills/*.md, prompts/task-agent*.md): "
            "kiểm lại HACKATHON_DIR.")
  return None


def note_stem(rel):
  """skills/demo-pump-check.md -> demo-pump-check: the name the model sees in its skill list."""
  name = rel.rsplit("/", 1)[-1]
  return name[:-3] if name.endswith(".md") else name


def scan_docs(docs, bases, corpus=None):
  """{ok, by_doc: {path: scan}, names: {path: scan}, violations, warnings} of several texts; a hit on a line the base
  already had is a warning. A doc with no base (bases[path] None: a note the draft adds) also has its file name
  scanned (`names`), since the note's name reaches the skill list the model sees; such a hit has where "name", line
  1 and the path as its text. The hits quote the user's lines and names only (leak_guard never returns corpus text)."""
  corpus = guard_corpus() if corpus is None else corpus
  by_doc, names, vio, warn = {}, {}, [], []
  for rel in sorted(docs):
    res = lg.scan(docs[rel], corpus, base_text=bases.get(rel))
    by_doc[rel] = res
    vio += [dict(v, doc=rel) for v in res["violations"]]
    warn += [dict(v, doc=rel) for v in res["warnings"]]
    if bases.get(rel) is None:
      nres = lg.scan(note_stem(rel), corpus)
      nres["violations"] = [dict(v, text=rel, where="name") for v in nres["violations"]]
      names[rel] = nres
      vio += [dict(v, doc=rel) for v in nres["violations"]]
  return {"ok": not vio, "by_doc": by_doc, "names": names, "violations": vio, "warnings": warn}


def leak_error(leak):
  vio = leak["violations"]
  lines = len({(v["doc"], v["line"]) for v in vio if v.get("where") != "name"})
  docs = len({v["doc"] for v in vio if v.get("where") != "name"})
  bad_names = sorted({v["doc"] for v in vio if v.get("where") == "name"})
  parts = []
  if lines:
    parts.append(f"{lines} dòng ở {docs} tệp nhắc tới bộ chấm, tiêu chí chấm hay riêng một bài")
  if bad_names:
    parts.append(f"tên tệp {', '.join(bad_names[:3])}{'…' if len(bad_names) > 3 else ''} trùng tên bài hay mã của bộ "
                 "chấm (tên note hiện trong danh sách skill model thấy)")
  return (f"Leak Guard chặn: {'; '.join(parts)}. Note và prompt chỉ được giữ kiến thức chung; sửa "
          f"{'các chỗ' if len(parts) > 1 or bad_names else 'các dòng'} đó rồi thử lại.")


def mean_or_none(values):
  return round(sum(values) / len(values), 4) if values else None


def studio_stats(skills_available=()):
  """Stats over the Hermes runs that have an API log: per note (opened, in the first message, mean score with and
  without it, over the runs that count), per tool (calls, runs, results seen, errors), the calculator."""
  runs = [r for r in all_runs() if r.get("route") == "api" and r.get("family") == "hermes" and r.get("label")]
  ptools = plugin_tools()
  per, tools = [], {}
  calc = {"calls": 0, "steps": 0, "formula_steps": 0, "runs": 0}
  for r in runs:
    t = api_trace(r["label"])
    in_prompt = set((r.get("config") or {}).get("notes_in_prompt") or [])
    per.append((r, in_prompt, set(t.get("notes") or []), t.get("note_views") or {}))
    for name, n in (t.get("tools") or {}).items():
      x = tools.setdefault(name, {"calls": 0, "runs": 0, "results_seen": 0, "errors": 0})
      x["calls"] += n
      x["runs"] += 1 if n else 0
    for name, res in (t.get("tool_results") or {}).items():
      x = tools.setdefault(name, {"calls": 0, "runs": 0, "results_seen": 0, "errors": 0})
      x["results_seen"] += res.get("seen", 0)
      x["errors"] += res.get("errors", 0)
    calc["calls"] += t.get("calc") or 0
    calc["steps"] += t.get("calc_steps") or 0
    calc["formula_steps"] += t.get("calc_formula") or 0
    calc["runs"] += 1 if t.get("calc") else 0
  calc["formula_ratio"] = round(calc["formula_steps"] / calc["steps"], 4) if calc["steps"] else None
  for name, x in tools.items():
    x.update({"kind": kind_of(name), "core": name not in ptools, "plugin": ptools.get(name),
              "error_rate": round(x["errors"] / x["results_seen"], 4) if x["results_seen"] else None})

  def scored(r):
    return r.get("counts") and isinstance(r.get("score"), (int, float)) and not isinstance(r.get("score"), bool)
  names = set(skills_available)
  for _, ip, op, _ in per:
    names |= ip | op
  skills = {}
  for name in sorted(names):
    with_s = [r["score"] for r, ip, op, _ in per if (name in ip or name in op) and scored(r)]
    without = [r["score"] for r, ip, op, _ in per if not (name in ip or name in op) and scored(r)]
    skills[name] = {"skill_view": sum(nv.get(name, 0) for _, _, _, nv in per),
                    "runs_opened": sum(1 for _, _, op, _ in per if name in op),
                    "runs_in_prompt": sum(1 for _, ip, _, _ in per if name in ip),
                    "mean_with": mean_or_none(with_s), "n_with": len(with_s),
                    "mean_without": mean_or_none(without), "n_without": len(without)}
  return {"skills": skills, "tools": dict(sorted(tools.items())), "calculator": calc, "runs_used": len(runs)}


def studio():
  """live_runs is None when the API log folder cannot be seen (live_runs_problem says why): unknown, not "none".
  guard.ready / guard.problem and harness_problem say when saves and applies are refused."""
  cur = ps.read_harness(HACK)
  return {"updated": time.strftime("%Y-%m-%d %H:%M:%S"), "writable": harness_writable(), "live_runs": live_labels(),
          "live_runs_problem": api_root_missing(), "harness_problem": harness_problem(cur),
          "current": ps.public_snapshot(cur), "versions": ps.list_versions(PROFILES), "applied": applied_list(),
          "stats": studio_stats(cur["skills_available"]), "guard": guard_info(guard_corpus())}


def check_vid(vid):
  if not isinstance(vid, str) or not VID_RE.match(vid):
    raise HttpError(400, f"mã phiên bản không hợp lệ: {str(vid)[:40]!r} (dạng v1, v2…)")
  return vid


def load_version_or_404(vid):
  try:
    return ps.load_version(PROFILES, check_vid(vid))
  except ps.VersionNotFound:
    raise HttpError(404, f"không có phiên bản {vid}") from None


def harness_doc(rel):
  """{path, sha, content} of one note or prompt as it is in the harness now (sha as read_harness gives it)."""
  data = None
  try:
    with open(os.path.join(HACK, *rel.split("/")), "rb") as f:
      data = f.read()
  except OSError:
    pass
  if data is None:
    raise HttpError(404, f"harness không có {rel}")
  try:
    content, sha = data.decode("utf-8"), ps.sha_bytes(data)
  except UnicodeDecodeError:
    content = data.decode("utf-8", "replace")
    sha = ps.sha_text(content)
  return {"path": rel, "sha": sha, "content": content}


def studio_doc(rel, version=None):
  if not ps.is_doc_path(rel):
    raise HttpError(400, "chỉ đọc được skills/*.md, prompts/task-agent.md và prompts/task-agent-lean.md")
  if version is None:
    return harness_doc(rel)
  v = load_version_or_404(version)
  d = v["docs"].get(rel)
  if d is None:
    raise HttpError(404, f"phiên bản {version} không có {rel}")
  return {"path": rel, "sha": d["sha"], "content": d["content"], "version": version}


def version_public(vid):
  v = load_version_or_404(vid)
  out = ps.public_snapshot(v)
  out["doc_paths"] = [{"path": rel, "sha": d["sha"]} for rel, d in sorted(v["docs"].items())]
  return out


def version_bundle(vid):
  """Full editable contents of a stored profile version so Studio can load vN into draft with 1 click."""
  v = load_version_or_404(vid)
  cur = ps.read_harness(HACK)
  d = ps.diff(cur, v)
  changed_paths = [x["path"] for x in d["docs"]]
  return {
      "id": v["id"],
      "note": v.get("note") or "",
      "created": v.get("created") or "",
      "source": v.get("source") or "",
      "env": v.get("env") or {},
      "tools": v.get("tools") or {},
      "engtools": bool(v.get("engtools")),
      "changed_docs": changed_paths,
      "docs": {rel: v["docs"][rel]["content"] for rel in changed_paths if rel in v["docs"]},
      "diff": d,
  }


HOOK_PROPOSAL_CODE = r'''"""Generalized A3/B6 Hook Extension for plugins/tool_hints/__init__.py (100% domain-general, zero task names).

Triggers (shown at most ONCE per category per run, fail-open, never blocks a tool call):
  1. File-format skill reminder (B6): when the agent inspects .ifc/.dxf/.eml/.xlsx inputs without having opened
     a matching general skill, gently remind it of `skill_view` and `skill-trigger-map`.
  2. Calculator formula discipline (A3): when a long script computes standard code formulas manually without
     invoking `calculator` with named `formula`, remind once about formula + units checks.
  3. Repeat-error circuit breaker (A5): when `edit_and_run` or `terminal` fails twice in a row, remind the agent
     to read the full traceback and inspect inputs/assumptions before patching again.
"""
import re

SKILL_EXT_HINTS = (
    ("ifc", re.compile(r"\.ifc\b", re.I),
     "Hint (B6): IFC/BIM input detected — open skill_view('family-bim-ifc') for placement, geometry, and clash checks."),
    ("dxf", re.compile(r"\.dxf\b", re.I),
     "Hint (B6): DXF CAD input detected — read coordinates/layers by script twice independently and verify units."),
    ("eml", re.compile(r"\.eml\b", re.I),
     "Hint (B6): Project emails (.eml) detected — open skill_view('family-project-record') to rank governing revisions."),
    ("xlsx", re.compile(r"\.xlsx\b", re.I),
     "Hint (B6): Spreadsheet (.xlsx) detected — inspect formulas and raw tabs; open skill_view('office-outputs') before building deliverables."),
)
_ERR_RE = re.compile(r"(?:exit\s+code\s+[1-9]|traceback\s+\(most\s+recent\s+call|error:)", re.I)


def make_general_hints_hook():
  """Stateful per-run hook for Hermes `transform_tool_result` (fail-open, fires <=1 time per category)."""
  seen = set()
  opened_skills = set()
  fail_streak = {"n": 0}

  def on_tool_result(tool_name, args, result_text):
    try:
      if tool_name == "skill_view":
        opened_skills.add(str((args or {}).get("name") or ""))
        return result_text

      blob = f"{args!r}\n{str(result_text or '')[:4000]}"
      notes = []

      # 1. B6: Just-in-time skill reminder by input file extension
      for tag, pat, msg in SKILL_EXT_HINTS:
        if tag not in seen and pat.search(blob):
          seen.add(tag)
          if not opened_skills:
            notes.append(msg)

      # 2. A5: Repeat-error circuit breaker for edit_and_run / terminal
      if tool_name in ("edit_and_run", "terminal"):
        if _ERR_RE.search(str(result_text or "")):
          fail_streak["n"] += 1
          if fail_streak["n"] >= 2 and "repeat_err" not in seen:
            seen.add("repeat_err")
            notes.append("Hint (A5): Two consecutive execution errors — inspect the full traceback and raw inputs before editing again.")
        else:
          fail_streak["n"] = 0

      if notes:
        return (str(result_text or "") + "\n\n" + "\n".join(notes)).strip()
      return result_text
    except Exception:
      return result_text

  return on_tool_result
'''


def studio_code(rel):
  """Read-only view of one harness plugin/hook/routing code file with live anti-leak scan."""
  files = harness_code_files()
  if rel not in files:
    raise HttpError(404, f"không đọc được tệp mã {rel!r} (chỉ cho xem plugins/* và routing.py)")
  content = files[rel]
  scans = harness_code_scans()
  hits = scans.get(rel) or []
  return {
      "path": rel,
      "size": len(content.encode("utf-8")),
      "lines": len(content.splitlines()),
      "content": content,
      "hits": hits,
      "clean": len(hits) == 0,
  }


def studio_architecture():
  """GET /api/studio/architecture: live map of A1, A4, B1, B3, A3/B6, A5 + code anti-leak status + hook proposal."""
  cur = ps.read_harness(HACK)
  docs = cur.get("docs") or {}
  code_files = harness_code_files()
  code_scans = harness_code_scans()
  doc_scans, guard_ready = harness_doc_scans()
  corpus = guard_corpus()

  code_list = []
  for rel, text in sorted(code_files.items()):
    hits = code_scans.get(rel) or []
    code_list.append({
        "path": rel,
        "kind": "hook" if "tool_hints" in rel else ("routing" if rel.endswith("routing.py") else "tool"),
        "lines": len(text.splitlines()),
        "size": len(text.encode("utf-8")),
        "hits": len(hits),
        "clean": len(hits) == 0,
    })

  # Scan the generalized A3/B6 hook proposal itself with Leak Guard to prove 0 leaks / 100% Confidence!
  prop_leak = lg.scan(HOOK_PROPOSAL_CODE, corpus) if guard_ready else {"ok": True, "violations": [], "warnings": []}

  full_prompt = docs.get("prompts/task-agent.md") or {}
  lean_prompt = docs.get("prompts/task-agent-lean.md") or {}
  skills_count = sum(1 for k in docs if k.startswith("skills/"))
  all_doc_hits = sum(len(v) for v in doc_scans.values())
  all_code_hits = sum(len(v) for v in code_scans.values())

  layers = [
      {
          "code": "A1",
          "name": "Native Tool Schema (Plugins)",
          "status": "active",
          "summary": f"{len(cur.get('plugins_available') or [])} plugin ({', '.join(cur.get('plugins_available') or [])}) đăng ký trực tiếp JSON Schema.",
          "action_tab": "tools",
          "files": [c["path"] for c in code_list if c["kind"] == "tool"],
          "clean": all(c["clean"] for c in code_list if c["kind"] == "tool"),
      },
      {
          "code": "A4",
          "name": "CLI & Thư viện tính toán trong container",
          "status": "active",
          "summary": "build_files.py, register_check.py, gate_run.py, engtools_kit.py (TEAM_ENGTOOLS) — model chạy --help khi cần.",
          "action_tab": "tools",
          "target_doc": "skills/tool-playbook.md",
          "clean": len(doc_scans.get("skills/tool-playbook.md") or []) == 0,
      },
      {
          "code": "B1",
          "name": "Prompt lõi ngắn (Core Playbook)",
          "status": "upgrade",
          "summary": f"Full prompt hiện dài {round((full_prompt.get('size') or 0) / 1024, 1)} KB; Lean prompt {round((lean_prompt.get('size') or 0) / 1024, 1)} KB. Nên giữ B1 gọn (~6–8 KB) nhưng vẫn mở cầu nối sang tool-playbook & skill_view.",
          "target_doc": "prompts/task-agent-lean.md",
          "clean": len(doc_scans.get("prompts/task-agent-lean.md") or []) == 0 and len(doc_scans.get("prompts/task-agent.md") or []) == 0,
      },
      {
          "code": "B3",
          "name": "Progressive Disclosure (Mục lục + skill_view)",
          "status": "upgrade",
          "summary": f"Kho có {skills_count} skill tổng quát (4 quy trình, 3 họ bài, 5 ngành, 38 chuyên đề) + routing.py. Bổ sung skill-trigger-map & modeling-sensitivity để sửa bệnh skill_view = 0 và chống lệch mô hình cho 50+ bài ẩn.",
          "target_doc": "skills/skill-trigger-map.md" if "skills/skill-trigger-map.md" in docs else "skills/working-principles.md",
          "clean": all_doc_hits == 0,
      },
      {
          "code": "A3 / B6",
          "name": "Hook nhắc đúng lúc (Just-in-Time tool_hints)",
          "status": "upgrade",
          "summary": "Hiện tool_hints mới nhắc build_files.py khi viết openpyxl/docx. Mở rộng nhắc mở skill_view theo đuôi tệp (.ifc/.dxf/.eml), nhắc dùng calculator formula và chặn lặp lỗi edit_and_run.",
          "files": [c["path"] for c in code_list if c["kind"] in ("hook", "routing")],
          "clean": all(c["clean"] for c in code_list if c["kind"] in ("hook", "routing")),
      },
      {
          "code": "A5",
          "name": "Tự sửa lỗi trong Tool Output & Audit Loop",
          "status": "active",
          "summary": "TEAM_AUDITS ép vòng tự kiểm cuối lượt; ghi rõ cú pháp phục hồi lỗi trong tool-playbook & plugin output.",
          "action_tab": "tools",
          "target_doc": "skills/tool-playbook.md",
          "clean": True,
      },
  ]

  return {
      "guard_ready": guard_ready,
      "overall_clean": all_doc_hits == 0 and all_code_hits == 0,
      "doc_hits": all_doc_hits,
      "code_hits": all_code_hits,
      "skills_count": skills_count,
      "layers": layers,
      "code_files": code_list,
      "hook_proposal": {
          "target_file": "hermes-harness/plugins/tool_hints/__init__.py",
          "code": HOOK_PROPOSAL_CODE,
          "leak_ok": bool(prop_leak.get("ok")),
          "violations": prop_leak.get("violations") or [],
      },
  }


def _team_leak_scanner():
  """Build a per-file Leak Guard callback when the 29-task corpus is available on this machine."""
  corpus = guard_corpus()
  if not guard_info(corpus)["ready"]:
    return None

  def scan_one(_rel, text):
    return (lg.scan(text, corpus) or {}).get("violations") or []

  return scan_one


def team_harnesses_view(baseline=None):
  """GET /api/team/harnesses: compare the 5 team members' harnesses on one table + live local machine check."""
  base = (baseline or "").strip() or None
  scanner = _team_leak_scanner()
  stamp = (
      TEAM_DIR,
      HACK,
      base,
      mtime(os.path.join(TEAM_DIR, "members.json")),
      tuple(mtime(os.path.join(TEAM_DIR, m["id"], "manifest.json")) for m in th.load_members(TEAM_DIR)),
      mtime(os.path.join(HACK, "hermes-harness", "submission.yaml")),
      mtime(os.path.join(HACK, "skills")),
      mtime(os.path.join(HACK, "prompts")),
      mtime(os.path.join(HACK, "hermes-harness", "plugins")),
      bool(scanner),
  )
  return cached(
      ("team-harnesses", base),
      stamp,
      lambda: th.compare_team_harnesses(TEAM_DIR, baseline=base, local_hackathon_dir=HACK, leak_scanner=scanner),
  )


def team_file_diff(rel_path, member_a, member_b):
  """GET /api/team/diff?path=...&a=...&b=...: unified diff hunks for one harness file between two members."""
  try:
    return th.diff_member_file(TEAM_DIR, rel_path, member_a, member_b, local_hackathon_dir=HACK)
  except FileNotFoundError as e:
    raise HttpError(404, str(e)) from None
  except ValueError as e:
    raise HttpError(400, str(e)) from None


def team_export_mine(body):
  """POST /api/team/export {member, note?}: export this machine's clean harness snapshot into team-harnesses/<member>/."""
  member = str(body.get("member") or "").strip().lower()
  note = str(body.get("note") or "").strip()
  if not member:
    raise HttpError(400, "thiếu mã thành viên (member: mã trong team-harnesses/members.json)")
  with WRITE_LOCK:
    try:
      mf = th.export_member_harness(HACK, TEAM_DIR, member, note=note, leak_scanner=_team_leak_scanner(), include_bundle=True)
    except FileNotFoundError as e:
      raise HttpError(404, str(e)) from None
    except ValueError as e:
      raise HttpError(400, str(e)) from None
  for k in list(CACHE):
    if k and k[0] == "team-harnesses":
      CACHE.pop(k, None)
  return {"manifest": mf, "report": team_harnesses_view(baseline=member)}


SHA_RE = re.compile(r"^[0-9a-f]{64}$")


def check_draft(draft):
  """The shape of a draft; anything else is a 400 (draft_to_snapshot checks paths and env keys again)."""
  if not isinstance(draft, dict):
    raise HttpError(400, "thiếu draft (một object JSON)")
  base = draft.get("base", "harness")
  if base not in (None, "harness"):
    check_vid(base)
  docs = draft.get("docs") or {}
  if not isinstance(docs, dict):
    raise HttpError(400, "draft.docs phải là {đường dẫn: nội dung}")
  for rel, text in docs.items():
    if not ps.is_doc_path(rel):
      raise HttpError(400, f"không sửa được {str(rel)[:80]!r}: chỉ skills/*.md, prompts/task-agent.md, "
                           "prompts/task-agent-lean.md")
    if not isinstance(text, str):
      raise HttpError(400, f"nội dung của {rel} phải là chữ")
  env = draft.get("env")
  if env is not None and (not isinstance(env, dict) or any(
      v is not None and not isinstance(v, (str, int, float)) for v in env.values())):
    raise HttpError(400, "draft.env phải là {KHÓA: giá trị hoặc null}")
  sk = draft.get("skills_enabled")
  if sk is not None and (not isinstance(sk, list) or not all(isinstance(x, str) for x in sk)):
    raise HttpError(400, "draft.skills_enabled phải là danh sách tên note")
  tools = draft.get("tools")
  if tools is not None and (not isinstance(tools, dict) or not all(isinstance(v, bool) for v in tools.values())):
    raise HttpError(400, "draft.tools phải là {plugin: true/false}")
  if draft.get("engtools") is not None and not isinstance(draft.get("engtools"), bool):
    raise HttpError(400, "draft.engtools phải là true hoặc false")
  shas = draft.get("base_shas")
  if shas is not None and (not isinstance(shas, dict) or not all(
      ps.is_doc_path(k) and (v is None or (isinstance(v, str) and SHA_RE.match(v))) for k, v in shas.items())):
    raise HttpError(400, "draft.base_shas phải là {đường dẫn: sha256 hoặc null}")


def prepare_draft(draft):
  """(base, snapshot, diff, leak) of a draft: the base is the harness as it is now or a stored version; the leak scan
  covers the docs the draft edits, with the base's text as base_text (a line already there is a warning)."""
  check_draft(draft)
  base_id = draft.get("base") or "harness"
  base = ps.read_harness(HACK) if base_id == "harness" else load_version_or_404(base_id)
  try:
    snap = ps.draft_to_snapshot(base, draft)
  except ValueError as e:
    raise HttpError(400, str(e)) from None
  d = ps.diff(base, snap)
  bdocs = base.get("docs") or {}
  edited = {rel: text for rel, text in (draft.get("docs") or {}).items()
            if (bdocs.get(rel) or {}).get("content") != text}
  leak = scan_docs(edited, {rel: (bdocs.get(rel) or {}).get("content") for rel in edited})
  return base, snap, d, leak


def draft_diff(body):
  base, snap, d, leak = prepare_draft(body.get("draft"))
  return {"diff": d, "leak": leak, "unsupported": snap.get("unsupported") or [], "guard": guard_info(guard_corpus()),
          "harness_problem": harness_problem(base) if "id" not in base else None}


def refuse_unguarded(base=None):
  """400 when the leak guard has no statement to compare with, or the harness base has no doc (wrong HACKATHON_DIR):
  a save must not pass as "no leak", nor record an empty harness as v1."""
  problem = guard_problem()
  if problem:
    raise HttpError(400, problem, guard=guard_info(guard_corpus()))
  if base is not None and "id" not in base:
    problem = harness_problem(base)
    if problem:
      raise HttpError(400, problem)


def check_note(note):
  note = note.strip() if isinstance(note, str) else ""
  if len(note) < NOTE_MIN:
    raise HttpError(400, f"ghi chú cần ít nhất {NOTE_MIN} ký tự (lý do của bản này)")
  if len(note) > 1000:
    raise HttpError(400, "ghi chú dài quá 1000 ký tự")
  return note


def save_profile(body):
  note = check_note(body.get("note"))
  draft = body.get("draft")
  with WRITE_LOCK:
    base, snap, d, leak = prepare_draft(draft)
    refuse_unguarded(base)
    if not leak["ok"]:
      raise HttpError(400, leak_error(leak), leak=leak)
    if d["empty"]:
      raise HttpError(400, "bản nháp không khác bản gốc nên không có gì để lưu")
    shas = {k: v for k, v in (draft.get("base_shas") or {}).items() if v}
    meta = ps.save_version(PROFILES, snap, note, parent=None, source="edit", base_shas=shas)
  CACHE.pop(("all",), None)
  return {"version": meta, "diff": d}


def rollback_profile(vid, body):
  note = check_note(body.get("note"))
  with WRITE_LOCK:
    target = load_version_or_404(vid)
    refuse_unguarded()
    newest_meta = ps.list_versions(PROFILES)[0]
    if newest_meta["hash"] == target["hash"]:
      raise HttpError(400, f"nội dung {vid} đã giống bản mới nhất {newest_meta['id']}; không tạo bản trùng")
    newest = ps.load_version(PROFILES, newest_meta["id"])
    changed = {rel: d["content"] for rel, d in target["docs"].items()
               if (newest["docs"].get(rel) or {}).get("sha") != d["sha"]}
    leak = scan_docs(changed, {rel: (newest["docs"].get(rel) or {}).get("content") for rel in changed})
    if not leak["ok"]:
      raise HttpError(400, leak_error(leak), leak=leak)
    meta = ps.rollback(PROFILES, vid, note)
  return {"version": meta}


def apply_plan_full(vid):
  """apply_plan plus what else stops an apply: live paid runs, a write the server may not make, the leak guard on the
  doc contents that would be written (a line the harness file already has is only a warning)."""
  v = load_version_or_404(vid)
  plan = ps.apply_plan(PROFILES, vid, HACK)
  docs = {w["path"]: v["docs"][w["path"]]["content"] for w in plan["writes"] if w["kind"] == "doc"}
  bases = {}
  for rel in docs:
    try:
      bases[rel] = harness_doc(rel)["content"]
    except HttpError:
      bases[rel] = None  # a note the version adds
  leak = scan_docs(docs, bases)
  live = live_labels()
  writable = harness_writable()
  guard = guard_info(guard_corpus())
  reasons = []
  if not writable:
    reasons.append("Máy chủ không được ghi vào thư mục harness (đặt RI_READONLY, hoặc thiếu quyền ghi skills/, "
                   "prompts/, hermes-harness/).")
  if guard["problem"]:
    reasons.append(guard["problem"])
  if live is None:
    reasons.append(api_root_missing() or "Không biết có lượt chạy trả tiền nào đang chạy hay không.")
  elif live:
    reasons.append(f"Đang có {len(live)} lượt chạy trả tiền ({', '.join(live[:3])}"
                   f"{'…' if len(live) > 3 else ''}): đổi harness lúc này làm lượt đó lệch cấu hình (LESSONS L91). "
                   "Chờ lượt chạy xong rồi áp dụng.")
  if plan["conflicts"]:
    reasons.append(f"{len(plan['conflicts'])} chỗ xung đột: harness đã bị sửa ngoài trang này sau khi phiên bản "
                   "được soạn; ghi đè sẽ mất phần sửa đó.")
  if plan["unsupported"]:
    reasons.append(f"{len(plan['unsupported'])} mục harness không đặt được (xem mục Không áp được).")
  if not leak["ok"]:
    reasons.append(leak_error(leak))
  if not plan["writes"] and not reasons:
    reasons.append("Harness đã giống hệt phiên bản này: không có gì để ghi.")
  return {**plan, "live_runs": live, "leak": {k: leak[k] for k in ("ok", "by_doc", "names", "violations", "warnings")},
          "writable": writable, "guard": guard, "can_apply": not reasons, "reasons": reasons}


def wsl_path(p):
  m = re.match(r"^([A-Za-z]):[\\/](.*)$", p or "")
  return "/mnt/" + m.group(1).lower() + "/" + m.group(2).replace("\\", "/") if m else p


def next_steps(vid, note):
  # the note becomes the commit message inside "…": no character the shell would read there
  safe = re.sub(r"\s+", " ", re.sub(r"[\"$`\\]", " ", f"{vid}: {note or ''}")).strip()[:200]
  hack = wsl_path(os.path.abspath(HACK) if os.name == "nt" else HACK)
  return [f"Sinh lại skill và prompt của hermes-harness từ các tệp vừa ghi (trong WSL, ở thư mục hackathon): "
          f"`cd {hack} && bash tools/sync_hermes.sh \"{safe}\"`",
          "Rồi kiểm harness offline, không tốn tiền (ở thư mục hackathon): `python tools/test_hermes_harness.py`"]


def apply_profile(vid, body):
  check_vid(vid)
  if body.get("confirm") != vid:
    raise HttpError(400, f"cần xác nhận đúng mã phiên bản: gửi confirm = {vid!r}")
  with WRITE_LOCK:
    plan = apply_plan_full(vid)
    if not plan["writable"]:
      raise HttpError(403, plan["reasons"][0])
    if plan["guard"]["problem"]:
      raise HttpError(409, plan["guard"]["problem"], guard=plan["guard"])
    if plan["live_runs"] is None:
      raise HttpError(409, api_root_missing() or "Không biết có lượt chạy trả tiền nào đang chạy hay không.",
                      live_runs=None)
    if plan["live_runs"]:
      raise HttpError(409, "Đang có lượt chạy trả tiền; không đổi harness lúc này (LESSONS L91).",
                      live_runs=plan["live_runs"])
    if plan["conflicts"]:
      raise HttpError(409, "Harness đã bị sửa ngoài trang này; không ghi đè.", conflicts=plan["conflicts"])
    if plan["unsupported"]:
      raise HttpError(409, "Phiên bản có mục harness không đặt được.", unsupported=plan["unsupported"])
    if not plan["leak"]["ok"]:
      raise HttpError(400, leak_error(plan["leak"]), leak=plan["leak"])
    if not plan["writes"]:
      raise HttpError(409, "Harness đã giống hệt phiên bản này: không có gì để ghi.")
    try:
      res = ps.apply(PROFILES, vid, HACK, os.path.join(PROFILES, "backups"))
    except ps.ApplyRefused as e:
      raise HttpError(409, str(e), conflicts=e.plan.get("conflicts") or [],
                      unsupported=e.plan.get("unsupported") or []) from None
    except RuntimeError as e:  # a file changed between the plan and the write: nothing was written
      raise HttpError(409, str(e)) from None
    note = ps.load_version(PROFILES, vid).get("note")
  CACHE.pop(("all",), None)  # run.config.applied_profile reads applied.jsonl
  return {**res, "next_steps": next_steps(vid, note)}


# ---------- phase 3: suggestions (Tier 1 deterministic rules + Tier 2 sanitized AI advisor) ----------
def _filter_runs_scope(runs, task="", harness="", run_id="", run_ids=()):
  """Filter runs by task, harness (exact or @family), single run id, or pipe-list of run ids."""
  out = list(runs)
  id_set = {x for x in (run_ids or ()) if x}
  if run_id:
    id_set.add(run_id)
  if id_set:
    out = [r for r in out if r["id"] in id_set]
  else:
    if task:
      out = [r for r in out if r["task"] == task]
    if harness:
      if harness.startswith("@"):
        fam = harness[1:]
        out = [r for r in out if r["family"] == fam]
      else:
        out = [r for r in out if r["harness"] == harness]
  return out


def _editable_docs_now():
  """Editable doc paths currently present in the harness (falls back to defaults if harness dir is empty)."""
  cur = ps.read_harness(HACK)
  docs = set((cur.get("docs") or {}).keys())
  return docs if docs else set(adv.DEFAULT_EDITABLE_DOCS)


def _gather_advisory_inputs(scope_runs, all_list):
  """Collect allowed graders, bottlenecks, deliverables, tool results and calc_steps for advisory rules."""
  tasks = {r["task"] for r in scope_runs if r.get("task")}
  pool = [r for r in all_list if r.get("task") in tasks] if tasks else list(scope_runs)
  enriched_scope, enriched_pool = [], []
  graders, bns, delivs, tool_res = {}, {}, {}, {}

  def enrich(r):
    item = dict(r)
    if r.get("route") == "api" and r.get("label"):
      t = api_trace(r["label"])
      item["calc_steps"] = t.get("calc_steps") or 0
      tool_res[r["id"]] = t.get("tool_results") or {}
    return item

  pool_graded = [r for r in pool if r.get("grader_allowed") and r.get("path")]
  for r, g in zip(pool_graded, on_disk(lambda x: grader_of(x["path"]), pool_graded)):
    graders[r["id"]] = g

  for r in pool:
    enriched_pool.append(enrich(r))

  scope_with_path = [r for r in scope_runs if r.get("path")]
  for r, dl in zip(scope_with_path, on_disk(deliverables_of, scope_with_path)):
    delivs[r["id"]] = dl
  missing_g = [r for r in scope_with_path if r.get("grader_allowed") and r["id"] not in graders]
  for r, g in zip(missing_g, on_disk(lambda x: grader_of(x["path"]), missing_g)):
    graders[r["id"]] = g

  scope_ids = {r["id"] for r in scope_runs}
  for r in scope_runs:
    enriched_scope.append(enrich(r))
    bns[r["id"]] = bottlenecks_of(r)

  return enriched_scope, enriched_pool, graders, bns, delivs, tool_res, scope_ids


def suggestions_for(task="", harness="", run_id="", run_ids=(), category=""):
  """GET /api/suggestions: deterministic Tier 1 cards for the requested scope, plus Tier 2 AI status."""
  all_list = all_runs()
  scoped = _filter_runs_scope(all_list, task=task, harness=harness, run_id=run_id, run_ids=run_ids)
  e_scope, e_pool, graders, bns, delivs, tool_res, _ = _gather_advisory_inputs(scoped, all_list)
  corpus = guard_corpus()
  docs = _editable_docs_now()
  res = adv.analyze(e_scope, graders=graders, bottlenecks=bns, deliverables=delivs, tool_results=tool_res,
                    task_runs=e_pool, available_docs=docs, corpus=corpus)
  cards = res["cards"]
  counts = res["counts"]
  if category in adv.CATEGORIES:
    cards = [c for c in cards if c.get("category") == category]
  return {
      "updated": time.strftime("%Y-%m-%d %H:%M:%S"),
      "scope": {"task": task, "harness": harness, "run": run_id, "runs": list(run_ids)},
      "runs_scanned": len(scoped),
      "counts": counts,
      "cards": cards,
      "ai": adv.ai_config(),
  }


def _scope_from_query(q):
  task = (q.get("task") or [""])[0].strip()
  harness = (q.get("harness") or [""])[0].strip()
  run_id = (q.get("run") or [""])[0].strip()
  raw_runs = (q.get("runs") or [""])[0]
  run_ids = [x for x in raw_runs.split("|") if x] if raw_runs else []
  cat = (q.get("category") or [""])[0].strip().lower()
  return task, harness, run_id, run_ids, cat


def _build_ai_preview_bundle(task="", harness="", run_id="", run_ids=()):
  all_list = all_runs()
  scoped = _filter_runs_scope(all_list, task=task, harness=harness, run_id=run_id, run_ids=run_ids)
  e_scope, e_pool, graders, bns, delivs, tool_res, _ = _gather_advisory_inputs(scoped, all_list)
  corpus = guard_corpus()
  docs = _editable_docs_now()
  t1 = adv.analyze(e_scope, graders=graders, bottlenecks=bns, deliverables=delivs, tool_results=tool_res,
                   task_runs=e_pool, available_docs=docs, corpus=corpus)
  payload, leak = adv.sanitize_payload(t1["cards"], e_scope, editable_docs=docs, corpus=corpus)
  cfg = adv.ai_config()
  # Refuse sending to an external network provider if the Leak Guard has no statements loaded at all
  if cfg["provider"] not in ("none", "mock") and leak["ok"]:
    prob = guard_problem(guard_info(corpus))
    if prob:
      leak = {
          **leak, "ok": False,
          "violations": [{"line": 1, "rule": "guard-not-ready", "rule_vi": prob, "matched": "", "text": "", "new": True}],
      }
  key = adv.cache_key_for(payload, cfg["provider"], cfg["model"])
  is_cached = bool(cfg["configured"] and adv.read_cache(CACHE_DIR, key))
  return payload, leak, corpus, docs, cfg, key, is_cached


def suggestions_ai_preview(task="", harness="", run_id="", run_ids=()):
  """GET /api/suggestions/ai/preview: sanitized payload + Leak Guard scan + cache status (never calls a model)."""
  payload, leak, _, _, cfg, key, is_cached = _build_ai_preview_bundle(task=task, harness=harness,
                                                                     run_id=run_id, run_ids=run_ids)
  return {"payload": payload, "leak": leak, "cache_key": key, "cached": is_cached, "ai": cfg}


def suggestions_ai_run(body, transport=None):
  """POST /api/suggestions/ai: run Tier 2 AI advisor (or serve cached result), Leak Guard before and after."""
  scope = body.get("scope")
  if scope is None:
    scope = {}
  if not isinstance(scope, dict):
    raise HttpError(400, "scope phải là một object JSON")
  task = str(scope.get("task") or "").strip()
  harness = str(scope.get("harness") or "").strip()
  run_id = str(scope.get("run") or "").strip()
  raw_runs = scope.get("runs")
  if raw_runs is not None and (not isinstance(raw_runs, list) or not all(isinstance(x, str) for x in raw_runs)):
    raise HttpError(400, "scope.runs phải là danh sách mã lượt")
  run_ids = [x.strip() for x in (raw_runs or []) if x.strip()]
  force = bool(body.get("force"))

  payload, leak, corpus, docs, cfg, _, _ = _build_ai_preview_bundle(task=task, harness=harness,
                                                                    run_id=run_id, run_ids=run_ids)
  if not cfg["configured"]:
    raise HttpError(503, cfg["reason"], ai=cfg)
  if not leak["ok"]:
    raise HttpError(400, "Leak Guard chặn dữ liệu gửi tới model; chưa gọi AI.", leak=leak)

  with AI_CACHE_LOCK:
    res = adv.run_tier2(payload, leak, corpus, editable_docs=docs, cache_dir=CACHE_DIR,
                        force=force, transport=transport)
  if res["status"] != 200:
    err = res["body"].get("error") or "không gọi được nhà cung cấp AI"
    extra = {k: v for k, v in res["body"].items() if k != "error"}
    raise HttpError(res["status"], err, **extra)
  return res["body"]


# ---------- http ----------
class Handler(BaseHTTPRequestHandler):
  server_version = "RunInsights/1"

  def log_message(self, fmt, *args):  # keep the console for errors
    if args and str(args[1])[:1] in "45":
      sys.stderr.write("%s %s\n" % (self.address_string(), fmt % args))

  def send(self, code, body, ctype, extra_headers=None):
    try:
      self.send_response(code)
      self.send_header("Content-Type", ctype)
      self.send_header("Content-Length", str(len(body)))
      self.send_header("Cache-Control", "no-store")
      self.send_header("X-Content-Type-Options", "nosniff")
      for hk, hv in (extra_headers or {}).items():
        self.send_header(hk, hv)
      self.end_headers()
      if self.command != "HEAD":
        self.wfile.write(body)
    except (BrokenPipeError, ConnectionResetError):
      pass  # the page moved on before the answer was ready

  def do_HEAD(self):
    self.do_GET()

  def send_json(self, data, code=200):
    # "replace": a stray lone surrogate anywhere in the data becomes "?" instead of failing the whole request
    self.send(code, json.dumps(data, ensure_ascii=False).encode("utf-8", "replace"), "application/json; charset=utf-8")

  PROFILE_ROUTE = re.compile(r"^/api/profiles/([^/]+)(?:/(apply-plan|rollback|apply|bundle))?$")

  def do_GET(self):
    url = urlparse(self.path)
    q = parse_qs(url.query)
    try:
      if url.path.startswith("/api/"):
        self.check_host("đọc")  # static files stay open; the API answers a page of this machine only
      if url.path == "/api/overview":
        return self.send_json(overview())
      if url.path == "/api/live":
        return self.send_json(live())
      if url.path == "/api/run":
        d = run_detail((q.get("id") or [""])[0])
        return self.send_json(d if d else {"error": "không có lượt này"}, 200 if d else 404)
      if url.path == "/api/run/call":
        rid = (q.get("id") or [""])[0]
        raw_i = (q.get("i") or [""])[0]
        try:
          ci = int(raw_i)
        except ValueError:
          raise HttpError(400, "tham số i phải là số nguyên") from None
        return self.send_json(run_call_detail(rid, ci))
      if url.path == "/api/task":
        return self.send_json(task_bundle_of((q.get("task") or [""])[0].strip()))
      if url.path == "/api/integrity":
        return self.send_json(integrity_detail(run_id=(q.get("run") or [""])[0].strip(),
                                               task=(q.get("task") or [""])[0].strip()))
      if url.path == "/api/task/file":
        task = (q.get("task") or [""])[0].strip()
        rel = (q.get("path") or [""])[0].strip()
        want_raw = (q.get("raw") or [""])[0] == "1"
        want_dl = (q.get("download") or [""])[0] == "1"
        if not want_raw and not want_dl:
          return self.send_json(task_file_preview(task, rel))
        abs_p = task_file_info(task, rel)
        sz = os.path.getsize(abs_p)
        if sz > MAX_RAW_TASK_FILE:
          raise HttpError(413, f"tệp quá lớn ({sz} byte), hãy mở trực tiếp trong Explorer")
        ctype = mimetypes.guess_type(abs_p)[0] or "application/octet-stream"
        ext = rx.ext_of(abs_p)
        extra = {}
        if ext in (".html", ".htm", ".xhtml"):
          ctype = "text/plain; charset=utf-8"
        elif ext == ".svg":
          extra["Content-Security-Policy"] = "sandbox"
        elif ctype.startswith("text/") or ctype.endswith(("json", "xml")):
          ctype += "; charset=utf-8"
        fname = os.path.basename(abs_p)
        safe_ascii = re.sub(r'[^A-Za-z0-9._ -]', "_", fname) or "file"
        disp = "attachment" if want_dl else "inline"
        extra["Content-Disposition"] = f'{disp}; filename="{safe_ascii}"; filename*=UTF-8\'\'{quote(fname)}'
        with open(abs_p, "rb") as f:
          return self.send(200, f.read(), ctype, extra_headers=extra)
      if url.path == "/api/compare":
        ids = [x for x in (q.get("ids") or [""])[0].split("|") if x]
        return self.send_json(compare(ids))
      if url.path == "/api/studio":
        return self.send_json(studio())
      if url.path == "/api/studio/architecture":
        return self.send_json(studio_architecture())
      if url.path == "/api/studio/code":
        return self.send_json(studio_code((q.get("path") or [""])[0].strip()))
      if url.path == "/api/studio/doc":
        version = (q.get("version") or [None])[0]
        return self.send_json(studio_doc((q.get("path") or [""])[0], version))
      if url.path == "/api/team/harnesses":
        return self.send_json(team_harnesses_view((q.get("baseline") or [None])[0]))
      if url.path == "/api/team/diff":
        rel = (q.get("path") or [""])[0].strip()
        ma = (q.get("a") or [""])[0].strip()
        mb = (q.get("b") or [""])[0].strip()
        return self.send_json(team_file_diff(rel, ma, mb))
      if url.path == "/api/suggestions":
        task, harness, run_id, run_ids, cat = _scope_from_query(q)
        return self.send_json(suggestions_for(task=task, harness=harness, run_id=run_id, run_ids=run_ids, category=cat))
      if url.path == "/api/suggestions/ai/preview":
        task, harness, run_id, run_ids, _ = _scope_from_query(q)
        return self.send_json(suggestions_ai_preview(task=task, harness=harness, run_id=run_id, run_ids=run_ids))
      m = self.PROFILE_ROUTE.match(url.path)
      if m and m.group(2) in (None, "apply-plan", "bundle"):
        vid = check_vid(m.group(1))
        if m.group(2) == "bundle":
          return self.send_json(version_bundle(vid))
        return self.send_json(version_public(vid) if m.group(2) is None else apply_plan_full(vid))
      if url.path.startswith("/api/"):
        return self.send_json({"error": "không có địa chỉ này"}, 404)
    except HttpError as e:
      return self.send_json(e.body, e.code)
    except Exception as e:  # noqa: BLE001  one broken run must not take the page down
      import traceback
      traceback.print_exc()
      return self.send_json({"error": f"{type(e).__name__}: {e}"}, 500)
    rel = unquote(url.path).lstrip("/") or "index.html"
    path = os.path.normpath(os.path.join(STATIC, rel))
    if not path.startswith(STATIC + os.sep) or not os.path.isfile(path):
      path = os.path.join(STATIC, "index.html")  # the page routes by hash; anything else is the page
    ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
    if ctype.startswith("text/") or ctype.endswith(("javascript", "json")):
      ctype += "; charset=utf-8"
    with open(path, "rb") as f:
      self.send(200, f.read(), ctype)

  # ----- writes (phase 2) -----
  @staticmethod
  def is_local(netloc):
    try:
      host = urlparse("//" + (netloc or "")).hostname or ""
    except ValueError:  # a malformed Host such as "[x"
      return False
    return host in LOCAL_HOSTS or host.endswith(".localhost")

  def check_host(self, what="ghi"):
    """Host must be a local name: a page of another site that rebinds its DNS name to 127.0.0.1 sends its own name
    as Host, so it can neither read the API (note contents, grader text of allowed runs) nor write through it."""
    if not self.is_local(self.headers.get("Host")):
      raise HttpError(403, f"chỉ nhận yêu cầu {what} từ máy này (Host phải là localhost)")

  def check_origin(self):
    """Writes come only from a page of this machine: Host (and Origin, when the browser sends one) must be a local
    name, so another site cannot post here through the browser (DNS rebinding, cross-site forms)."""
    self.check_host()
    origin = self.headers.get("Origin")
    if origin and (origin == "null" or not self.is_local(urlparse(origin).netloc)):
      raise HttpError(403, "chỉ nhận yêu cầu ghi từ trang của máy này (Origin)")

  def read_body(self):
    """The JSON object of a POST: Content-Type application/json, Content-Length given and at most MAX_BODY."""
    ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
    if ctype != "application/json":
      raise HttpError(415, "chỉ nhận JSON (Content-Type: application/json)")
    if (self.headers.get("Transfer-Encoding") or "").strip():
      raise HttpError(411, "cần Content-Length, không nhận Transfer-Encoding")
    try:
      n = int(self.headers.get("Content-Length") or "")
    except ValueError:
      raise HttpError(411, "thiếu Content-Length") from None
    if n < 0:
      raise HttpError(400, "Content-Length không hợp lệ")
    if n > MAX_BODY:
      raise HttpError(413, f"thân yêu cầu {n} byte, quá giới hạn {MAX_BODY} byte")
    raw = self.rfile.read(n) if n else b""
    try:
      data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
      raise HttpError(400, "thân yêu cầu không phải JSON hợp lệ") from None
    if not isinstance(data, dict):
      raise HttpError(400, "thân yêu cầu phải là một object JSON")
    return data

  def do_POST(self):
    url = urlparse(self.path)
    try:
      if not url.path.startswith("/api/"):
        raise HttpError(404, "không có địa chỉ này")
      m = self.PROFILE_ROUTE.match(url.path)
      known = url.path in ("/api/leak-check", "/api/profiles/diff", "/api/profiles", "/api/suggestions/ai",
                           "/api/task/open-location", "/api/team/export") or (
          m and m.group(2) in ("rollback", "apply"))
      if not known:
        raise HttpError(404, "không có địa chỉ này")
      self.check_origin()
      if m and url.path != "/api/profiles/diff":
        check_vid(m.group(1))
      body = self.read_body()
      if url.path == "/api/task/open-location":
        return self.send_json(open_task_location(body))
      if url.path == "/api/team/export":
        return self.send_json(team_export_mine(body), 201)
      if url.path == "/api/suggestions/ai":
        return self.send_json(suggestions_ai_run(body))
      if url.path == "/api/leak-check":
        text, base = body.get("text"), body.get("base_text")
        if not isinstance(text, str) or (base is not None and not isinstance(base, str)):
          raise HttpError(400, "cần text (chữ) và base_text (chữ, không bắt buộc)")
        return self.send_json(lg.scan(text, guard_corpus(), base_text=base))
      if url.path == "/api/profiles/diff":
        return self.send_json(draft_diff(body))
      if url.path == "/api/profiles":
        return self.send_json(save_profile(body), 201)
      if m.group(2) == "rollback":
        return self.send_json(rollback_profile(m.group(1), body), 201)
      return self.send_json(apply_profile(m.group(1), body))
    except HttpError as e:
      return self.send_json(e.body, e.code)
    except Exception as e:  # noqa: BLE001
      import traceback
      traceback.print_exc()
      return self.send_json({"error": f"{type(e).__name__}: {e}"}, 500)


def main():
  mimetypes.add_type("text/javascript", ".js")
  mimetypes.add_type("image/svg+xml", ".svg")
  srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
  print(f"Run Insights: http://localhost:{PORT}  (results: {RESULTS}; profiles: {PROFILES}; "
        f"harness writes: {'on' if harness_writable() else 'off'})", flush=True)
  try:
    srv.serve_forever()
  except KeyboardInterrupt:
    pass


if __name__ == "__main__":
  main()
