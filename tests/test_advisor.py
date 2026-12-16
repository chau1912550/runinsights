#!/usr/bin/env python3
"""Unit tests for advisor.py (phase 3 pure core): Tier 1 deterministic rules (covering the real cases in
insights.json: 429 overwrite, skill_view=0, calculator unused library formulas, common lost rubric criteria,
package hard_rate=0 and wrong register rows, terminal streaks, low cache, missing deliverables, tool errors)
and Tier 2 sanitization, Leak Guard filtering, caching, and provider error handling.

  WSL:      cd /mnt/d/Local/Projects/Active/run-insights && python3 -m unittest tests/test_advisor.py -v
  Windows:  cd D:\\Local\\Projects\\Active\\run-insights && python -X utf8 -m unittest tests/test_advisor.py -v
"""
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
  sys.path.insert(0, ROOT)
import advisor as adv  # noqa: E402
import leak_guard as lg  # noqa: E402


def make_run(rid, task="demo-task", harness="hermes-full", family="hermes", route="api", role="design",
             label="package", score=0.5, ok=True, counts=True, minutes=10.0, model_min=8.0, usd=0.4, cap=2.0,
             tools=None, notes=None, calc=0, calc_steps=0, calc_formula=0, cache_share=0.85, prompt_tok=100000,
             convs=1, variant="", env=None, deliverables=True, folder="run-01__demo"):
  tools = {"terminal": 2} if tools is None else tools
  return {
      "id": rid, "task": task, "run": 1, "folder": folder, "date": "2026-12-15 10:00",
      "harness": harness, "family": family, "route": route, "score": score, "ok": ok, "counts": counts,
      "measured": ok, "status": "ok" if ok else "error",
      "minutes": minutes, "model_min": model_min, "usd": usd, "cap": cap,
      "tools": tools, "tool_calls": sum(tools.values()), "notes": [] if notes is None else notes,
      "calc": calc, "calc_steps": calc_steps, "calc_formula": calc_formula,
      "cache_share": cache_share, "tokens": {"prompt": prompt_tok, "cached": int(prompt_tok * (cache_share or 0))},
      "convs": convs, "variant": variant, "deliverables": deliverables,
      "config": {"env": env or {}},
      "task_kind": {"group": "A" if label == "package" else "B", "label": label, "role": role,
                    "role_vi": "Thiết kế" if role == "design" else "Thẩm tra"},
  }


def sample_corpus():
  return lg.build_corpus(
      statements={
          "roof-truss-sizing": "Size the timber roof truss members and their connections for snow and dead loads.",
          "slab-crack-verification": "Verify the slab crack widths against the allowable limits on drawing A-900.",
          "pump-test-validation-memo": "Review the pump acceptance test report and validate compliance with the specification.",
      },
      criteria=[
          {"task": "pump-test-validation-memo",
           "text": "The memo explicitly checks the vibration acceptance requirement under the stated pump test protocol"},
      ],
      codes=[
          {"task": "roof-truss-sizing", "code": "Q04"},
          {"task": "roof-truss-sizing", "code": "Q12"},
          {"task": "roof-truss-sizing", "code": "K3_LOAD_MATCH"},
      ],
  )


