#!/usr/bin/env python3
"""Unit tests for run_extras.py, on synthetic data only (nothing under the hackathon folder is written).

  WSL:      cd /mnt/d/Local/Projects/Active/run-insights && python3 -m unittest discover -s tests
  Windows:  cd D:\\Local\\Projects\\Active\\run-insights && python -X utf8 -m unittest discover -s tests
"""
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import run_extras as rx  # noqa: E402

ATLAS = """# Bản đồ

## 4 nhóm bài

| Nhóm | Số bài | Agent nhận gì |
|---|--:|---|
| A | `not-a-task-row` | Kết cấu | checks | x |

## Bảng 29 bài

| Nhóm | Bài | Ngành | Chấm | Nộp | Đầu vào chính | MCP | RAM |
|---|---|---|---|---|---|--:|--:|
| A | `demo-beam-shear` | Kết cấu | checks | submission.zip | pdf 12 | 0 | 8 GB |
| A | `demo-cable-sizing` | Điện | checks-judge | submission.zip | pdf 14 | 0 | 8 GB |
| B | `demo-slab-verification` | Xây dựng | rubric | /filesystem | pdf 37 | 9 | 8 GB |
| C | `demo-test-validation-memo` | Cơ khí | rubric | files | pdf 16 | 0 | 4 GB |
| D | `demo-duct-routing` | Cơ khí | checks | solution.py | png 7 | 0 | 4 GB |
| B | `demo-solver-convergence` | Cơ khí | rubric | /filesystem | pdf 16 | 8 | 8 GB |
| B | `odd-grading-task` | Cơ khí | judge-x | /filesystem | pdf 16 | 8 | 8 GB |

## Đặc điểm chung

| A | `after-the-table` | Kết cấu | checks | x |
"""

L92_TEXT = """custom rate-limited every one of 3 attempts — it looks temporarily unavailable. Wait a minute and send /retry, or switch models with /model.

Provider said: Gemini HTTP 429 (error): litellm.RateLimitError: vertex_aiException - {
  "error": {
    "code": 429,
    "message": "Resource exhausted. Please try again later.",
    "status": "RESOURCE_EXHAUSTED"
  }
}
"""

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def docx_bytes(paragraphs):
  """A minimal docx: [Content_Types].xml and word/document.xml."""
  body = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs)
  buf = io.BytesIO()
  with zipfile.ZipFile(buf, "w") as z:
    z.writestr("[Content_Types].xml",
               '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
               '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.'
               'wordprocessingml.document.main+xml"/></Types>')
    z.writestr("word/document.xml", f'<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="{W}"><w:body>{body}'
                                    "<w:p/></w:body></w:document>")
  return buf.getvalue()


def xlsx_bytes(sheets):
  buf = io.BytesIO()
  with zipfile.ZipFile(buf, "w") as z:
    z.writestr("xl/workbook.xml", '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheets>'
               + "".join(f'<sheet name="{s}" sheetId="{i + 1}"/>' for i, s in enumerate(sheets)) + "</sheets></workbook>")
  return buf.getvalue()


def call(i, secs=1.0, usd=0.01, tools=(), p=1000, c=0, status=200, error="", thoughts="", text="", judge=False,
         blocked=False):
  return {"i": i, "at": float(i * 10), "secs": secs, "usd": usd, "status": status, "error": error, "judge": judge,
          "blocked": blocked, "thoughts": thoughts, "text": text, "tok": {"p": p, "c": c, "o": 10, "t": 5},
          "tools": [{"name": n, "kind": "run", "brief": b} for n, b in tools]}


