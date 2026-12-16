#!/usr/bin/env python3
"""Tests for profiles_store.py on a tiny fake hackathon folder in a temp dir (never the real harness).

  python3 -m unittest discover -s tests        (from the run-insights folder)
"""
import hashlib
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
import profiles_store as ps  # noqa: E402

SUBMISSION = (
    "# Copyright line\r\n"
    "# env (README lists every setting):\r\n"
    "#   TEAM_SKILLS \"tools\": one general note\r\n"
    "\r\n"
    "name: hermes-harness\r\n"
    "serve: /opt/harness/venv/bin/python {src}/serve.py\r\n"
    "env:\r\n"
    "  # settings of the team\r\n"
    "  TEAM_GEMINI_NATIVE: \"1\"\r\n"
    "  TEAM_SKILLS: \"tools\"   # one note only\r\n"
    "  TEAM_PLUGINS: \"calculator\"\r\n"
    "\r\n"
    "other: value\r\n"
)
A_MD = "".join(f"line {i}\n" for i in range(1, 21))
DOCS = {
    "skills/a.md": A_MD,
    "skills/tool-playbook.md": "# Tool playbook\nUse the calculator.\n",
    "skills/working-principles.md": "# Principles\nCheck once.\n",
    "prompts/task-agent.md": "# Method\nRead, plan, do, check.\n",
    "prompts/task-agent-lean.md": "# Lean\nGoal and limits.\n",
}


