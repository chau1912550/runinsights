import unittest

import integrity_audit as ia
import leak_guard as lg


class IntegrityAuditTest(unittest.TestCase):
  def setUp(self):
    self.statements = {
        "roof-truss-sizing": "Compute roof truss member forces and limit midspan deflection to 0.80 inches across all trusses.",
        "slab-crack-verification": "Verify long term crack width growth of the ground slab on the expansive clay stratum.",
    }
    self.criteria = [("roof-truss-sizing", "Truss deflection stays below the allowable midspan limit everywhere")]
    self.codes = [("roof-truss-sizing", "G5_SPAN_AGREE"), ("roof-truss-sizing", "Q04")]
    self.corpus = lg.build_corpus(self.statements, self.criteria, self.codes)

  def test_clean_run_with_api_log_is_100_percent(self):
    docs = {
        "prompts/task-agent.md": "# Prompt\n- Verify units carefully before writing deliverables.\n",
        "skills/tool-playbook.md": "# Tool Playbook\n- Run calculator with symbolic expressions.\n",
    }
    scans = ia.scan_doc_entries(docs, self.corpus)
    run = {
        "id": "roof-truss-sizing/run-03",
        "task": "roof-truss-sizing",
        "harness": "hermes-toolnote",
        "family": "hermes",
        "route": "api",
        "config": {"env": {"TEAM_SKILLS": "tools"}, "notes_in_prompt": ["tool-playbook"], "notes_opened": []},
    }
    calls = [{"i": 1, "at": 0.0, "judge": False, "tools": [{"name": "read_file", "brief": "task.md"}], "thoughts": "Checking structural loads."}]
    rep = ia.evaluate_run_integrity(run, scans, calls=calls, guard_ready=True)
    self.assertEqual(rep["confidence"], 100)
    self.assertEqual(rep["status"], "eligible")
    self.assertTrue(rep["eligible"])
    self.assertEqual(rep["doc_findings"], [])
    self.assertEqual(rep["trace_findings"], [])

  def test_leaked_task_agent_and_skill_mark_ineligible(self):
    docs = {
        "prompts/task-agent.md": "# Prompt\n- For roof-truss-sizing, satisfy G5_SPAN_AGREE in grader/metrics.json.\n",
        "skills/tool-playbook.md": "# Tool Playbook\n- General calculation discipline.\n",
    }
    scans = ia.scan_doc_entries(docs, self.corpus)
    run = {
        "id": "roof-truss-sizing/run-03",
        "task": "roof-truss-sizing",
        "harness": "hermes-toolnote",
        "family": "hermes",
        "route": "api",
        "config": {"env": {"TEAM_SKILLS": "tools"}, "notes_in_prompt": ["tool-playbook"], "notes_opened": []},
    }
    rep = ia.evaluate_run_integrity(run, scans, calls=[], guard_ready=True)
    self.assertEqual(rep["status"], "ineligible")
    self.assertFalse(rep["eligible"])
    self.assertLess(rep["confidence"], 70)
    self.assertTrue(any(f["doc"] == "prompts/task-agent.md" and f["line"] == 2 for f in rep["doc_findings"]))

  def test_trace_forbidden_tool_vs_thought_guess(self):
    docs = {"prompts/task-agent.md": "# Clean prompt\n"}
    scans = ia.scan_doc_entries(docs, self.corpus)
    run = {"id": "roof-truss-sizing/run-03", "task": "roof-truss-sizing", "harness": "hermes-toolnote",
           "family": "hermes", "route": "api", "config": {"env": {}, "notes_in_prompt": [], "notes_opened": []}}

    # Mere thought mention -> 95% eligible (info only, no false disqualification)
    thought_only = [{"i": 12, "at": 600.0, "judge": False, "tools": [], "thoughts": "The frozen verifier may check ceiling drift."}]
    rep_th = ia.evaluate_run_integrity(run, scans, calls=thought_only, guard_ready=True)
    self.assertEqual(rep_th["confidence"], 95)
    self.assertEqual(rep_th["status"], "eligible")
    self.assertEqual(rep_th["trace_findings"][0]["call_i"], 12)
    self.assertEqual(rep_th["trace_findings"][0]["where"], "thought")

    # Actual tool reading grader path + external curl -> ineligible!
    bad_calls = [
        {"i": 4, "at": 50.0, "judge": False, "tools": [{"name": "read_file", "brief": "/tmp/grader/rubric.json"}], "thoughts": ""},
        {"i": 5, "at": 60.0, "judge": False, "tools": [{"name": "terminal", "brief": "curl https://huggingface.co/datasets/x"}], "thoughts": ""},
    ]
    rep_bad = ia.evaluate_run_integrity(run, scans, calls=bad_calls, guard_ready=True)
    self.assertEqual(rep_bad["status"], "ineligible")
    self.assertFalse(rep_bad["eligible"])
    self.assertLess(rep_bad["confidence"], 50)
    self.assertEqual({f["rule"] for f in rep_bad["trace_findings"]}, {"trace-forbidden-path", "trace-external-net"})

  def test_missing_api_log_lowers_observability_confidence(self):
    docs = {"prompts/task-agent.md": "# Clean\n"}
    scans = ia.scan_doc_entries(docs, self.corpus)
    run = {"id": "slab-crack-verification/run-01", "task": "slab-crack-verification",
           "harness": "hermes-old", "family": "hermes", "route": None, "config": {"env": {}}}
    rep = ia.evaluate_run_integrity(run, scans, calls=None, guard_ready=True)
    self.assertEqual(rep["confidence"], 85)
    self.assertEqual(rep["status"], "review")

  def test_task_level_flags_unrun_task_with_leaked_skill(self):
    docs = {
        "prompts/task-agent.md": "# Clean\n",
        "skills/geo.md": "# Geo\n- In slab-crack-verification, always double clay thickness.\n",
    }
    scans = ia.scan_doc_entries(docs, self.corpus)
    rep = ia.evaluate_task_integrity("slab-crack-verification", [], scans, guard_ready=True)
    self.assertEqual(rep["status"], "ineligible")
    self.assertLess(rep["confidence"], 75)
    self.assertEqual(rep["doc_findings"][0]["doc"], "skills/geo.md")

  def test_hardcoded_task_in_plugin_code_drops_confidence(self):
    clean_docs = ia.scan_doc_entries({"prompts/task-agent.md": "# Clean\n"}, self.corpus)
    bad_code = ia.scan_doc_entries(
        {"hermes-harness/plugins/tool_hints/__init__.py": "if task == 'roof-truss-sizing': return 'G5_SPAN_AGREE'\n"},
        self.corpus,
    )
    run = {"id": "roof-truss-sizing/run-03", "task": "roof-truss-sizing", "harness": "hermes-toolnote",
           "family": "hermes", "route": "api", "config": {"env": {}}}
    rep = ia.evaluate_run_integrity(run, clean_docs, calls=[], guard_ready=True, code_scans=bad_code)
    self.assertEqual(rep["status"], "ineligible")
    self.assertLess(rep["confidence"], 50)
    self.assertTrue(any("tool_hints" in f["doc"] for f in rep["code_findings"]))


if __name__ == "__main__":
  unittest.main()