class AtlasAndKind(unittest.TestCase):
  def test_parse_atlas_only_the_table(self):
    a = rx.parse_atlas(ATLAS)
    self.assertEqual(len(a), 7)
    self.assertNotIn("not-a-task-row", a)
    self.assertNotIn("after-the-table", a)
    self.assertEqual(a["demo-beam-shear"], {"group": "A", "grading": "checks", "field": "Kết cấu"})
    self.assertEqual(a["demo-cable-sizing"]["grading"], "checks-judge")
    self.assertEqual(a["demo-duct-routing"]["group"], "D")
    self.assertIsNone(a["odd-grading-task"]["grading"])  # a grading outside the contract stays unknown

  def test_parse_atlas_without_table(self):
    self.assertEqual(rx.parse_atlas("# nothing\n| A | `x` | y | checks |\n"), {})
    self.assertEqual(rx.parse_atlas(""), {})

  def test_task_kind_labels_and_keywords(self):
    a = rx.parse_atlas(ATLAS)
    k = rx.task_kind("demo-beam-shear", a, {})
    self.assertEqual((k["group"], k["grading"], k["label"], k["label_vi"]), ("A", "checks", "package", "Gói tính toán"))
    self.assertEqual((k["role"], k["role_vi"], k["role_source"]), ("design", "Thiết kế", "từ khóa tên bài"))
    k = rx.task_kind("demo-slab-verification", a, {})
    self.assertEqual((k["label"], k["label_vi"], k["role"], k["role_vi"]), ("rubric", "Hồ sơ, chấm rubric", "verification", "Thẩm tra"))
    k = rx.task_kind("demo-test-validation-memo", a, {})
    self.assertEqual((k["group"], k["label"], k["role"]), ("C", "rubric", "verification"))
    k = rx.task_kind("demo-duct-routing", a, {})
    self.assertEqual((k["label"], k["label_vi"], k["role"]), ("ifc", "Mô hình 3D", "design"))
    # both kinds of word: verification wins
    self.assertEqual(rx.task_kind("demo-wall-design-verification", a, {})["role"], "verification")
    # a plural keyword still counts
    self.assertEqual(rx.task_kind("demo-sheet-corrections", a, {})["role"], "verification")
    self.assertEqual(rx.task_kind("demo-lighting-specifications", a, {})["role"], "design")

  def test_task_kind_unknown(self):
    a = rx.parse_atlas(ATLAS)
    k = rx.task_kind("demo-solver-convergence", a, {})
    self.assertEqual((k["group"], k["role"], k["role_vi"], k["role_source"]), ("B", "unknown", "chưa phân loại", None))
    k = rx.task_kind("not-in-atlas", a, None)
    self.assertEqual((k["group"], k["grading"], k["label"], k["label_vi"]), (None, None, None, "chưa có"))
    self.assertEqual(k["role"], "unknown")

  def test_task_kind_override_wins(self):
    a = rx.parse_atlas(ATLAS)
    k = rx.task_kind("demo-slab-verification", a, {"demo-slab-verification": "design"})
    self.assertEqual((k["role"], k["role_vi"], k["role_source"]), ("design", "Thiết kế", "task-kinds.json"))
    k = rx.task_kind("demo-solver-convergence", a, {"demo-solver-convergence": "verification"})
    self.assertEqual((k["role"], k["role_source"]), ("verification", "task-kinds.json"))

  def test_load_overrides(self):
    d = tempfile.mkdtemp()
    try:
      p = os.path.join(d, "task-kinds.json")
      with open(p, "w", encoding="utf-8") as f:
        json.dump({"_note": "bỏ qua", "a-task": "design", "b-task": "verification", "c-task": "maybe", "d-task": 3}, f)
      self.assertEqual(rx.load_overrides(p), {"a-task": "design", "b-task": "verification"})
      self.assertEqual(rx.load_overrides(os.path.join(d, "missing.json")), {})
      with open(p, "w", encoding="utf-8") as f:
        f.write("not json")
      self.assertEqual(rx.load_overrides(p), {})
    finally:
      shutil.rmtree(d)

  @unittest.skipUnless(os.path.isfile(os.path.join(os.path.dirname(ROOT), "hackathon", "docs", "task-atlas.md")),
                       "hackathon/docs/task-atlas.md not on this machine")
  def test_real_atlas_has_29_tasks(self):
    with open(os.path.join(os.path.dirname(ROOT), "hackathon", "docs", "task-atlas.md"), encoding="utf-8") as f:
      a = rx.parse_atlas(f.read())
    self.assertEqual(len(a), 29)
    groups = {}
    for v in a.values():
      groups[v["group"]] = groups.get(v["group"], 0) + 1
    # the rows of the table (its "4 nhóm bài" summary above says B = 10, but the 29 rows hold 12 of group B)
    self.assertEqual(groups, {"A": 12, "B": 12, "C": 2, "D": 3})
    self.assertTrue(all(v["grading"] in rx.GRADINGS for v in a.values()))


class TaskContext(unittest.TestCase):
  def setUp(self):
    self.hack = tempfile.mkdtemp()
    folder = os.path.join(self.hack, "docs", "tasks", "de", "ket-cau", "demo-task")
    os.makedirs(folder)
    with open(os.path.join(folder, "DE-BAI.md"), "w", encoding="utf-8") as f:
      f.write("<!-- demo-task: đề bài, đúng như agent nhận được -->\n\nIntro line.\n\n# Building A2 design\n\n"
              "## What you are given\n\n```python\n# not a heading\n```\n\n### Details\n\n#### too deep\n\n"
              + "x" * 13000)
    with open(os.path.join(folder, "THONG-TIN.md"), "w", encoding="utf-8") as f:
      f.write("# demo-task\n\n**Bold title of the task**\n\nSummary.\n\n| | |\n|---|---|\n| Ngành | Kết cấu |\n"
              "| Dạng bài | A. Gói tính toán |\n| Chấm | script |\n| Thời gian tối đa | 360 phút |\n| RAM container | 8 GB |\n"
              "| Ứng dụng (MCP) | 0 |\n| Tệp đầu vào | 36: pdf 12 |\n| Nơi nộp | `/filesystem/out/submission.zip` |\n"
              "| Link gốc | https://example.invalid/x |\n")

  def tearDown(self):
    shutil.rmtree(self.hack)

  def test_context(self):
    c = rx.task_context(self.hack, "demo-task")
    self.assertEqual(c["source"], "docs/tasks/de/ket-cau/demo-task/DE-BAI.md")
    self.assertEqual(c["title"], "Building A2 design")
    self.assertEqual(c["outline"], ["# Building A2 design", "## What you are given", "### Details"])
    self.assertEqual([f["k"] for f in c["facts"]],
                     ["Ngành", "Dạng bài", "Chấm", "Thời gian tối đa", "Ứng dụng (MCP)", "Tệp đầu vào", "Nơi nộp"])
    self.assertEqual(c["facts"][-1]["v"], "/filesystem/out/submission.zip")
    self.assertFalse(c["text"].startswith("<!--"))
    self.assertTrue(c["text"].startswith("Intro line."))
    self.assertEqual(len(c["text"]), 12000)
    self.assertTrue(c["truncated"])
    self.assertGreater(c["chars_total"], 12000)

  def test_title_falls_back_to_info(self):
    folder = os.path.join(self.hack, "docs", "tasks", "de", "ket-cau", "demo-task")
    with open(os.path.join(folder, "DE-BAI.md"), "w", encoding="utf-8") as f:
      f.write("<!-- c -->\nA message from a colleague, no heading.\n")
    c = rx.task_context(self.hack, "demo-task")
    self.assertEqual(c["title"], "Bold title of the task")
    self.assertEqual(c["outline"], [])
    self.assertFalse(c["truncated"])

  def test_missing_and_unsafe_names(self):
    self.assertIsNone(rx.task_context(self.hack, "no-such-task"))
    self.assertIsNone(rx.task_context(self.hack, "../ket-cau"))
    self.assertIsNone(rx.task_context(self.hack, "*"))
    self.assertIsNone(rx.task_context(self.hack, ""))


