#!/usr/bin/env python3
"""Builds /tmp/ri-live: a copy of the API-log folder with one fake run that looks live, to try the live view without a
paid run. Runs in WSL (it reads /root/ple/api-trace) and writes only under /tmp/ri-live:

  python3 /mnt/d/Local/Projects/Active/run-insights/tests/make_live_fixture.py

/tmp/ri-live holds a symlink to every real folder of /root/ple/api-trace, plus one real folder
hermes-livedemo-<task>-<stamp> made from the latest Hermes log that has calls:
  calls.jsonl   its first 12 calls, with every time "t" moved by one offset so the last copied call ended a minute ago
                (the copied rows are otherwise unchanged: tokens, dollars, thoughts, tools)
  state.json    its state, with label, start time, calls, dollars and tokens made to agree with the 12 calls
  task.txt, harness.txt, variant.txt (if any)   copied
  run.out       one line, without "eval exit" (so the server counts the run as live)
All file times are set to now. The fake run is live for 45 minutes after this script runs; run it again to refresh.
Then start a second server on it (the app's launch config "run-insights-live-demo" does the same):

  PORT=8796 API_TRACE_ROOT=/tmp/ri-live python3 /mnt/d/Local/Projects/Active/run-insights/server.py
"""
import json
import os
import shutil
import sys
import time

SRC = "/root/ple/api-trace"
DST = "/tmp/ri-live"
FAKE = "hermes-livedemo-"
SKIP_LABEL = ("smoke", "local", "probe", "kitcheck")  # the same words server.py skips
KEEP = 12


def latest_source():
  """The newest Hermes task log (by state.json "started", else calls.jsonl time) that has at least one call."""
  best = None
  for name in sorted(os.listdir(SRC)):
    d = os.path.join(SRC, name)
    calls = os.path.join(d, "calls.jsonl")
    if not name.startswith("hermes") or name.startswith(FAKE) or any(w in name for w in SKIP_LABEL) \
        or not os.path.isdir(d) or not os.path.isfile(calls) or os.path.getsize(calls) == 0:
      continue
    try:
      with open(os.path.join(d, "task.txt"), encoding="utf-8") as f:
        if not f.read().strip():
          continue
    except OSError:
      continue
    try:
      with open(os.path.join(d, "state.json"), encoding="utf-8") as f:
        started = json.load(f).get("started") or ""
    except (OSError, ValueError):
      started = ""
    key = (started, os.path.getmtime(calls))
    if best is None or key > best[0]:
      best = (key, name)
  return best[1] if best else None


def clear_dst():
  """Empties /tmp/ri-live: symlinks are unlinked (their targets are never touched), only our own fake folders are
  removed whole."""
  if os.path.islink(DST):
    sys.exit(f"{DST} is a symlink: not touching it")
  if not os.path.isdir(DST):
    os.makedirs(DST)
    return
  for name in os.listdir(DST):
    p = os.path.join(DST, name)
    if os.path.islink(p) or os.path.isfile(p):
      os.unlink(p)
    elif os.path.isdir(p) and name.startswith(FAKE):
      shutil.rmtree(p)
    else:
      print(f"left alone (not made by this script): {p}")


def main():
  if not os.path.isdir(SRC):
    sys.exit(f"{SRC} not found: run this in WSL, where the API logs are")
  clear_dst()
  real = [n for n in sorted(os.listdir(SRC)) if os.path.isdir(os.path.join(SRC, n))]
  for name in real:
    os.symlink(os.path.join(SRC, name), os.path.join(DST, name))

  src_name = latest_source()
  if not src_name:
    sys.exit("no Hermes log with calls found")
  src = os.path.join(SRC, src_name)
  with open(os.path.join(src, "task.txt"), encoding="utf-8") as f:
    task = f.read().strip()
  rows = []
  with open(os.path.join(src, "calls.jsonl"), encoding="utf-8", errors="replace") as f:
    for line in f:
      if line.strip():
        try:
          rows.append(json.loads(line))
        except ValueError:
          continue
      if len(rows) == KEEP:
        break
  now = time.time()
  timed = [r for r in rows if isinstance(r.get("t"), (int, float))]
  offset = (now - 60) - (timed[-1]["t"] + (timed[-1].get("secs") or 0)) if timed else 0
  for r in timed:
    r["t"] = r["t"] + offset

  label = f"{FAKE}{task}-{time.strftime('%Y%m%d-%H%M', time.localtime(now))}"
  out = os.path.join(DST, label)
  os.makedirs(out)
  with open(os.path.join(out, "calls.jsonl"), "w", encoding="utf-8") as f:
    for r in rows:
      f.write(json.dumps(r, ensure_ascii=False) + "\n")

  try:
    with open(os.path.join(src, "state.json"), encoding="utf-8") as f:
      state = json.load(f)
  except (OSError, ValueError):
    state = {}
  real_rows = [r for r in rows if not r.get("judge") and not r.get("blocked")]
  t0 = timed[0]["t"] if timed else now
  state.update({
      "label": label,
      "started": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t0)),
      "calls": len(rows),
      "spent_usd": next((r.get("usd_total") for r in reversed(rows) if isinstance(r.get("usd_total"), (int, float))),
                        sum(r.get("usd") or 0 for r in rows)),
      "errors": sum(1 for r in real_rows if (r.get("status") or 200) >= 400 or r.get("error")),
      "blocked": sum(1 for r in rows if r.get("blocked")),
      "tokens": {k: sum((r.get("tokens") or {}).get(k, 0) for r in real_rows)
                 for k in ("prompt", "cached", "output", "thoughts")},
  })
  state.pop("pid", None)
  with open(os.path.join(out, "state.json"), "w", encoding="utf-8") as f:
    json.dump(state, f, ensure_ascii=False, indent=1)
  for name in ("task.txt", "harness.txt", "variant.txt"):
    if os.path.isfile(os.path.join(src, name)):
      shutil.copyfile(os.path.join(src, name), os.path.join(out, name))
  with open(os.path.join(out, "run.out"), "w", encoding="utf-8") as f:
    f.write(f"{time.strftime('%m-%d %H:%M')} fake live run for Run Insights: first {len(rows)} calls of {src_name}, "
            "times moved to now\n")
  for name in os.listdir(out):
    os.utime(os.path.join(out, name), (now, now))

  print(f"{DST}: {len(real)} links to {SRC}, plus the fake live run {label}")
  print(f"  copied from {src_name}: {len(rows)} calls, task {task}")
  print("Start a second server on it (or the launch config run-insights-live-demo):")
  print(f"  PORT=8796 API_TRACE_ROOT={DST} python3 /mnt/d/Local/Projects/Active/run-insights/server.py")
  print("The fake run stays live for 45 minutes; run this script again to refresh it.")


if __name__ == "__main__":
  main()
