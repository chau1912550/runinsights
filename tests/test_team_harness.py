#!/usr/bin/env python3
"""Unit tests for team_harness.py (5-member harness sync check, secret blocking, CRLF normalization, diff)."""
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
  sys.path.insert(0, ROOT)

import team_harness as th  # noqa: E402


def _w(root, rel, content):
  p = os.path.join(root, *rel.split("/"))
  os.makedirs(os.path.dirname(p), exist_ok=True)
  with open(p, "wb") as f:
    f.write(content.encode("utf-8") if isinstance(content, str) else content)


def _make_hackathon(root, crlf=False, skills_env="tools", extra_skill=None, playbook_tail=""):
  nl = "\r\n" if crlf else "\n"
  _w(root, "hermes-harness/submission.yaml",
     f"name: hermes-harness{nl}model_api: google-cloud/gemini-4-neon{nl}env:{nl}"
     f"  TEAM_GEMINI_NATIVE: \"1\"{nl}  TEAM_SKILLS: \"{skills_env}\"{nl}")
  _w(root, "hermes-harness/serve.py", f"def serve():{nl}  return True{nl}")
  _w(root, "hermes-harness/routing.py", f"ALWAYS_NOTES = ['tool-playbook']{nl}")
  _w(root, "hermes-harness/plugins/calculator/__init__.py", f"def run(): return 1{nl}")
  _w(root, "hermes-harness/plugins/calculator/plugin.yaml", f"name: calculator{nl}")
  _w(root, "hermes-harness/plugins/_example_tool/__init__.py", f"# should be skipped{nl}")
  _w(root, "hermes-harness/toolkit/gate_run.py", f"def gate(): return 0{nl}")
  _w(root, "hermes-harness/engtools/units.py", f"SI = True{nl}")
  _w(root, "prompts/task-agent.md", f"# Full prompt{nl}Work carefully.{nl}")
  _w(root, "prompts/task-agent-lean.md", f"# Lean prompt{nl}Short brief.{nl}")
  _w(root, "skills/tool-playbook.md", f"# Tool playbook{nl}- Use calculator.{nl}{playbook_tail}")
  _w(root, "skills/general.md", f"# General{nl}- Check units.{nl}")
  if extra_skill:
    _w(root, f"skills/{extra_skill}.md", f"# Extra{nl}- Note{nl}")
  # Non-harness / sensitive folders that MUST NEVER be exported
  _w(root, "results/demo-task/run-01/summary.json", '{"score": 0.99}\n')
  _w(root, "results/demo-task/run-01/grader/rubric.json", '{"secret": true}\n')
  _w(root, "docs/tasks/de/demo/DE-BAI.md", "Confidential exam statement\n")
  _w(root, ".env", "ANTHROPIC_API_KEY=" + "sk-" + "ant-1234567890123456789012345\n")  # built here so the file holds no key-shaped text