class FinalOverwritten(unittest.TestCase):
  def test_l92_text_is_flagged(self):
    f = rx.final_overwritten(L92_TEXT)
    self.assertTrue(f["flag"])
    self.assertIn("rate-limited every one of 3 attempts", f["match"])
    self.assertIn("L92", f["reason"])

  def test_normal_long_message(self):
    text = ("The package is complete. Shear wall loads were checked against the 429 plf limit and the "
            "quota of panels; lever arm 1.1429. ") * 40
    self.assertGreater(len(text), 1500)
    self.assertEqual(rx.final_overwritten(text), {"flag": False, "reason": None, "match": None})

  def test_short_normal_and_empty(self):
    self.assertFalse(rx.final_overwritten("Deliverable written to output/submission.zip; lever arm 1.1429.")["flag"])
    for text in ("Package written to output/submission.zip. Governing unit shear 429 plf at line B.",
                 "Flush complete: velocity held under the flow rate limit of 3 m/s; see output/report.docx.",
                 "Beam B3 is overloaded by 12 % under case 1.2D+1.6L; resized to W14x30. Quota of panels met.",
                 "Report done; the traceback of revisions is in the log. Error code 4290 not used."):
      self.assertFalse(rx.final_overwritten(text)["flag"], text)
    self.assertFalse(rx.final_overwritten("")["flag"])
    self.assertFalse(rx.final_overwritten(None)["flag"])

  def test_other_provider_words(self):
    for text in ("Error: 503 the model is overloaded", "Traceback (most recent call last):\n  File x",
                 "500 Internal Server Error", "You exceeded your current quota", "HTTP 429 Too Many Requests",
                 "status: 429", "openai.RateLimitError: rate limit exceeded", "429 RESOURCE_EXHAUSTED"):
      self.assertTrue(rx.final_overwritten(text)["flag"], text)


class Bottlenecks(unittest.TestCase):
  def calls(self):
    return [
        call(1, secs=10, usd=0.05, tools=[("read_file", "a.txt")], p=20000),
        call(2, secs=95, usd=0.40, tools=[("terminal", "ls")], p=150000, c=5000),     # slowest, costliest, cache miss
        call(3, secs=30, usd=0.10, tools=[("terminal", "python a.py"), ("terminal", "python b.py")], p=150000, c=120000),
        call(4, secs=60, usd=0.30, tools=[("terminal", "cat x")], p=120000, c=1000),  # cache miss
        call(5, secs=5, usd=0.02, tools=[("terminal", "pytest"), ("terminal", "ls out")]),  # streak ends here: 6 terminals
        call(6, secs=8, usd=0.01, status=429, error="", tools=[("read_file", "b.txt")]),
        call(7, secs=2, usd=0.0, status=None, error="litellm.RateLimitError: RESOURCE_EXHAUSTED"),
        call(8, secs=3, usd=0.0, status=400, error="Bad request"),
        call(9, secs=1, usd=0.0, blocked=True),
        call(10, secs=500, usd=9.0, judge=True, tools=[("terminal", "judge")] * 9),  # the judge's call never counts
        call(11, secs=20, usd=0.20, p=99999, c=0),   # under the size threshold: not a cache miss
    ]

  def test_top_three(self):
    b = rx.bottlenecks(self.calls())
    self.assertEqual([x["i"] for x in b["slowest"]], [2, 4, 3])
    self.assertEqual(b["slowest"][0], {"i": 2, "secs": 95, "at": 20.0})
    self.assertEqual([x["i"] for x in b["costliest"]], [2, 4, 11])

  def test_streak(self):
    b = rx.bottlenecks(self.calls())
    self.assertEqual(b["streaks"], [{"name": "terminal", "count": 6, "from_i": 2, "to_i": 5}])

  def test_errors(self):
    e = rx.bottlenecks(self.calls())["errors"]
    self.assertEqual((e["http_429"], e["http_other"], e["blocked"]), (2, 1, 1))
    self.assertEqual(e["calls"], [6, 7, 8, 9])

  def test_cache_misses(self):
    b = rx.bottlenecks(self.calls())
    self.assertEqual(b["cache_misses"], [{"i": 2, "prompt": 150000, "cached": 5000}, {"i": 4, "prompt": 120000, "cached": 1000}])

  def test_markers(self):
    b = rx.bottlenecks(self.calls())
    kinds = sorted({m["kind"] for m in b["markers"]})
    self.assertEqual(kinds, ["cache", "cost", "error", "slow", "streak"])
    self.assertEqual(len(b["markers"]), 3 + 3 + 1 + 4 + 2)
    self.assertEqual([m["i"] for m in b["markers"]], sorted(m["i"] for m in b["markers"]))
    slow = next(m for m in b["markers"] if m["kind"] == "slow" and m["i"] == 2)
    self.assertEqual(slow["label"], "Chậm thứ 1: 1,6 phút")
    cost = next(m for m in b["markers"] if m["kind"] == "cost" and m["i"] == 2)
    self.assertEqual(cost["label"], "Tốn tiền thứ 1: 0,40 USD")
    self.assertTrue(all(10 != m["i"] for m in b["markers"]))

  def test_short_streak_is_not_reported(self):
    calls = [call(i, tools=[("terminal", "x")]) for i in range(1, 5)] + [call(5, tools=[("read_file", "y")])]
    self.assertEqual(rx.bottlenecks(calls)["streaks"], [])

  def test_final_message_and_empty_shape(self):
    self.assertTrue(rx.bottlenecks(self.calls(), L92_TEXT)["final_overwritten"]["flag"])
    e = rx.empty_bottlenecks(L92_TEXT)
    self.assertTrue(e["final_overwritten"]["flag"])
    self.assertEqual((e["slowest"], e["costliest"], e["streaks"], e["cache_misses"], e["markers"]), ([], [], [], [], []))
    self.assertEqual(e["errors"], {"http_429": 0, "http_other": 0, "blocked": 0, "calls": []})
    self.assertEqual(rx.bottlenecks([])["slowest"], [])


