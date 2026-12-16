#!/usr/bin/env python3
"""HTTP integration tests for phase 3 endpoints in server.py (/api/suggestions, /api/suggestions/ai/preview,
POST /api/suggestions/ai), driven through Handler with fake sockets against an isolated temp world.

  WSL:      cd /mnt/d/Local/Projects/Active/run-insights && python3 -m unittest tests/test_server_suggestions.py -v
  Windows:  cd D:\\Local\\Projects\\Active\\run-insights && python -X utf8 -m unittest tests/test_server_suggestions.py -v
"""
import email.message
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
  sys.path.insert(0, ROOT)
import server  # noqa: E402
from tests import test_server_studio as base_fixture  # noqa: E402


def dispatch(method, path, body=None, headers=None):
  raw_body = b"" if body is None else (body if isinstance(body, bytes) else json.dumps(body).encode("utf-8"))
  hdrs = {"Host": "localhost:8795"}
  if body is not None:
    hdrs["Content-Type"] = "application/json"
    hdrs["Content-Length"] = str(len(raw_body))
  if headers:
    hdrs.update(headers)
  msg = email.message.Message()
  for k, v in hdrs.items():
    msg[k] = v

  h = server.Handler.__new__(server.Handler)
  h.command = method
  h.path = path
  h.headers = msg
  h.rfile = io.BytesIO(raw_body)
  h.wfile = io.BytesIO()
  h.client_address = ("127.0.0.1", 54321)
  h.request_version = "HTTP/1.1"
  h._status = 200

  def send_response(code, message=None):
    h._status = code

  h.send_response = send_response
  h.send_header = lambda k, v: None
  h.end_headers = lambda: None
  if method == "GET":
    h.do_GET()
  else:
    h.do_POST()
  raw = h.wfile.getvalue().decode("utf-8", "replace")
  try:
    return h._status, json.loads(raw)
  except ValueError:
    return h._status, raw


