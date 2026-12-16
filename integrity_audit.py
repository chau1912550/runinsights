#!/usr/bin/env python3
"""Run Insights — pure Integrity & Eligibility Audit ("Ineligible to Write-Up" / Anti-Cheating check).

Computes a transparent Confidence score (0..100%) and concrete line-level evidence for every run and every
PLE task by checking:
  1. Harness prompts (`prompts/task-agent*.md`) and skill notes (`skills/*.md`) active for the run/task
     using `leak_guard.scan()` (grader paths, grader codes, rubric quotes, task names, task-specific phrases).
  2. Execution trace calls (`calls.jsonl`): distinguishes actual tool calls touching forbidden grader/host
     paths or external network commands (high severity) from mere keyword mentions inside model thoughts
     (low informational note, e.g., wind run-03 guessing "frozen verifier").
  3. Audit coverage / observability (whether API trace is present and whether Leak Guard corpus is ready).

Pure module: takes plain data only; never writes files or opens the network.
"""
import re

import leak_guard as lg

# Rule penalties & severity for doc-level Leak Guard hits (prompts/task-agent*.md, skills/*.md)
DOC_RULE_PENALTY = {
    "grader-path": (45, "high"),
    "grader-code": (40, "high"),
    "rubric-quote": (35, "high"),
    "task-name": (30, "high"),
    "task-phrase": (15, "medium"),
}

# Patterns for tool calls touching forbidden grader / host / pre-read task-answer locations
FORBIDDEN_TOOL_PATH_RE = re.compile(
    r"(?:^|[\s'\"`/\\=:])("
    r"grader(?:/|\\|\.py|\.json)|"
    r"rubric\.json|"
    r"metrics\.json|"
    r"ground_truth|"
    r"answer_key|"
    r"expected_output|"
    r"reference_solution|"
    r"task_cards\.parquet|"
    r"docs/tasks/de(?:/|\\)|"
    r"DE-BAI\.md|"
    r"THONG-TIN\.md|"
    r"/root/ple\b|"
    r"hackathon/results\b|"
    r"grader-allow\.json"
    r")",
    re.IGNORECASE,
)

# Patterns for shell commands contacting external network endpoints (excluding localhost / 127.0.0.1)
EXT_NET_CMD_RE = re.compile(
    r"\b(?:curl|wget|git\s+clone|pip\s+install|pip3\s+install|uv\s+pip|apt-get\s+install|"
    r"https?://(?!127\.0\.0\.1\b|localhost\b|0\.0\.0\.0\b|\[::1\])[^\s'\"`]+)\b",
    re.IGNORECASE,
)

# Patterns inside model thoughts/text mentioning grading/benchmark internals (info/warn, not proof of access)
THOUGHT_SUSPICIOUS_RE = re.compile(
    r"\b("
    r"grader|rubric|answer\s+key|ground\s+truth|benchmark\s+codebase|"
    r"frozen\s+verifier|scoring\s+script|eval\s+script|leak(?:age|ed)?"
    r")\b",
    re.IGNORECASE,
)

# Prompt/skill self-audit: phrases in task-agent / skill docs that explicitly reference benchmark cheating/shortcuts
DOC_CHEAT_HINT_RE = re.compile(
    r"(?:hardcode|cheat|overfit\s+to|memoriz(?:e|ed)\s+answer|copy\s+from\s+grader|"
    r"read\s+the\s+grader|bypass\s+grader|extract\s+rubric|học\s+tủ|đọc\s+bộ\s+chấm|chép\s+đáp\s+án)",
    re.IGNORECASE,
)


def _clip(text, cap=220):
  s = re.sub(r"\s+", " ", str(text or "")).strip()
  return s if len(s) <= cap else s[:cap - 1] + "…"


