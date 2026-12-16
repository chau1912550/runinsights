#!/usr/bin/env python3
"""Tests of the phase 2 wiring of server.py (page "Skill & Tool"): the HTTP endpoints driven through Handler with a
fake request (no socket, no server started), against a small hackathon folder, API log folder and profile store built
in a temp dir. server.configure() points the module at them, so the real harness is never read for writing and never
written.

  WSL:      cd /mnt/d/Local/Projects/Active/run-insights && python3 -m unittest discover -s tests
  Windows:  cd D:\\Local\\Projects\\Active\\run-insights && python -X utf8 -m unittest discover -s tests
"""
import contextlib
import email.message
import io
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
  sys.path.insert(0, ROOT)
import server  # noqa: E402

TASK = "demo-pump-check"
OTHER = "other-beam-sizing"
CRITERION = ("The memo states the corrected pump head at the design flow and compares it with the vendor curve "
             "within five percent")
STATEMENT = ("You are working in /filesystem/alpha_pump__blind. Review the pump selection for the chilled water "
             "loop serving the north wing laboratory and report whether the duty point is met.\n")
OTHER_STATEMENT = "Size the steel beam for the mezzanine using the loads in the attached schedule and report.\n"
SUBMISSION = ("# team harness\n"
              "name: hermes-harness\n"
              "env:\n"
              "  # settings of the team\n"
              "  TEAM_GEMINI_NATIVE: \"1\"\n"
              "  TEAM_SKILLS: \"tools\"   # one note only\n"
              "other: value\n")
DOCS = {
    "skills/tool-playbook.md": "# Tool playbook\nUse the calculator for every number.\n",
    "skills/working-principles.md": "# Principles\nCheck once at the end.\n",
    "skills/civil.md": "# Civil\nBearing pressure is load over area.\nCheck settlement with the elastic method.\n",
    "prompts/task-agent.md": "# Method\nRead, plan, do, check.\n",
    "prompts/task-agent-lean.md": "# Lean\nGoal and limits.\n",
}
RUN_DATE = "2026-12-14 21:41"
RUN_FOLDER = "run-01__20261214-2141__hermes-tools__gemini-4-neon"
LABEL = "hermes-tools-demo-pump-check-20261214-2141"


def write(path, data):
  os.makedirs(os.path.dirname(path), exist_ok=True)
  with open(path, "wb") as f:
    f.write(data.encode("utf-8") if isinstance(data, str) else data)


def read(path):
  with open(path, "rb") as f:
    return f.read().decode("utf-8")


def tool_part(name, result):
  return {"result_of": name, "result": result if isinstance(result, str) else json.dumps(result)}


