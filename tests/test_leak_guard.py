#!/usr/bin/env python3
"""Unit tests for leak_guard.py, on a synthetic corpus only (no real statement, criterion or grader code here).

  WSL:      cd /mnt/d/Local/Projects/Active/run-insights && python3 -m unittest discover -s tests
  Windows:  cd D:\\Local\\Projects\\Active\\run-insights && python -X utf8 -m unittest discover -s tests
"""
import json
import os
import random
import shutil
import sys
import tempfile
import time
import unicodedata
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import leak_guard as lg  # noqa: E402

STATEMENTS = {
    "pump-curve-check": (
        "Item 12 on the register covers the booster pumps of the east plant room. Confirm that the duty point sits "
        "inside the preferred operating region of the selected impeller and report the margin. Files are under "
        "/filesystem/alpha_pump__blind and the reply goes in /filesystem/Reply_Item12.docx. Copy the cover sheet "
        "from the template supplied with the record before you issue anything."),
    "beam-notch-review": (
        "Review the notched timber beams over the loading bay and state whether the residual section carries the "
        "factored shear. Copy the cover sheet from the template supplied with the record before you issue anything."),
    "data-hall": "Route the chilled water mains through the hall without clashing with the cable trays overhead.",
    "data-hall-offset": "Route the mains again with the grid shifted by one bay and keep the clearances listed.",
    "cau-tieu-nuoc": "Kiểm tra khả năng thoát nước của cống hộp dưới nền đường đắp cao trong mùa lũ năm nay.",
}
CRITERIA = [
    {"task": "beam-notch-review", "text": "The memo states the governing load combination with the dead load factor shown."},
    {"task": "beam-notch-review", "text": "Reviewer confirms that it is not one of the panels listed in the schedule."},
    {"task": "pump-curve-check", "text": "Says \"NPSH margin\" is checked, at the worst-case suction level; cites the pump curve."},
]
CODES = [{"task": "pump-curve-check", "code": "Z07"}, {"task": "pump-curve-check", "code": "K3_LOAD_MATCH"},
         {"task": "beam-notch-review", "code": "K3_LOAD_MATCH"}]

CLEAN_NOTE = """# Pumps: checking a duty point

Read the pump curve at the design flow; the head the system needs comes from the friction loss (Darcy-Weisbach,
f from Colebrook) plus the static lift. NPSH available = p_atm/(rho g) + z_s - h_f,s - p_v/(rho g); keep a margin
over NPSH required as the maker's data sheet gives it. Write every input with its unit and its source.
"""


def corpus():
  return lg.build_corpus(STATEMENTS, CRITERIA, CODES, ["vendor-xyz-pack"])


def rules_of(res, key="violations"):
  return [v["rule"] for v in res[key]]


class Shape(unittest.TestCase):
  def test_clean_note_passes(self):
    res = lg.scan(CLEAN_NOTE, corpus())
    self.assertTrue(res["ok"], res["violations"])
    self.assertEqual(res["violations"], [])
    self.assertEqual(res["warnings"], [])
    self.assertEqual(res["checked_lines"], len(CLEAN_NOTE.split("\n")))
    self.assertEqual(res["rules"], list(lg.RULES))

  def test_violation_fields(self):
    res = lg.scan("intro line\nSee grader/metrics.json for it", corpus())
    self.assertFalse(res["ok"])
    v = res["violations"][0]
    self.assertEqual(set(v), {"line", "text", "rule", "rule_vi", "matched", "task", "new"})
    self.assertEqual(v["line"], 2)
    self.assertEqual(v["text"], "See grader/metrics.json for it")
    self.assertEqual(v["rule"], "grader-path")
    self.assertEqual(v["rule_vi"], lg.RULE_VI["grader-path"])
    self.assertIsNone(v["task"])
    self.assertTrue(v["new"])

  def test_empty_corpus_runs_only_path_rule(self):
    res = lg.scan("Z07 pump-curve-check", lg.build_corpus({}, [], [], []))
    self.assertTrue(res["ok"])
    self.assertEqual(res["rules"], ["grader-path"])
    self.assertEqual(lg.scan("", corpus())["checked_lines"], 0)

  def test_long_line_is_clipped_around_the_match(self):
    line = "word " * 120 + "grader/ here " + "tail " * 40
    v = lg.scan(line, corpus())["violations"][0]
    self.assertLessEqual(len(v["text"]), lg.LINE_CAP)
    self.assertIn("grader/", v["text"])