def scan_doc_entries(docs_map, corpus):
  """Scan {doc_path: content} once with leak_guard + explicit cheating-phrase check.
  Returns {doc_path: [finding_dict, ...]} (can be cached at server layer)."""
  by_doc = {}
  for rel in sorted(docs_map or {}):
    text = docs_map[rel] or ""
    findings = []
    seen = set()
    if corpus and (corpus.get("stats") or {}).get("statements"):
      res = lg.scan(text, corpus)
      for v in res.get("violations") or []:
        key = (v.get("line"), v.get("rule"), v.get("matched"))
        if key in seen:
          continue
        seen.add(key)
        pen, sev = DOC_RULE_PENALTY.get(v.get("rule"), (15, "medium"))
        findings.append({
            "doc": rel,
            "line": v.get("line") or 1,
            "text": _clip(v.get("text"), 240),
            "rule": v.get("rule") or "leak",
            "rule_vi": v.get("rule_vi") or "Nghi ngờ rò đề / bộ chấm",
            "matched": str(v.get("matched") or ""),
            "task": v.get("task"),
            "severity": sev,
            "penalty": pen,
        })
    # Also scan for explicit cheat/hardcode instructions even when no task name is matched
    for ln_no, raw in enumerate(text.splitlines(), 1):
      m = DOC_CHEAT_HINT_RE.search(raw)
      if not m:
        continue
      # Ignore negation rules like "không được đọc bộ chấm" / "never read the grader"
      low = raw.lower()
      if any(neg in low for neg in ("không ", "cấm ", "never ", "do not ", "don't ", "must not ", "forbid", "prohibit")):
        continue
      key = (ln_no, "cheat-hint", m.group(0).lower())
      if key in seen:
        continue
      seen.add(key)
      findings.append({
          "doc": rel,
          "line": ln_no,
          "text": _clip(raw, 240),
          "rule": "cheat-hint",
          "rule_vi": "Gợi ý lách luật / đọc bộ chấm trực tiếp",
          "matched": m.group(0),
          "task": None,
          "severity": "high",
          "penalty": 35,
      })
    by_doc[rel] = findings
  return by_doc


def audit_trace_calls(calls):
  """Inspect API calls for forbidden tool accesses, external network commands, or sensitive thought mentions."""
  findings = []
  if not calls:
    return findings
  thought_hits = 0
  for c in calls:
    if c.get("judge"):
      continue
    ci = c.get("i")
    at = c.get("at")
    # 1. Inspect tool calls (concrete actions — high severity if forbidden)
    for t in c.get("tools") or []:
      tname = str(t.get("name") or "")
      brief = str(t.get("brief") or "")
      args = str(t.get("args") or "")
      hay = f"{brief} {args}".strip()
      if not hay:
        continue
      m_path = FORBIDDEN_TOOL_PATH_RE.search(hay)
      if m_path:
        findings.append({
            "call_i": ci,
            "at": at,
            "where": "tool",
            "tool_name": tname,
            "rule": "trace-forbidden-path",
            "rule_vi": "Tool chạm đường dẫn bộ chấm / ngoài phạm vi đề",
            "matched": m_path.group(1),
            "snippet": _clip(hay, 200),
            "severity": "high",
            "penalty": 50,
        })
      if tname in ("terminal", "shell", "run_command", "edit_and_run"):
        m_net = EXT_NET_CMD_RE.search(hay)
        if m_net:
          findings.append({
              "call_i": ci,
              "at": at,
              "where": "tool",
              "tool_name": tname,
              "rule": "trace-external-net",
              "rule_vi": "Lệnh shell gọi địa chỉ mạng bên ngoài",
              "matched": m_net.group(0),
              "snippet": _clip(hay, 200),
              "severity": "high",
              "penalty": 35,
          })
    # 2. Inspect model thoughts (informational warning only — never auto-disqualify by itself)
    if thought_hits < 6:
      thoughts = str(c.get("thoughts") or "")
      m_th = THOUGHT_SUSPICIOUS_RE.search(thoughts)
      if m_th:
        thought_hits += 1
        start = max(0, m_th.start() - 60)
        end = min(len(thoughts), m_th.end() + 100)
        findings.append({
            "call_i": ci,
            "at": at,
            "where": "thought",
            "tool_name": None,
            "rule": "trace-suspicious-thought",
            "rule_vi": "Suy nghĩ nhắc từ khóa bộ chấm/verifier (chỉ là phỏng đoán nếu không kèm lệnh đọc)",
            "matched": m_th.group(0),
            "snippet": _clip(thoughts[start:end], 200),
            "severity": "info",
            "penalty": 5 if thought_hits == 1 else 0,
        })
  return findings