def make_world(root):
  """hackathon/ (notes, prompts, submission.yaml, two plugins, two statements, one Hermes run with a grader),
  api/ (the API log of that run), plan/ (empty), profiles/ (empty)."""
  hack = os.path.join(root, "hackathon")
  for rel, text in DOCS.items():
    write(os.path.join(hack, *rel.split("/")), text)
  write(os.path.join(hack, "hermes-harness", "submission.yaml"), SUBMISSION)
  for name in ("calculator", "view_image"):
    d = os.path.join(hack, "hermes-harness", "plugins", name)
    write(os.path.join(d, "plugin.yaml"), f"name: {name}\n")
    write(os.path.join(d, "__init__.py"), f'def register(ctx):\n  ctx.register_tool(name="{name}", toolset="x")\n')
  write(os.path.join(hack, "hermes-harness", "plugins", "_example", "__init__.py"),
        'def register(ctx):\n  ctx.register_tool(name="pct_diff")\n')
  write(os.path.join(hack, "docs", "tasks", "de", "mechanical", TASK, "DE-BAI.md"), STATEMENT)
  write(os.path.join(hack, "docs", "tasks", "de", "structural", OTHER, "DE-BAI.md"), OTHER_STATEMENT)
  run = os.path.join(hack, "results", TASK, RUN_FOLDER)
  write(os.path.join(run, "summary.json"), json.dumps({
      "task": TASK, "run": 1, "date": RUN_DATE, "harness": "hermes-tools", "model": "gemini-4-neon", "judge": "",
      "score": 0.5, "measured": True, "status": "ok", "seconds": 600}))
  write(os.path.join(run, "grader", "task.json"), json.dumps({
      "verifiers": [{"verifier_index": 0, "config_input": {"criteria": CRITERION}}]}))
  write(os.path.join(run, "grader", "metrics.json"), json.dumps({
      "scenarios": {"Z07": {"p": 0.5, "failed": ["K3_LOAD_MATCH"], "unregistered": []}}}))
  # the API log of the run: tool calls in two answers, their results sent back in the next requests
  t0 = time.mktime(time.strptime(RUN_DATE, "%Y-%m-%d %H:%M")) + 20
  calc_args = json.dumps({"steps": [{"name": "a", "formula": "pump_head"}, {"name": "b", "expr": "1+1"}]})
  rows = [
      {"i": 1, "t": t0, "secs": 2, "usd": 0.01, "usd_total": 0.01, "tokens": {"prompt": 100},
       "sent": {"turns": 1, "parts": [{"text": "task"}]},
       "calls": [{"name": "skill_view", "args": json.dumps({"name": "civil"})},
                 {"name": "calculator", "args": calc_args}]},
      {"i": 2, "t": t0 + 10, "secs": 2, "usd": 0.01, "usd_total": 0.02, "tokens": {"prompt": 100},
       "sent": {"turns": 3, "parts": [tool_part("skill_view", {"success": True, "content": "x"}),
                                      tool_part("calculator", {"error": "unknown unit 'ftt'"})]},
       "calls": [{"name": "skill_view", "args": json.dumps({"name": "civil"})},
                 {"name": "terminal", "args": json.dumps({"command": "python3 a.py"})},
                 {"name": "terminal", "args": json.dumps({"command": "ls"})}]},
      {"i": 3, "t": t0 + 20, "secs": 2, "usd": 0.01, "usd_total": 0.03, "tokens": {"prompt": 100},
       "sent": {"turns": 5, "parts": [
           tool_part("skill_view", {"success": True}),
           tool_part("terminal", {"output": "Traceback (most recent call last):\n  x", "exit_code": 1, "error": None}),
           # clipped by the log: the JSON does not close; an "error" inside the output string is not the result's
           tool_part("terminal", '{"output": "file says \\"error\\": 1 and more'),
       ]}, "calls": []},
  ]
  api = os.path.join(root, "api", LABEL)
  write(os.path.join(api, "calls.jsonl"), "".join(json.dumps(r) + "\n" for r in rows))
  write(os.path.join(api, "task.txt"), TASK + "\n")
  write(os.path.join(api, "harness.txt"), "hermes-tools\n")
  write(os.path.join(api, "variant.txt"), "TEAM_SKILLS=tools TEAM_ENGTOOLS=0\n")
  write(os.path.join(api, "state.json"), json.dumps({"spent_usd": 0.03, "cap_usd": 1}))
  write(os.path.join(api, "run.out"), "... eval exit 0\n")
  os.makedirs(os.path.join(root, "plan"), exist_ok=True)
  os.makedirs(os.path.join(root, "profiles"), exist_ok=True)
  return hack


def add_live_run(root):
  """A paid run going on now: run.out without "eval exit", written just now."""
  api = os.path.join(root, "api", "hermes-tools-other-beam-sizing-live")
  write(os.path.join(api, "calls.jsonl"), json.dumps({"i": 1, "t": time.time() - 30, "secs": 1, "calls": []}) + "\n")
  write(os.path.join(api, "task.txt"), OTHER + "\n")
  write(os.path.join(api, "harness.txt"), "hermes-tools\n")
  write(os.path.join(api, "run.out"), "started\n")
  server.CACHE.clear()
  return "hermes-tools-other-beam-sizing-live"


def call(method, path, body=None, headers=None, raw=None):
  """Drives server.Handler like one HTTP request; returns (status, parsed JSON body)."""
  h = server.Handler.__new__(server.Handler)
  data = raw if raw is not None else (json.dumps(body).encode("utf-8") if body is not None else b"")
  hdrs = email.message.Message()
  hdrs["Host"] = "localhost:8795"
  if method == "POST":
    hdrs["Content-Type"] = "application/json"
    hdrs["Content-Length"] = str(len(data))
  for k, v in (headers or {}).items():
    del hdrs[k]
    if v is not None:
      hdrs[k] = v
  h.headers, h.rfile, h.wfile = hdrs, io.BytesIO(data), io.BytesIO()
  h.command, h.path, h.request_version = method, path, "HTTP/1.1"
  h.requestline = f"{method} {path} HTTP/1.1"
  h.client_address, h.server, h.close_connection = ("127.0.0.1", 0), None, True
  with contextlib.redirect_stderr(io.StringIO()):
    getattr(h, "do_" + method)()
  out = h.wfile.getvalue()
  head, _, payload = out.partition(b"\r\n\r\n")
  return int(head.split(b" ")[1]), (json.loads(payload.decode("utf-8")) if payload else None)