class Deliverables(unittest.TestCase):
  def setUp(self):
    self.tmp = tempfile.mkdtemp()
    self.run = os.path.join(self.tmp, "run-01")
    out = os.path.join(self.run, "deliverables", "filesystem", "task", "output")
    os.makedirs(out)
    self.out = out
    rows = "\n".join(",".join(f"c{r}_{k}" for k in range(15)) for r in range(30))
    with zipfile.ZipFile(os.path.join(out, "submission.zip"), "w") as z:
      z.writestr("wire_schedule.csv", "id,from,to\n1,A,B\n2,B,C\n")
      z.writestr("design_basis.md", "# Basis\n\nText.")
      z.writestr("memo.docx", docx_bytes(["Inside the zip", "Second line"]))
      z.writestr("calc_book.xlsx", xlsx_bytes(["Inputs", "Results"]))
      z.writestr("calculations.pdf", b"%PDF-1.4 fake")
      z.writestr("wide.csv", rows)
    with open(os.path.join(out, "report.docx"), "wb") as f:
      f.write(docx_bytes(["Memorandum", "To: Project Engineer", "Findings &amp; disposition"]))
    with open(os.path.join(out, "blob.bin"), "wb") as f:
      f.write(bytes(range(256)) * 8)
    with open(os.path.join(out, "data.json"), "w", encoding="utf-8") as f:
      json.dump({"a": 1, "b": [1, 2, 3]}, f)
    with open(os.path.join(out, "long.txt"), "w", encoding="utf-8") as f:
      f.write("ă" * 5000)  # 10000 bytes in utf-8
    with open(os.path.join(out, "broken.zip"), "wb") as f:
      f.write(b"PK\x03\x04 not really a zip")
    with open(os.path.join(out, "broken.docx"), "wb") as f:
      f.write(b"not a docx")
    self.outside = os.path.join(self.tmp, "secret.txt")
    with open(self.outside, "w", encoding="utf-8") as f:
      f.write("outside the run folder")

  def tearDown(self):
    shutil.rmtree(self.tmp)

  def by_name(self, d):
    return {f["path"].rsplit("/", 1)[-1]: f for f in d["files"]}

  def test_listing_and_previews(self):
    d = rx.list_deliverables(self.run)
    self.assertEqual(d["root"], "deliverables")
    self.assertEqual(d["total_files"], 7)
    self.assertEqual(d["listed"], 7)
    files = self.by_name(d)
    self.assertEqual(files["report.docx"]["path"], "filesystem/task/output/report.docx")
    self.assertEqual(d["total_bytes"], sum(os.path.getsize(os.path.join(self.out, n)) for n in os.listdir(self.out)))
    self.assertEqual({k: v["kind"] for k, v in files.items()},
                     {"submission.zip": "zip", "report.docx": "docx", "blob.bin": "other", "data.json": "text",
                      "long.txt": "text", "broken.zip": "zip", "broken.docx": "docx"})
    # docx: plain text of the paragraphs
    p = files["report.docx"]["preview"]
    self.assertEqual(p["type"], "docx-text")
    self.assertEqual(p["text"], "Memorandum\nTo: Project Engineer\nFindings & disposition")
    # binary and broken files give "none", never an error
    self.assertEqual(files["blob.bin"]["preview"]["type"], "none")
    self.assertEqual(files["broken.zip"]["preview"]["type"], "none")
    self.assertEqual(files["broken.docx"]["preview"]["type"], "none")
    # json pretty-printed; a long text capped at 6000 bytes on a character boundary
    self.assertEqual(files["data.json"]["preview"]["type"], "json")
    self.assertIn('"b": [', files["data.json"]["preview"]["text"])
    long = files["long.txt"]["preview"]
    self.assertTrue(long["truncated"])
    self.assertLessEqual(len(long["text"].encode("utf-8")), 6000)
    self.assertNotIn("\ufffd", long["text"])

  def test_zip_members(self):
    z = self.by_name(rx.list_deliverables(self.run))["submission.zip"]["preview"]
    self.assertEqual(z["type"], "members")
    self.assertFalse(z["truncated"])
    m = {x["name"]: x for x in z["members"]}
    self.assertEqual(set(m), {"wire_schedule.csv", "design_basis.md", "memo.docx", "calc_book.xlsx", "calculations.pdf", "wide.csv"})
    self.assertEqual(m["wire_schedule.csv"]["preview"], {"type": "csv", "rows": [["id", "from", "to"], ["1", "A", "B"], ["2", "B", "C"]], "truncated": False})
    self.assertEqual(m["design_basis.md"]["preview"]["type"], "text")
    self.assertEqual(m["memo.docx"]["preview"]["text"], "Inside the zip\nSecond line")
    self.assertEqual(m["calc_book.xlsx"]["preview"], {"type": "sheets", "sheets": ["Inputs", "Results"], "truncated": False})
    self.assertNotIn("preview", m["calculations.pdf"])
    wide = m["wide.csv"]["preview"]
    self.assertEqual(len(wide["rows"]), 20)
    self.assertEqual(len(wide["rows"][0]), 12)
    self.assertTrue(wide["truncated"])

  def test_symlink_is_skipped(self):
    link = os.path.join(self.out, "link.txt")
    try:
      os.symlink(self.outside, link)
    except (OSError, NotImplementedError) as e:
      self.skipTest(f"this system does not let the test make a symlink: {e}")
    dlink = os.path.join(self.out, "linked-dir")
    os.symlink(self.tmp, dlink, target_is_directory=True)
    d = rx.list_deliverables(self.run)
    paths = [f["path"] for f in d["files"]]
    self.assertFalse(any("link" in p for p in paths), paths)
    self.assertEqual(d["total_files"], 7)

  def test_name_not_utf8(self):
    """A file name with bytes that are not UTF-8 (possible on Linux) is listed and still encodes as UTF-8 JSON."""
    self.assertEqual(rx.clean_name("bad\udce9name.txt"), "bad�name.txt")
    self.assertEqual(rx.clean_name("lone\ud800.txt"), "lone?.txt")
    self.assertEqual(rx.clean_name("bình thường.csv"), "bình thường.csv")
    if os.name != "posix":
      self.skipTest("only a POSIX file system stores raw non-UTF-8 bytes in a file name")
    with open(os.path.join(os.fsencode(self.out), b"bad\xe9name.txt"), "wb") as f:
      f.write(b"hello")
    d = rx.list_deliverables(self.run)
    names = [f["path"].rsplit("/", 1)[-1] for f in d["files"]]
    self.assertIn("bad�name.txt", names)
    json.dumps(d, ensure_ascii=False).encode("utf-8")  # raised UnicodeEncodeError before the fix
    bad = self.by_name(d)["bad�name.txt"]
    self.assertEqual(bad["preview"]["text"], "hello")  # the file is still read by its real path

  def test_limit_and_missing(self):
    for k in range(70):
      with open(os.path.join(self.out, f"n{k:03d}.txt"), "w", encoding="utf-8") as f:
        f.write("x")
    d = rx.list_deliverables(self.run)
    self.assertEqual((d["total_files"], d["listed"], len(d["files"])), (77, 60, 60))
    self.assertIsNone(rx.list_deliverables(os.path.join(self.tmp, "no-run")))
    self.assertIsNone(rx.list_deliverables(None))

  def test_text_preview_shapes(self):
    self.assertEqual(rx.text_preview("a.csv", b"x,y\n1,2\n", 6000)["rows"], [["x", "y"], ["1", "2"]])
    cut = rx.text_preview("a.csv", b"x,y\n1,2\n3,4", 9)  # the partial last row is dropped
    self.assertEqual(cut, {"type": "csv", "rows": [["x", "y"], ["1", "2"]], "truncated": True})
    self.assertEqual(rx.text_preview("a.json", b"{bad json", 6000)["type"], "json")
    self.assertEqual(rx.text_preview("a.dxf", b"0\nSECTION\n2\nHEADER\n", 4000)["type"], "text")