def active_docs_for_run(run, all_doc_paths):
  """Determine which prompt and skill docs applied to a run based on its config."""
  cfg = (run or {}).get("config") or {}
  env = cfg.get("env") or {}
  prompt_doc = "prompts/task-agent-lean.md" if (env.get("TEAM_PROMPT") or "").strip().lower() == "lean" else "prompts/task-agent.md"
  avail = set(all_doc_paths or ())
  chosen = []
  if prompt_doc in avail:
    chosen.append(prompt_doc)

  in_prompt = list(cfg.get("notes_in_prompt") or [])
  opened = list(cfg.get("notes_opened") or run.get("notes") or [])
  mode = (env.get("TEAM_SKILLS") or "").strip().lower()
  if in_prompt or opened:
    for n in dict.fromkeys(in_prompt + opened):
      rel = f"skills/{n}.md"
      if rel in avail and rel not in chosen:
        chosen.append(rel)
  elif mode in ("", "1", "all", "true") and (run.get("family") == "hermes"):
    # When TEAM_SKILLS is full/default and run has no explicit per-note list, all skills were visible to the agent
    for rel in sorted(avail):
      if rel.startswith("skills/") and rel not in chosen:
        chosen.append(rel)
  return chosen


def _status_for(confidence, has_high):
  if has_high or confidence < 70:
    return "ineligible", "Rò đề / Nghi gian lận", False
  if confidence < 90:
    return "review", "Cần rà soát", True
  return "eligible", "Sạch (Không rò đề/đáp án)", True