class SuggestionsServer(unittest.TestCase):
  def setUp(self):
    self.tmp = tempfile.mkdtemp(prefix="ri-srv-sug-")
    base_fixture.make_world(self.tmp)
    self.hack = os.path.join(self.tmp, "hackathon")
    self.api_dir = os.path.join(self.tmp, "api")
    self.plan_dir = os.path.join(self.tmp, "plan")
    self.prof_dir = os.path.join(self.tmp, "profiles")
    self.cache_dir = os.path.join(self.tmp, "cache")
    os.makedirs(self.plan_dir, exist_ok=True)
    # Add final_message.md overwritten by a 429 error on the Hermes run so Tier 1 produces rich findings
    run_dir = os.path.join(self.hack, "results", base_fixture.TASK, base_fixture.RUN_FOLDER)
    base_fixture.write(os.path.join(run_dir, "final_message.md"),
                       "Error: HTTP 429 RESOURCE_EXHAUSTED from Vertex AI after 3 retries.")
    self._saved = (server.HACK, server.PROFILES, server.CACHE_DIR, server.API_ROOT, server.TRACES)
    server.configure(hackathon_dir=self.hack, profiles_dir=self.prof_dir, cache_dir=self.cache_dir,
                     api_root=self.api_dir, plan_root=self.plan_dir)

  def tearDown(self):
    server.configure(*self._saved)
    shutil.rmtree(self.tmp, ignore_errors=True)

  def test_get_suggestions_returns_tier1_cards_and_ai_status(self):
    with mock.patch.dict(os.environ, {"RI_AI_PROVIDER": "none"}, clear=False):
      code, data = dispatch("GET", "/api/suggestions")
    self.assertEqual(code, 200)
    self.assertGreaterEqual(data["runs_scanned"], 1)
    self.assertIn("counts", data)
    self.assertIn("cards", data)
    self.assertFalse(data["ai"]["configured"])
    ids = {c["id"] for c in data["cards"]}
    self.assertIn("speed-429-overwrite", ids)
    # Category filter restricts cards while keeping counts
    code_f, data_f = dispatch("GET", "/api/suggestions?category=speed")
    self.assertEqual(code_f, 200)
    self.assertTrue(all(c["category"] == "speed" for c in data_f["cards"]))
    self.assertEqual(data_f["counts"]["speed"], len(data_f["cards"]))

  def test_get_suggestions_respects_local_host_guard(self):
    code, data = dispatch("GET", "/api/suggestions", headers={"Host": "evil.example"})
    self.assertEqual(code, 403)
    self.assertIn("localhost", data["error"])

  def test_ai_preview_sanitizes_and_never_calls_provider(self):
    with mock.patch.dict(os.environ, {"RI_AI_PROVIDER": "mock"}, clear=False):
      code, pv = dispatch("GET", "/api/suggestions/ai/preview")
    self.assertEqual(code, 200)
    self.assertTrue(pv["leak"]["ok"], pv["leak"])
    self.assertFalse(pv["cached"])
    self.assertEqual(len(pv["cache_key"]), 64)
    raw = json.dumps(pv["payload"], ensure_ascii=False)
    self.assertNotIn(base_fixture.TASK, raw)
    self.assertNotIn("Z07", raw)
    self.assertNotIn("K3_LOAD_MATCH", raw)

  def test_post_ai_503_when_unconfigured_and_403_bad_origin(self):
    with mock.patch.dict(os.environ, {"RI_AI_PROVIDER": "none"}, clear=False):
      code, data = dispatch("POST", "/api/suggestions/ai", body={"scope": {}, "force": False})
    self.assertEqual(code, 503)
    self.assertFalse(data["ai"]["configured"])

    code_o, _ = dispatch("POST", "/api/suggestions/ai", body={"scope": {}},
                         headers={"Origin": "https://evil.example"})
    self.assertEqual(code_o, 403)

  def test_post_ai_mock_end_to_end_and_caching(self):
    with mock.patch.dict(os.environ, {"RI_AI_PROVIDER": "mock"}, clear=False):
      code1, res1 = dispatch("POST", "/api/suggestions/ai", body={"scope": {}, "force": False})
      self.assertEqual(code1, 200)
      self.assertFalse(res1["cached"])
      self.assertEqual(res1["provider"], "mock")
      self.assertGreaterEqual(len(res1["suggestions"]), 1)

      # Preview now reports cached=True
      _, pv = dispatch("GET", "/api/suggestions/ai/preview")
      self.assertTrue(pv["cached"])

      # Second POST hits cache
      code2, res2 = dispatch("POST", "/api/suggestions/ai", body={"scope": {}, "force": False})
      self.assertEqual(code2, 200)
      self.assertTrue(res2["cached"])

      # Force bypasses cache
      code3, res3 = dispatch("POST", "/api/suggestions/ai", body={"scope": {}, "force": True})
      self.assertEqual(code3, 200)
      self.assertFalse(res3["cached"])

  def test_post_ai_blocks_if_leak_guard_corpus_missing_for_external_provider(self):
    # Remove statements so Leak Guard is not ready; external provider must be refused with 400 + leak object
    shutil.rmtree(os.path.join(self.hack, "docs"), ignore_errors=True)
    server.CACHE.clear()
    with mock.patch.dict(os.environ, {"RI_AI_PROVIDER": "anthropic", "ANTHROPIC_API_KEY": "sk-test"}, clear=False):
      code, data = dispatch("POST", "/api/suggestions/ai", body={"scope": {}, "force": False})
    self.assertEqual(code, 400)
    self.assertFalse(data["leak"]["ok"])

  def test_compare_runs_scope_query(self):
    rid = f"{base_fixture.TASK}/{base_fixture.RUN_FOLDER}"
    code, data = dispatch("GET", f"/api/suggestions?task={base_fixture.TASK}&runs={rid}")
    self.assertEqual(code, 200)
    self.assertEqual(data["runs_scanned"], 1)

  def test_overview_tasks_catalog_includes_atlas_and_counts_hermes_only(self):
    # Write a mini task-atlas.md with 3 tasks (including 1 untested task) and add an agy run that must NOT count as Hermes
    base_fixture.write(os.path.join(self.hack, "docs", "task-atlas.md"),
                       "## Bảng 3 bài\n| Nhóm | Bài | Ngành | Chấm |\n|---|---|---|---|\n"
                       f"| B | `{base_fixture.TASK}` | Cơ khí | rubric |\n"
                       f"| A | `{base_fixture.OTHER}` | Kết cấu | checks |\n"
                       "| A | `untested-third-task` | Điện | checks |\n")
    agy_dir = os.path.join(self.hack, "results", base_fixture.TASK, "run-02__20261214-2200__agy-v3__gemini-4-neon")
    base_fixture.write(os.path.join(agy_dir, "summary.json"), json.dumps({
        "task": base_fixture.TASK, "run": 2, "date": "2026-12-14 22:00", "harness": "agy-v3",
        "model": "gemini-4-neon", "judge": "", "score": 0.99, "measured": True, "status": "ok", "seconds": 300,
    }))
    server.CACHE.clear()
    code, ov = dispatch("GET", "/api/overview")
    self.assertEqual(code, 200)
    by_id = {t["id"]: t for t in ov["tasks"]}
    self.assertEqual(set(by_id.keys()), {base_fixture.TASK, base_fixture.OTHER, "untested-third-task"})
    # Only the 1 Hermes run counts (agy-v3 run with 0.99 must be excluded from hermes_count & best_hermes_score)
    self.assertEqual(by_id[base_fixture.TASK]["hermes_count"], 1)
    self.assertEqual(by_id[base_fixture.TASK]["best_hermes_score"], 0.5)
    self.assertEqual(by_id["untested-third-task"]["hermes_count"], 0)
    self.assertIsNone(by_id["untested-third-task"]["best_hermes_score"])


if __name__ == "__main__":
  unittest.main()