class Related(unittest.TestCase):
  def calls(self):
    return [
        call(1, thoughts="**Reading the register**\n\nOpening the verification register and boring logs.",
             tools=[("read_file", "/tmp/work/txt/Verification_Register.xlsx.txt")]),
        call(2, thoughts="Computing the consolidation settlement of the clay beneath footing C2 with the founding elevation.",
             tools=[("terminal", "python settlement.py")]),
        call(3, text="The founding elevation on record differs between the drawings.", tools=[]),
        call(4, thoughts="Diaphragm shear check for wind direction W02; collector forces agree.",
             tools=[("calculator", "shear agree W02")]),
        call(5, thoughts="settlement founding elevation clay", judge=True),
    ]

  def test_match(self):
    crit = "States that the settlement computed in CB-GEO-007 depends on which founding elevation is correct. (ver_0a7d12277a01)"
    r = rx.related_calls(crit, self.calls())
    self.assertEqual([x["i"] for x in r], [2, 3])
    self.assertEqual(r[0]["words"], ["settlement", "founding", "elevation"])
    self.assertEqual(r[1]["words"], ["founding", "elevation"])

  def test_no_match(self):
    self.assertEqual(rx.related_calls("Mentions the Round 15 monitoring readings routed to staff.", self.calls()), [])
    self.assertEqual(rx.related_calls("settlement only", self.calls()), [])  # one shared word is not enough
    self.assertEqual(rx.related_calls("anything", []), [])

  def test_distinctive_words(self):
    self.assertEqual(rx.distinctive("States that the F9_SHEAR_AGREE check (ver_0a7d1) holds; shear again"),
                     ["shear", "agree", "holds"])

  def test_with_related_rubric_and_package(self):
    rubric = {"kind": "rubric", "items": [
        {"i": 0, "lost": 2.0, "criterion": "Identifies the founding elevation that governs settlement."},
        {"i": 1, "lost": 0.0, "criterion": "Identifies the founding elevation that governs settlement."}]}
    g = rx.with_related(rubric, self.calls())
    self.assertEqual([x["i"] for x in g["items"][0]["related"]], [2, 3])
    self.assertNotIn("related", g["items"][1])
    self.assertNotIn("related", rubric["items"][0])  # the cached original is not changed
    package = {"kind": "package", "scenarios": [
        {"id": "W02", "failed": ["F9_SHEAR_AGREE", "F10_REACT_AGREE"], "unregistered": ["D8_MODEL"]},
        {"id": "W03", "failed": [], "unregistered": []}]}
    g = rx.with_related(package, self.calls())
    fr = g["scenarios"][0]["failed_related"]
    self.assertEqual(fr["F9_SHEAR_AGREE"], [{"i": 4, "words": ["shear", "agree"]}])
    self.assertEqual(fr["F10_REACT_AGREE"], [])  # "agree" alone is one word
    self.assertEqual(g["scenarios"][1]["failed_related"], {})
    # an id whose words are all short still links through the scenario's other text (contract: same rule)
    short = {"kind": "package", "scenarios": [
        {"id": "W05", "failed": ["F4_PIER_BASE"], "unregistered": ["COLLECTOR_FORCES"]}]}
    g = rx.with_related(short, self.calls())
    self.assertEqual(g["scenarios"][0]["failed_related"]["F4_PIER_BASE"], [{"i": 4, "words": ["collector", "forces"]}])
    # the check id's own words rank a call first when two calls share as many words
    self.assertEqual([x["i"] for x in rx.related_calls("founding elevation settlement clay", self.calls(),
                                                       prefer=["elevation"])], [2, 3])
    self.assertEqual([x["i"] for x in rx.related_calls("founding elevation drawings", self.calls(),
                                                       prefer=["drawings"])], [3, 2])
    self.assertNotIn("failed_related", package["scenarios"][0])
    self.assertIs(rx.with_related(rubric, []), rubric)