class GraderPath(unittest.TestCase):
  def test_grader_files_and_folders_blocked(self):
    c = corpus()
    for line in ("open grader/metrics.json first", "results/x/run-01/grader/grade.json", "read metrics.json",
                 "paper_score.json", "check reward.txt", "reward.delivered.txt", "client_metrics", "verifier.log",
                 "look in tests/test_outputs.py", "the task's /tests/ folder", "copy from artifacts/drawings",
                 "grader\\reward.json"):
      res = lg.scan(line, c)
      self.assertIn("grader-path", rules_of(res), line)

  def test_grader_path_reports_matched_words(self):
    v = lg.scan("Never open grader/metrics.json during a run", corpus())["violations"]
    self.assertEqual([x["rule"] for x in v], ["grader-path"])  # one entry per line and rule
    self.assertIn("grader/", v[0]["matched"])
    self.assertIn("metrics.json", v[0]["matched"])

  def test_last_segment_without_slash_blocked(self):
    c = corpus()
    for line, part in (("Look in run-01/grader for the hints", "grader"),
                       ("open the grader folder: results/x/run-01/grader", "grader"),
                       ("the task's /tests folder has the checks", "tests"), ("copy /artifacts", "artifacts"),
                       ("C:\\kit\\tests", "tests"), ("see results/x/grader.", "grader")):
      v = lg.scan(line, c)["violations"]
      self.assertEqual([x["rule"] for x in v], ["grader-path"], line)
      self.assertEqual(v[0]["matched"], part, line)

  def test_generic_tests_and_artifacts_folders_are_flagged_on_purpose(self):
    # tests/ is where a task's checks live and artifacts/ is a path the agent must not use: a note names the method
    for line in ("Run pytest tests/ before commit", "save under artifacts/ of your build"):
      self.assertEqual(rules_of(lg.scan(line, corpus())), ["grader-path"], line)

  def test_plain_words_pass(self):
    for line in ("Your answer is graded against an expert rubric.", "the grader decides", "artifacts of the build",
                 "metrics of the run", "unit_tests/ folder of a library", "attests/ this", "the tests were done",
                 "a/graders list", "x/tests_old", "path/to/latests", "/grader-notes", "the grader folder"):
      self.assertTrue(lg.scan(line, corpus())["ok"], line)


class GraderCode(unittest.TestCase):
  def test_code_blocked_as_whole_token(self):
    res = lg.scan("Fix Z07 before filing", corpus())
    self.assertEqual(rules_of(res), ["grader-code"])
    self.assertEqual(res["violations"][0]["matched"], "Z07")
    self.assertEqual(res["violations"][0]["task"], "pump-curve-check")
    res = lg.scan("(K3_LOAD_MATCH).", corpus())
    self.assertEqual(rules_of(res), ["grader-code"])
    self.assertEqual(res["violations"][0]["tasks"], ["beam-notch-review", "pump-curve-check"])

  def test_code_inside_a_longer_word_passes(self):
    for line in ("XZ07", "Z071", "Z07_extra", "K3_LOAD_MATCH_2", "AK3_LOAD_MATCH", "z07 lower case"):
      self.assertTrue(lg.scan(line, corpus())["ok"], line)

  def test_codes_with_other_characters(self):
    c = lg.build_corpus({}, [], [{"task": "t-one", "code": "S-01.a"}], [])
    self.assertFalse(lg.scan("see S-01.a now", c)["ok"])
    self.assertTrue(lg.scan("see XS-01.ab now", c)["ok"])

  def test_short_and_numeric_codes_dropped(self):
    c = lg.build_corpus({}, [], [{"task": "t", "code": x} for x in ("1", "F", "_", "AB", "123", "Q11")], [])
    self.assertEqual(c["stats"]["codes"], 1)
    self.assertTrue(lg.scan("Step 1: set F = 2 kN; AB axis, 123 m", c)["ok"])
    self.assertFalse(lg.scan("see Q11", c)["ok"])