class Tier1Rules(unittest.TestCase):
  def setUp(self):
    self.corpus = sample_corpus()

  def test_429_overwrite_rule_matches_l92(self):
    r = make_run("slab-crack-verification/run-02", task="slab-crack-verification",
                 role="verification", label="rubric", score=0.270)
    bn = {
        r["id"]: {
            "final_overwritten": {"flag": True, "reason": "chỉ chứa thông báo 429 RESOURCE_EXHAUSTED của Vertex"},
            "errors": {"http_429": 3, "http_other": 0, "blocked": 0},
            "streaks": [], "cache_misses": [], "slowest": [],
        }
    }
    res = adv.analyze([r], bottlenecks=bn, corpus=self.corpus)
    by_id = {c["id"]: c for c in res["cards"]}
    self.assertIn("speed-429-overwrite", by_id)
    c = by_id["speed-429-overwrite"]
    self.assertEqual(c["category"], "speed")
    self.assertEqual(c["severity"], "high")
    self.assertEqual(c["target_skill_or_tool"], "harness:serve.py")
    self.assertIsNone(c["patch"])

  def test_common_rubric_lost_across_runs(self):
    r1 = make_run("pump-test-validation-memo/run-08", task="pump-test-validation-memo",
                  harness="hermes-full", role="verification", label="rubric", score=0.6)
    r2 = make_run("pump-test-validation-memo/run-09", task="pump-test-validation-memo",
                  harness="hermes-tools", role="verification", label="rubric", score=0.65)
    g1 = {"kind": "rubric", "possible": 208, "points": 150, "lost_points": 58, "items": [
        {"i": 3, "w": 15, "lost": 15}, {"i": 6, "w": 14, "lost": 14}, {"i": 12, "w": 20, "lost": 20},
        {"i": 99, "w": 9, "lost": 9},
    ]}
    g2 = {"kind": "rubric", "possible": 208, "points": 159, "lost_points": 49, "items": [
        {"i": 3, "w": 15, "lost": 15}, {"i": 6, "w": 14, "lost": 14}, {"i": 12, "w": 20, "lost": 20},
        {"i": 99, "w": 9, "lost": 0},
    ]}
    res = adv.analyze([r1, r2], graders={r1["id"]: g1, r2["id"]: g2}, corpus=self.corpus)
    cid = "score-common-rubric:pump-test-validation-memo"
    card = next((c for c in res["cards"] if c["id"] == cid), None)
    self.assertIsNotNone(card)
    self.assertEqual(card["severity"], "high")
    self.assertEqual(card["role"], "verification")
    self.assertIn("49/208", card["evidence"][0]["text"])
    self.assertIsNotNone(card["patch"])
    self.assertTrue(lg.scan(card["patch"]["text"], self.corpus)["ok"])

  def test_package_zero_gate_and_wrong_register_rows(self):
    r1 = make_run("roof-truss-sizing/run-03", task="roof-truss-sizing", role="design", label="package", score=0.680)
    r2 = make_run("roof-truss-sizing/run-04", task="roof-truss-sizing", role="design", label="package", score=0.290)
    g1 = {"kind": "package", "mean_p": 0.85, "hard_rate": 0.71, "objective_raw": 0.86, "rebuilt_ok": True,
          "scenarios": [{"id": "Q04", "failed": ["K3_LOAD_MATCH"]}, {"id": "Q12", "failed": ["K3_LOAD_MATCH"]}],
          "register": {"rows_judged": 60, "wrong_rows": 0, "recall_hard": 1.0}, "missing_families": []}
    g2 = {"kind": "package", "mean_p": 0.778, "hard_rate": 0.0, "objective_raw": 0.90, "rebuilt_ok": True,
          "scenarios": [{"id": "Q04", "failed": ["K3_LOAD_MATCH"]}],
          "register": {"rows_judged": 60, "wrong_rows": 18, "recall_hard": 0.5},
          "missing_families": ["fam_a", "fam_b", "fam_c", "fam_d"]}
    res = adv.analyze([r1, r2], graders={r1["id"]: g1, r2["id"]: g2}, corpus=self.corpus)
    ids = {c["id"]: c for c in res["cards"]}
    self.assertIn("score-common-package:roof-truss-sizing", ids)
    self.assertIn("output-register-schema", ids)
    self.assertEqual(ids["output-register-schema"]["severity"], "high")
    self.assertIn("18/60", ids["output-register-schema"]["evidence"][0]["text"])
    for c in ids.values():
      if c["patch"]:
        self.assertTrue(lg.scan(c["patch"]["text"], self.corpus)["ok"])

  def test_skill_view_zero_respects_disabled_and_lean(self):
    r_enabled = make_run("t/r1", task="t", notes=[], env={"TEAM_SKILLS": "1"})
    r_disabled = make_run("t/r2", task="t", notes=[], env={"TEAM_SKILLS": "0"})
    r_lean = make_run("t/r3", task="t", notes=[], env={"TEAM_PROMPT": "lean"})
    # Only disabled/lean -> no skill_view=0 card
    res_off = adv.analyze([r_disabled, r_lean], corpus=self.corpus)
    self.assertFalse(any(c["id"] == "knowledge-skill-view-zero" for c in res_off["cards"]))
    # Enabled with 0 notes -> fires
    res_on = adv.analyze([r_enabled], corpus=self.corpus)
    card = next((c for c in res_on["cards"] if c["id"] == "knowledge-skill-view-zero"), None)
    self.assertIsNotNone(card)
    self.assertEqual(card["category"], "knowledge")
    self.assertIsNotNone(card["patch"])

  def test_calculator_no_library_formula(self):
    r1 = make_run("t/r1", calc=2, calc_steps=10, calc_formula=0, tools={"terminal": 15, "calculator": 2})
    r2 = make_run("t/r2", calc=0, calc_steps=0, calc_formula=0, tools={"terminal": 18})
    r3 = make_run("t/r3", calc=1, calc_steps=5, calc_formula=0, tools={"terminal": 12, "calculator": 1})
    res = adv.analyze([r1, r2, r3], corpus=self.corpus)
    card = next((c for c in res["cards"] if c["id"] == "knowledge-calc-no-formula"), None)
    self.assertIsNotNone(card)
    self.assertEqual(card["severity"], "high")
    self.assertIsNotNone(card["patch"])
    self.assertTrue(lg.scan(card["patch"]["text"], self.corpus)["ok"])

  def test_terminal_streak_low_cache_missing_deliv_and_tool_errors(self):
    r = make_run("roof-truss-sizing/run-05", task="roof-truss-sizing", role="design", label="package",
                 tools={"terminal": 25, "read_file": 3}, cache_share=0.40, usd=1.8, cap=2.0,
                 minutes=20.0, model_min=10.0, deliverables=False)
    bn = {
        r["id"]: {
            "final_overwritten": {"flag": False},
            "errors": {"http_429": 0, "http_other": 0, "blocked": 0},
            "streaks": [{"name": "terminal", "count": 8, "from_i": 3, "to_i": 10}],
            "cache_misses": [{"i": 4}, {"i": 9}],
            "slowest": [{"i": 5, "secs": 210}],
        }
    }
    delivs = {r["id"]: {"total_files": 0, "files": []}}
    tool_res = {r["id"]: {"calculator": {"seen": 6, "errors": 4}}}
    res = adv.analyze([r], bottlenecks=bn, deliverables=delivs, tool_results=tool_res, corpus=self.corpus)
    ids = {c["id"] for c in res["cards"]}
    self.assertIn("speed-terminal-streak", ids)
    self.assertIn("speed-low-cache", ids)
    self.assertIn("speed-wait-budget", ids)
    self.assertIn("output-missing-deliverables", ids)
    self.assertIn("output-tool-errors:calculator", ids)
    # Every patch produced by Tier 1 must be 100% clean against Leak Guard
    for c in res["cards"]:
      if c["patch"]:
        scan = lg.scan(c["patch"]["text"], self.corpus)
        self.assertTrue(scan["ok"], f"Tier 1 patch leaked in {c['id']}: {scan['violations']}")

  def test_role_gap_between_design_and_verification(self):
    r_d = make_run("w/r1", task="roof-truss-sizing", harness="hermes-tools", role="design", score=0.680)
    r_v = make_run("f/r1", task="slab-crack-verification", harness="hermes-tools", role="verification", score=0.419)
    res = adv.analyze([r_d, r_v], corpus=self.corpus)
    card = next((c for c in res["cards"] if c["id"] == "score-role-gap:hermes-tools"), None)
    self.assertIsNotNone(card)
    self.assertEqual(card["role"], "mixed")
    self.assertEqual(card["target_skill_or_tool"], "env:TEAM_SKILLS")