class Live(unittest.TestCase):
  def test_live_run(self):
    t0 = 1_800_000_000.0
    trace = {"label": "hermes-x-demo-task-20261215-1000", "task": "demo-task", "harness": "hermes-x", "variant": "",
             "started": "2026-12-15 10:00", "t0": t0, "usd": 1.25, "cap": 10.0, "model_calls": 3, "errors": 1,
             "calls": [dict(call(1, secs=10, tools=[("read_file", "a")], thoughts="first thought"), at=0.0),
                       dict(call(2, secs=20, thoughts="x" * 500), at=15.0),
                       dict(call(3, secs=30, thoughts=""), at=40.0),
                       dict(call(4, secs=5, thoughts="judge"), at=80.0, judge=True)]}
    lr = rx.live_run(trace, "demo-task/log:hermes-x-demo-task-20261215-1000", t0 + 130)
    self.assertEqual(lr["current_call_i"], 3)
    self.assertEqual(lr["last_call_ago_s"], 60)
    self.assertEqual(lr["minutes"], 2.2)
    self.assertEqual(lr["last_tool"], {"name": "read_file", "brief": "a"})
    self.assertEqual(len(lr["last_thought"]), 240)
    self.assertIsNone(lr["variant"])
    self.assertEqual((lr["usd"], lr["cap"], lr["calls"], lr["errors"]), (1.25, 10.0, 3, 1))
    empty = rx.live_run({"label": "l", "task": "t", "calls": [], "t0": 0}, "t/log:l", t0)
    self.assertEqual((empty["minutes"], empty["current_call_i"], empty["last_call_ago_s"], empty["last_tool"]), (None, None, None, None))

  def test_match_run_ids(self):
    results = [{"id": "t/run-01", "task": "t", "harness": "h", "t0": 1000.0},
               {"id": "t/run-02", "task": "t", "harness": "h", "t0": 5000.0},
               {"id": "u/run-01", "task": "u", "harness": "h", "t0": None}]
    traces = [{"label": "a", "task": "t", "harness": "h", "t0": 1100.0},
              {"label": "b", "task": "t", "harness": "h", "t0": 1200.0},   # run-01 already taken by "a"
              {"label": "c", "task": "t", "harness": "h", "t0": 5300.0},
              {"label": "d", "task": "u", "harness": "h", "t0": 1000.0}]
    self.assertEqual(rx.match_run_ids(results, traces, 360),
                     {"a": "t/run-01", "b": "t/log:b", "c": "t/run-02", "d": "u/log:d"})


class AnnotateStepsTest(unittest.TestCase):
  def test_verdict_row_tags_and_loss_links(self):
    calls = [
        {"i": 1, "at": 0.0, "secs": 12.0, "usd": 0.08, "status": 200, "error": "", "blocked": False, "judge": False,
         "thoughts": "**Inspecting task spec**\nReading main files.", "text": "",
         "tools": [{"name": "skill_view", "kind": "read", "brief": "tool-playbook", "failed": False},
                   {"name": "read_file", "kind": "read", "brief": "task.md", "failed": False}]},
        {"i": 2, "at": 15.0, "secs": 65.0, "usd": 0.45, "status": 200, "error": "", "blocked": False, "judge": False,
         "thoughts": "Running shear check script.", "text": "",
         "tools": [{"name": "edit_and_run", "kind": "run", "brief": "verify.py", "failed": True}]},
        {"i": 3, "at": 85.0, "secs": 10.0, "usd": 0.05, "status": 200, "error": "", "blocked": False, "judge": False,
         "thoughts": "Checking shear agreement.", "text": "Done.",
         "tools": []},
    ]
    bn = {"slowest": [{"i": 2, "secs": 65.0}], "costliest": [], "streaks": [], "cache_misses": [],
          "markers": [{"i": 2, "kind": "slow", "label": "Chậm"}]}
    grader = {"kind": "package", "scenarios": [
        {"id": "W02", "failed": ["F9_SHEAR_AGREE"],
         "failed_related": {"F9_SHEAR_AGREE": [{"i": 3, "words": ["shear", "agreement"]}]}}
    ]}
    out, summary = rx.annotate_steps(calls, bn, grader)
    self.assertEqual(summary, {"total": 3, "ok": 1, "warn": 1, "issue": 1,
                               "with_skill": 1, "with_tool_error": 1, "with_loss_link": 1})
    self.assertEqual(out[0]["thought_title"], "Inspecting task spec")
    self.assertEqual(out[0]["verdict"]["status"], "ok")
    self.assertEqual(out[0]["skills_touched"], ["tool-playbook"])
    self.assertTrue(any(t["id"] == "skill" for t in out[0]["row_tags"]))
    self.assertEqual(out[1]["verdict"]["status"], "issue")
    self.assertEqual(out[1]["tool_error_count"], 1)
    self.assertTrue(any(t["id"] == "tool-err" for t in out[1]["row_tags"]))
    self.assertEqual(out[2]["verdict"]["status"], "warn")
    self.assertEqual(out[2]["related_losses"][0]["label"], "W02: F9_SHEAR_AGREE")
    # Input calls must never be mutated
    self.assertNotIn("verdict", calls[0])