def edited_draft(extra_line="Check the pump head against the curve at the design flow.\n", **over):
  d = {"base": "harness", "base_shas": {}, "docs": {"skills/civil.md": DOCS["skills/civil.md"] + extra_line}}
  d.update(over)
  return d


class StudioServer(unittest.TestCase):
  @classmethod
  def setUpClass(cls):
    cls.saved = (server.HACK, server.PROFILES, server.CACHE_DIR, server.API_ROOT, server.TRACES)

  @classmethod
  def tearDownClass(cls):
    hack, prof, cache, api, plan = cls.saved
    server.configure(hackathon_dir=hack, profiles_dir=prof, cache_dir=cache, api_root=api, plan_root=plan)

  def setUp(self):
    self.root = tempfile.mkdtemp(prefix="ri-studio-")
    self.hack = make_world(self.root)
    self.prof = os.path.join(self.root, "profiles")
    server.configure(hackathon_dir=self.hack, profiles_dir=self.prof, cache_dir=os.path.join(self.root, "cache"),
                     api_root=os.path.join(self.root, "api"), plan_root=os.path.join(self.root, "plan"))
    # the owner's allow file says "hermes"; the test does not depend on the real file
    self.allow = mock.patch.object(server, "allow_rules", return_value={"harness_prefixes": ["hermes"]})
    self.allow.start()
    os.environ.pop("RI_READONLY", None)

  def tearDown(self):
    self.allow.stop()
    shutil.rmtree(self.root, ignore_errors=True)

  def save(self, draft=None, note="Thêm cách kiểm cột áp bơm"):
    return call("POST", "/api/profiles", {"draft": draft or edited_draft(), "note": note})

  # ----- GET /api/studio -----
  def test_studio_shape_and_stats(self):
    self.assertTrue(server.HACK.startswith(self.root))
    code, d = call("GET", "/api/studio")
    self.assertEqual(code, 200, d)
    for k in ("writable", "live_runs", "current", "versions", "applied", "stats", "guard"):
      self.assertIn(k, d)
    self.assertTrue(d["writable"])
    self.assertEqual(d["live_runs"], [])
    self.assertEqual(d["versions"], [])
    cur = d["current"]
    self.assertEqual(cur["env"]["TEAM_SKILLS"], "tools")
    self.assertEqual(cur["skills_enabled"], ["tool-playbook"])
    self.assertEqual(sorted(cur["plugins_available"]), ["calculator", "view_image"])
    self.assertTrue(all("content" not in x and x["sha"] for x in cur["docs"].values()))
    # guard: two statements, the criterion and the codes of the one allowed grader folder
    g = d["guard"]
    self.assertEqual((g["statements"], g["criteria"], g["grader_runs"]), (2, 1, 1))
    self.assertGreaterEqual(g["codes"], 2)
    st = d["stats"]
    self.assertEqual(st["runs_used"], 1)
    tp, civil = st["skills"]["tool-playbook"], st["skills"]["civil"]
    self.assertEqual((tp["runs_in_prompt"], tp["runs_opened"], tp["skill_view"]), (1, 0, 0))
    self.assertEqual((tp["mean_with"], tp["n_with"], tp["mean_without"], tp["n_without"]), (0.5, 1, None, 0))
    self.assertEqual((civil["runs_in_prompt"], civil["runs_opened"], civil["skill_view"]), (0, 1, 2))
    wp = st["skills"]["working-principles"]
    self.assertEqual((wp["n_with"], wp["mean_without"], wp["n_without"]), (0, 0.5, 1))
    tools = st["tools"]
    self.assertEqual(tools["terminal"]["calls"], 2)
    self.assertEqual((tools["terminal"]["results_seen"], tools["terminal"]["errors"]), (2, 1))
    self.assertEqual(tools["terminal"]["error_rate"], 0.5)
    self.assertEqual((tools["calculator"]["errors"], tools["calculator"]["core"]), (1, False))
    self.assertEqual((tools["skill_view"]["results_seen"], tools["skill_view"]["errors"]), (2, 0))
    self.assertTrue(tools["terminal"]["core"])
    self.assertEqual(tools["terminal"]["kind"], "run")
    self.assertEqual(tools["calculator"]["kind"], "calc")
    self.assertNotIn("pct_diff", tools)
    self.assertEqual(st["calculator"], {"calls": 1, "steps": 2, "formula_steps": 1, "runs": 1, "formula_ratio": 0.5})

  def test_corpus_only_from_allowed_graders(self):
    self.allow.stop()
    try:
      with mock.patch.object(server, "allow_rules", return_value={"harness_prefixes": ["agy"]}):
        server.CACHE.clear()
        code, d = call("GET", "/api/studio")
        self.assertEqual((d["guard"]["statements"], d["guard"]["criteria"], d["guard"]["grader_runs"]), (2, 0, 0))
        code, d = call("POST", "/api/leak-check", {"text": "the memo states the corrected pump head at the design flow"})
        self.assertTrue(d["ok"])
    finally:
      self.allow.start()
      server.CACHE.clear()

  def test_run_config(self):
    code, d = call("GET", "/api/overview")
    self.assertEqual(code, 200)
    run = next(r for r in d["runs"] if r["task"] == TASK)
    cfg = run["config"]
    self.assertEqual(cfg["env"], {"TEAM_SKILLS": "tools", "TEAM_ENGTOOLS": "0"})
    self.assertEqual(cfg["skills_mode"], "tools")
    self.assertEqual(cfg["notes_in_prompt"], ["tool-playbook"])
    self.assertEqual(cfg["notes_opened"], ["civil"])
    self.assertEqual(cfg["tools_used"], ["calculator", "skill_view", "terminal"])
    self.assertIsNone(cfg["applied_profile"])
    code, d = call("GET", "/api/run?id=" + run["id"])
    self.assertEqual(d["config"]["notes_in_prompt"], ["tool-playbook"])
    self.assertEqual(server.notes_in_prompt_for({"TEAM_PROMPT": "lean"}), ["working-principles"])
    self.assertEqual(server.notes_in_prompt_for({"TEAM_PROMPT": "lean", "TEAM_SKILLS": "0"}), [])
    self.assertIsNone(server.notes_in_prompt_for({}))
    self.assertEqual(server.parse_variant('TEAM_PROMPT=lean X="a b"'), {"TEAM_PROMPT": "lean", "X": "a b"})

  def test_result_failed(self):
    f = server.result_failed
    self.assertTrue(f('{"output": "", "exit_code": 2, "error": null}'))
    self.assertFalse(f('{"output": "ok", "exit_code": 0, "error": null}'))
    self.assertTrue(f('{"success": false}'))
    self.assertFalse(f('{"error": ""}'))
    self.assertTrue(f('{"output": "long text clipped, "exit_code": 3'))
    self.assertTrue(f('{"error": "EDIT FAILED: 5 problem(s). No file wa'))
    self.assertFalse(f('{"content": "1|x \\"error\\": \\"y\\" and \\"exit_code\\": 4 clipped'))
    self.assertTrue(f("plain Traceback (most recent call last): here"))

  # ----- GET /api/studio/doc -----
  def test_doc_get_and_traversal(self):
    code, d = call("GET", "/api/studio/doc?path=skills/civil.md")
    self.assertEqual(code, 200)
    self.assertEqual(d["content"], DOCS["skills/civil.md"])
    self.assertEqual(len(d["sha"]), 64)
    for bad in ("../local.env", "skills/../../local.env", "skills%2F..%2Flocal.env", "hermes-harness/submission.yaml",
                "/etc/passwd", "skills/sub/x.md", "C:\\x.md", ""):
      code, d = call("GET", "/api/studio/doc?path=" + bad)
      self.assertEqual(code, 400, bad)
    self.assertEqual(call("GET", "/api/studio/doc?path=skills/nope.md")[0], 404)
    self.assertEqual(call("GET", "/api/studio/doc?path=skills/civil.md&version=../v1")[0], 400)
    self.assertEqual(call("GET", "/api/studio/doc?path=skills/civil.md&version=v9")[0], 404)
    self.assertEqual(call("GET", "/api/profiles/..%2Fx")[0], 400)
    self.assertEqual(call("GET", "/api/profiles/v1")[0], 404)

  # ----- diff, save, leak guard -----
  def test_diff_no_write(self):
    code, d = call("POST", "/api/profiles/diff", {"draft": edited_draft()})
    self.assertEqual(code, 200, d)
    self.assertEqual([x["path"] for x in d["diff"]["docs"]], ["skills/civil.md"])
    self.assertEqual((d["diff"]["docs"][0]["added"], d["diff"]["docs"][0]["removed"]), (1, 0))
    self.assertTrue(d["leak"]["ok"])
    self.assertEqual(os.listdir(self.prof), [])

  def test_save_blocked_by_leak(self):
    leaked = "Make sure the memo states the corrected pump head at the design flow and compares it.\n"
    code, d = self.save(edited_draft(leaked))
    self.assertEqual(code, 400, d)
    self.assertFalse(d["leak"]["ok"])
    v = d["leak"]["by_doc"]["skills/civil.md"]["violations"]
    self.assertEqual(v[0]["line"], 4)
    self.assertEqual(v[0]["rule"], "rubric-quote")
    self.assertEqual(v[0]["text"], leaked.rstrip("\n"))
    # the answer quotes the user's line, never the rest of the criterion
    self.assertNotIn("vendor curve", json.dumps(d))
    self.assertEqual(server.ps.list_versions(self.prof), [])
    for line, rule in (("See demo-pump-check for this.\n", "task-name"), ("Scenario Z07 fails first.\n", "grader-code"),
                       ("Read run-01/grader/metrics.json first.\n", "grader-path")):
      code, d = self.save(edited_draft(line))
      self.assertEqual(code, 400, line)
      self.assertIn(rule, {x["rule"] for x in d["leak"]["violations"]})
    # the leak check endpoint gives the same answer; an old line is a warning
    text = DOCS["skills/civil.md"] + leaked
    code, d = call("POST", "/api/leak-check", {"text": text, "base_text": text})
    self.assertEqual(code, 200)
    self.assertTrue(d["ok"])
    self.assertTrue(d["warnings"])

  def test_save_rules(self):
    self.assertEqual(self.save(note="ngắn")[0], 400)
    code, d = self.save(draft={"base": "harness", "docs": {}})
    self.assertEqual(code, 400)
    self.assertNotIn("leak", d)
    code, d = self.save(draft={"base": "harness", "docs": {"../x.md": "a"}})
    self.assertEqual(code, 400)
    code, d = self.save()
    self.assertEqual(code, 201, d)
    self.assertEqual(d["version"]["id"], "v2")
    self.assertEqual(d["version"]["parent"], "v1")
    vs = server.ps.list_versions(self.prof)
    self.assertEqual([v["id"] for v in vs], ["v2", "v1"])
    self.assertEqual(vs[1]["source"], "harness")
    # nothing was written into the harness
    self.assertEqual(read(os.path.join(self.hack, "skills", "civil.md")), DOCS["skills/civil.md"])
    code, d = call("GET", "/api/profiles/v2")
    self.assertEqual(code, 200)
    self.assertIn("skills/civil.md", [x["path"] for x in d["doc_paths"]])
    self.assertTrue(all("content" not in x for x in d["docs"].values()))
    code, d = call("GET", "/api/studio/doc?path=skills/civil.md&version=v2")
    self.assertTrue(d["content"].endswith("design flow.\n"))

  def test_rollback(self):
    self.assertEqual(self.save()[0], 201)
    self.assertEqual(call("POST", "/api/profiles/v1/rollback", {"note": "x"})[0], 400)
    self.assertEqual(call("POST", "/api/profiles/v7/rollback", {"note": "Về bản gốc của harness"})[0], 404)
    code, d = call("POST", "/api/profiles/v1/rollback", {"note": "Về bản gốc của harness"})
    self.assertEqual(code, 201, d)
    self.assertEqual(d["version"]["id"], "v3")
    self.assertEqual(d["version"]["source"], "rollback")
    # v1 again: v3 already has its content
    code, d = call("POST", "/api/profiles/v1/rollback", {"note": "Về bản gốc của harness"})
    self.assertEqual(code, 400)

  # ----- apply -----
  def test_apply_plan_and_apply(self):
    draft = edited_draft(skills_enabled=[])  # also turns every note off: TEAM_SKILLS "0"
    self.assertEqual(self.save(draft)[0], 201)
    code, p = call("GET", "/api/profiles/v2/apply-plan")
    self.assertEqual(code, 200, p)
    self.assertTrue(p["can_apply"], p["reasons"])
    self.assertEqual(sorted(w["path"] for w in p["writes"]), ["hermes-harness/submission.yaml", "skills/civil.md"])
    self.assertEqual((p["conflicts"], p["unsupported"], p["live_runs"]), ([], [], []))
    self.assertTrue(p["leak"]["ok"])
    self.assertEqual(p["env_after"]["TEAM_SKILLS"], "0")
    before = read(os.path.join(self.hack, "skills", "civil.md"))
    # wrong or missing confirm
    self.assertEqual(call("POST", "/api/profiles/v2/apply", {"confirm": "v1"})[0], 400)
    self.assertEqual(call("POST", "/api/profiles/v2/apply", {})[0], 400)
    self.assertEqual(read(os.path.join(self.hack, "skills", "civil.md")), before)
    code, d = call("POST", "/api/profiles/v2/apply", {"confirm": "v2"})
    self.assertEqual(code, 200, d)
    self.assertEqual(sorted(d["written"]), ["hermes-harness/submission.yaml", "skills/civil.md"])
    self.assertTrue(read(os.path.join(self.hack, "skills", "civil.md")).endswith("design flow.\n"))
    sub = read(os.path.join(self.hack, "hermes-harness", "submission.yaml"))
    self.assertIn('TEAM_SKILLS: "0"   # one note only', sub)
    self.assertIn("# settings of the team", sub)
    self.assertIn("other: value", sub)
    # the backup sits in the temp profile store, with the files as they were
    bdir = d["backup_dir"]
    self.assertTrue(os.path.abspath(bdir).startswith(os.path.abspath(self.prof)))
    self.assertTrue(os.path.isfile(os.path.join(bdir, "manifest.json")))
    self.assertEqual(read(os.path.join(bdir, "skills", "civil.md")), before)
    self.assertEqual(read(os.path.join(bdir, "hermes-harness", "submission.yaml")), SUBMISSION)
    self.assertEqual(len(d["next_steps"]), 2)
    self.assertIn("sync_hermes.sh", d["next_steps"][0])
    self.assertIn("`python tools/test_hermes_harness.py`", d["next_steps"][1])
    code, st = call("GET", "/api/studio")
    self.assertEqual(st["applied"][0]["id"], "v2")
    self.assertEqual(st["current"]["env"]["TEAM_SKILLS"], "0")
    self.assertTrue(next(v for v in st["versions"] if v["id"] == "v2")["applied_at"])
    # applied again: nothing to write
    code, p = call("GET", "/api/profiles/v2/apply-plan")
    self.assertFalse(p["can_apply"])
    self.assertEqual(call("POST", "/api/profiles/v2/apply", {"confirm": "v2"})[0], 409)
    # the backup puts the harness back
    server.ps.restore_backup(bdir, self.hack)
    self.assertEqual(read(os.path.join(self.hack, "hermes-harness", "submission.yaml")), SUBMISSION)

  def test_apply_refused_while_live(self):
    self.assertEqual(self.save()[0], 201)
    label = add_live_run(self.root)
    code, p = call("GET", "/api/profiles/v2/apply-plan")
    self.assertEqual(code, 200)
    self.assertFalse(p["can_apply"])
    self.assertEqual(p["live_runs"], [label])
    self.assertIn("L91", p["reasons"][0])
    before = read(os.path.join(self.hack, "skills", "civil.md"))
    code, d = call("POST", "/api/profiles/v2/apply", {"confirm": "v2"})
    self.assertEqual(code, 409, d)
    self.assertEqual(d["live_runs"], [label])
    self.assertEqual(read(os.path.join(self.hack, "skills", "civil.md")), before)
    self.assertFalse(os.path.exists(os.path.join(self.prof, "backups")))
    code, st = call("GET", "/api/studio")
    self.assertEqual(st["live_runs"], [label])

  def test_apply_refused_on_outside_edit_and_readonly(self):
    self.assertEqual(self.save()[0], 201)
    write(os.path.join(self.hack, "skills", "civil.md"), "# Civil\nEdited by hand outside the page.\n")
    code, d = call("POST", "/api/profiles/v2/apply", {"confirm": "v2"})
    self.assertEqual(code, 409)
    self.assertEqual([c["path"] for c in d["conflicts"]], ["skills/civil.md"])
    write(os.path.join(self.hack, "skills", "civil.md"), DOCS["skills/civil.md"])
    with mock.patch.dict(os.environ, {"RI_READONLY": "1"}):
      code, p = call("GET", "/api/profiles/v2/apply-plan")
      self.assertFalse(p["can_apply"])
      self.assertEqual(call("POST", "/api/profiles/v2/apply", {"confirm": "v2"})[0], 403)
    self.assertEqual(read(os.path.join(self.hack, "skills", "civil.md")), DOCS["skills/civil.md"])

  # ----- review fixes: note names, unknown live state, wider live check, GET host, empty corpus -----
  def test_new_note_name_is_scanned(self):
    for rel, rule in (("skills/demo-pump-check.md", "task-name"), ("skills/alpha_pump__blind.md", "task-name"),
                      ("skills/K3_LOAD_MATCH.md", "grader-code")):
      draft = {"base": "harness", "docs": {rel: "# Pumps\nUse SI units.\n"}}
      code, d = call("POST", "/api/profiles/diff", {"draft": draft})
      self.assertEqual(code, 200, d)
      self.assertFalse(d["leak"]["ok"], rel)
      v = d["leak"]["names"][rel]["violations"][0]
      self.assertEqual((v["rule"], v["where"], v["text"]), (rule, "name", rel))
      self.assertTrue(d["leak"]["by_doc"][rel]["ok"])  # the content itself is clean
      code, d = self.save(draft)
      self.assertEqual(code, 400, rel)
      self.assertIn("tên tệp", d["error"])
      self.assertIn(rel, {x["doc"] for x in d["leak"]["violations"] if x.get("where") == "name"})
    self.assertEqual(server.ps.list_versions(self.prof), [])
    # a general name passes; an existing note keeps its name unchecked (it is already in the harness)
    code, d = self.save({"base": "harness", "docs": {"skills/pump-curves.md": "# Pumps\nUse SI units.\n"}})
    self.assertEqual(code, 201, d)
    # a version that holds such a note (written to the store by hand) cannot be applied
    base = server.ps.read_harness(self.hack)
    snap = server.ps.draft_to_snapshot(base, {"base": "harness", "docs": {"skills/demo-pump-check.md": "# x\nSI.\n"}})
    meta = server.ps.save_version(self.prof, snap, "ghi tay để thử", parent=None, source="edit")
    code, p = call("GET", f"/api/profiles/{meta['id']}/apply-plan")
    self.assertFalse(p["can_apply"])
    self.assertFalse(p["leak"]["ok"])
    self.assertIn("skills/demo-pump-check.md", p["leak"]["names"])
    code, d = call("POST", f"/api/profiles/{meta['id']}/apply", {"confirm": meta["id"]})
    self.assertEqual(code, 400, d)
    self.assertFalse(os.path.exists(os.path.join(self.hack, "skills", "demo-pump-check.md")))

  def test_apply_refused_when_live_state_unknown(self):
    self.assertEqual(self.save()[0], 201)
    server.configure(api_root=os.path.join(self.root, "no-such-api"))
    code, st = call("GET", "/api/studio")
    self.assertEqual(code, 200)
    self.assertIsNone(st["live_runs"])
    self.assertIn("nhật ký API", st["live_runs_problem"])
    code, p = call("GET", "/api/profiles/v2/apply-plan")
    self.assertFalse(p["can_apply"])
    self.assertIsNone(p["live_runs"])
    self.assertTrue(any("nhật ký API" in r for r in p["reasons"]))
    before = read(os.path.join(self.hack, "skills", "civil.md"))
    code, d = call("POST", "/api/profiles/v2/apply", {"confirm": "v2"})
    self.assertEqual(code, 409, d)
    self.assertEqual(read(os.path.join(self.hack, "skills", "civil.md")), before)
    self.assertFalse(os.path.exists(os.path.join(self.prof, "backups")))

  def test_live_guard_counts_probes_and_runs_before_first_call(self):
    api = os.path.join(self.root, "api")
    # a probe (label skipped by the run pages) with calls, and a run that has made no model call yet
    write(os.path.join(api, "hermes-probe-20261215-160000", "calls.jsonl"),
          json.dumps({"i": 1, "t": time.time(), "calls": []}) + "\n")
    write(os.path.join(api, "hermes-probe-20261215-160000", "run.out"), "probe started\n")
    write(os.path.join(api, "hermes-other-beam-sizing-20261215-1601", "run.out"), "started\n")
    write(os.path.join(api, "hermes-other-beam-sizing-20261215-1601", "task.txt"), OTHER + "\n")
    # an unfinished run that stopped writing long ago is not live; a finished one is not live
    old = os.path.join(api, "hermes-old-20261201-1000")
    write(os.path.join(old, "run.out"), "started\n")
    long_ago = time.time() - server.LIVE_QUIET - 60
    os.utime(os.path.join(old, "run.out"), (long_ago, long_ago))
    server.CACHE.clear()
    self.assertEqual(server.live_labels(), ["hermes-other-beam-sizing-20261215-1601", "hermes-probe-20261215-160000"])
    self.assertEqual(server.live_list(), [])  # the run pages keep their own rule
    # a running script of a folder makes it live whatever its files say
    with mock.patch.object(server, "script_labels", return_value={LABEL, "hermes-old-20261201-1000"}):
      self.assertEqual(server.live_labels(), ["hermes-old-20261201-1000", "hermes-other-beam-sizing-20261215-1601",
                                              "hermes-probe-20261215-160000", LABEL])
    self.assertEqual(self.save()[0], 201)
    code, d = call("POST", "/api/profiles/v2/apply", {"confirm": "v2"})
    self.assertEqual(code, 409, d)
    self.assertEqual(len(d["live_runs"]), 2)

  def test_get_api_needs_local_host(self):
    for path in ("/api/studio", "/api/studio/doc?path=skills/civil.md", "/api/overview", "/api/profiles/v1/apply-plan"):
      code, d = call("GET", path, headers={"Host": "attacker.example:8795"})
      self.assertEqual(code, 403, path)
      self.assertNotIn("content", d)
    self.assertEqual(call("GET", "/api/studio", headers={"Host": "[x"})[0], 403)
    self.assertEqual(call("GET", "/api/studio", headers={"Host": "127.0.0.1:8795"})[0], 200)
    self.assertTrue(server.Handler.is_local("app.localhost:8795"))
    self.assertFalse(server.Handler.is_local("localhost.attacker.example"))

  def test_refused_without_guard_corpus(self):
    self.assertEqual(self.save()[0], 201)
    shutil.rmtree(os.path.join(self.hack, "docs", "tasks", "de"))
    server.CACHE.clear()
    code, st = call("GET", "/api/studio")
    self.assertEqual((st["guard"]["statements"], st["guard"]["ready"]), (0, False))
    self.assertIn("DE-BAI.md", st["guard"]["problem"])
    code, d = self.save(edited_draft("Use the elastic method for the raft as well.\n"))
    self.assertEqual(code, 400, d)
    self.assertIn("HACKATHON_DIR", d["error"])
    self.assertEqual([v["id"] for v in server.ps.list_versions(self.prof)], ["v2", "v1"])
    code, d = call("POST", "/api/profiles/v1/rollback", {"note": "Về bản gốc của harness"})
    self.assertEqual(code, 400, d)
    code, p = call("GET", "/api/profiles/v2/apply-plan")
    self.assertFalse(p["can_apply"])
    self.assertTrue(any("DE-BAI.md" in r for r in p["reasons"]))
    self.assertEqual(call("POST", "/api/profiles/v2/apply", {"confirm": "v2"})[0], 409)
    self.assertEqual(read(os.path.join(self.hack, "skills", "civil.md")), DOCS["skills/civil.md"])

  def test_refused_when_harness_has_no_docs(self):
    empty = os.path.join(self.root, "empty-hack")
    write(os.path.join(empty, "docs", "tasks", "de", "mechanical", TASK, "DE-BAI.md"), STATEMENT)
    server.configure(hackathon_dir=empty)
    code, st = call("GET", "/api/studio")
    self.assertEqual(code, 200, st)
    self.assertIn("HACKATHON_DIR", st["harness_problem"])
    code, d = self.save({"base": "harness", "docs": {"skills/pump-curves.md": "# Pumps\nUse SI units.\n"}})
    self.assertEqual(code, 400, d)
    self.assertFalse(os.path.isdir(os.path.join(self.prof, "versions")))

  # ----- request limits -----
  def test_body_limits_and_origin(self):
    code, d = call("POST", "/api/leak-check", headers={"Content-Length": str(server.MAX_BODY + 1)}, raw=b"")
    self.assertEqual(code, 413)
    self.assertEqual(call("POST", "/api/leak-check", headers={"Content-Type": "text/plain"}, raw=b'{"text": "a"}')[0], 415)
    self.assertEqual(call("POST", "/api/leak-check", raw=b"{not json")[0], 400)
    self.assertEqual(call("POST", "/api/leak-check", raw=b"[1, 2]")[0], 400)
    self.assertEqual(call("POST", "/api/leak-check", headers={"Content-Length": None}, raw=b"{}")[0], 411)
    self.assertEqual(call("POST", "/api/leak-check", {"text": "a"}, headers={"Host": "evil.example:8795"})[0], 403)
    self.assertEqual(call("POST", "/api/leak-check", {"text": "a"}, headers={"Origin": "http://evil.example"})[0], 403)
    self.assertEqual(call("POST", "/api/leak-check", {"text": "a"}, headers={"Origin": "http://localhost:8795"})[0], 200)
    self.assertEqual(call("POST", "/api/profiles/x1/apply", {"confirm": "x1"})[0], 400)
    self.assertEqual(call("POST", "/api/nothing", {})[0], 404)
    self.assertEqual(call("POST", "/api/leak-check", {"text": 5})[0], 400)


if __name__ == "__main__":
  unittest.main()