class RubricQuote(unittest.TestCase):
  def test_seven_word_quote_blocked(self):
    res = lg.scan("Always state the governing load combination with the dead factor.", corpus())
    self.assertEqual(rules_of(res), ["rubric-quote"])
    v = res["violations"][0]
    self.assertEqual(v["task"], "beam-notch-review")
    self.assertEqual(v["matched"], "the governing load combination with the dead")

  def test_six_word_overlap_passes(self):
    # "the governing load combination with the" is 6 shared words, then the texts part
    self.assertTrue(lg.scan("Always give the governing load combination with the wind.", corpus())["ok"])

  def test_stopword_heavy_window_does_not_count(self):
    # shares "that it is not one of the panels" (8 words) with a criterion, but every 7-word window is >= 70 % stopwords
    self.assertTrue(lg.scan("Note that it is not one of the panels here.", corpus())["ok"])
    self.assertTrue(lg.stop_heavy("it is not one of the panels".split(), lg.STOP_SHARE))
    self.assertFalse(lg.stop_heavy("state the governing load combination with the".split(), lg.STOP_SHARE))

  def test_punctuation_and_case_normalised(self):
    res = lg.scan("says npsh MARGIN is checked — at the WORST case suction level", corpus())
    self.assertEqual(rules_of(res), ["rubric-quote"])
    self.assertEqual(res["violations"][0]["task"], "pump-curve-check")

  def test_quote_across_a_line_break_hits_both_lines(self):
    res = lg.scan("We state the governing load\ncombination with the dead load factor.", corpus())
    self.assertEqual([(v["line"], v["rule"]) for v in res["violations"]], [(1, "rubric-quote"), (2, "rubric-quote")])
    self.assertEqual(res["violations"][0]["matched"], "the governing load")
    self.assertEqual(res["violations"][1]["matched"], "combination with the dead load factor")


class TaskName(unittest.TestCase):
  def test_task_id_blocked(self):
    res = lg.scan("As in pump-curve-check, read the curve.", corpus())
    self.assertEqual(rules_of(res), ["task-name"])
    self.assertEqual(res["violations"][0]["task"], "pump-curve-check")
    self.assertEqual(res["violations"][0]["matched"], "pump-curve-check")

  def test_folder_name_from_statement_blocked(self):
    res = lg.scan("Inputs live in `/filesystem/ALPHA_PUMP__BLIND/` usually", corpus())
    self.assertEqual(rules_of(res), ["task-name"])
    self.assertEqual(res["violations"][0]["task"], "pump-curve-check")
    # a deliverable file name is not a folder name
    self.assertTrue(lg.scan("Reply_Item12.docx", corpus())["ok"])

  def test_extra_name_and_longest_name_wins(self):
    self.assertEqual(rules_of(lg.scan("the vendor-xyz-pack", corpus())), ["task-name"])
    res = lg.scan("compare data-hall-offset runs", corpus())
    self.assertEqual([v["task"] for v in res["violations"]], ["data-hall-offset"])

  def test_separator_variants_blocked(self):
    for line, task in (("pump_curve_check", "pump-curve-check"), ("PUMP__CURVE-check", "pump-curve-check"),
                       ("alpha-pump--blind", "pump-curve-check"), ("alpha-pump-blind", "pump-curve-check"),
                       ("data_hall", "data-hall"), ("data_hall_offset", "data-hall-offset"),
                       ("batch4__x_task5_pump_curve_check__blind", "pump-curve-check")):
      res = lg.scan(line, corpus())
      self.assertEqual([(v["rule"], v["task"]) for v in res["violations"]], [("task-name", task)], line)

  def test_name_inside_a_longer_word_passes(self):
    for line in ("pump-curve-checker", "data-hallway", "xdata-hall", "data_hallway", "pump curve check", "datahall"):
      self.assertTrue(lg.scan(line, corpus())["ok"], line)