class TeamHarnessTests(unittest.TestCase):
  def test_all_five_identical_across_crlf_and_lf_is_ready(self):
    with tempfile.TemporaryDirectory() as td:
      team_dir = os.path.join(td, "team")
      h_lf = os.path.join(td, "hack_lf")
      h_crlf = os.path.join(td, "hack_crlf")
      _make_hackathon(h_lf, crlf=False)
      _make_hackathon(h_crlf, crlf=True)

      for idx, mid in enumerate(("tv1", "tv2", "tv3", "tv4", "tv5")):
        src = h_crlf if idx % 2 else h_lf
        mf = th.export_member_harness(src, team_dir, mid, note=f"Test {mid}")
        self.assertEqual(mf["files_count"], 11)
        # Whitelist never pulls results/, grader/, docs/tasks/, .env, or _example_tool
        for forbidden in ("results/", "docs/", ".env", "_example_tool"):
          self.assertFalse(any(forbidden in p for p in mf["files"]))

      rep = th.compare_team_harnesses(team_dir, baseline="tv1", local_hackathon_dir=h_lf)
      self.assertEqual(rep["verdict"]["status"], "ready")
      self.assertTrue(rep["verdict"]["unified_all_five"])
      self.assertEqual(rep["verdict"]["diff_files_count"], 0)
      self.assertEqual(rep["diff_files"], [])
      self.assertEqual(len(rep["local"]["matched_members"]), 5)
      self.assertTrue(all(g["same"] for g in rep["group_matrix"]))
      self.assertTrue(all(e["same"] for e in rep["env_matrix"]))

  def test_partial_upload_reports_missing_members(self):
    with tempfile.TemporaryDirectory() as td:
      team_dir = os.path.join(td, "team")
      h = os.path.join(td, "hack")
      _make_hackathon(h)
      th.export_member_harness(h, team_dir, "tv1")
      th.export_member_harness(h, team_dir, "tv2")

      rep = th.compare_team_harnesses(team_dir, baseline="tv1")
      self.assertEqual(rep["verdict"]["status"], "partial_match")
      self.assertFalse(rep["verdict"]["unified_all_five"])
      self.assertTrue(rep["verdict"]["uploaded_identical"])
      self.assertEqual(rep["verdict"]["missing_members"], ["Thành viên 3", "Thành viên 4", "Thành viên 5"])

  def test_divergence_detected_in_env_groups_files_and_diff(self):
    with tempfile.TemporaryDirectory() as td:
      team_dir = os.path.join(td, "team")
      h_base = os.path.join(td, "h_base")
      h_tuan = os.path.join(td, "h_tuan")
      h_hoc = os.path.join(td, "h_hoc")
      h_hung = os.path.join(td, "h_hung")
      _make_hackathon(h_base)
      _make_hackathon(h_tuan, playbook_tail="- Extra line from Tuan\n")
      _make_hackathon(h_hoc, skills_env="all")
      _make_hackathon(h_hung, extra_skill="custom-note")

      th.export_member_harness(h_base, team_dir, "tv1")
      th.export_member_harness(h_base, team_dir, "tv2")
      th.export_member_harness(h_tuan, team_dir, "tv3")
      th.export_member_harness(h_hoc, team_dir, "tv4")
      th.export_member_harness(h_hung, team_dir, "tv5")

      rep = th.compare_team_harnesses(team_dir, baseline="tv1")
      self.assertEqual(rep["verdict"]["status"], "diverged")
      self.assertFalse(rep["verdict"]["unified_all_five"])
      self.assertFalse(rep["verdict"]["uploaded_identical"])

      diff_paths = {d["path"] for d in rep["diff_files"]}
      self.assertEqual(
          diff_paths,
          {"hermes-harness/submission.yaml", "skills/tool-playbook.md", "skills/custom-note.md"},
      )

      env_by_key = {e["key"]: e for e in rep["env_matrix"]}
      self.assertFalse(env_by_key["TEAM_SKILLS"]["same"])
      self.assertEqual(env_by_key["TEAM_SKILLS"]["members"]["tv4"]["value"], "all")
      self.assertTrue(env_by_key["TEAM_GEMINI_NATIVE"]["same"])

      d = th.diff_member_file(team_dir, "skills/tool-playbook.md", "tv1", "tv3")
      self.assertFalse(d["identical"])
      self.assertEqual(d["added"], 1)
      self.assertTrue(any(ln["op"] == "+" and "Tuan" in ln["text"] for h in d["hunks"] for ln in h["lines"]))

      # Path traversal refused
      with self.assertRaises(ValueError):
        th.diff_member_file(team_dir, "../manifest.json", "tv1", "tv3")

  def test_blocks_hardcoded_api_key_in_harness(self):
    with tempfile.TemporaryDirectory() as td:
      team_dir = os.path.join(td, "team")
      h = os.path.join(td, "hack")
      _make_hackathon(h)
      _w(h, "hermes-harness/serve.py", 'API = "' + "AI" + 'zaSyD1234567890abcdefghijklmnopqrs"\n')
      with self.assertRaises(ValueError) as ctx:
        th.export_member_harness(h, team_dir, "tv1")
      self.assertIn("khóa bí mật", str(ctx.exception))

  def test_cli_exit_codes(self):
    with tempfile.TemporaryDirectory() as td:
      team_dir = os.path.join(td, "team")
      h = os.path.join(td, "hack")
      _make_hackathon(h)
      rc = th.main(["export", "--member", "tv1", "--hackathon", h, "--team-dir", team_dir])
      self.assertEqual(rc, 0)
      # Only 1/5 uploaded -> check exits 1
      self.assertEqual(th.main(["check", "--team-dir", team_dir]), 1)
      for mid in ("tv2", "tv3", "tv4", "tv5"):
        self.assertEqual(th.main(["export", "--member", mid, "--hackathon", h, "--team-dir", team_dir]), 0)
      # All 5 identical -> check exits 0
      self.assertEqual(th.main(["check", "--team-dir", team_dir]), 0)


if __name__ == "__main__":
  unittest.main()