class Tier2SanitizerAndCache(unittest.TestCase):
  def setUp(self):
    self.corpus = sample_corpus()
    self.tmp = tempfile.mkdtemp(prefix="ri-adv-test-")

  def tearDown(self):
    shutil.rmtree(self.tmp, ignore_errors=True)

  def test_sanitize_payload_anonymizes_tasks_runs_and_passes_leak_guard(self):
    r1 = make_run("roof-truss-sizing/run-03__20261214__hermes", task="roof-truss-sizing",
                  role="design", label="package", score=0.680)
    r2 = make_run("roof-truss-sizing/run-04__20261214__hermes", task="roof-truss-sizing",
                  role="design", label="package", score=0.290)
    g2 = {"kind": "package", "mean_p": 0.778, "hard_rate": 0.0, "objective_raw": 0.90, "rebuilt_ok": True,
          "scenarios": [{"id": "Q04", "failed": ["K3_LOAD_MATCH"]}],
          "register": {"rows_judged": 60, "wrong_rows": 18, "recall_hard": 0.5},
          "missing_families": ["fam_a"]}
    t1 = adv.analyze([r1, r2], graders={r2["id"]: g2}, corpus=self.corpus)
    payload, leak = adv.sanitize_payload(t1["cards"], [r1, r2], corpus=self.corpus)
    raw = json.dumps(payload, ensure_ascii=False)
    self.assertNotIn("roof-truss-sizing", raw)
    self.assertNotIn("run-03__20261214__hermes", raw)
    self.assertNotIn("Q04", raw)
    self.assertNotIn("K3_LOAD_MATCH", raw)
    self.assertTrue(leak["ok"], f"Sanitized payload leaked: {leak['violations']}")

  def test_filter_ai_suggestions_rejects_leaky_patches_and_keeps_clean(self):
    raw = [
        {
            "id": "good-1", "category": "score", "severity": "high",
            "title": "Kiểm tra chéo đơn vị trước khi nộp",
            "action": "Ghi rõ đơn vị cho mọi đại lượng tính toán.",
            "expected_impact": "Giảm sai số đổi đơn vị.",
            "patch": {"doc": "skills/working-principles.md", "op": "append",
                      "text": "## Kiểm tra đơn vị\n- Ghi rõ đơn vị SI/US cho mọi biến đầu vào và đầu ra."},
        },
        {
            "id": "bad-grader", "category": "score", "severity": "high",
            "title": "Đọc tệp điểm chấm",
            "action": "Kiểm tra kết quả.",
            "patch": {"doc": "skills/working-principles.md", "op": "append",
                      "text": "Đọc grader/metrics.json và kiểm tra mã Q04."},
        },
        {
            "id": "bad-task", "category": "knowledge", "severity": "medium",
            "title": "Sửa bài riêng",
            "action": "Áp cho bài roof-truss-sizing.",
            "patch": None,
        },
        {
            "id": "bad-doc", "category": "speed", "severity": "low",
            "title": "Ghi sai tệp",
            "action": "Thêm dòng vào serve.py.",
            "patch": {"doc": "hermes-harness/serve.py", "op": "append", "text": "# hello"},
        },
    ]
    acc, rej = adv.filter_ai_suggestions(raw, self.corpus)
    self.assertEqual([x["id"] for x in acc], ["good-1"])
    self.assertEqual(len(rej), 3)

  def test_run_tier2_mock_caching_and_force_refresh(self):
    r = make_run("t/r1", task="t", notes=[], env={"TEAM_SKILLS": "1"})
    t1 = adv.analyze([r], corpus=self.corpus)
    payload, leak = adv.sanitize_payload(t1["cards"], [r], corpus=self.corpus)
    env = {"RI_AI_PROVIDER": "mock"}

    first = adv.run_tier2(payload, leak, self.corpus, cache_dir=self.tmp, force=False, env=env)
    self.assertEqual(first["status"], 200)
    self.assertFalse(first["body"]["cached"])
    self.assertGreaterEqual(len(first["body"]["suggestions"]), 1)

    second = adv.run_tier2(payload, leak, self.corpus, cache_dir=self.tmp, force=False, env=env)
    self.assertEqual(second["status"], 200)
    self.assertTrue(second["body"]["cached"])
    self.assertEqual(second["body"]["cache_key"], first["body"]["cache_key"])

    forced = adv.run_tier2(payload, leak, self.corpus, cache_dir=self.tmp, force=True, env=env)
    self.assertEqual(forced["status"], 200)
    self.assertFalse(forced["body"]["cached"])

  def test_run_tier2_anthropic_transport_and_502_not_cached(self):
    r = make_run("t/r1", task="t", notes=[], env={"TEAM_SKILLS": "1"})
    t1 = adv.analyze([r], corpus=self.corpus)
    payload, leak = adv.sanitize_payload(t1["cards"], [r], corpus=self.corpus)
    env = {"RI_AI_PROVIDER": "anthropic", "ANTHROPIC_API_KEY": "sk-test", "RI_AI_MODEL": "claude-sonnet-4-6"}

    # Failing transport -> 502 and nothing cached
    def bad_transport(url, headers, body, timeout):
      raise adv.AIProviderError("simulated timeout")

    fail = adv.run_tier2(payload, leak, self.corpus, cache_dir=self.tmp, env=env, transport=bad_transport)
    self.assertEqual(fail["status"], 502)
    self.assertEqual(os.listdir(self.tmp), [])

    # Good transport returning 1 clean + 1 leaky patch -> 200, clean kept, leaky rejected
    def ok_transport(url, headers, body, timeout):
      self.assertEqual(headers["x-api-key"], "sk-test")
      reply = {
          "suggestions": [
              {
                  "id": "ai-ok", "category": "knowledge", "severity": "high",
                  "title": "Đọc ghi chú phương pháp sớm",
                  "rationale": "Giảm lỗi quy chuẩn ngay đầu lượt.",
                  "action": "Mở 1–2 ghi chú liên quan ngay sau khi đọc đầu bài.",
                  "expected_impact": "Tăng điểm độ đầy đủ.",
                  "patch": {"doc": "prompts/task-agent.md", "op": "append",
                            "text": "## Mở ghi chú sớm\n- Đọc ghi chú phương pháp phù hợp ngay sau bước phân tích đầu bài."},
              },
              {
                  "id": "ai-leak", "category": "score", "severity": "high",
                  "title": "Bản vá rò bộ chấm",
                  "action": "Cải thiện kiểm tra.",
                  "patch": {"doc": "prompts/task-agent.md", "op": "append",
                            "text": "Kiểm tra trực tiếp grader/grade.json và kịch bản Q12."},
              },
          ]
      }
      return {"content": [{"type": "text", "text": "```json\n" + json.dumps(reply, ensure_ascii=False) + "\n```"}],
              "usage": {"input_tokens": 321, "output_tokens": 123}}

    ok = adv.run_tier2(payload, leak, self.corpus, cache_dir=self.tmp, env=env, transport=ok_transport)
    self.assertEqual(ok["status"], 200)
    self.assertEqual(len(ok["body"]["suggestions"]), 1)
    self.assertEqual(len(ok["body"]["rejected"]), 1)
    self.assertEqual(ok["body"]["usage"]["input_tokens"], 321)
    self.assertEqual(len(os.listdir(self.tmp)), 1)

  def test_run_tier2_unconfigured_returns_503(self):
    payload, leak = adv.sanitize_payload([], [], corpus=self.corpus)
    res = adv.run_tier2(payload, leak, self.corpus, env={"RI_AI_PROVIDER": "none"})
    self.assertEqual(res["status"], 503)
    self.assertFalse(res["body"]["ai"]["configured"])


if __name__ == "__main__":
  unittest.main()