class TaskPhrase(unittest.TestCase):
  def test_phrase_of_one_statement_blocked(self):
    res = lg.scan("Check whether the duty point sits inside the preferred operating region.", corpus())
    self.assertEqual(rules_of(res), ["task-phrase"])
    self.assertEqual(res["violations"][0]["task"], "pump-curve-check")

  def test_seven_words_pass(self):
    self.assertTrue(lg.scan("the duty point sits inside the preferred zone", corpus())["ok"])

  def test_phrase_in_two_statements_passes(self):
    self.assertTrue(lg.scan("Copy the cover sheet from the template supplied with the record before you issue anything.",
                            corpus())["ok"])

  def test_vietnamese_normalised(self):
    nfd = unicodedata.normalize("NFD", "KHẢ NĂNG THOÁT NƯỚC CỦA CỐNG HỘP DƯỚI NỀN ĐƯỜNG, đắp cao")
    self.assertNotEqual(nfd, unicodedata.normalize("NFC", nfd))
    res = lg.scan("Ghi chú: " + nfd + "!", corpus())
    self.assertEqual(rules_of(res), ["task-phrase"])
    self.assertEqual(res["violations"][0]["task"], "cau-tieu-nuoc")
    self.assertTrue(lg.scan("khả năng thoát nước của cống tròn", corpus())["ok"])

  def test_words(self):
    self.assertEqual(lg.words("Đường-ĐẮP, cao (k=0,95)!"), ["đường", "đắp", "cao", "k", "0", "95"])
    self.assertEqual(lg.words(unicodedata.normalize("NFD", "Thoát")), ["thoát"])


class BaseText(unittest.TestCase):
  BASE = "# Note\nUse Z07 as the check name.\nGeneral line.\n"

  def test_unchanged_lines_warn(self):
    res = lg.scan(self.BASE, corpus(), base_text=self.BASE)
    self.assertTrue(res["ok"])
    self.assertEqual(res["violations"], [])
    self.assertEqual([(w["line"], w["rule"], w["new"]) for w in res["warnings"]], [(2, "grader-code", False)])

  def test_added_line_blocks_and_old_line_still_warns(self):
    text = self.BASE + "Also see pump-curve-check.\n"
    res = lg.scan(text, corpus(), base_text=self.BASE)
    self.assertFalse(res["ok"])
    self.assertEqual([(v["line"], v["rule"], v["new"]) for v in res["violations"]], [(4, "task-name", True)])
    self.assertEqual([(w["line"], w["new"]) for w in res["warnings"]], [(2, False)])

  def test_changed_line_blocks(self):
    text = self.BASE.replace("check name.", "check name, always.")
    res = lg.scan(text, corpus(), base_text=self.BASE)
    self.assertFalse(res["ok"])
    self.assertEqual([(v["line"], v["rule"]) for v in res["violations"]], [(2, "grader-code")])

  def test_moved_line_stays_a_warning(self):
    text = "General line.\n# Note\nUse Z07 as the check name.\n"
    res = lg.scan(text, corpus(), base_text=self.BASE)
    self.assertTrue(res["ok"])
    self.assertEqual([w["line"] for w in res["warnings"]], [3])

  def test_quote_finished_on_a_new_line_blocks_on_that_line(self):
    base = "We state the governing load\n"
    res = lg.scan(base + "combination with the dead load factor.\n", corpus(), base_text=base)
    self.assertEqual([(v["line"], v["rule"]) for v in res["violations"]], [(2, "rubric-quote")])
    self.assertEqual([(w["line"], w["rule"]) for w in res["warnings"]], [(1, "rubric-quote")])

  def test_without_base_every_hit_is_a_violation(self):
    res = lg.scan(self.BASE, corpus())
    self.assertEqual([(v["line"], v["new"]) for v in res["violations"]], [(2, True)])
    self.assertEqual(lg.counts(res)["grader-code"], 1)