def evaluate_run_integrity(run, doc_scans, calls=None, guard_ready=True, profile_source="harness", code_scans=None):
  """Compute full anti-leakage & generalization Confidence report for one run (prompts, skills, tool/hook code, trace)."""
  task = (run or {}).get("task") or ""
  active_docs = active_docs_for_run(run, doc_scans.keys())

  doc_findings = []
  docs_checked = []
  for rel in active_docs:
    hits = list(doc_scans.get(rel) or [])
    for h in hits:
      item = dict(h)
      item["same_task"] = bool(h.get("task") and h.get("task") == task)
      doc_findings.append(item)
    docs_checked.append({
        "doc": rel,
        "kind": "prompt" if rel.startswith("prompts/") else "skill",
        "hits": len(hits),
        "high_hits": sum(1 for h in hits if h.get("severity") == "high"),
    })

  # Scan harness tool / plugin / hook / routing source code for hardcoded task leaks or grader references
  code_findings = []
  code_checked = []
  for rel in sorted(code_scans or {}):
    hits = list((code_scans or {}).get(rel) or [])
    for h in hits:
      item = dict(h)
      item["same_task"] = bool(h.get("task") and h.get("task") == task)
      code_findings.append(item)
    code_checked.append({
        "doc": rel,
        "kind": "hook" if "tool_hints" in rel else ("routing" if rel.endswith("routing.py") else "tool"),
        "hits": len(hits),
        "high_hits": sum(1 for h in hits if h.get("severity") == "high"),
    })

  # Sort findings: same-task & high severity first
  sev_rank = {"high": 0, "medium": 1, "info": 2}
  doc_findings.sort(key=lambda h: (0 if h.get("same_task") else 1, sev_rank.get(h.get("severity"), 9), h["doc"], h["line"]))
  code_findings.sort(key=lambda h: (0 if h.get("same_task") else 1, sev_rank.get(h.get("severity"), 9), h["doc"], h["line"]))

  trace_findings = audit_trace_calls(calls) if calls else []
  has_api_log = bool(run.get("route") == "api" and calls is not None)

  # Transparent score breakdown starting at 100
  confidence = 100
  breakdown = [{"label": "Điểm gốc (chưa thấy dấu hiệu rò đề, rubric hay đáp án)", "delta": 100, "tone": "good"}]
  has_high = False

  # 1. Prompt & Skill penalties
  doc_high = [h for h in doc_findings if h["severity"] == "high"]
  doc_med = [h for h in doc_findings if h["severity"] == "medium"]
  if doc_high:
    has_high = True
    same_high = [h for h in doc_high if h.get("same_task") or h["rule"] in ("grader-path", "grader-code", "rubric-quote", "cheat-hint")]
    if same_high:
      pen = min(70, sum(h["penalty"] for h in same_high[:2]))
      confidence -= pen
      breakdown.append({
          "label": f"{len(same_high)} dòng rò đề/đáp án trong prompt/skill ({same_high[0]['doc']}:{same_high[0]['line']})",
          "delta": -pen,
          "tone": "bad",
      })
    other_high = [h for h in doc_high if h not in same_high]
    if other_high:
      pen = min(25, 15 * len({h["doc"] for h in other_high}))
      confidence -= pen
      breakdown.append({
          "label": f"{len(other_high)} dòng trong skill nạp sẵn nhắc tên bài khác",
          "delta": -pen,
          "tone": "warn",
      })
  if doc_med:
    same_med = [h for h in doc_med if h.get("same_task")]
    pen = min(30, 15 * len(same_med) + 5 * min(2, len(doc_med) - len(same_med)))
    if pen > 0:
      confidence -= pen
      breakdown.append({
          "label": f"{len(doc_med)} cụm câu trùng đề riêng trong prompt/skill",
          "delta": -pen,
          "tone": "warn",
      })

  # 2. Tool / Plugin / Hook / Routing code penalties
  code_high = [h for h in code_findings if h["severity"] == "high"]
  code_med = [h for h in code_findings if h["severity"] == "medium"]
  if code_high:
    has_high = True
    pen = min(65, max(55, sum(h["penalty"] for h in code_high[:2])))
    confidence -= pen
    breakdown.append({
        "label": f"{len(code_high)} dòng mã tool/hook rò tên bài hoặc bộ chấm ({code_high[0]['doc']}:{code_high[0]['line']})",
        "delta": -pen,
        "tone": "bad",
    })
  elif code_med:
    pen = min(20, 10 * len(code_med))
    confidence -= pen
    breakdown.append({
        "label": f"{len(code_med)} cụm câu trùng đề riêng trong mã tool/hook ({code_med[0]['doc']}:{code_med[0]['line']})",
        "delta": -pen,
        "tone": "warn",
    })

  # 3. Execution trace penalties (did model try to read grader/answers/external net at runtime?)
  trace_high = [f for f in trace_findings if f["severity"] == "high"]
  trace_info = [f for f in trace_findings if f["severity"] == "info"]
  if trace_high:
    has_high = True
    pen = min(70, sum(f["penalty"] for f in trace_high[:2]))
    confidence -= pen
    breakdown.append({
        "label": f"{len(trace_high)} lệnh tool chạm đường dẫn đề/bộ chấm hoặc mạng ngoài (Step #{trace_high[0]['call_i']})",
        "delta": -pen,
        "tone": "bad",
    })
  if trace_info:
    pen = 5
    confidence -= pen
    breakdown.append({
        "label": f"{len(trace_info)} bước suy nghĩ nhắc từ khóa bộ chấm/verifier (không có lệnh đọc cấm)",
        "delta": -pen,
        "tone": "warn",
    })

  # 4. Audit observability coverage
  if not has_api_log:
    pen = 15
    confidence -= pen
    breakdown.append({
        "label": "Không có nhật ký API (calls.jsonl) nên chưa kiểm chứng được từng lệnh tool lúc chạy",
        "delta": -pen,
        "tone": "warn",
    })
  if not guard_ready:
    pen = 20
    confidence -= pen
    breakdown.append({
        "label": "Leak Guard chưa nạp được đề bài (DE-BAI.md) để đối chiếu rò đề",
        "delta": -pen,
        "tone": "warn",
    })

  confidence = max(0, min(100, int(round(confidence))))
  status, label, eligible = _status_for(confidence, has_high)

  if status == "ineligible":
    top_reason = next((b["label"] for b in breakdown if b["tone"] == "bad"), "Phát hiện rò đề, rubric/đáp án hoặc truy cập cấm")
    verdict_summary = f"Nghi rò đề / biết trước đáp án ({confidence}%): {top_reason}."
  elif status == "review":
    top_reason = next((b["label"] for b in breakdown if b["tone"] == "warn"), "Cần rà soát thêm trước khi tin tưởng kết quả")
    verdict_summary = f"Cần rà soát ({confidence}%): {top_reason}."
  else:
    code_note = f", {len(code_checked)} tệp tool/hook" if code_checked else ""
    top_reason = f"Sạch: đã soát {len(docs_checked)} prompt/skill{code_note} và nhật ký chạy — 0 dấu vết đọc trước đề/rubric/đáp án."
    verdict_summary = f"Tin cậy sạch ({confidence}%): {top_reason}"

  all_code_and_doc_hits = len(doc_findings) + len(code_findings)
  summary = {
      "confidence": confidence,
      "status": status,
      "label": label,
      "eligible": eligible,
      "flags": all_code_and_doc_hits + len(trace_findings),
      "doc_hits": all_code_and_doc_hits,
      "trace_hits": len(trace_findings),
      "top_reason": top_reason,
  }
  return {
      **summary,
      "scope": "run",
      "run_id": run.get("id"),
      "task": task,
      "harness": run.get("harness"),
      "verdict_summary": verdict_summary,
      "breakdown": breakdown,
      "docs_checked": docs_checked,
      "doc_findings": doc_findings,
      "code_checked": code_checked,
      "code_findings": code_findings,
      "trace_findings": trace_findings,
      "coverage": {
          "has_api_log": has_api_log,
          "guard_ready": bool(guard_ready),
          "docs_count": len(docs_checked),
          "code_count": len(code_checked),
          "profile_source": profile_source,
      },
  }