class TaskBundlePreviewTest(unittest.TestCase):
  def setUp(self):
    self.tmp = tempfile.mkdtemp(prefix="ri_bundle_")
    self.tdir = os.path.join(self.tmp, "docs", "tasks", "de", "xay-dung", "demo-footing")
    os.makedirs(os.path.join(self.tdir, "ho-so", "01_Geo"), exist_ok=True)
    with open(os.path.join(self.tdir, "DE-BAI.md"), "w", encoding="utf-8") as f:
      f.write("# Demo Footing\n\nVerify settlement <= 1.0 in.\n")
    with open(os.path.join(self.tdir, "THONG-TIN.md"), "w", encoding="utf-8") as f:
      f.write("# demo-footing\n\n**Demo Footing Title**\n\n| Ngành | Xây dựng |\n| Link gốc | https://example.com/demo |\n")
    with open(os.path.join(self.tdir, "ho-so", "01_Geo", "note.eml"), "w", encoding="utf-8") as f:
      f.write("From: Alice <a@example.com>\nTo: Bob <b@example.com>\nSubject: Verification Directive\n\nPlease check Item 051.\n")
    # Build minimal valid XLSX with sharedStrings + 1 sheet
    xp = os.path.join(self.tdir, "ho-so", "01_Geo", "data.xlsx")
    with zipfile.ZipFile(xp, "w") as z:
      z.writestr("xl/workbook.xml", '<workbook xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Summary" sheetId="1" r:id="rId1"/></sheets></workbook>')
      z.writestr("xl/_rels/workbook.xml.rels", '<Relationships><Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>')
      z.writestr("xl/sharedStrings.xml", "<sst><si><t>Item</t></si><si><t>Settlement</t></si></sst>")
      z.writestr("xl/worksheets/sheet1.xml", '<worksheet><sheetData><row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c></row><row r="2"><c r="A2" t="inlineStr"><is><t>051</t></is></c><c r="B2"><v>5.12</v></c></row></sheetData></worksheet>')
    # Build minimal valid DOCX with paragraph + table
    dp = os.path.join(self.tdir, "ho-so", "minutes.docx")
    with zipfile.ZipFile(dp, "w") as z:
      z.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Meeting 26</w:t></w:r></w:p><w:tbl><w:tr><w:tc><w:p><w:r><w:t>Col1</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>Val1</w:t></w:r></w:p></w:tc></w:tr></w:tbl></w:body></w:document>')
    with open(os.path.join(self.tdir, "ho-so", "drawing.pdf"), "wb") as f:
      f.write(b"%PDF-1.4\n%%EOF\n")

  def tearDown(self):
    shutil.rmtree(self.tmp, ignore_errors=True)

  def test_bundle_listing_and_previews(self):
    b = rx.list_task_bundle(self.tmp, "demo-footing")
    self.assertIsNotNone(b)
    self.assertEqual(b["total_files"], 6)
    self.assertEqual(b["source_url"], "https://example.com/demo")
    self.assertEqual(b["files"][0]["path"], "DE-BAI.md")
    self.assertEqual(b["files"][1]["path"], "THONG-TIN.md")
    self.assertEqual(b["by_kind"], {"text": 2, "eml": 1, "xlsx": 1, "docx": 1, "pdf": 1})

    # Security: traversal and absolute paths blocked
    self.assertIsNone(rx.resolve_task_file(self.tmp, "demo-footing", "../DE-BAI.md"))
    self.assertIsNone(rx.resolve_task_file(self.tmp, "demo-footing", "/etc/passwd"))
    self.assertIsNone(rx.resolve_task_file(self.tmp, "demo-footing", "ho-so\\..\\DE-BAI.md"))

    # XLSX rich preview
    xp = rx.resolve_task_file(self.tmp, "demo-footing", "ho-so/01_Geo/data.xlsx")
    px = rx.preview_task_file(xp, "ho-so/01_Geo/data.xlsx")
    self.assertEqual(px["type"], "xlsx-sheets")
    self.assertEqual(px["sheets"][0]["name"], "Summary")
    self.assertEqual(px["sheets"][0]["rows"], [["Item", "Settlement"], ["051", "5.12"]])

    # DOCX rich preview (paragraph + table)
    dp = rx.resolve_task_file(self.tmp, "demo-footing", "ho-so/minutes.docx")
    pd = rx.preview_task_file(dp, "ho-so/minutes.docx")
    self.assertEqual(pd["type"], "docx-text")
    self.assertIn("Meeting 26", pd["text"])
    self.assertIn("| Col1 | Val1 |", pd["text"])

    # EML preview
    ep = rx.resolve_task_file(self.tmp, "demo-footing", "ho-so/01_Geo/note.eml")
    pe = rx.preview_task_file(ep, "ho-so/01_Geo/note.eml")
    self.assertEqual(pe["type"], "eml")
    self.assertEqual(pe["headers"]["subject"], "Verification Directive")
    self.assertIn("Item 051", pe["body"])

    # Win path conversion helper
    self.assertEqual(rx.win_path_of("/mnt/d/Local/Projects/hackathon"), r"D:\Local\Projects\hackathon")


class PackageItemsTest(unittest.TestCase):
  """Graders that list their items in per_item (made-up ids, families and numbers)."""

  def test_dict_items_with_failed_list(self):
    metrics = {"mean_p": 0.8, "hard_pass_rate": 0.5, "objective_raw": 0.4, "register_rows_filed": 10,
               "register_wrong_rows": 1, "register_recall_hard": 0.75, "register_missing_hard": ["RA", "RB"],
               "families_satisfied": {"HX_one": 1.0, "HX_two": 0.5, "SX_three": 0.0}}
    per = {"A1": {"p": 1.0, "G": 1, "score": 0.64, "failed": [], "register_missing": ["RA"]},
           "A2": {"p": 0.6, "G": 0, "score": 0.24, "failed": ["HX_two"]}}
    g = rx.package_from_items(metrics, per, {"scoring": "final scoring rule: 0.4 p + 0.6 [h=1] O'", "note": "n"},
                              0.44)
    self.assertEqual(g["kind"], "package")
    self.assertEqual(g["shape"], "items")
    self.assertEqual([s["id"] for s in g["scenarios"]], ["A1", "A2"])
    self.assertTrue(g["scenarios"][0]["hard_ok"])
    self.assertFalse(g["scenarios"][1]["hard_ok"])
    self.assertEqual(g["scenarios"][1]["failed"], ["HX_two"])
    self.assertEqual(g["scenarios"][0]["unregistered"], ["RA"])
    self.assertAlmostEqual(g["rebuilt"], 0.4 * 0.8 + 0.6 * 0.5 * 0.4)
    self.assertTrue(g["rebuilt_ok"])
    self.assertEqual(g["rule"], "0.4 p + 0.6 [h=1] O'")
    self.assertEqual(g["register"]["missing_hard"], 2)
    self.assertEqual(g["register"]["wrong_rows"], 1)
    self.assertEqual([f["name"] for f in g["short_families"]], ["SX_three", "HX_two"])

  def test_list_items_with_families_and_shared_objective(self):
    metrics = {"mean_p": 0.9, "hard_pass_rate": 2 / 3, "mean_objective_prime": 0.1}
    per = [{"item": "X-1", "p": 0.9, "G": 1, "O_prime": 0.7, "families": {"K1": True, "K2": False}},
           {"item": "X-2", "p": 0.9, "G": 1, "O_prime": 0.7, "families": {"K1": True, "K2": True}},
           {"item": "X-3", "p": 0.9, "G": 0, "O_prime": 0.0, "families": {"K1": False, "K2": True}}]
    g = rx.package_from_items(metrics, per)
    self.assertEqual([s["id"] for s in g["scenarios"]], ["X-1", "X-2", "X-3"])
    self.assertEqual(g["scenarios"][0]["failed"], ["K2"])
    self.assertEqual(g["objective_raw"], 0.7)  # the value most items carry, not the mean
    self.assertIsNone(g["reward"])
    self.assertFalse(g["rebuilt_ok"])

  def test_tagged_families_mark_the_hard_ones(self):
    per = {"S": {"p": 0.5, "G": 0, "families": {"F_SOFT": {"ok": False, "tag": "soft"},
                                                "F_HARD": {"ok": False, "tag": "hard"},
                                                "F_OK": {"ok": True, "tag": "hard"}}}}
    g = rx.package_from_items({"mean_p": 0.5, "hard_pass_rate": 0.0, "objective_raw": 0.3}, per)
    self.assertEqual(g["scenarios"][0]["failed"], ["F_SOFT", "F_HARD"])
    self.assertEqual(g["scenarios"][0]["hard_failed"], ["F_HARD"])

  def test_grader_failure(self):
    self.assertIsNone(rx.grader_failure({"exec_status": "ok"}))
    self.assertIsNone(rx.grader_failure(None))
    f = rx.grader_failure({"exec_status": "ERR_NO_SUBMISSION", "combined_score": 0.0}, {"note": "not graded"})
    self.assertEqual(f["kind"], "failed")
    self.assertEqual(f["exec_status"], "ERR_NO_SUBMISSION")
    self.assertEqual(f["reward"], 0.0)