class LoadCorpus(unittest.TestCase):
  def setUp(self):
    self.tmp = tempfile.mkdtemp(prefix="ri-leak-")
    hack = self.hack = os.path.join(self.tmp, "hackathon")
    d = os.path.join(hack, "docs", "tasks", "de", "field-a", "pump-curve-check")
    os.makedirs(d)
    with open(os.path.join(d, "DE-BAI.md"), "w", encoding="utf-8") as f:
      f.write("<!-- pump-curve-check: đề bài -->\n\n" + STATEMENTS["pump-curve-check"])
    d = os.path.join(hack, "docs", "tasks", "de", "field-b", "beam-notch-review")
    os.makedirs(d)
    with open(os.path.join(d, "DE-BAI.md"), "w", encoding="utf-8") as f:
      f.write(STATEMENTS["beam-notch-review"])
    self.g1 = os.path.join(hack, "results", "beam-notch-review", "run-01__x__hermes-harness__m", "grader")
    os.makedirs(self.g1)
    with open(os.path.join(self.g1, "task.json"), "w", encoding="utf-8") as f:
      json.dump({"task_name": "beam_notch_internal", "verifiers": [
          {"verifier_index": 0, "config_input": {"criteria": CRITERIA[0]["text"]}}]}, f)
    with open(os.path.join(self.g1, "bn01-notched-beam-review-1a2b3c4d.json"), "w", encoding="utf-8") as f:
      json.dump({"rubrics": [{"name": CRITERIA[1]["text"], "weight": 1}]}, f)
    self.g2 = os.path.join(hack, "results", "pump-curve-check", "run-02__y__hermes-lean__m", "grader")
    os.makedirs(self.g2)
    with open(os.path.join(self.g2, "metrics.json"), "w", encoding="utf-8") as f:
      json.dump({"scenarios": {"Q11": {"p": 0.5, "failed": ["F2_HEAD_OK"], "unregistered": ["G4_NOTE"]}},
                 "register": {"registered_families": ["D1_FLOW"], "touched_families": ["D1_FLOW", "D9_VALVE"]}}, f)
    self.g3 = os.path.join(hack, "results", "pump-curve-check", "run-03__z__agy__m", "grader")  # never passed
    os.makedirs(self.g3)
    with open(os.path.join(self.g3, "metrics.json"), "w", encoding="utf-8") as f:
      json.dump({"scenarios": {"QX99": {"failed": ["SECRET_ONLY_HERE"]}}}, f)

  def tearDown(self):
    shutil.rmtree(self.tmp, ignore_errors=True)

  def test_reads_statements_and_given_graders_only(self):
    c = lg.load_corpus(self.hack, [self.g1, self.g2, os.path.join(self.tmp, "missing")])
    self.assertEqual(c["stats"]["statements"], 2)
    self.assertEqual(c["stats"]["criteria"], 2)
    self.assertEqual(c["stats"]["codes"], 5)  # Q11, F2_HEAD_OK, G4_NOTE, D1_FLOW, D9_VALVE; nothing of g3
    self.assertEqual(c["stats"]["grader_runs"], 2)
    for line, rule, task in (("F2_HEAD_OK", "grader-code", "pump-curve-check"),
                             ("D9_VALVE and Q11", "grader-code", "pump-curve-check"),
                             ("the governing load combination with the dead load", "rubric-quote", "beam-notch-review"),
                             ("bn01-notched-beam-review-1a2b3c4d", "task-name", "beam-notch-review"),
                             ("beam_notch_internal", "task-name", "beam-notch-review"),
                             ("alpha_pump__blind", "task-name", "pump-curve-check")):
      res = lg.scan(line, c)
      self.assertEqual([(v["rule"], v["task"]) for v in res["violations"]], [(rule, task)], line)
    self.assertTrue(lg.scan("QX99 SECRET_ONLY_HERE", c)["ok"])
    # the export's leading comment is not part of the statement
    self.assertEqual(lg.strip_lead_comment("<!-- pump-curve-check: đề bài -->\n\nBody").strip(), "Body")

  def test_odd_grader_json_shapes_are_skipped_not_fatal(self):
    g = os.path.join(self.hack, "results", "pump-curve-check", "run-04__w__hermes-harness__m", "grader")
    os.makedirs(g)
    files = {
        "task.json": {"verifiers": 5, "task_name": 7},
        "rubric-a.json": {"rubrics": 3},
        "rubric-b.json": {"rubrics": "not a list", "verifiers": [None, "x", {"config_input": "y"}]},
        "metrics.json": {"scenarios": {"Q12": {"failed": "F1_X", "unregistered": None}, "Q13": "odd"},
                         "register": {"registered_families": "AB", "touched_families": ["D2_PIPE", 4, None]}},
        "list.json": [1, 2, 3],
    }
    for name, data in files.items():
      with open(os.path.join(g, name), "w", encoding="utf-8") as f:
        json.dump(data, f)
    with open(os.path.join(g, "broken.json"), "w", encoding="utf-8") as f:
      f.write("{not json")
    c = lg.load_corpus(self.hack, [g])
    self.assertEqual(c["stats"]["grader_runs"], 1)
    self.assertEqual(c["stats"]["criteria"], 0)
    self.assertEqual(sorted(c["codes"]), ["D2_PIPE", "Q12", "Q13"])
    self.assertTrue(lg.scan("Step 1: set F = 2 kN; X axis, AB line, F1_X", c)["ok"])
    # a list of scenario objects with their own ids
    with open(os.path.join(g, "metrics.json"), "w", encoding="utf-8") as f:
      json.dump({"scenarios": [{"id": "Q21", "failed": ["F7_DROP"]}, "bad", {"scenario_id": "Q22"}]}, f)
    c = lg.load_corpus(self.hack, [g])
    self.assertEqual(sorted(c["codes"]), ["F7_DROP", "Q21", "Q22"])

  def test_task_pair_and_task_from_path(self):
    self.assertEqual(lg.task_of_grader_dir(self.g2), "pump-curve-check")
    c = lg.load_corpus(self.hack, [("other-task", self.g2)])
    self.assertEqual(lg.scan("F2_HEAD_OK", c)["violations"][0]["task"], "other-task")


