#!/usr/bin/env python3
"""Prints what the server would serve, without starting it: one line per run, then one run in detail, then the
phase 1 additions (task kind, deliverables, bottlenecks, final-message check) for every logged run, then the live runs.

  wsl -d Ubuntu-24.04 -u root -- python3 <đường-dẫn>/run-insights/selfcheck.py [run id]
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import server  # noqa: E402
import run_extras as rx  # noqa: E402

o = server.overview()
print("sources", o["sources"], "| runs", len(o["runs"]), "| index", o["index_updated"])
if not o["runs"] and len(sys.argv) < 2:
  # a new machine: nothing to show in detail, and the web opens on its start page
  print("Chưa có lượt nào: web sẽ mở màn Bắt đầu. Web đọc <HACKATHON_DIR>/results/<bài>/run-*/summary.json và "
        "<API_TRACE_ROOT>/<nhãn>/calls.jsonl.")
  print("HACKATHON_DIR =", server.HACK, "| API_TRACE_ROOT =", server.API_ROOT)
  sys.exit(0)
print("runs with machine-side incidents:", sum(1 for r in o["runs"] if r.get("incidents")))
for r in o["runs"]:
  if r["route"] or r["family"] == "hermes":
    print(f"{r['date']} {r['task'][:30]:30s} run {str(r['run']):4s} {r['harness'][:16]:16s} score {r['score']} "
          f"route {r['route']} usd {r['usd']} calls {r['model_calls']} tools {r['tool_calls']} "
          f"notes {r['notes']} calc {r['calc']}/{r['calc_formula']} | {r['lost']}")
# an API-logged run when there is one (not on Windows Python, which cannot see /root/ple), else any numbered run
rid = sys.argv[1] if len(sys.argv) > 1 else next(
    (r["id"] for r in o["runs"] if r["route"] == "api" and r["run"]),
    next(r["id"] for r in o["runs"] if r["run"]))
d = server.run_detail(rid)
g = d["grader"]
print("\n==", rid, "| calls", len(d["calls"] or []), "| notes chars", len(d["notes_md"]), "| final", len(d["final_message"]))
print("grader", g["kind"], {k: v for k, v in g.items() if k not in ("items", "scenarios")})
for x in (g.get("items") or [])[:3]:
  print("  item", {k: (v if not isinstance(v, str) else v[:60]) for k, v in x.items()})
for s in (g.get("scenarios") or [])[:3]:
  print("  scen", s)
print("size overview", len(json.dumps(o)), "detail", len(json.dumps(d)))

# ---------- phase 1 ----------
tc = d["task_context"]
print("task_context", None if not tc else
      f"{tc['source']} | title {tc['title']!r} | facts {len(tc['facts'])} | outline {len(tc['outline'])} | "
      f"text {len(tc['text'])}/{tc['chars_total']} chars{' (cut)' if tc['truncated'] else ''}")
linked = [x for x in (g.get("items") or []) if x.get("related")]
print("related calls (keyword guess):", f"{len(linked)} lost items linked" if g.get("kind") == "rubric" else
      f"{sum(len(v) for s in g.get('scenarios') or [] for v in (s.get('failed_related') or {}).values())} links"
      if g.get("kind") == "package" else "no grader items")

print("\n== phase 1 per logged run: kind | deliverables | bottlenecks | final message")
for r in server.all_runs():
  if not r["route"]:
    continue
  k = r["task_kind"]
  dl = server.deliverables_of(r)
  final = server.read_text(os.path.join(r["path"], "final_message.md"), 30000) if r["path"] else ""
  bn = server.bottlenecks_of(r, final)
  if bn is None:
    bline = "none"
  else:
    e = bn["errors"]
    bline = (f"slow {[(x['i'], x['secs']) for x in bn['slowest']]} cost {[(x['i'], x['usd']) for x in bn['costliest']]} "
             f"streaks {[(s['name'], s['count']) for s in bn['streaks']]} 429 {e['http_429']} other {e['http_other']} "
             f"blocked {e['blocked']} cache-miss {[m['i'] for m in bn['cache_misses']]} markers {len(bn['markers'])}")
  fo = (bn or {}).get("final_overwritten") or {}
  print(f"{r['id'][:64]:64s} {k['label'] or '-':7s} {k['role']:12s} | "
        f"files {dl['total_files'] if dl else 'none'} | {bline} | overwritten {fo.get('flag')}"
        + (f" ({fo.get('match', '')[:50]!r})" if fo.get("flag") else ""))

# the cheap id matcher of /api/live gives the same ids as the full list
full = {r["label"]: r["id"] for r in server.all_runs() if r["route"] == "api"}
res = [{"id": r["id"], "task": r["task"], "harness": r["harness"], "t0": r["t0"]} for r in server.results_runs()]
traces = [{"label": lb, "task": server.api_trace(lb)["task"], "harness": server.api_trace(lb)["harness"],
           "t0": server.api_trace(lb)["t0"]} for lb, _, _ in server.api_labels()]
print("\nlive id matcher agrees with all_runs():", rx.match_run_ids(res, traces, server.MATCH_SEC) == full)

t = time.time()
lv = server.live()
print(f"\n== live ({len(lv['live'])}) at {lv['updated']}, /api/live built in {1000 * (time.time() - t):.0f} ms")
for x in lv["live"]:
  tool = x["last_tool"] or {}
  print(f"{x['id']} | {x['harness']} | started {x['started']} | {x['minutes']} min | {x['usd']}/{x['cap']} USD | "
        f"call {x['current_call_i']} ({x['last_call_ago_s']} s ago) | last tool {tool.get('name')} | errors {x['errors']}")
if not lv["live"]:
  print("(no run is live now; tests/make_live_fixture.py makes one under /tmp/ri-live)")

# ---------- phase 2: Skill & Tool (reads only: the harness, the profile store, the leak guard corpus) ----------
t = time.time()
st = server.studio()
cur = st["current"]
print(f"\n== studio built in {1000 * (time.time() - t):.0f} ms | harness {server.HACK} | store {server.PROFILES}")
print(f"writable {st['writable']} | live runs (apply guard) "
      f"{'không biết: ' + st['live_runs_problem'] if st['live_runs'] is None else st['live_runs']} | env {cur['env']}")
if st["harness_problem"]:
  print("harness problem:", st["harness_problem"])
t = time.time()
server.live_labels()
print(f"apply live check (every log folder, /proc scripts) took {1000 * (time.time() - t):.0f} ms")
print(f"docs {len(cur['docs'])} | notes enabled {len(cur['skills_enabled'])}/{len(cur['skills_available'])} | "
      f"plugins {cur['tools']} | engtools {cur['engtools']}")
vs = st["versions"]
print(f"versions {len(vs)}" + (f" | newest {vs[0]['id']} {vs[0]['created']} ({vs[0]['source']}): {vs[0]['note'][:60]!r}"
                               if vs else " (store empty)") + f" | applies {len(st['applied'])}")
g = st["guard"]
print(f"guard corpus: statements {g['statements']} | criteria {g['criteria']} | codes {g['codes']} | "
      f"task names {g['names']} | allowed grader runs {g['grader_runs']} | "
      f"{'ready' if g['ready'] else 'NOT READY: ' + g['problem']}")
s = st["stats"]
print(f"stats over {s['runs_used']} Hermes runs with an API log")
for name in ("tool-playbook", "working-principles"):
  x = s["skills"].get(name)
  print(f"  note {name}: " + (str(x) if x else "chưa có"))
opened = sorted(((n, x) for n, x in s["skills"].items() if x["runs_opened"]), key=lambda kv: -kv[1]["runs_opened"])
for n, x in opened[:5]:
  print(f"  opened {n}: {x['skill_view']} views in {x['runs_opened']} runs | mean with {x['mean_with']} (n {x['n_with']}) "
        f"without {x['mean_without']} (n {x['n_without']})")
print("  calculator", s["calculator"])
for n, x in sorted(s["tools"].items(), key=lambda kv: -kv[1]["calls"])[:8]:
  print(f"  tool {n:16s} {x['kind']:5s} core {str(x['core']):5s} calls {x['calls']:4d} runs {x['runs']:2d} "
        f"results {x['results_seen']:4d} errors {x['errors']:3d} rate {x['error_rate']}")
cfg = [(r["id"], r["config"]) for r in server.all_runs() if r.get("route") == "api"][:4]
for rid, c in cfg:
  print(f"  config {rid[:60]:60s} env {c['env']} in prompt {c.get('notes_in_prompt')} opened {c['notes_opened']} "
        f"applied {c['applied_profile']}")
# a timing the contract fixes: a 30 KB note scanned against the full corpus in under 300 ms
corpus = server.guard_corpus()
note = server.read_text(os.path.join(server.HACK, "skills", "tool-playbook.md")) or "x"
note = (note * (30000 // max(1, len(note)) + 1))[:30000]
t = time.time()
res = server.lg.scan(note, corpus)
print(f"leak scan of a 30 KB note: {1000 * (time.time() - t):.0f} ms, {len(res['violations'])} hits, rules {res['rules']}")

# ---------- phase 3: suggestions (Tier 1 rules + Tier 2 sanitized preview, no AI call) ----------
t = time.time()
sg = server.suggestions_for()
print(f"\n== suggestions built in {1000 * (time.time() - t):.0f} ms | runs {sg['runs_scanned']} | "
      f"counts {sg['counts']} | total {len(sg['cards'])} | ai {sg['ai']}")
for c in sg["cards"][:6]:
  p = c.get("patch")
  print(f"  [{c['severity']:6s}] [{c['category']:9s}] {c['id']}: {c['title']}"
        + (f" -> patch {p['doc']}" if p else ""))
pv = server.suggestions_ai_preview()
print(f"ai preview: leak ok {pv['leak']['ok']} ({len(pv['leak']['violations'])} hits) | "
      f"cached {pv['cached']} | key {pv['cache_key'][:12]} | findings {len(pv['payload']['tier1_findings'])}")