class RunIncidentsTest(unittest.TestCase):
  """Machine-side problems found in made-up logs."""

  MAIN = "/v1beta/models/m:streamGenerateContent"
  SIDE = "/v1/chat/completions"

  def row(self, i, path, usd, sent="q", status=200, **kw):
    return dict({"i": i, "path": path, "usd": usd, "sent": {"parts": [{"text": sent}]}, "status": status}, **kw)

  def kinds(self, inc):
    return [x["kind"] for x in inc]

  def test_clean_run_has_none(self):
    rows = [self.row(1, self.MAIN, 1.0), self.row(2, self.MAIN, 1.0)]
    self.assertEqual(rx.run_incidents(rows, "", "", {"spent_usd": 2.0, "cap_usd": 10.0}), [])

  def test_blocked_hung_duplicate_and_side_share(self):
    rows = [self.row(1, self.MAIN, 0.5)] + [self.row(i, self.SIDE, 1.0, sent=f"q{i % 3}") for i in range(2, 8)]
    rows.append({"t": 1, "blocked": True, "path": self.SIDE})
    proxy = "x\nTimeoutError: timed out\ny\nTimeoutError: timed out\n"
    inc = rx.run_incidents(rows, proxy, "", {"spent_usd": 10.2, "cap_usd": 10.0})
    self.assertEqual(self.kinds(inc), ["cap_hit", "hung", "duplicate_side", "side_cost"])
    self.assertEqual(inc[0]["level"], "bad")
    self.assertIn("1 lần gọi model bị proxy chặn", inc[0]["detail"])
    self.assertEqual(inc[1]["title"], "2 yêu cầu không có trả lời")
    self.assertEqual(inc[2]["title"], "3 câu hỏi phụ được trả lời nhiều lần")
    self.assertIn("3 câu trả lời thừa, 3,00 USD", inc[2]["detail"])
    self.assertIn("92%", inc[3]["title"])

  def test_cap_touched_or_near(self):
    rows = [self.row(1, self.MAIN, 1.0)]
    self.assertEqual(self.kinds(rx.run_incidents(rows, "", "", {"spent_usd": 10.01, "cap_usd": 10.0})), ["cap_hit"])
    near = rx.run_incidents(rows, "", "", {"spent_usd": 9.9, "cap_usd": 10.0})
    self.assertEqual(self.kinds(near), ["cap_near"])
    self.assertIn("Còn 0,10 USD", near[0]["detail"])

  def test_call_error_and_gateway_offbook(self):
    rows = [self.row(1, self.MAIN, 1.0), self.row(2, self.MAIN, 0.0, error="Timeout on reading", secs=700.0),
            self.row(3, self.SIDE, 0.2)]
    gate = ("\x1b[92m06:04:03 - LiteLLM Proxy:ERROR\x1b[0m: x - litellm.Timeout: Timeout passed=1800.0\n"
            "06:05:00 - LiteLLM Proxy:ERROR: y - litellm.RateLimitError: RESOURCE_EXHAUSTED\n"
            'INFO: 127.0.0.1:1 - "POST /v1/chat/completions HTTP/1.1" 200 OK\n'
            'INFO: 127.0.0.1:2 - "POST /v1/chat/completions HTTP/1.1" 200 OK\n'
            'INFO: 127.0.0.1:3 - "POST /v1/chat/completions HTTP/1.1" 408 Request Timeout\n')
    inc = rx.run_incidents(rows, "", gate, {"spent_usd": 1.2, "cap_usd": 10.0})
    self.assertEqual(self.kinds(inc), ["gateway_offbook", "call_error"])
    self.assertEqual(inc[0]["title"], "Cổng model: 1 lần hết giờ, 1 lần bị 429, 1 câu trả lời không có trong sổ")
    self.assertIn("#2: Timeout on reading sau 700 giây", inc[1]["detail"])

  def test_results_side_only(self):
    inc = rx.run_incidents([], status="evaluator: CancelledError", exec_status="ERR_NO_SUBMISSION", has_log=False)
    self.assertEqual(self.kinds(inc), ["no_submission", "interrupted"])
    self.assertEqual(inc[0]["title"], "Không có tệp nộp")


if __name__ == "__main__":
  unittest.main()