class Speed(unittest.TestCase):
  def test_30kb_note_against_30_statements_of_10kb(self):
    rnd = random.Random(7)
    vocab = ["".join(rnd.choice("abcdefghijklmnoprstuvy") for _ in range(rnd.randint(3, 9))) for _ in range(4000)]
    vocab += sorted(lg.STOPWORDS)[:60]

    def blob(size):
      out, n = [], 0
      while n < size:
        line = " ".join(rnd.choice(vocab) for _ in range(rnd.randint(8, 16))) + "."
        out.append(line)
        n += len(line) + 1
      return "\n".join(out)
    statements = {f"task-{i:02d}": blob(10_000) for i in range(30)}
    criteria = [{"task": f"task-{i % 30:02d}", "text": blob(150)} for i in range(400)]
    codes = [{"task": f"task-{i % 30:02d}", "code": f"C{i}_CHECK"} for i in range(300)]
    c = lg.build_corpus(statements, criteria, codes, [])
    note = blob(30_000)
    # put real hits in so the slow path (report building) runs too
    note += "\n" + statements["task-03"][200:600] + "\nC12_CHECK grader/metrics.json task-07\n"
    lg.scan(note, c)  # warm up
    t = time.perf_counter()
    res = lg.scan(note, c, base_text=note[:15_000])
    ms = (time.perf_counter() - t) * 1000
    self.assertLess(ms, 300, f"{ms:.0f} ms")
    self.assertGreaterEqual(len(note), 30_000)
    got = set(rules_of(res))
    self.assertTrue({"grader-code", "grader-path", "task-name", "task-phrase"} <= got, got)


if __name__ == "__main__":
  unittest.main()