def make_hack(root, submission=SUBMISSION):
  hack = os.path.join(root, "hackathon")
  for rel, text in DOCS.items():
    p = os.path.join(hack, *rel.split("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
      f.write(text.encode("utf-8"))
  os.makedirs(os.path.join(hack, "hermes-harness"), exist_ok=True)
  with open(os.path.join(hack, "hermes-harness", "submission.yaml"), "wb") as f:
    f.write(submission.encode("utf-8"))
  for name in ("calculator", "view_image", "_example"):
    d = os.path.join(hack, "hermes-harness", "plugins", name)
    os.makedirs(d)
    with open(os.path.join(d, "plugin.yaml"), "w") as f:
      f.write(f"name: {name}\n")
  os.makedirs(os.path.join(hack, "hermes-harness", "plugins", "no_yaml"))  # no plugin.yaml: serve.py skips it
  # a file outside DOC_GLOBS that must never be read as a doc
  with open(os.path.join(hack, "prompts", "README.md"), "w") as f:
    f.write("not a prompt\n")
  return hack


def tree_bytes(root):
  out = {}
  for d, _, files in os.walk(root):
    for n in files:
      p = os.path.join(d, n)
      with open(p, "rb") as f:
        out[os.path.relpath(p, root)] = f.read()
  return out


def read(path):
  with open(path, "rb") as f:
    return f.read().decode("utf-8")


class Base(unittest.TestCase):
  def setUp(self):
    self.tmp = tempfile.mkdtemp(prefix="ri-ps-")
    self.hack = make_hack(self.tmp)
    self.store = os.path.join(self.tmp, "profiles")
    self.backups = os.path.join(self.tmp, "backups")

  def tearDown(self):
    shutil.rmtree(self.tmp, ignore_errors=True)

  def sub_path(self):
    return os.path.join(self.hack, "hermes-harness", "submission.yaml")

  def doc_path(self, rel):
    return os.path.join(self.hack, *rel.split("/"))

  def save_edit(self, draft, note="sửa note a cho thử"):
    snap = ps.draft_to_snapshot(ps.read_harness(self.hack), dict(draft, base="harness"))
    return ps.save_version(self.store, snap, note, None, "edit", draft.get("base_shas"))


class ReadHarness(Base):
  def test_snapshot(self):
    s = ps.read_harness(self.hack)
    self.assertEqual(sorted(s["docs"]), sorted(DOCS))
    self.assertEqual(s["docs"]["skills/a.md"]["sha"], hashlib.sha256(A_MD.encode()).hexdigest())
    self.assertEqual(s["docs"]["skills/a.md"]["size"], len(A_MD.encode()))
    self.assertEqual(s["docs"]["skills/a.md"]["content"], A_MD)
    self.assertEqual(s["env"], {"TEAM_SKILLS": "tools", "TEAM_PROMPT": None, "TEAM_PLUGINS": "calculator",
                                "TEAM_ENGTOOLS": None, "TEAM_AUDITS": None})
    self.assertEqual(s["plugins_available"], ["calculator", "view_image"])  # no "_example", no folder without yaml
    self.assertEqual(s["skills_available"], ["a", "tool-playbook", "working-principles"])
    self.assertEqual(s["skills_enabled"], ["tool-playbook"])
    self.assertEqual(s["tools"], {"calculator": True, "view_image": False})
    self.assertFalse(s["engtools"])
    with open(self.sub_path(), "rb") as f:
      self.assertEqual(s["submission_sha"], hashlib.sha256(f.read()).hexdigest())

  def test_skills_enabled_rules(self):
    avail = ["a", "tool-playbook", "working-principles"]
    cases = [
        ({"TEAM_SKILLS": "0"}, []), ({"TEAM_SKILLS": "off"}, []), ({"TEAM_SKILLS": "tools"}, ["tool-playbook"]),
        ({"TEAM_SKILLS": "1"}, avail), ({}, avail), ({"TEAM_SKILLS": None}, avail),
        ({"TEAM_PROMPT": "lean"}, ["working-principles"]),
        ({"TEAM_PROMPT": "lean", "TEAM_SKILLS": "tools"}, ["working-principles"]),
        ({"TEAM_PROMPT": "lean", "TEAM_SKILLS": "0"}, []),
        ({"TEAM_PROMPT": "full", "TEAM_SKILLS": "1"}, avail),
    ]
    for env, want in cases:
      self.assertEqual(ps.skills_enabled_for(env, avail), want, env)

  def test_plugins_and_engtools_rules(self):
    av = ["calculator", "edit_and_run", "view_image"]
    self.assertEqual(ps.plugins_on({}, av), {n: True for n in av})
    self.assertEqual(ps.plugins_on({"TEAM_PLUGINS": "all"}, av), {n: True for n in av})
    self.assertEqual(ps.plugins_on({"TEAM_PLUGINS": "none"}, av), {n: False for n in av})
    self.assertEqual(ps.plugins_on({"TEAM_PROMPT": "lean"}, av),
                     {"calculator": False, "edit_and_run": False, "view_image": True})
    self.assertEqual(ps.plugins_on({"TEAM_PLUGINS": "calculator:view_image"}, av),
                     {"calculator": True, "edit_and_run": False, "view_image": True})
    self.assertTrue(ps.engtools_on({"TEAM_ENGTOOLS": "1"}))
    self.assertFalse(ps.engtools_on({"TEAM_ENGTOOLS": "0"}))
    self.assertFalse(ps.engtools_on({}))

  def test_env_parse_values(self):
    text = ("env:\n  A: \"x \\\" y\"  # c\n  B: 'it''s'\n  C: plain # c\n  D:\n  E: ~\n"
            "top: 1\n  F: \"not env\"\n")
    self.assertEqual(ps.parse_env(text), {"A": 'x " y', "B": "it's", "C": "plain", "D": None, "E": None})

  def test_absent_submission_and_plugins(self):
    os.remove(self.sub_path())
    shutil.rmtree(os.path.join(self.hack, "hermes-harness", "plugins"))
    s = ps.read_harness(self.hack)
    self.assertIsNone(s["submission_sha"])
    self.assertEqual(s["env"]["TEAM_SKILLS"], None)
    self.assertEqual(s["plugins_available"], [])
    self.assertEqual(s["skills_enabled"], ["a", "tool-playbook", "working-principles"])


class SaveAndHash(Base):
  def test_first_save_records_harness_then_edit(self):
    meta = self.save_edit({"docs": {"skills/a.md": A_MD.replace("line 5\n", "line five\n")}})
    self.assertEqual(meta["id"], "v2")
    vs = ps.list_versions(self.store)
    self.assertEqual([v["id"] for v in vs], ["v2", "v1"])
    self.assertEqual(vs[1]["source"], "harness")
    self.assertIsNone(vs[1]["parent"])
    self.assertEqual(vs[0]["parent"], "v1")
    self.assertEqual(vs[0]["source"], "edit")
    self.assertEqual(vs[0]["docs_changed"], 1)
    self.assertIsNone(vs[0]["applied_at"])
    self.assertRegex(vs[0]["created"], r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d$")
    # v1 is the harness as read: same hash as a fresh read, contents equal byte for byte
    self.assertEqual(vs[1]["hash"], ps.content_hash(ps.read_harness(self.hack)))
    v1 = ps.load_version(self.store, "v1")
    for rel, text in DOCS.items():
      self.assertEqual(v1["docs"][rel]["content"], text)
      self.assertEqual(v1["docs"][rel]["base_sha"], v1["docs"][rel]["sha"])
    v2 = ps.load_version(self.store, "v2")
    self.assertEqual(v2["docs"]["skills/a.md"]["base_sha"], v1["docs"]["skills/a.md"]["sha"])
    self.assertNotEqual(v2["docs"]["skills/a.md"]["sha"], v1["docs"]["skills/a.md"]["sha"])

  def test_blobs_deduplicated_and_hash_stable(self):
    self.save_edit({"docs": {"skills/a.md": A_MD + "more\n"}})
    blobs = [f for _, _, fs in os.walk(os.path.join(self.store, "blobs")) for f in fs]
    self.assertEqual(len(blobs), len(DOCS) + 1)  # v2 shares the four unchanged notes with v1
    v2 = ps.load_version(self.store, "v2")
    self.assertEqual(ps.content_hash(v2), ps.list_versions(self.store)[0]["hash"])
    # saving the same content again: same hash, no new blob
    snap = ps.draft_to_snapshot(v2, {"base": "v2"})
    meta = ps.save_version(self.store, snap, "lưu lại y hệt", None, "edit", None)
    self.assertEqual(meta["id"], "v3")
    self.assertEqual(meta["parent"], "v2")  # a draft from v2 has v2 as parent
    self.assertEqual(meta["hash"], ps.list_versions(self.store)[1]["hash"])
    self.assertEqual(meta["docs_changed"], 0)
    blobs2 = [f for _, _, fs in os.walk(os.path.join(self.store, "blobs")) for f in fs]
    self.assertEqual(len(blobs2), len(blobs))
    # the hash does not depend on note or date
    self.assertEqual(ps.content_hash(ps.load_version(self.store, "v3")), meta["hash"])

  def test_second_harness_drift_is_recorded(self):
    self.save_edit({"docs": {"skills/a.md": A_MD + "x\n"}})
    with open(self.doc_path("prompts/task-agent.md"), "w", newline="\n") as f:
      f.write("# Method changed outside\n")
    meta = self.save_edit({"docs": {"skills/a.md": A_MD + "y\n"}})
    vs = ps.list_versions(self.store)
    self.assertEqual([v["id"] for v in vs], ["v4", "v3", "v2", "v1"])
    self.assertEqual(vs[1]["source"], "harness")
    self.assertEqual(meta["parent"], "v3")

  def test_empty_store_without_base_refuses(self):
    snap = ps.read_harness(self.hack)
    with self.assertRaises(ValueError):
      ps.save_version(self.store, snap, "không có gốc", None, "edit", None)
    meta = ps.save_version(self.store, snap, "harness", None, "harness", None)
    self.assertEqual((meta["id"], meta["source"], meta["parent"]), ("v1", "harness", None))

  def test_bad_paths_and_keys(self):
    base = ps.read_harness(self.hack)
    for rel in ("../x.md", "skills/../../x.md", "skills/sub/x.md", "prompts/README.md", "/etc/passwd",
                "C:/x.md", "skills\\x.md", "skills/.hidden.md"):
      with self.assertRaises(ValueError, msg=rel):
        ps.draft_to_snapshot(base, {"docs": {rel: "x"}})
    with self.assertRaises(ValueError):
      ps.draft_to_snapshot(base, {"env": {"TEAM_GEMINI_NATIVE": "0"}})
    with self.assertRaises(ps.VersionNotFound):
      ps.load_version(self.store, "v9")
    with self.assertRaises(ps.VersionNotFound):
      ps.load_version(self.store, "../x")
    self.assertTrue(ps.is_doc_path("skills/new-note.md"))
    self.assertFalse(ps.is_doc_path("hermes-harness/submission.yaml"))


class Diff(Base):
  def test_doc_hunks_and_counts(self):
    a = ps.read_harness(self.hack)
    new = A_MD.replace("line 5\n", "line five\nline 5b\n").replace("line 18\n", "")
    b = ps.draft_to_snapshot(a, {"docs": {"skills/a.md": new}})
    d = ps.diff(a, b)
    self.assertFalse(d["empty"])
    self.assertEqual(len(d["docs"]), 1)
    doc = d["docs"][0]
    self.assertEqual((doc["path"], doc["status"], doc["added"], doc["removed"]), ("skills/a.md", "changed", 2, 2))
    self.assertEqual(len(doc["hunks"]), 2)
    h1, h2 = doc["hunks"]
    self.assertEqual((h1["a_start"], h1["b_start"]), (2, 2))
    self.assertEqual([(x["op"], x["text"]) for x in h1["lines"]],
                     [(" ", "line 2"), (" ", "line 3"), (" ", "line 4"), ("-", "line 5"), ("+", "line five"),
                      ("+", "line 5b"), (" ", "line 6"), (" ", "line 7"), (" ", "line 8")])
    self.assertEqual((h2["a_start"], h2["b_start"]), (15, 16))
    self.assertEqual([(x["op"], x["text"]) for x in h2["lines"]],
                     [(" ", "line 15"), (" ", "line 16"), (" ", "line 17"), ("-", "line 18"), (" ", "line 19"),
                      (" ", "line 20")])
    self.assertEqual(d["env"], [])
    self.assertEqual(d["skills_enabled"], {"added": [], "removed": []})
    self.assertEqual(d["tools"], [])
    self.assertIsNone(d["engtools"])

  def test_added_doc_and_settings(self):
    a = ps.read_harness(self.hack)
    b = ps.draft_to_snapshot(a, {"docs": {"skills/new.md": "one\ntwo\n"},
                                 "skills_enabled": ["a", "new", "tool-playbook", "working-principles"],
                                 "tools": {"calculator": True, "view_image": True}, "engtools": True})
    d = ps.diff(a, b)
    self.assertEqual([(x["path"], x["status"], x["added"], x["removed"]) for x in d["docs"]],
                     [("skills/new.md", "added", 2, 0)])
    self.assertEqual(d["docs"][0]["hunks"][0]["b_start"], 1)
    self.assertEqual({e["key"]: (e["from"], e["to"]) for e in d["env"]},
                     {"TEAM_SKILLS": ("tools", "1"), "TEAM_PLUGINS": ("calculator", None), "TEAM_ENGTOOLS": (None, "1")})
    self.assertEqual(d["skills_enabled"], {"added": ["a", "new", "working-principles"], "removed": []})
    self.assertEqual(d["tools"], [{"name": "view_image", "from": False, "to": True}])
    self.assertEqual(d["engtools"], {"from": False, "to": True})
    back = ps.diff(b, a)
    self.assertEqual(back["docs"][0]["status"], "removed")
    self.assertEqual(back["docs"][0]["removed"], 2)

  def test_empty(self):
    a = ps.read_harness(self.hack)
    self.assertTrue(ps.diff(a, ps.draft_to_snapshot(a, {}))["empty"])
    # an edit that puts back the same text is no change
    self.assertTrue(ps.diff(a, ps.draft_to_snapshot(a, {"docs": {"skills/a.md": A_MD}}))["empty"])
    # switches that the env already gives change nothing
    same = ps.draft_to_snapshot(a, {"skills_enabled": ["tool-playbook"], "tools": {"calculator": True},
                                    "engtools": False})
    self.assertTrue(ps.diff(a, same)["empty"])
    self.assertEqual(same["env"]["TEAM_PLUGINS"], "calculator")


class Rollback(Base):
  def test_rollback_equals_v1(self):
    self.save_edit({"docs": {"skills/a.md": "changed\n"}, "engtools": True})
    meta = ps.rollback(self.store, "v1", "quay về harness gốc")
    self.assertEqual((meta["id"], meta["source"], meta["parent"]), ("v3", "rollback", "v2"))
    vs = {v["id"]: v for v in ps.list_versions(self.store)}
    self.assertEqual(vs["v3"]["hash"], vs["v1"]["hash"])
    self.assertEqual(vs["v3"]["docs_changed"], 1)
    self.assertTrue(ps.diff(ps.load_version(self.store, "v3"), ps.load_version(self.store, "v1"))["empty"])
    self.assertEqual(sorted(vs), ["v1", "v2", "v3"])  # nothing deleted


class Plan(Base):
  def test_conflict_when_harness_changed_after_base(self):
    self.save_edit({"docs": {"skills/a.md": A_MD + "mine\n"}})
    with open(self.doc_path("skills/a.md"), "w", newline="\n") as f:
      f.write(A_MD + "someone else\n")
    plan = ps.apply_plan(self.store, "v2", self.hack)
    self.assertEqual([c["path"] for c in plan["conflicts"]], ["skills/a.md"])
    self.assertEqual(plan["unsupported"], [])
    before = tree_bytes(self.hack)
    with self.assertRaises(ps.ApplyRefused) as cm:
      ps.apply(self.store, "v2", self.hack, self.backups)
    self.assertEqual(cm.exception.plan["conflicts"][0]["path"], "skills/a.md")
    self.assertEqual(tree_bytes(self.hack), before)  # nothing written
    self.assertFalse(os.path.exists(self.backups))  # no backup either
    self.assertEqual(ps.list_applied(self.store), [])

  def test_env_conflict_and_deleted_and_extra_doc(self):
    self.save_edit({"engtools": True})
    with open(self.sub_path(), "rb") as f:
      text = f.read().decode()
    with open(self.sub_path(), "wb") as f:
      f.write(text.replace('TEAM_PLUGINS: "calculator"', 'TEAM_PLUGINS: "view_image"').encode())
    os.remove(self.doc_path("skills/working-principles.md"))
    with open(self.doc_path("skills/extra.md"), "w") as f:
      f.write("new outside\n")
    plan = ps.apply_plan(self.store, "v2", self.hack)
    paths = sorted(c["path"] for c in plan["conflicts"])
    self.assertEqual(paths, ["hermes-harness/submission.yaml (TEAM_PLUGINS)", "skills/extra.md",
                             "skills/working-principles.md"])

  def test_unsupported_note_sets(self):
    self.save_edit({"skills_enabled": ["a", "tool-playbook"]})
    v2 = ps.load_version(self.store, "v2")
    self.assertEqual(v2["skills_enabled"], ["a", "tool-playbook"])  # saved as asked
    self.assertEqual(v2["env"]["TEAM_SKILLS"], "tools")  # env left as it was
    self.assertEqual(len(v2["unsupported"]), 1)
    plan = ps.apply_plan(self.store, "v2", self.hack)
    self.assertEqual(len(plan["unsupported"]), 1)
    self.assertIn("không có công tắc cho từng note", plan["unsupported"][0])
    with self.assertRaises(ps.ApplyRefused):
      ps.apply(self.store, "v2", self.hack, self.backups)
    # working-principles alone needs the lean prompt
    base = ps.read_harness(self.hack)
    s = ps.draft_to_snapshot(base, {"skills_enabled": ["working-principles"]})
    self.assertIn("lean", s["unsupported"][0])
    s = ps.draft_to_snapshot(base, {"skills_enabled": ["working-principles"], "env": {"TEAM_PROMPT": "lean"}})
    self.assertEqual(s["unsupported"], [])
    self.assertEqual(s["env"]["TEAM_SKILLS"], "tools")  # lean + "tools" already gives working-principles
    s = ps.draft_to_snapshot(base, {"skills_enabled": [], "env": {"TEAM_PROMPT": "lean"}})
    self.assertEqual(s["env"]["TEAM_SKILLS"], "0")
    s = ps.draft_to_snapshot(base, {"skills_enabled": ["a", "tool-playbook", "working-principles"]})
    self.assertEqual((s["env"]["TEAM_SKILLS"], s["unsupported"]), ("1", []))
    s = ps.draft_to_snapshot(base, {"skills_enabled": []})
    self.assertEqual(s["env"]["TEAM_SKILLS"], "0")
    s = ps.draft_to_snapshot(base, {"tools": {"calculator": True, "ghost": True}})
    self.assertEqual(len(s["unsupported"]), 1)
    s = ps.draft_to_snapshot(base, {"env": {"TEAM_AUDITS": "two", "TEAM_PROMPT": "short"}})
    self.assertEqual(len(s["unsupported"]), 2)
    s = ps.draft_to_snapshot(base, {"env": {"TEAM_AUDITS": "1", "TEAM_PROMPT": "full"}})
    self.assertEqual(s["unsupported"], [])

  def test_stale_draft_does_not_overwrite_outside_edit(self):
    # the page read a.md (H1) into a draft; someone edits a.md outside (H2); then the draft is saved. Saving records
    # the harness as read now (H2) as v1, but the edit's base stays H1, so applying it must not erase H2.
    h1 = ps.read_harness(self.hack)["docs"]["skills/a.md"]["sha"]
    with open(self.doc_path("skills/a.md"), "w", newline="\n") as f:
      f.write(A_MD + "OUTSIDE EDIT\n")
    meta = self.save_edit({"docs": {"skills/a.md": A_MD + "mine\n"}, "base_shas": {"skills/a.md": h1}})
    self.assertEqual([v["source"] for v in ps.list_versions(self.store)], ["edit", "harness"])
    self.assertEqual(ps.load_version(self.store, meta["id"])["docs"]["skills/a.md"]["base_sha"], h1)
    plan = ps.apply_plan(self.store, meta["id"], self.hack)
    self.assertEqual([c["path"] for c in plan["conflicts"]], ["skills/a.md"])
    with self.assertRaises(ps.ApplyRefused):
      ps.apply(self.store, meta["id"], self.hack, self.backups)
    self.assertIn("OUTSIDE EDIT", read(self.doc_path("skills/a.md")))

  def test_outside_edit_recorded_by_a_later_save_still_conflicts(self):
    # v2 edits a.md; a.md is then edited outside; an unrelated save records that harness state as v3. The store now
    # holds the outside content, but it is not v2's base nor what the page applied: v2 must still conflict.
    self.save_edit({"docs": {"skills/a.md": A_MD + "mine\n"}})
    with open(self.doc_path("skills/a.md"), "w", newline="\n") as f:
      f.write(A_MD + "OUTSIDE EDIT\n")
    self.save_edit({"docs": {"skills/tool-playbook.md": "other note\n"}})
    self.assertEqual([v["source"] for v in ps.list_versions(self.store)], ["edit", "harness", "edit", "harness"])
    plan = ps.apply_plan(self.store, "v2", self.hack)
    self.assertEqual([c["path"] for c in plan["conflicts"]], ["skills/a.md"])
    self.assertEqual(plan["writes"], [])

  def test_env_value_held_by_another_version_still_conflicts(self):
    self.save_edit({"tools": {"calculator": False, "view_image": True}})  # v2 holds TEAM_PLUGINS "view_image"
    self.save_edit({"engtools": True})  # v3, base TEAM_PLUGINS "calculator"
    with open(self.sub_path(), "rb") as f:
      text = f.read().decode()
    with open(self.sub_path(), "wb") as f:
      f.write(text.replace('TEAM_PLUGINS: "calculator"', 'TEAM_PLUGINS: "view_image"').encode())
    plan = ps.apply_plan(self.store, "v3", self.hack)
    self.assertEqual([c["path"] for c in plan["conflicts"]], ["hermes-harness/submission.yaml (TEAM_PLUGINS)"])

  def test_versions_built_on_versions_apply_without_false_conflicts(self):
    self.save_edit({"docs": {"skills/a.md": "e2\n"}})
    v2 = ps.load_version(self.store, "v2")
    s3 = ps.draft_to_snapshot(v2, {"base": "v2", "docs": {"skills/a.md": "e3\n"}})
    m3 = ps.save_version(self.store, s3, "sửa tiếp từ v2", None, "edit",
                         {rel: d["sha"] for rel, d in v2["docs"].items()})
    self.assertEqual(m3["parent"], "v2")
    # v3 inherits v2's base (the harness v2 came from), so it applies on the untouched harness
    self.assertEqual(ps.load_version(self.store, "v3")["docs"]["skills/a.md"]["base_sha"],
                     v2["docs"]["skills/a.md"]["base_sha"])
    self.assertEqual(ps.apply_plan(self.store, "v3", self.hack)["conflicts"], [])
    ps.apply(self.store, "v2", self.hack, self.backups)
    self.assertEqual(ps.apply_plan(self.store, "v3", self.hack)["conflicts"], [])  # harness = what the page applied
    ps.apply(self.store, "v3", self.hack, self.backups)
    self.assertEqual(read(self.doc_path("skills/a.md")), "e3\n")
    meta = ps.rollback(self.store, "v1", "quay về harness gốc")
    self.assertEqual(ps.apply_plan(self.store, meta["id"], self.hack)["conflicts"], [])
    with open(self.doc_path("skills/a.md"), "w", newline="\n") as f:
      f.write("outside\n")
    self.assertEqual([c["path"] for c in ps.apply_plan(self.store, meta["id"], self.hack)["conflicts"]],
                     ["skills/a.md"])

  def test_plugin_added_after_save(self):
    with open(self.sub_path(), "wb") as f:
      f.write(SUBMISSION.replace('  TEAM_PLUGINS: "calculator"\r\n', "").encode())  # every plugin on
    self.save_edit({"docs": {"skills/a.md": "x\n"}})
    self.save_edit({"tools": {"calculator": True, "view_image": False}})
    d = os.path.join(self.hack, "hermes-harness", "plugins", "newtool")
    os.makedirs(d)
    with open(os.path.join(d, "plugin.yaml"), "w") as f:
      f.write("name: newtool\n")
    plan = ps.apply_plan(self.store, "v2", self.hack)  # absent stays absent: the new plugin is on, as written
    self.assertEqual((plan["env_after"]["TEAM_PLUGINS"], plan["unsupported"], plan["conflicts"]), (None, [], []))
    self.assertEqual([w["kind"] for w in plan["writes"]], ["doc"])
    plan = ps.apply_plan(self.store, "v3", self.hack)  # an explicit list stays as written
    self.assertEqual((plan["env_after"]["TEAM_PLUGINS"], plan["unsupported"]), ("calculator", []))
    # when TEAM_PLUGINS would have to be rewritten, a plugin the version never saw is reported, not switched off
    env, uns = ps.env_for({"TEAM_PLUGINS": None}, None, {"calculator": True, "view_image": False}, None,
                          ["calculator", "newtool", "view_image"], [], new_plugins=["newtool"])
    self.assertIsNone(env["TEAM_PLUGINS"])
    self.assertEqual(len(uns), 1)
    self.assertIn("newtool", uns[0])

  def test_plan_reads_only(self):
    self.save_edit({"docs": {"skills/a.md": "x\n"}, "engtools": True})
    before = tree_bytes(self.hack)
    plan = ps.apply_plan(self.store, "v2", self.hack)
    self.assertEqual(tree_bytes(self.hack), before)
    self.assertEqual(sorted((w["path"], w["kind"]) for w in plan["writes"]),
                     [("hermes-harness/submission.yaml", "env"), ("skills/a.md", "doc")])
    self.assertEqual(plan["env_after"]["TEAM_ENGTOOLS"], "1")
    self.assertEqual(plan["env_after"]["TEAM_SKILLS"], "tools")


class Apply(Base):
  def test_apply_writes_docs_and_env_then_restore(self):
    original = tree_bytes(self.hack)
    new_a = A_MD.replace("line 3\n", "line three\n")
    self.save_edit({"docs": {"skills/a.md": new_a, "skills/new.md": "brand new\n"},
                    "skills_enabled": ["a", "new", "tool-playbook", "working-principles"],
                    "tools": {"calculator": True, "view_image": True}, "engtools": True})
    order = []
    real = ps._write_atomic

    def spy(path, data):
      order.append(os.path.relpath(path, self.tmp).replace(os.sep, "/"))
      return real(path, data)
    with mock.patch.object(ps, "_write_atomic", spy):
      res = ps.apply(self.store, "v2", self.hack, self.backups)
    self.assertEqual(sorted(res["written"]), ["hermes-harness/submission.yaml", "skills/a.md", "skills/new.md"])
    # manifest first, then the copies, then the harness files
    self.assertTrue(order[0].startswith("backups/") and order[0].endswith("/manifest.json"), order)
    first_hack = next(i for i, p in enumerate(order) if p.startswith("hackathon/"))
    self.assertTrue(all(p.startswith("backups/") for p in order[:first_hack]))
    self.assertEqual(len([p for p in order[:first_hack] if not p.endswith("manifest.json")]), 2)  # new.md is new
    self.assertEqual(read(self.doc_path("skills/a.md")), new_a)
    self.assertEqual(read(self.doc_path("skills/new.md")), "brand new\n")
    text = read(self.sub_path())
    old_lines = SUBMISSION.split("\r\n")
    new_lines = text.split("\r\n")
    self.assertNotIn("\n", text.replace("\r\n", ""))  # line endings kept CRLF
    for line in old_lines:
      if "TEAM_SKILLS" in line and line.startswith("  ") or "TEAM_PLUGINS" in line and line.startswith("  "):
        continue
      self.assertIn(line, new_lines)  # comments and unrelated lines unchanged
    self.assertIn('  TEAM_SKILLS: "1"   # one note only', new_lines)  # value changed, trailing comment kept
    self.assertFalse(any(x.startswith("  TEAM_PLUGINS") for x in new_lines))  # every plugin on: removed
    self.assertIn('  TEAM_ENGTOOLS: "1"', new_lines)
    self.assertLess(new_lines.index('  TEAM_ENGTOOLS: "1"'), new_lines.index("other: value"))
    self.assertEqual(ps.parse_env(text)["TEAM_GEMINI_NATIVE"], "1")
    now = ps.read_harness(self.hack)
    self.assertEqual(now["skills_enabled"], ["a", "new", "tool-playbook", "working-principles"])
    self.assertEqual(now["tools"], {"calculator": True, "view_image": True})
    self.assertTrue(now["engtools"])
    # backup
    bdir = res["backup_dir"]
    self.assertTrue(os.path.basename(bdir).endswith("-v2"))
    with open(os.path.join(bdir, "manifest.json"), encoding="utf-8") as f:
      man = json.load(f)
    self.assertEqual({x["path"]: x["existed"] for x in man["files"]},
                     {"skills/a.md": True, "skills/new.md": False, "hermes-harness/submission.yaml": True})
    with open(os.path.join(bdir, "skills", "a.md"), "rb") as f:
      self.assertEqual(f.read(), A_MD.encode())
    # recorded
    applied = ps.list_applied(self.store)
    self.assertEqual([(a["id"], a["backup_dir"]) for a in applied], [("v2", bdir)])
    self.assertEqual(ps.list_versions(self.store)[0]["applied_at"], res["at"])
    self.assertEqual(ps.applied_before(self.store, res["at"]), {"id": "v2", "at": res["at"]})
    self.assertIsNone(ps.applied_before(self.store, "2000-01-01 00:00"))
    # nothing left to apply
    self.assertEqual(ps.apply_plan(self.store, "v2", self.hack)["writes"], [])
    # restore: the folder is byte for byte what it was, the new note removed
    restored = ps.restore_backup(bdir, self.hack)
    self.assertEqual(sorted(restored), ["hermes-harness/submission.yaml", "skills/a.md", "skills/new.md"])
    self.assertEqual(tree_bytes(self.hack), original)

  def test_some_plugins_written_joined(self):
    self.save_edit({"tools": {"calculator": False, "view_image": True}})
    ps.apply(self.store, "v2", self.hack, self.backups)
    self.assertEqual(ps.parse_env(read(self.sub_path()))["TEAM_PLUGINS"], "view_image")
    self.save_edit({"tools": {"calculator": False, "view_image": False}})
    ps.apply(self.store, "v3", self.hack, self.backups)
    self.assertEqual(ps.parse_env(read(self.sub_path()))["TEAM_PLUGINS"], "none")

  def test_some_of_three_plugins_written_colon_joined(self):
    d = os.path.join(self.hack, "hermes-harness", "plugins", "edit_and_run")
    os.makedirs(d)
    with open(os.path.join(d, "plugin.yaml"), "w") as f:
      f.write("name: edit_and_run\n")
    self.save_edit({"tools": {"edit_and_run": True, "calculator": True, "view_image": False}})
    res = ps.apply(self.store, "v2", self.hack, self.backups)
    self.assertEqual(res["written"], ["hermes-harness/submission.yaml"])
    self.assertIn('  TEAM_PLUGINS: "calculator:edit_and_run"', read(self.sub_path()).split("\r\n"))
    now = ps.read_harness(self.hack)
    self.assertEqual(now["env"]["TEAM_PLUGINS"], "calculator:edit_and_run")
    self.assertEqual(now["tools"], {"calculator": True, "edit_and_run": True, "view_image": False})

  def test_non_utf8_note_is_overwritten_and_restored_exactly(self):
    with open(self.doc_path("skills/a.md"), "wb") as f:
      f.write(b"caf\xe9\n")  # Latin-1 byte: read_harness shows it with a replacement character
    original = tree_bytes(self.hack)
    self.save_edit({"docs": {"skills/a.md": "cafe fixed\n"}})
    res = ps.apply(self.store, "v2", self.hack, self.backups)
    self.assertEqual(read(self.doc_path("skills/a.md")), "cafe fixed\n")
    ps.restore_backup(res["backup_dir"], self.hack)
    self.assertEqual(tree_bytes(self.hack), original)

  def test_apply_then_rollback_applies_cleanly(self):
    self.save_edit({"docs": {"skills/a.md": "edited\n"}, "tools": {"calculator": True, "view_image": True}})
    ps.apply(self.store, "v2", self.hack, self.backups)
    ps.rollback(self.store, "v1", "quay về v1")
    plan = ps.apply_plan(self.store, "v3", self.hack)
    self.assertEqual((plan["conflicts"], plan["unsupported"]), ([], []))
    time.sleep(0)  # backup names carry the second; a second apply in the same second gets "-2"
    res = ps.apply(self.store, "v3", self.hack, self.backups)
    self.assertNotEqual(res["backup_dir"], ps.list_applied(self.store)[1]["backup_dir"])
    self.assertEqual(read(self.doc_path("skills/a.md")), A_MD)
    self.assertEqual(ps.read_harness(self.hack)["env"]["TEAM_PLUGINS"], "calculator")
    self.assertEqual(ps.content_hash(ps.read_harness(self.hack)), ps.list_versions(self.store)[-1]["hash"])

  def test_failed_write_puts_backup_back(self):
    original = tree_bytes(self.hack)
    self.save_edit({"docs": {"skills/a.md": "x\n", "skills/tool-playbook.md": "y\n"}, "engtools": True})
    real = ps._write_atomic
    calls = {"n": 0}

    def flaky(path, data):
      if os.path.relpath(path, self.tmp).startswith("hackathon"):
        calls["n"] += 1
        if calls["n"] == 2:
          raise OSError("disk full (simulated)")
      return real(path, data)
    with mock.patch.object(ps, "_write_atomic", flaky):
      with self.assertRaises(OSError):
        ps.apply(self.store, "v2", self.hack, self.backups)
    self.assertEqual(tree_bytes(self.hack), original)
    self.assertEqual(ps.list_applied(self.store), [])

  def test_no_env_block_and_lf_file(self):
    with open(self.sub_path(), "wb") as f:
      f.write(b"name: hermes-harness\nserve: x\n")
    self.save_edit({"engtools": True})
    ps.apply(self.store, "v2", self.hack, self.backups)
    self.assertEqual(read(self.sub_path()), 'name: hermes-harness\nserve: x\nenv:\n  TEAM_ENGTOOLS: "1"\n')

  def test_symlinked_folder_out_of_root_is_refused(self):
    outside = os.path.join(self.tmp, "real-skills")
    shutil.move(os.path.join(self.hack, "skills"), outside)
    try:
      os.symlink(outside, os.path.join(self.hack, "skills"), target_is_directory=True)
    except (OSError, NotImplementedError):
      self.skipTest("this system does not create symlinks")
    self.save_edit({"docs": {"skills/a.md": "x\n"}})
    with self.assertRaises(ValueError):
      ps.apply(self.store, "v2", self.hack, self.backups)
    with open(os.path.join(outside, "a.md"), "rb") as f:
      self.assertEqual(f.read(), A_MD.encode())


class SetEnv(unittest.TestCase):
  def test_set_env_minimal_edit(self):
    text = "a: 1\nenv:\n  X: \"1\"\n  TEAM_SKILLS: tools # c\n\n# tail comment\nb: 2"
    out = ps.set_env(text, {"TEAM_SKILLS": "0", "TEAM_AUDITS": "3", "X": None})
    self.assertEqual(out, "a: 1\nenv:\n  TEAM_SKILLS: \"0\" # c\n  TEAM_AUDITS: \"3\"\n\n# tail comment\nb: 2")
    self.assertEqual(ps.set_env(text, {"TEAM_SKILLS": "tools"}), text)  # same value: untouched
    with self.assertRaises(ValueError):
      ps.set_env("env: {A: 1}\n", {"TEAM_SKILLS": "0"})

  def test_column0_comment_inside_env_block(self):
    text = "env:\n  A: \"1\"\n# comment at column 0\n  TEAM_SKILLS: \"tools\"\n# tail comment\nb: 2\n"
    self.assertEqual(ps.parse_env(text), {"A": "1", "TEAM_SKILLS": "tools"})
    out = ps.set_env(text, {"TEAM_SKILLS": "0", "TEAM_AUDITS": "2"})
    self.assertEqual(out, "env:\n  A: \"1\"\n# comment at column 0\n  TEAM_SKILLS: \"0\"\n  TEAM_AUDITS: \"2\"\n"
                          "# tail comment\nb: 2\n")  # changed in place: no second TEAM_SKILLS key
    # a column-0 comment followed by a top-level key still ends the block
    self.assertEqual(ps.parse_env("env:\n  A: \"1\"\n# c\nb: 2\n  C: \"x\"\n"), {"A": "1"})

  def test_env_block_at_end_without_newline(self):
    out = ps.set_env("env:\n  A: \"1\"", {"TEAM_SKILLS": "1"})
    self.assertEqual(out, "env:\n  A: \"1\"\n  TEAM_SKILLS: \"1\"\n")


if __name__ == "__main__":
  unittest.main()