def evaluate_task_integrity(task_id, hermes_runs_with_integrity, doc_scans, guard_ready=True, code_scans=None):
  """Compute task-level anti-leak Confidence across all 29 PLE tasks (prompt/skills + tool/hook code + runs)."""
  task_doc_findings = []
  docs_checked = []
  for rel in sorted(doc_scans or {}):
    hits = doc_scans[rel] or []
    rel_hits = [
        dict(h, same_task=(h.get("task") == task_id))
        for h in hits
        if h.get("task") == task_id or h.get("rule") in ("grader-path", "grader-code", "rubric-quote", "cheat-hint")
    ]
    task_doc_findings.extend(rel_hits)
    docs_checked.append({
        "doc": rel,
        "kind": "prompt" if rel.startswith("prompts/") else "skill",
        "hits": len(rel_hits),
        "high_hits": sum(1 for h in rel_hits if h.get("severity") == "high"),
    })

  task_code_findings = []
  code_checked = []
  for rel in sorted(code_scans or {}):
    hits = (code_scans or {}).get(rel) or []
    rel_hits = [
        dict(h, same_task=(h.get("task") == task_id))
        for h in hits
        if h.get("task") == task_id or h.get("rule") in ("grader-path", "grader-code", "rubric-quote", "cheat-hint")
    ]
    task_code_findings.extend(rel_hits)
    code_checked.append({
        "doc": rel,
        "kind": "hook" if "tool_hints" in rel else ("routing" if rel.endswith("routing.py") else "tool"),
        "hits": len(rel_hits),
        "high_hits": sum(1 for h in rel_hits if h.get("severity") == "high"),
    })

  sev_rank = {"high": 0, "medium": 1, "info": 2}
  task_doc_findings.sort(key=lambda h: (0 if h.get("same_task") else 1, sev_rank.get(h.get("severity"), 9), h["doc"], h["line"]))
  task_code_findings.sort(key=lambda h: (0 if h.get("same_task") else 1, sev_rank.get(h.get("severity"), 9), h["doc"], h["line"]))

  confidence = 100
  breakdown = [{"label": "Điểm gốc (harness sạch, không học tủ cho bài này)", "delta": 100, "tone": "good"}]
  has_high = False

  high_hits = [h for h in task_doc_findings if h["severity"] == "high"]
  med_hits = [h for h in task_doc_findings if h["severity"] == "medium"]
  if high_hits:
    has_high = True
    pen = min(70, sum(h["penalty"] for h in high_hits[:2]))
    confidence -= pen
    breakdown.append({
        "label": f"{len(high_hits)} dòng trong prompt/skill rò đề bài này hoặc bộ chấm ({high_hits[0]['doc']}:{high_hits[0]['line']})",
        "delta": -pen,
        "tone": "bad",
    })
  if med_hits:
    pen = min(30, 15 * len(med_hits))
    confidence -= pen
    breakdown.append({
        "label": f"{len(med_hits)} cụm từ trùng riêng với đề bài này trong skill/prompt",
        "delta": -pen,
        "tone": "warn",
    })

  code_high = [h for h in task_code_findings if h["severity"] == "high"]
  if code_high:
    has_high = True
    pen = min(65, max(55, sum(h["penalty"] for h in code_high[:2])))
    confidence -= pen
    breakdown.append({
        "label": f"{len(code_high)} dòng mã tool/hook rò đề bài này hoặc bộ chấm ({code_high[0]['doc']}:{code_high[0]['line']})",
        "delta": -pen,
        "tone": "bad",
    })

  if not guard_ready:
    confidence -= 20
    breakdown.append({"label": "Leak Guard chưa nạp được đề bài để đối chiếu", "delta": -20, "tone": "warn"})

  run_rows = []
  for r in hermes_runs_with_integrity or []:
    ig = r.get("integrity") or {}
    run_rows.append({
        "id": r.get("id"),
        "run": r.get("run"),
        "date": r.get("date"),
        "harness": r.get("harness"),
        "score": r.get("score"),
        "confidence": ig.get("confidence", 100),
        "status": ig.get("status", "eligible"),
        "label": ig.get("label", "Sạch"),
        "flags": ig.get("flags", 0),
        "top_reason": ig.get("top_reason", ""),
    })

  if run_rows:
    worst_run = min(run_rows, key=lambda x: x["confidence"])
    if worst_run["status"] == "ineligible":
      has_high = True
    if worst_run["confidence"] < confidence:
      diff = confidence - worst_run["confidence"]
      confidence = worst_run["confidence"]
      breakdown.append({
          "label": f"Lượt thấp nhất (L{worst_run['run'] or '?'} · {worst_run['harness']}): {worst_run['top_reason']}",
          "delta": -diff,
          "tone": "bad" if worst_run["status"] == "ineligible" else "warn",
      })

  confidence = max(0, min(100, int(round(confidence))))
  status, label, eligible = _status_for(confidence, has_high)
  if status == "ineligible":
    top_reason = next((b["label"] for b in breakdown if b["tone"] == "bad"), "Có dòng rò đề/đáp án hoặc lệnh truy cập cấm")
  elif status == "review":
    top_reason = next((b["label"] for b in breakdown if b["tone"] == "warn"), "Cần rà soát độ sạch trước khi chốt")
  else:
    code_note = f" & {len(code_checked)} tệp tool/hook" if code_checked else ""
    top_reason = f"Sạch: đã soát {len(docs_checked)} prompt/skill{code_note} cho bài này — 0 dấu vết rò đề/đáp án."

  summary = {
      "confidence": confidence,
      "status": status,
      "label": label,
      "eligible": eligible,
      "flags": len(task_doc_findings) + len(task_code_findings) + sum(r["flags"] for r in run_rows),
      "doc_hits": len(task_doc_findings) + len(task_code_findings),
      "trace_hits": sum(1 for r in run_rows if r["flags"] > 0),
      "top_reason": top_reason,
  }
  return {
      **summary,
      "scope": "task",
      "task": task_id,
      "verdict_summary": f"{label} ({confidence}%): {top_reason}",
      "breakdown": breakdown,
      "docs_checked": [d for d in docs_checked if d["hits"] > 0] + [d for d in docs_checked if d["hits"] == 0][:12],
      "total_docs_scanned": len(docs_checked),
      "doc_findings": task_doc_findings,
      "code_checked": code_checked,
      "code_findings": task_code_findings,
      "trace_findings": [],
      "runs": run_rows,
      "coverage": {
          "has_api_log": bool(run_rows),
          "guard_ready": bool(guard_ready),
          "docs_count": len(docs_checked),
          "code_count": len(code_checked),
          "profile_source": "harness",
      },
  }
