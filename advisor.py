#!/usr/bin/env python3
"""Run Insights, phase 3: pure advisory core (Tier 1 deterministic rules + Tier 2 sanitized AI advisor).

Everything in Tier 1 takes plain dicts (runs, allowed graders, bottlenecks, deliverables, studio stats) and returns
structured suggestion cards — no disk I/O, no network, no grader folders opened directly. server.py decides which
grader folders may be read (grader-allow.json) and hands the data in.

Tier 2 builds a sanitized summary (task names -> "bài 1", run ids -> "lượt 1", grader paths and codes scrubbed),
runs leak_guard over the exact payload before sending, caches successful answers on disk under RI_CACHE_DIR, and
filters every AI-returned suggestion and patch through leak_guard before it can reach the UI.

Standard library only.
"""
import hashlib
import json
import os
import re
import tempfile
import time
import urllib.error
import urllib.request

import leak_guard as lg

CATEGORIES = ("score", "speed", "knowledge", "output")
SEVERITIES = ("high", "medium", "low")
SEV_RANK = {"high": 0, "medium": 1, "low": 2}
CAT_RANK = {"score": 0, "speed": 1, "knowledge": 2, "output": 3}
ROLE_VI = {
    "design": "bài thiết kế",
    "verification": "bài thẩm tra",
    "mixed": "cả bài thiết kế và thẩm tra",
    "unknown": "chưa phân loại",
}
OFF = {"0", "off", "false", "no"}
PATCH_DOC_RE = re.compile(r"^(skills/[A-Za-z0-9._-]+\.md|prompts/task-agent(?:-lean)?\.md)$")
DEFAULT_EDITABLE_DOCS = ("skills/tool-playbook.md", "skills/working-principles.md", "prompts/task-agent.md",
                         "prompts/task-agent-lean.md")
DEFAULT_MODELS = {"anthropic": "claude-sonnet-4-6", "mock": "mock-advisor-v1", "none": ""}
ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_VERSION = "2023-06-01"
DEFAULT_TIMEOUT = 120

RUN_FOLDER_RE = re.compile(r"\brun-\d+__[A-Za-z0-9._-]+")
LOG_LABEL_RE = re.compile(r"\blog:[A-Za-z0-9._-]+")
PATH_SCRUB_RE = re.compile(r"(?:[A-Za-z]:\\[^\s\"']+|[/-](?:mnt|root|tmp|filesystem|home|var)/[^\s\"']+)")


class AIProviderError(Exception):
  """Raised when the configured AI provider fails or returns an unusable response (maps to HTTP 502)."""


# ---------- formatting helpers ----------
def fmt_num(v, dp=2):
  if not isinstance(v, (int, float)) or isinstance(v, bool):
    return "chưa có"
  s = f"{v:.{dp}f}".rstrip("0").rstrip(".") if dp else str(int(round(v)))
  return s.replace(".", ",")


def fmt_pct(v, dp=0):
  if not isinstance(v, (int, float)) or isinstance(v, bool):
    return "chưa có"
  return f"{fmt_num(v * 100, dp)}%"


def role_of_runs(runs):
  roles = {(r.get("task_kind") or {}).get("role") for r in runs}
  known = {x for x in roles if x in ("design", "verification")}
  if len(known) == 1:
    return next(iter(known))
  if len(known) > 1:
    return "mixed"
  return "unknown"


def scope_of_runs(runs):
  return {
      "tasks": sorted({r["task"] for r in runs if r.get("task")}),
      "harnesses": sorted({r["harness"] for r in runs if r.get("harness")}),
  }


def valid_patch(patch, available_docs=None, corpus=None):
  """Keep a patch only when it targets an editable doc present in the harness and passes leak_guard."""
  if not isinstance(patch, dict):
    return None
  doc = str(patch.get("doc") or "").strip()
  text = str(patch.get("text") or "").strip()
  op = patch.get("op", "append")
  if not doc or not text or op != "append" or not PATCH_DOC_RE.match(doc):
    return None
  if available_docs is not None and doc not in available_docs:
    return None
  if corpus is not None:
    scan = lg.scan(text, corpus)
    if not scan["ok"]:
      return None
  return {"doc": doc, "op": "append", "text": text, "title": str(patch.get("title") or "").strip()}


def pick_doc(candidates, available_docs):
  """First candidate doc that exists in available_docs (or candidates[0] when available_docs is None)."""
  if available_docs is None:
    return candidates[0] if candidates else None
  for c in candidates:
    if c in available_docs:
      return c
  return None


def make_card(cid, category, severity, title, evidence, action, expected_impact, target, runs, role=None,
              patch=None, available_docs=None, corpus=None, source="tier1"):
  p = valid_patch(patch, available_docs=available_docs, corpus=corpus)
  return {
      "id": cid,
      "category": category,
      "severity": severity,
      "title": title,
      "evidence": evidence,
      "action": action,
      "expected_impact": expected_impact,
      "target_skill_or_tool": target,
      "scope": scope_of_runs(runs),
      "role": role or role_of_runs(runs),
      "patch": p,
      "source": source,
  }


def sort_cards(cards):
  return sorted(cards, key=lambda c: (SEV_RANK.get(c.get("severity"), 3),
                                      CAT_RANK.get(c.get("category"), 9),
                                      c.get("id") or ""))


def count_by_category(cards):
  out = {k: 0 for k in CATEGORIES}
  for c in cards:
    k = c.get("category")
    if k in out:
      out[k] += 1
  return out


# ---------- Tier 1: deterministic rules over run data ----------
def _env_of(r):
  cfg = r.get("config") or {}
  return cfg.get("env") if isinstance(cfg.get("env"), dict) else {}


def _skills_enabled_for(r):
  """True when skills/notes were available to open with skill_view in this run (not TEAM_SKILLS=0 and not lean)."""
  env = _env_of(r)
  prompt = str(env.get("TEAM_PROMPT") or "full").strip().lower()
  if prompt == "lean":
    return False
  mode = str(env.get("TEAM_SKILLS") or "").strip().lower()
  if mode in OFF:
    return False
  # If variant string explicitly marks skills off/lean even without config.env
  v = str(r.get("variant") or "").lower()
  if "team_prompt=lean" in v or "team_skills=0" in v or "team_skills=off" in v:
    return False
  return True


def _rule_common_rubric(scope_runs, pool_runs, graders, available_docs, corpus):
  cards = []
  scope_ids = {r["id"] for r in scope_runs}
  by_task = {}
  for r in pool_runs:
    g = graders.get(r["id"])
    if g and g.get("kind") == "rubric" and g.get("items"):
      by_task.setdefault(r["task"], []).append((r, g))

  for task, pairs in sorted(by_task.items()):
    if len(pairs) < 2:
      continue
    if not any(r["id"] in scope_ids for r, _ in pairs):
      continue
    lost_maps = []
    for r, g in pairs:
      lost_maps.append({x["i"]: x for x in g["items"] if (x.get("lost") or 0) > 0})
    common_idx = sorted(set.intersection(*(set(m.keys()) for m in lost_maps))) if lost_maps else []
    if not common_idx:
      continue
    first_g = pairs[0][1]
    by_i = {x["i"]: x for x in first_g["items"]}
    all_pts = round(sum(float(by_i[i].get("w") or 0) for i in common_idx if i in by_i), 2)
    possible = float(first_g.get("possible") or 0)
    if all_pts <= 0:
      continue
    runs_t = [r for r, _ in pairs]
    role = role_of_runs(runs_t)
    share = all_pts / possible if possible > 0 else 0.0
    sev = "high" if share >= 0.15 or len(common_idx) >= 3 else "medium"
    idx_txt = ", ".join(str(i) for i in common_idx[:8]) + ("…" if len(common_idx) > 8 else "")
    harnesses = sorted({r["harness"] for r in runs_t if r.get("harness")})
    ev = [{
        "text": (f"{len(runs_t)} lượt cùng mất {fmt_num(all_pts)}/{fmt_num(possible)} điểm ({fmt_pct(share)}) "
                 f"ở {len(common_idx)} tiêu chí chung (mã {idx_txt}), trên {len(harnesses)} cấu hình harness."),
        "runs": [r["id"] for r in runs_t],
    }]
    if role == "verification":
      action = ("Bổ sung bước đối chiếu đầy đủ trước khi chốt báo cáo thẩm tra: kiểm tra từng yêu cầu đầu bài, "
                "trích dẫn rõ số hiệu tài liệu/bản vẽ và ngày phát hành, ghi rõ giả thiết và kết luận đạt/không đạt.")
      patch_text = (
          "## Tự kiểm trước khi chốt báo cáo thẩm tra\n"
          "- Rà từng yêu cầu của đầu bài thành danh sách mục riêng; mỗi mục phải có kết luận đạt/không đạt kèm số tính.\n"
          "- Ghi rõ số hiệu tài liệu, bản vẽ, tiêu chuẩn và ngày/phiên bản trích dẫn cho mọi thông số đầu vào quan trọng.\n"
          "- Kiểm tra lại sự nhất quán giữa bảng tính, phụ lục và phần kết luận cuối cùng trước khi nộp."
      )
    else:
      action = ("Bổ sung danh sách rà soát chung trước khi nộp: đối chiếu đủ các mục đầu ra bắt buộc, kiểm tra điều "
                "kiện biên và nguồn thông số đầu vào để tránh lặp lại cùng một nhóm thiếu sót qua nhiều lượt.")
      patch_text = (
          "## Tự kiểm đủ mục trước khi nộp\n"
          "- Lập danh sách mọi mục đầu ra và điều kiện kiểm tra bắt buộc từ đầu bài, đánh dấu từng mục sau khi tính xong.\n"
          "- Đối chiếu lại đơn vị, nguồn thông số đầu vào và các giới hạn cho phép giữa bản tính và báo cáo kết luận."
      )
    doc = pick_doc(("prompts/task-agent.md", "skills/working-principles.md"), available_docs)
    patch = {"doc": doc, "op": "append", "text": patch_text, "title": "Bổ sung bước tự kiểm đủ mục trước khi nộp"} if doc else None
    cards.append(make_card(
        cid=f"score-common-rubric:{task}",
        category="score",
        severity=sev,
        title=f"Điểm mất chung lặp lại qua {len(runs_t)} lượt ({ROLE_VI.get(role, role)})",
        evidence=ev,
        action=action,
        expected_impact=f"Có thể thu hồi tới {fmt_num(all_pts)}/{fmt_num(possible)} điểm ({fmt_pct(share)}) đang mất cố định ở mọi lượt.",
        target=doc or "prompts/task-agent.md",
        runs=runs_t,
        role=role,
        patch=patch,
        available_docs=available_docs,
        corpus=corpus,
    ))
  return cards


def _rule_single_rubric(scope_runs, existing_tasks, graders, available_docs, corpus):
  """When looking at a single run whose task has no multi-run common-loss card, still surface heavy rubric losses."""
  if len(scope_runs) != 1:
    return []
  r = scope_runs[0]
  if r["task"] in existing_tasks:
    return []
  g = graders.get(r["id"])
  if not g or g.get("kind") != "rubric" or not g.get("items"):
    return []
  lost_pts = float(g.get("lost_points") or 0)
  possible = float(g.get("possible") or 0)
  share = lost_pts / possible if possible > 0 else 0.0
  if share < 0.20:
    return []
  lost_items = sorted([x for x in g["items"] if (x.get("lost") or 0) > 0], key=lambda x: -float(x.get("lost") or 0))
  sev = "high" if share >= 0.35 else "medium"
  role = role_of_runs([r])
  top_w = ", ".join(f"mục {x['i']} (−{fmt_num(x['lost'])})" for x in lost_items[:4])
  ev = [{
      "text": f"Lượt mất {fmt_num(lost_pts)}/{fmt_num(possible)} điểm ({fmt_pct(share)}) ở {len(lost_items)} tiêu chí; nặng nhất: {top_w}.",
      "runs": [r["id"]],
  }]
  doc = pick_doc(("prompts/task-agent.md", "skills/working-principles.md"), available_docs)
  patch_text = (
      "## Rà đủ bằng chứng và trích dẫn trước khi kết thúc\n"
      "- Đối chiếu từng yêu cầu trong đầu bài với nội dung báo cáo cuối cùng; không bỏ sót chứng cứ hoặc nguồn tài liệu.\n"
      "- Với mọi số liệu quyết định, nêu rõ phương pháp tính, giả thiết và giới hạn so sánh."
  )
  patch = {"doc": doc, "op": "append", "text": patch_text, "title": "Rà đủ yêu cầu và chứng cứ trước khi nộp"} if doc else None
  return [make_card(
      cid=f"score-single-rubric:{r['id']}",
      category="score",
      severity=sev,
      title=f"Mất {fmt_pct(share)} tổng điểm ở {len(lost_items)} tiêu chí",
      evidence=ev,
      action="Đối chiếu từng tiêu chí yêu cầu trước khi chốt báo cáo, bổ sung đầy đủ trích dẫn nguồn tài liệu và kết luận rõ từng mục.",
      expected_impact=f"Giảm phần mất điểm đang chiếm {fmt_num(lost_pts)}/{fmt_num(possible)} điểm.",
      target=doc or "prompts/task-agent.md",
      runs=[r],
      role=role,
      patch=patch,
      available_docs=available_docs,
      corpus=corpus,
  )]


def _rule_common_package(scope_runs, pool_runs, graders, available_docs, corpus):
  cards = []
  scope_ids = {r["id"] for r in scope_runs}
  by_task = {}
  for r in pool_runs:
    g = graders.get(r["id"])
    if g and g.get("kind") == "package" and g.get("scenarios") is not None:
      by_task.setdefault(r["task"], []).append((r, g))

  for task, pairs in sorted(by_task.items()):
    if not any(r["id"] in scope_ids for r, _ in pairs):
      continue
    runs_t = [r for r, _ in pairs]
    fail_sets = [{f"{s['id']}: {f}" for s in g.get("scenarios") or [] for f in s.get("failed") or []}
                 for _, g in pairs]
    common_fails = sorted(set.intersection(*fail_sets)) if len(pairs) >= 2 else []
    zero_gate = [(r, g) for r, g in pairs if g.get("hard_rate") == 0 and (g.get("mean_p") or 0) >= 0.4]
    low_gate = [(r, g) for r, g in pairs if isinstance(g.get("hard_rate"), (int, float)) and g["hard_rate"] < 0.8]
    if not common_fails and not zero_gate and len(low_gate) < 2:
      continue
    ev = []
    if common_fails:
      ev.append({
          "text": f"{len(pairs)} lượt cùng trượt {len(common_fails)} phép kiểm giống nhau trên các kịch bản chấm.",
          "runs": [r["id"] for r in runs_t],
      })
    if zero_gate:
      parts = [f"mean_p {fmt_num(g.get('mean_p'), 3)}, O′ {fmt_num(g.get('objective_raw'), 3)}" for _, g in zero_gate[:3]]
      ev.append({
          "text": (f"{len(zero_gate)} lượt có hard_rate = 0 (mất toàn bộ phần 0,6 × O′): " + "; ".join(parts) + "."),
          "runs": [r["id"] for r, _ in zero_gate],
      })
    elif low_gate:
      hrs = ", ".join(fmt_pct(g["hard_rate"]) for _, g in low_gate[:4])
      ev.append({
          "text": f"{len(low_gate)}/{len(pairs)} lượt có tỉ lệ qua cổng cứng thấp ({hrs}).",
          "runs": [r["id"] for r, _ in low_gate],
      })
    sev = "high" if zero_gate or len(common_fails) >= 2 else "medium"
    role = role_of_runs(runs_t)
    doc = pick_doc(("skills/working-principles.md", "prompts/task-agent.md"), available_docs)
    patch_text = (
        "## Kiểm tra độ nhạy giả thiết và cổng ràng buộc cứng\n"
        "- Trước khi tối ưu hàm mục tiêu, kiểm tra mọi kịch bản tải/điều kiện biên đều đạt 100% ràng buộc cứng có dự trữ an toàn.\n"
        "- Khi đề bài cho phép hai cách diễn giải phân bố tải hoặc mô hình lệch nhau lớn hơn phần dự trữ tới giới hạn, "
        "tính kiểm tra cả hai cách và chọn phương án thiết kế đạt đồng thời cả hai."
    )
    patch = {"doc": doc, "op": "append", "text": patch_text, "title": "Kiểm tra cổng cứng và độ nhạy hai cách hiểu mô hình"} if doc else None
    cards.append(make_card(
        cid=f"score-common-package:{task}",
        category="score",
        severity=sev,
        title=f"Trượt cổng cứng hoặc phép kiểm lặp lại ({len(runs_t)} lượt {ROLE_VI.get(role, role)})",
        evidence=ev,
        action=("Đặt ưu tiên qua toàn bộ ràng buộc cứng trước khi tối ưu chi phí/mục tiêu; khi hai cách hiểu mô hình "
                "lệch nhau lớn hơn phần dự trữ tới giới hạn, tính cả hai và chọn phương án đạt cả hai."),
        expected_impact="Mở khóa phần 0,6 × O′ bị mất khi trượt cổng cứng và giảm sai lệch kiểm định lại.",
        target=doc or "skills/working-principles.md",
        runs=runs_t,
        role=role,
        patch=patch,
        available_docs=available_docs,
        corpus=corpus,
    ))
  return cards


def _rule_role_gap(scope_runs):
  """Detect a single harness performing much better on design tasks than verification tasks (or vice versa)."""
  by_h = {}
  for r in scope_runs:
    if not r.get("counts") or not isinstance(r.get("score"), (int, float)):
      continue
    role = (r.get("task_kind") or {}).get("role")
    if role not in ("design", "verification"):
      continue
    by_h.setdefault(r["harness"], {"design": [], "verification": []})[role].append(r)

  cards = []
  for harness, buckets in sorted(by_h.items()):
    ds, vs = buckets["design"], buckets["verification"]
    if not ds or not vs:
      continue
    md = sum(r["score"] for r in ds) / len(ds)
    mv = sum(r["score"] for r in vs) / len(vs)
    gap = abs(md - mv)
    if gap < 0.15:
      continue
    stronger = "thiết kế" if md > mv else "thẩm tra"
    weaker = "thẩm tra" if md > mv else "thiết kế"
    both = ds + vs
    ev = [{
        "text": (f"Cấu hình {harness} đạt trung bình {fmt_num(md, 3)} ở bài thiết kế (n={len(ds)}) "
                 f"nhưng chỉ đạt {fmt_num(mv, 3)} ở bài thẩm tra (n={len(vs)}), chênh {fmt_num(gap, 3)} điểm."),
        "runs": [r["id"] for r in both],
    }]
    small = len(ds) < 3 or len(vs) < 3
    cards.append(make_card(
        cid=f"score-role-gap:{harness}",
        category="score",
        severity="medium",
        title=f"Cấu hình {harness} lệch điểm rõ giữa bài thiết kế và thẩm tra",
        evidence=ev,
        action=(f"Không chốt một cấu hình biến TEAM_SKILLS duy nhất cho cả hai nhóm bài; kiểm tra riêng cách nạp "
                f"note/tool cho nhóm bài {weaker}" + (" và đo thêm lượt để tách khỏi dao động mẫu nhỏ." if small else ".")),
        expected_impact=f"Thu hẹp khoảng chênh ~{fmt_num(gap, 3)} điểm cho nhóm bài {weaker} mà không làm giảm điểm nhóm {stronger}.",
        target="env:TEAM_SKILLS",
        runs=both,
        role="mixed",
        patch=None,
    ))
  return cards


def _rule_429_and_errors(scope_runs, bottlenecks):
  cards = []
  overwritten = []
  err_runs = []
  for r in scope_runs:
    bn = bottlenecks.get(r["id"])
    if not bn:
      continue
    fo = bn.get("final_overwritten") or {}
    e = bn.get("errors") or {}
    h429 = int(e.get("http_429") or 0)
    hoth = int(e.get("http_other") or 0)
    blk = int(e.get("blocked") or 0)
    if fo.get("flag"):
      overwritten.append((r, fo, h429))
    elif h429 >= 2 or hoth >= 2 or blk >= 1:
      err_runs.append((r, h429, hoth, blk))

  if overwritten:
    ev = []
    for r, fo, h429 in overwritten[:5]:
      extra = f", {h429} lời gọi HTTP 429" if h429 else ""
      ev.append({
          "text": f"Lời kết bị ghi đè bởi thông báo lỗi ({fo.get('reason') or 'dấu hiệu lỗi nhà cung cấp'}{extra}).",
          "runs": [r["id"]],
      })
    runs_o = [r for r, _, _ in overwritten]
    cards.append(make_card(
        cid="speed-429-overwrite",
        category="speed",
        severity="high",
        title=f"Lời kết bị thông báo lỗi API ghi đè ({len(overwritten)} lượt)",
        evidence=ev,
        action=("Trong vòng rà cuối của serve.py, chỉ thay lời kết khi lời gọi mới trả lời hợp lệ; nếu gặp HTTP 429 "
                "hoặc lỗi tạm thời thì giãn nhịp (backoff) và giữ nguyên bản lời kết hoàn chỉnh đã viết trước đó."),
        expected_impact="Ngăn sụt điểm nặng do mất báo cáo cuối khi bài tính đã hoàn tất.",
        target="harness:serve.py",
        runs=runs_o,
        patch=None,
    ))

  if err_runs:
    tot_429 = sum(x[1] for x in err_runs)
    tot_oth = sum(x[2] for x in err_runs)
    tot_blk = sum(x[3] for x in err_runs)
    runs_e = [x[0] for x in err_runs]
    ev = [{
        "text": (f"{len(err_runs)} lượt gặp lỗi gọi model: tổng {tot_429} lần HTTP 429, "
                 f"{tot_oth} lỗi HTTP khác và {tot_blk} lời gọi bị chặn."),
        "runs": [r["id"] for r in runs_e],
    }]
    cards.append(make_card(
        cid="speed-api-errors",
        category="speed",
        severity="medium",
        title=f"Nhiều lời gọi model bị lỗi 429 hoặc bị chặn ({len(err_runs)} lượt)",
        evidence=ev,
        action="Bổ sung cơ chế giãn nhịp theo lỗi 429 và rà nguyên nhân lời gọi bị chặn trong harness/proxy để tránh mất lượt gọi và thời gian chờ.",
        expected_impact="Giảm thời gian chết và nguy cơ đứt mạch suy luận giữa lượt.",
        target="harness:serve.py",
        runs=runs_e,
        patch=None,
    ))
  return cards


def _rule_terminal_streaks(scope_runs, bottlenecks, available_docs, corpus):
  hits = []
  for r in scope_runs:
    bn = bottlenecks.get(r["id"]) or {}
    streaks = [s for s in (bn.get("streaks") or []) if (s.get("count") or 0) >= 4]
    tools = r.get("tools") or {}
    term = int(tools.get("terminal") or 0)
    tot = int(r.get("tool_calls") or 0)
    heavy_term = term >= 20 and tot > 0 and (term / tot) >= 0.5
    if streaks or heavy_term:
      worst = max(streaks, key=lambda s: s["count"]) if streaks else None
      hits.append((r, worst, term, tot))

  if not hits:
    return []
  hits.sort(key=lambda x: (-(x[1]["count"] if x[1] else 0), -x[2]))
  max_streak = max((x[1]["count"] for x in hits if x[1]), default=0)
  sev = "high" if max_streak >= 7 or len(hits) >= 3 else "medium"
  ev = []
  for r, worst, term, tot in hits[:4]:
    parts = []
    if worst:
      parts.append(f"tool {worst['name']} gọi lặp {worst['count']} lần liên tiếp (từ lời gọi #{worst['from_i']} đến #{worst['to_i']})")
    if tot:
      parts.append(f"terminal chiếm {term}/{tot} lần gọi tool ({fmt_pct(term / tot)})")
    ev.append({"text": "; ".join(parts) + ".", "runs": [r["id"]]})
  runs_h = [x[0] for x in hits]
  doc = pick_doc(("skills/tool-playbook.md", "prompts/task-agent.md"), available_docs)
  patch_text = (
      "## Gom lệnh shell để giảm số lượt gọi\n"
      "- Thay vì gọi terminal nhiều lượt liên tiếp cho từng bước nhỏ, viết một script kiểm tra hoặc tính toán gộp "
      "rồi chạy một lần, in ra bảng tóm tắt đủ các giá trị cần đối chiếu.\n"
      "- Ưu tiên dùng tool đọc tệp trực tiếp khi chỉ cần xem nội dung thay vì mở shell."
  )
  patch = {"doc": doc, "op": "append", "text": patch_text, "title": "Gom bước tính vào một script thay vì gọi terminal lặp"} if doc else None
  return [make_card(
      cid="speed-terminal-streak",
      category="speed",
      severity=sev,
      title=f"Gọi lặp liên tiếp một tool nhiều lượt ({len(hits)} lượt chạy)",
      evidence=ev,
      action="Gom các bước thăm dò và tính toán ngắn vào một script chạy một lần có in đủ số kiểm chứng, hạn chế chuỗi gọi terminal rời rạc.",
      expected_impact="Cắt giảm 20–40% số vòng gọi model thừa và giảm tiền tích lũy prompt.",
      target=doc or "skills/tool-playbook.md",
      runs=runs_h,
      patch=patch,
      available_docs=available_docs,
      corpus=corpus,
  )]


def _rule_low_cache(scope_runs, bottlenecks):
  hits = []
  for r in scope_runs:
    if r.get("route") != "api":
      continue
    tok = r.get("tokens") or {}
    prompt = int(tok.get("prompt") or 0)
    cs = r.get("cache_share")
    bn = bottlenecks.get(r["id"]) or {}
    misses = bn.get("cache_misses") or []
    convs = int(r.get("convs") or 0)
    if (prompt >= 50000 and isinstance(cs, (int, float)) and cs < 0.65) or len(misses) >= 2 or convs >= 3:
      hits.append((r, cs, len(misses), convs))
  if not hits:
    return []
  hits.sort(key=lambda x: (x[1] if isinstance(x[1], (int, float)) else 1.0, -x[2]))
  worst_cs = min((x[1] for x in hits if isinstance(x[1], (int, float))), default=1.0)
  high_cost = any((x[0].get("usd") or 0) >= 1.0 and (x[1] or 1.0) < 0.50 for x in hits)
  sev = "high" if high_cost or worst_cs < 0.45 else "medium"
  ev = []
  for r, cs, nm, convs in hits[:4]:
    parts = [f"cache trúng {fmt_pct(cs, 1)}" if isinstance(cs, (int, float)) else "không rõ tỉ lệ cache"]
    if nm:
      parts.append(f"{nm} lần rớt cache")
    if convs >= 2:
      parts.append(f"{convs} vòng hội thoại")
    if isinstance(r.get("usd"), (int, float)):
      parts.append(f"tốn {fmt_num(r['usd'])} USD")
    ev.append({"text": ", ".join(parts) + ".", "runs": [r["id"]]})
  runs_h = [x[0] for x in hits]
  return [make_card(
      cid="speed-low-cache",
      category="speed",
      severity=sev,
      title=f"Tỉ lệ đọc cache thấp hoặc vỡ cache nhiều lần ({len(hits)} lượt)",
      evidence=ev,
      action="Giữ ổn định tiền tố prompt và danh sách tool giữa các lượt gọi, tránh mở nhiều vòng hội thoại mới không cần thiết làm mất prompt cache.",
      expected_impact="Giảm đáng kể chi phí token đầu vào và độ trễ chờ phản hồi đầu tiên.",
      target="harness:serve.py",
      runs=runs_h,
      patch=None,
  )]


def _rule_wait_and_budget(scope_runs, bottlenecks, available_docs, corpus):
  hits = []
  for r in scope_runs:
    if r.get("route") != "api":
      continue
    mins = r.get("minutes") or 0
    m_min = r.get("model_min")
    o_min = (mins - m_min) if isinstance(m_min, (int, float)) else None
    usd, cap = r.get("usd"), r.get("cap")
    near_cap = isinstance(usd, (int, float)) and isinstance(cap, (int, float)) and cap > 0 and (usd / cap) >= 0.85
    high_wait = isinstance(o_min, (int, float)) and mins >= 5 and o_min >= 5.0 and (o_min / mins) >= 0.35
    bn = bottlenecks.get(r["id"]) or {}
    slow = (bn.get("slowest") or [None])[0]
    very_slow = bool(slow and (slow.get("secs") or 0) >= 180)
    if near_cap or high_wait or very_slow:
      hits.append((r, o_min, near_cap, slow))
  if not hits:
    return []
  sev = "high" if any(x[2] for x in hits) else "medium"
  ev = []
  for r, o_min, near_cap, slow in hits[:4]:
    parts = []
    if near_cap:
      parts.append(f"tiêu {fmt_num(r['usd'])}/{fmt_num(r['cap'])} USD ({fmt_pct(r['usd'] / r['cap'])})")
    if isinstance(o_min, (int, float)) and o_min >= 5.0:
      parts.append(f"chờ tool/hệ thống {fmt_num(o_min, 1)} trên {fmt_num(r.get('minutes'), 1)} phút")
    if slow and (slow.get("secs") or 0) >= 180:
      parts.append(f"lời gọi #{slow['i']} mất {fmt_num(slow['secs'], 0)} giây")
    ev.append({"text": "; ".join(parts) + ".", "runs": [r["id"]]})
  runs_h = [x[0] for x in hits]
  doc = pick_doc(("skills/tool-playbook.md", "skills/working-principles.md"), available_docs)
  patch_text = (
      "## Kiểm soát thời gian và ngân sách trước các vòng tính nặng\n"
      "- Chạy thử mô hình hoặc vòng tối ưu ở cỡ nhỏ trước để kiểm đúng công thức và đơn vị rồi mới tăng độ mịn.\n"
      "- Dành quỹ thời gian cuối để kiểm tra đầy đủ tệp nộp và báo cáo thay vì tối ưu quá sâu đến sát hạn."
  )
  patch = {"doc": doc, "op": "append", "text": patch_text, "title": "Chạy thử cỡ nhỏ trước vòng tính nặng để tránh sát trần"} if doc else None
  return [make_card(
      cid="speed-wait-budget",
      category="speed",
      severity=sev,
      title=f"Thời gian chờ cao hoặc tiêu sát trần ngân sách ({len(hits)} lượt)",
      evidence=ev,
      action="Kiểm tra nhanh công thức trên cỡ mẫu nhỏ trước khi chạy mô phỏng/tối ưu nặng và giữ quỹ thời gian cho bước kiểm tra cuối.",
      expected_impact="Tránh cắt ngang trước khi hoàn tất bước kiểm chứng và giảm thời gian chạy tổng.",
      target=doc or "skills/tool-playbook.md",
      runs=runs_h,
      patch=patch,
      available_docs=available_docs,
      corpus=corpus,
  )]


def _rule_skill_view_zero(scope_runs, available_docs, corpus):
  eligible = []
  zero = []
  for r in scope_runs:
    if r.get("notes") is None:
      continue
    if not _skills_enabled_for(r):
      continue
    eligible.append(r)
    if len(r.get("notes") or []) == 0:
      zero.append(r)
  if not zero:
    return []
  # Check if all zero runs are TEAM_SKILLS=tools (which injects tool-playbook in first message without skill_view)
  non_tools_zero = [r for r in zero if str(_env_of(r).get("TEAM_SKILLS") or "").strip().lower() != "tools"]
  if non_tools_zero:
    target_runs = non_tools_zero
    sev = "high" if len(target_runs) >= 2 or len(scope_runs) == 1 else "medium"
    ev = [{
        "text": (f"{len(target_runs)}/{len(eligible)} lượt có bật kho note kỹ thuật nhưng gọi skill_view 0 lần "
                 f"(không mở note ngành nào)."),
        "runs": [r["id"] for r in target_runs],
    }]
    title = f"Model không mở ghi chú kỹ thuật nào (skill_view = 0 ở {len(target_runs)} lượt)"
    action = ("Rút gọn mô tả kích hoạt (trigger) ở đầu prompt và yêu cầu gọi skill_view chọn 1–2 note đúng ngành "
              "ngay sau bước đọc đề, trước khi bắt đầu tính.")
  else:
    target_runs = zero
    sev = "low"
    ev = [{
        "text": (f"{len(target_runs)} lượt chạy chế độ TEAM_SKILLS=tools (chỉ nạp tool-playbook vào lời đầu, "
                 f"không gọi skill_view để mở thêm note ngành)."),
        "runs": [r["id"] for r in target_runs],
    }]
    title = f"Chưa mở thêm note chuyên ngành (TEAM_SKILLS=tools ở {len(target_runs)} lượt)"
    action = "Nếu bài có yêu cầu chuyên ngành phức tạp, cân nhắc thử bật danh mục note kỹ thuật hoặc bổ sung nguyên tắc chung cần thiết."
  doc = pick_doc(("prompts/task-agent.md", "skills/working-principles.md"), available_docs)
  patch_text = (
      "## Chủ động mở ghi chú kỹ thuật đúng ngành sau khi đọc đề\n"
      "- Ngay sau khi tóm tắt yêu cầu đầu bài, rà danh sách kỹ năng hiện có và mở bằng `skill_view` tối đa 1–2 ghi chú "
      "sát nhất với phương pháp tính hoặc quy chuẩn của bài.\n"
      "- Đọc ngắn gọn phần công thức và bẫy thường gặp trước khi viết script tính."
  )
  patch = ({"doc": doc, "op": "append", "text": patch_text, "title": "Nhắc chủ động gọi skill_view đúng ngành sau khi đọc đề"}
           if doc and non_tools_zero else None)
  return [make_card(
      cid="knowledge-skill-view-zero",
      category="knowledge",
      severity=sev,
      title=title,
      evidence=ev,
      action=action,
      expected_impact="Tận dụng kho ghi chú phương pháp đã chuẩn bị, giảm lỗi công thức và thiếu mục.",
      target=doc if non_tools_zero and doc else "env:TEAM_SKILLS",
      runs=target_runs,
      patch=patch,
      available_docs=available_docs,
      corpus=corpus,
  )]


def _rule_calculator_formulas(scope_runs, available_docs, corpus):
  api_runs = [r for r in scope_runs if r.get("route") == "api" and r.get("family") == "hermes" and r.get("calc") is not None]
  if not api_runs:
    return []
  affected = []
  tot_calc = tot_steps = tot_form = tot_term = 0
  for r in api_runs:
    c = int(r.get("calc") or 0)
    f = int(r.get("calc_formula") or 0)
    s = int(r.get("calc_steps") or 0)
    term = int((r.get("tools") or {}).get("terminal") or 0)
    if (c == 0 and term >= 5) or (c > 0 and s > 0 and (f / s) < 0.25) or (c > 0 and s == 0 and f == 0):
      affected.append(r)
      tot_calc += c
      tot_steps += s
      tot_form += f
      tot_term += term
  if not affected:
    return []
  sev = "high" if (tot_form == 0 and len(affected) >= 3) else "medium"
  step_note = f" ({tot_steps} bước, {tot_form} bước dùng công thức thư viện)" if tot_steps else f" ({tot_form} bước dùng công thức thư viện)"
  ev = [{
      "text": (f"{len(affected)}/{len(api_runs)} lượt Hermes gọi calculator {tot_calc} lần{step_note}, "
               f"so với {tot_term} lần gọi terminal."),
      "runs": [r["id"] for r in affected],
  }]
  doc = pick_doc(("skills/tool-playbook.md", "prompts/task-agent.md"), available_docs)
  patch_text = (
      "## Tra cứu công thức thư viện của calculator trước khi viết script tay\n"
      "- Khi cần tính đại lượng kỹ thuật tiêu chuẩn hoặc đổi đơn vị nhiều bước, tra danh mục công thức sẵn có trong "
      "`calculator` trước để dùng tham số chuẩn hóa và kiểm chéo kết quả.\n"
      "- Dùng script tự viết cho phần lặp/tối ưu riêng, sau đó đối chiếu điểm quyết định bằng công thức chuẩn."
  )
  patch = {"doc": doc, "op": "append", "text": patch_text, "title": "Nhắc dùng thư viện công thức của calculator để kiểm chéo"} if doc else None
  return [make_card(
      cid="knowledge-calc-no-formula",
      category="knowledge",
      severity=sev,
      title="Thư viện công thức của calculator hầu như chưa được dùng",
      evidence=ev,
      action="Làm rõ quy trình tra cứu và gọi công thức có sẵn trong `calculator` ở `tool-playbook.md` để giảm sai sót đổi đơn vị và công thức viết tay.",
      expected_impact="Tăng độ tin cậy phép tính trung gian và giảm số lần sửa lỗi script ở terminal.",
      target=doc or "skills/tool-playbook.md",
      runs=affected,
      patch=patch,
      available_docs=available_docs,
      corpus=corpus,
  )]


def _rule_register_and_schema(scope_runs, graders, available_docs, corpus):
  affected = []
  for r in scope_runs:
    g = graders.get(r["id"])
    if not g or g.get("kind") != "package":
      continue
    reg = g.get("register") or {}
    wrong = int(reg.get("wrong_rows") or 0)
    judged = int(reg.get("rows_judged") or 0)
    missing = list(g.get("missing_families") or [])
    rebuilt_bad = g.get("rebuilt_ok") is False
    if wrong > 0 or missing or rebuilt_bad:
      affected.append((r, wrong, judged, len(missing), reg.get("recall_hard"), rebuilt_bad))
  if not affected:
    return []
  sev = "high" if any(x[1] >= 5 or x[3] >= 2 for x in affected) else "medium"
  ev = []
  for r, wrong, judged, n_miss, rec_h, rbad in affected[:4]:
    parts = []
    if wrong:
      parts.append(f"{wrong}/{judged} dòng sổ bị coi là sai" if judged else f"{wrong} dòng sổ bị coi là sai")
    if n_miss:
      parts.append(f"bỏ sót {n_miss} họ ràng buộc")
    if isinstance(rec_h, (int, float)) and rec_h < 1.0:
      parts.append(f"recall họ cứng {fmt_pct(rec_h)}")
    if rbad:
      parts.append("điểm dựng lại lệch với điểm ghi")
    ev.append({"text": "; ".join(parts) + ".", "runs": [r["id"]]})
  runs_a = [x[0] for x in affected]
  doc = pick_doc(("skills/working-principles.md", "skills/tool-playbook.md"), available_docs)
  patch_text = (
      "## Kiểm tra toàn bộ cột và danh mục của sổ ràng buộc trước khi nộp\n"
      "- Quét mọi cột của tệp bảng/sổ ràng buộc (không chỉ cột giá trị số), bảo đảm đúng kiểu dữ liệu và không ghi nhầm "
      "kết quả thiết kế vào cột mô tả hoặc danh sách hạng mục.\n"
      "- Đối chiếu danh sách toàn bộ nhóm/họ ràng buộc xuất hiện trong tính toán với các dòng đã khai báo trong sổ để không bỏ sót."
  )
  patch = {"doc": doc, "op": "append", "text": patch_text, "title": "Soát đủ mọi cột và họ ràng buộc của sổ trước khi nộp"} if doc else None
  return [make_card(
      cid="output-register-schema",
      category="output",
      severity=sev,
      title=f"Sổ ràng buộc có dòng sai định dạng hoặc bỏ sót họ ({len(affected)} lượt)",
      evidence=ev,
      action="Soát mọi cột của sổ ràng buộc trước khi nộp (không chỉ một cột giá trị) và đối chiếu đủ các nhóm ràng buộc đã chạm tới trong bài tính.",
      expected_impact="Tránh mất toàn bộ điểm cổng cứng (0,6 × O′) do lỗi ghi sổ dù tính toán đúng.",
      target=doc or "skills/working-principles.md",
      runs=runs_a,
      patch=patch,
      available_docs=available_docs,
      corpus=corpus,
  )]


def _rule_missing_deliverables(scope_runs, pool_runs, deliverables, available_docs, corpus):
  tasks_with_files = set()
  for r in pool_runs:
    if r.get("deliverables") is True:
      tasks_with_files.add(r["task"])
    dl = deliverables.get(r["id"])
    if dl and (dl.get("total_files") or 0) > 0:
      tasks_with_files.add(r["task"])

  missing = []
  for r in scope_runs:
    if not r.get("folder"):  # uncollected live/log-only run
      continue
    dl = deliverables.get(r["id"])
    has_zero = (dl is not None and (dl.get("total_files") or 0) == 0) or (dl is None and r.get("deliverables") is False)
    if not has_zero:
      continue
    label = (r.get("task_kind") or {}).get("label")
    expects_files = label in ("package", "ifc") or (r["task"] in tasks_with_files)
    if expects_files and (r.get("ok") or r.get("measured") or r.get("status") == "ok"):
      missing.append(r)
  if not missing:
    return []
  ev = [{
      "text": f"{len(missing)} lượt kết thúc nhưng không có tệp nào trong thư mục bài nộp (deliverables = 0) dù dạng bài yêu cầu tệp nộp.",
      "runs": [r["id"] for r in missing],
  }]
  doc = pick_doc(("prompts/task-agent.md", "skills/working-principles.md"), available_docs)
  patch_text = (
      "## Xác nhận tệp bài nộp trước khi trả lời cuối\n"
      "- Liệt kê lại thư mục đầu ra bắt buộc, xác nhận mọi tệp cần nộp đều tồn tại, dung lượng > 0 và đọc lại được đúng định dạng."
  )
  patch = {"doc": doc, "op": "append", "text": patch_text, "title": "Kiểm tra tồn tại và định dạng tệp đầu ra trước khi nộp"} if doc else None
  return [make_card(
      cid="output-missing-deliverables",
      category="output",
      severity="high",
      title=f"Thiếu tệp bài nộp dù lượt đã hoàn tất ({len(missing)} lượt)",
      evidence=ev,
      action="Bổ sung bước liệt kê và xác nhận mọi tệp đầu ra bắt buộc đã được ghi đúng thư mục và không rỗng trước khi trả lời kết thúc.",
      expected_impact="Tránh điểm 0 hoặc trượt toàn bộ kiểm tra tự động do thiếu tệp nộp.",
      target=doc or "prompts/task-agent.md",
      runs=missing,
      patch=patch,
      available_docs=available_docs,
      corpus=corpus,
  )]


def _rule_tool_errors(scope_runs, tool_results_by_run, available_docs, corpus):
  agg = {}
  for r in scope_runs:
    res = tool_results_by_run.get(r["id"]) or {}
    for name, st in res.items():
      seen = int(st.get("seen") or 0)
      errs = int(st.get("errors") or 0)
      if not seen:
        continue
      a = agg.setdefault(name, {"seen": 0, "errors": 0, "runs": []})
      a["seen"] += seen
      a["errors"] += errs
      if errs > 0:
        a["runs"].append(r)

  cards = []
  for name, a in sorted(agg.items(), key=lambda kv: -(kv[1]["errors"] / max(kv[1]["seen"], 1))):
    if a["seen"] < 4:
      continue
    rate = a["errors"] / a["seen"]
    if rate < 0.25:
      continue
    sev = "high" if rate >= 0.45 and a["errors"] >= 4 else "medium"
    ev = [{
        "text": f"Tool {name} trả lỗi {a['errors']}/{a['seen']} lần ({fmt_pct(rate, 1)}) trên {len(a['runs'])} lượt.",
        "runs": [r["id"] for r in a["runs"]],
    }]
    is_playbook = name in ("calculator", "terminal", "read_file", "write_file", "patch", "edit_file")
    doc = pick_doc(("skills/tool-playbook.md",), available_docs) if is_playbook else None
    patch = None
    if doc and name == "calculator":
      patch = {
          "doc": doc, "op": "append", "title": "Kiểm tra tên đơn vị và khóa tham số trước khi gọi calculator",
          "text": (
              "## Giảm lỗi cú pháp và đơn vị khi gọi công cụ tính\n"
              "- Dùng đúng ký hiệu đơn vị chuẩn và kiểm tra tên khóa tham số trước khi gửi chuỗi nhiều bước.\n"
              "- Nếu một bước báo lỗi định dạng, sửa đúng bước đó thay vì lặp lại y nguyên cấu trúc bị lỗi."
          ),
      }
    cards.append(make_card(
        cid=f"output-tool-errors:{name}",
        category="output",
        severity=sev,
        title=f"Tool {name} có tỉ lệ lỗi cao ({fmt_pct(rate, 0)})",
        evidence=ev,
        action=(f"Rà lại hướng dẫn cú pháp, kiểu tham số và đơn vị của tool `{name}` trong `tool-playbook.md` "
                "hoặc kiểm tra thông báo lỗi trả về của tool để model tự sửa ngay lần đầu."),
        expected_impact=f"Giảm {a['errors']} lần gọi tool thất bại và tiết kiệm lượt sửa lặp.",
        target=doc or f"tool:{name}",
        runs=a["runs"],
        patch=patch,
        available_docs=available_docs,
        corpus=corpus,
    ))
    if len(cards) >= 3:
      break
  return cards


def analyze(runs, graders=None, bottlenecks=None, deliverables=None, tool_results=None,
            task_runs=None, available_docs=None, corpus=None):
  """Run all Tier 1 deterministic rules and return sorted cards + category counts."""
  runs = list(runs or [])
  pool = list(task_runs) if task_runs is not None else runs
  graders = graders or {}
  bottlenecks = bottlenecks or {}
  deliverables = deliverables or {}
  tool_results = tool_results or {}
  docs = set(available_docs) if available_docs is not None else set(DEFAULT_EDITABLE_DOCS)

  cards = []
  common_rubric = _rule_common_rubric(runs, pool, graders, docs, corpus)
  cards.extend(common_rubric)
  existing_rubric_tasks = {c["id"].split(":", 1)[1] for c in common_rubric if ":" in c["id"]}
  cards.extend(_rule_single_rubric(runs, existing_rubric_tasks, graders, docs, corpus))
  cards.extend(_rule_common_package(runs, pool, graders, docs, corpus))
  cards.extend(_rule_role_gap(runs))
  cards.extend(_rule_429_and_errors(runs, bottlenecks))
  cards.extend(_rule_terminal_streaks(runs, bottlenecks, docs, corpus))
  cards.extend(_rule_low_cache(runs, bottlenecks))
  cards.extend(_rule_wait_and_budget(runs, bottlenecks, docs, corpus))
  cards.extend(_rule_skill_view_zero(runs, docs, corpus))
  cards.extend(_rule_calculator_formulas(runs, docs, corpus))
  cards.extend(_rule_register_and_schema(runs, graders, docs, corpus))
  cards.extend(_rule_missing_deliverables(runs, pool, deliverables, docs, corpus))
  cards.extend(_rule_tool_errors(runs, tool_results, docs, corpus))

  cards = sort_cards(cards)
  return {"cards": cards, "counts": count_by_category(cards)}


# ---------- Tier 2: config, sanitizer, cache, provider, Leak Guard ----------
def ai_config(env=None):
  """Current Tier 2 provider status from environment variables (never leaks the API key)."""
  e = os.environ if env is None else env
  provider = str(e.get("RI_AI_PROVIDER") or "none").strip().lower() or "none"
  model = str(e.get("RI_AI_MODEL") or DEFAULT_MODELS.get(provider, "")).strip()
  if provider == "none":
    return {
        "configured": False, "provider": "none", "model": "",
        "reason": "Máy chủ chưa cấu hình nhà cung cấp AI (đặt RI_AI_PROVIDER=anthropic kèm ANTHROPIC_API_KEY, hoặc RI_AI_PROVIDER=mock để thử không gọi mạng).",
    }
  if provider == "mock":
    return {"configured": True, "provider": "mock", "model": model or DEFAULT_MODELS["mock"], "reason": ""}
  if provider == "anthropic":
    key = str(e.get("ANTHROPIC_API_KEY") or e.get("RI_AI_API_KEY") or "").strip()
    if not key:
      return {
          "configured": False, "provider": "anthropic", "model": model or DEFAULT_MODELS["anthropic"],
          "reason": "Đã đặt RI_AI_PROVIDER=anthropic nhưng thiếu ANTHROPIC_API_KEY (hoặc RI_AI_API_KEY).",
      }
    return {"configured": True, "provider": "anthropic", "model": model or DEFAULT_MODELS["anthropic"], "reason": ""}
  return {
      "configured": False, "provider": provider, "model": model,
      "reason": f"Nhà cung cấp RI_AI_PROVIDER={provider!r} chưa được hỗ trợ (chọn 'anthropic', 'mock' hoặc 'none').",
  }


def _scrub_text(text, task_map, run_map, corpus=None):
  """Replace task names, run ids/folders, filesystem/grader paths and grader codes with anonymous labels."""
  s = str(text or "")
  # 1. Replace exact run ids first (longer strings first)
  for rid in sorted(run_map, key=len, reverse=True):
    if rid in s:
      s = s.replace(rid, run_map[rid])
  # 2. Replace task names (exact and separator variants)
  for task in sorted(task_map, key=len, reverse=True):
    pat = re.compile(r"(?<![A-Za-z0-9])" + re.escape(task).replace(r"\-", r"[-_]+").replace(r"\_", r"[-_]+") + r"(?![A-Za-z0-9])", re.I)
    s = pat.sub(task_map[task], s)
  # 3. Replace any corpus extra task names (e.g. /filesystem folder names)
  if corpus and corpus.get("name_re"):
    s = corpus["name_re"].sub("[tên bài]", s)
  # 4. Replace remaining run folder / log labels and filesystem paths
  s = RUN_FOLDER_RE.sub("[thư mục lượt]", s)
  s = LOG_LABEL_RE.sub("[nhật ký]", s)
  s = PATH_SCRUB_RE.sub("[đường dẫn]", s)
  # 5. Scrub grader paths and grader codes
  s = lg.GRADER_PATH.sub("[tệp hệ thống]", s)
  if corpus:
    plain = corpus.get("plain_codes") or {}
    if plain:
      s = lg.CODE_TOKEN.sub(lambda m: "[mã kiểm]" if m.group(0) in plain else m.group(0), s)
    odd_re = corpus.get("odd_code_re")
    if odd_re:
      s = odd_re.sub("[mã kiểm]", s)
  return s


def sanitize_payload(cards, runs, editable_docs=None, corpus=None):
  """Build the anonymized JSON summary sent to Tier 2 AI, plus its Leak Guard scan."""
  tasks = sorted({r["task"] for r in (runs or []) if r.get("task")}
                 | {t for c in (cards or []) for t in (c.get("scope") or {}).get("tasks") or []})
  run_ids = sorted({r["id"] for r in (runs or []) if r.get("id")}
                   | {rid for c in (cards or []) for e in (c.get("evidence") or []) for rid in (e.get("runs") or [])})
  task_map = {t: f"bài {i + 1}" for i, t in enumerate(tasks)}
  run_map = {rid: f"lượt {i + 1}" for i, rid in enumerate(run_ids)}

  role_counts = {"design": 0, "verification": 0, "unknown": 0}
  for r in runs or []:
    role = (r.get("task_kind") or {}).get("role") or "unknown"
    role_counts[role if role in role_counts else "unknown"] += 1

  docs = sorted(d for d in (editable_docs if editable_docs is not None else DEFAULT_EDITABLE_DOCS) if PATCH_DOC_RE.match(d))
  findings = []
  for c in cards or []:
    cid = _scrub_text(c.get("id") or "", task_map, run_map, corpus)
    ev = []
    for e in c.get("evidence") or []:
      ev.append({
          "text": _scrub_text(e.get("text") or "", task_map, run_map, corpus),
          "runs": [run_map.get(rid, "lượt khác") for rid in (e.get("runs") or [])],
      })
    findings.append({
        "id": cid,
        "category": c.get("category"),
        "severity": c.get("severity"),
        "role": c.get("role") or "unknown",
        "target": c.get("target_skill_or_tool") or "",
        "title": _scrub_text(c.get("title") or "", task_map, run_map, corpus),
        "evidence": ev,
        "action": _scrub_text(c.get("action") or "", task_map, run_map, corpus),
        "expected_impact": _scrub_text(c.get("expected_impact") or "", task_map, run_map, corpus),
    })

  payload = {
      "schema_version": 1,
      "summary": {
          "runs_count": len(runs or []),
          "tasks_count": len(task_map),
          "roles": role_counts,
          "harnesses": sorted({r["harness"] for r in (runs or []) if r.get("harness")}),
          "editable_docs": docs,
      },
      "tier1_findings": findings,
  }
  serialized = json.dumps(payload, ensure_ascii=False, indent=2)
  leak = lg.scan(serialized, corpus or lg.build_corpus({}, [], []))
  return payload, leak


def cache_key_for(payload, provider, model):
  blob = json.dumps({"v": 1, "provider": provider, "model": model, "payload": payload},
                    sort_keys=True, ensure_ascii=False)
  return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def cache_path(cache_dir, key):
  if not re.match(r"^[0-9a-f]{64}$", str(key or "")):
    raise ValueError("invalid cache key")
  return os.path.join(cache_dir, f"{key}.json")


def read_cache(cache_dir, key):
  if not cache_dir:
    return None
  try:
    with open(cache_path(cache_dir, key), encoding="utf-8") as f:
      data = json.load(f)
    return data if isinstance(data, dict) else None
  except (OSError, ValueError):
    return None


def write_cache(cache_dir, key, data):
  if not cache_dir:
    return
  os.makedirs(cache_dir, exist_ok=True)
  target = cache_path(cache_dir, key)
  fd, tmp = tempfile.mkstemp(prefix=".sug-", suffix=".tmp", dir=cache_dir)
  try:
    with os.fdopen(fd, "w", encoding="utf-8") as f:
      json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, target)
  finally:
    if os.path.exists(tmp):
      try:
        os.unlink(tmp)
      except OSError:
        pass


def filter_ai_suggestions(raw_items, corpus, editable_docs=None):
  """Validate every AI suggestion and pass both its prose and patch through Leak Guard."""
  docs = set(editable_docs) if editable_docs is not None else set(DEFAULT_EDITABLE_DOCS)
  clean_corpus = corpus or lg.build_corpus({}, [], [])
  accepted, rejected = [], []

  for idx, item in enumerate(raw_items if isinstance(raw_items, list) else []):
    if not isinstance(item, dict):
      continue
    title = str(item.get("title") or "").strip()
    action = str(item.get("action") or "").strip()
    if not title or not action:
      continue
    cat = str(item.get("category") or "").strip().lower()
    if cat not in CATEGORIES:
      cat = "score"
    sev = str(item.get("severity") or "medium").strip().lower()
    if sev not in SEVERITIES:
      sev = "medium"
    rationale = str(item.get("rationale") or "").strip()
    impact = str(item.get("expected_impact") or "").strip()
    target = str(item.get("target_skill_or_tool") or item.get("target") or "").strip()
    role = str(item.get("role") or "unknown").strip().lower()
    if role not in ("design", "verification", "mixed", "unknown"):
      role = "unknown"

    # Scan prose fields first
    prose_blob = "\n".join(x for x in (title, action, rationale, impact) if x)
    prose_scan = lg.scan(prose_blob, clean_corpus)
    if not prose_scan["ok"]:
      rejected.append({"title": title, "doc": None, "leak": prose_scan})
      continue

    patch_in = item.get("patch")
    patch_out = None
    if patch_in is not None:
      if not isinstance(patch_in, dict):
        rejected.append({"title": title, "doc": None, "leak": {"ok": False, "violations": [], "error": "Bản vá không phải object JSON."}})
        continue
      pdoc = str(patch_in.get("doc") or "").strip()
      ptext = str(patch_in.get("text") or "").strip()
      pop = patch_in.get("op", "append")
      if not PATCH_DOC_RE.match(pdoc) or pdoc not in docs or pop != "append" or not ptext:
        rejected.append({
            "title": title, "doc": pdoc or None,
            "leak": {"ok": False, "violations": [], "error": f"Tệp bản vá {pdoc or '(trống)'} không nằm trong danh sách sửa được hoặc kiểu vá không hợp lệ."},
        })
        continue
      pscan = lg.scan(ptext, clean_corpus)
      if not pscan["ok"]:
        rejected.append({"title": title, "doc": pdoc, "leak": pscan})
        continue
      patch_out = {"doc": pdoc, "op": "append", "text": ptext, "title": str(patch_in.get("title") or title).strip()}
      if not target:
        target = pdoc

    ev = []
    for e in item.get("evidence") or []:
      if isinstance(e, dict) and str(e.get("text") or "").strip():
        et = str(e["text"]).strip()
        if lg.scan(et, clean_corpus)["ok"]:
          ev.append({"text": et, "runs": []})

    accepted.append({
        "id": str(item.get("id") or f"ai-{idx + 1}"),
        "category": cat,
        "severity": sev,
        "title": title,
        "evidence": ev,
        "rationale": rationale,
        "action": action,
        "expected_impact": impact,
        "target_skill_or_tool": target,
        "scope": {"tasks": [], "harnesses": []},
        "role": role,
        "patch": patch_out,
        "source": "ai",
    })

  return sort_cards(accepted), rejected


def _mock_synthesize(payload):
  """Offline deterministic Tier 2 synthesis for testing and local preview without API calls."""
  findings = payload.get("tier1_findings") or []
  docs = payload.get("summary", {}).get("editable_docs") or list(DEFAULT_EDITABLE_DOCS)
  prompt_doc = next((d for d in ("prompts/task-agent.md", "skills/working-principles.md") if d in docs), docs[0] if docs else None)
  tool_doc = next((d for d in ("skills/tool-playbook.md", "skills/working-principles.md") if d in docs), docs[0] if docs else None)

  cats = {f.get("category") for f in findings}
  out = []
  if "score" in cats or "output" in cats:
    out.append({
        "id": "ai-mock-checklist",
        "category": "score",
        "severity": "high",
        "title": "Chuẩn hóa cổng tự kiểm cuối lượt trước khi nộp bài",
        "rationale": "Tổng hợp từ các phát hiện mất điểm và lỗi cấu trúc bài nộp ở Tầng 1: thiếu đối chiếu từng mục đầu bài và kiểm tra định dạng bảng kết quả.",
        "action": "Thêm một bước tự kiểm cố định ở cuối quy trình để rà đủ yêu cầu đầu bài, nguồn tài liệu trích dẫn và định dạng tệp nộp.",
        "expected_impact": "Giảm lỗi bỏ sót mục chấm và tránh trượt cổng cứng do sai định dạng đầu ra.",
        "target_skill_or_tool": prompt_doc or "prompts/task-agent.md",
        "role": "mixed",
        "patch": ({
            "doc": prompt_doc, "op": "append", "title": "Thêm cổng tự kiểm cuối lượt",
            "text": (
                "## Cổng tự kiểm cuối lượt (AI đề xuất)\n"
                "- Rà soát từng yêu cầu đầu bài và xác nhận mỗi mục đã có số liệu, nguồn trích dẫn và kết luận rõ ràng.\n"
                "- Kiểm tra toàn bộ tệp đầu ra tồn tại, đúng cột/đơn vị và nhất quán với bản tóm tắt cuối."
            ),
        } if prompt_doc else None),
    })
  if "speed" in cats or "knowledge" in cats:
    out.append({
        "id": "ai-mock-workflow",
        "category": "speed" if "speed" in cats else "knowledge",
        "severity": "medium",
        "title": "Tối ưu nhịp nạp ghi chú kỹ thuật và gom bước tính toán",
        "rationale": "Tổng hợp từ Tầng 1 về việc bỏ qua ghi chú kỹ thuật hoặc gọi lặp shell nhiều lần liên tiếp.",
        "action": "Mở nhanh tối đa hai ghi chú sát phương pháp ngay sau khi đọc đề, ưu tiên dùng công thức thư viện và gom các phép kiểm ngắn vào một script chạy một lần.",
        "expected_impact": "Giảm số vòng gọi model thừa và giữ ổn định tỉ lệ trúng cache.",
        "target_skill_or_tool": tool_doc or "skills/tool-playbook.md",
        "role": "mixed",
        "patch": ({
            "doc": tool_doc, "op": "append", "title": "Gom bước tính và tra công thức trước khi viết script",
            "text": (
                "## Tối ưu nhịp gọi công cụ (AI đề xuất)\n"
                "- Tra cứu nhanh ghi chú phương pháp và công thức thư viện sẵn có trước khi tự viết mã tính lặp.\n"
                "- Gom các lệnh kiểm tra độc lập vào một script tổng hợp thay vì chạy nhiều lượt nhỏ liên tiếp."
            ),
        } if tool_doc else None),
    })
  if not out:
    out.append({
        "id": "ai-mock-general",
        "category": "knowledge",
        "severity": "low",
        "title": "Giữ ổn định cấu trúc quy trình đọc đề và tự kiểm",
        "rationale": "Tầng 1 chưa phát hiện lỗi vượt ngưỡng trong phạm vi đang chọn.",
        "action": "Tiếp tục đo thêm lượt ở cùng cấu hình trước khi thay đổi prompt hoặc ghi chú.",
        "expected_impact": "Tránh chỉnh quá tay dựa trên cỡ mẫu nhỏ.",
        "target_skill_or_tool": prompt_doc or "prompts/task-agent.md",
        "role": "unknown",
        "patch": None,
    })
  in_tok = max(100, len(json.dumps(payload, ensure_ascii=False)) // 4)
  out_tok = max(80, len(json.dumps(out, ensure_ascii=False)) // 4)
  return {"suggestions": out, "usage": {"input_tokens": in_tok, "output_tokens": out_tok}}


AI_SYSTEM_PROMPT = (
    "Bạn là kỹ sư tối ưu AI agent harness cho các bài toán kỹ thuật. "
    "Bạn nhận một bản tóm tắt JSON ĐÃ ẨN DANH các phát hiện Tầng 1. "
    "Hãy đề xuất 2 đến 4 cải tiến TỔNG QUÁT cho skill, prompt hoặc quy trình dùng tool bằng tiếng Việt.\n"
    "LUẬT BẮT BUỘC:\n"
    "- TUYỆT ĐỐI KHÔNG nhắc tên bài cụ thể, mã kịch bản, đường dẫn grader/tests/artifacts hay câu chữ riêng của một đề.\n"
    "- Mỗi bản vá (patch) chỉ được phép dùng op='append' vào một tệp có trong summary.editable_docs, hoặc đặt patch=null.\n"
    "- Trả về DUY NHẤT một JSON object hợp lệ theo mẫu:\n"
    "{\"suggestions\": [{\"id\": \"...\", \"category\": \"score|speed|knowledge|output\", "
    "\"severity\": \"high|medium|low\", \"title\": \"...\", \"rationale\": \"...\", \"action\": \"...\", "
    "\"expected_impact\": \"...\", \"target_skill_or_tool\": \"...\", \"role\": \"design|verification|mixed|unknown\", "
    "\"patch\": null | {\"doc\": \"skills/...md\", \"op\": \"append\", \"title\": \"...\", \"text\": \"...\"}}]}"
)


def _extract_json_object(text):
  """Extract the top-level JSON object from model text (handles ```json fences)."""
  s = str(text or "").strip()
  m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", s, re.S)
  if m:
    s = m.group(1)
  else:
    a, b = s.find("{"), s.rfind("}")
    if a >= 0 and b > a:
      s = s[a:b + 1]
  obj = json.loads(s)
  if not isinstance(obj, dict):
    raise ValueError("model output is not a JSON object")
  return obj


def _anthropic_call(model, payload, env, transport=None):
  key = str(env.get("ANTHROPIC_API_KEY") or env.get("RI_AI_API_KEY") or "").strip()
  if not key:
    raise AIProviderError("Thiếu khóa API Anthropic.")
  url = str(env.get("RI_AI_URL") or ANTHROPIC_URL).strip()
  try:
    timeout = float(env.get("RI_AI_TIMEOUT") or DEFAULT_TIMEOUT)
  except ValueError:
    timeout = float(DEFAULT_TIMEOUT)
  req_body = {
      "model": model,
      "max_tokens": 2048,
      "temperature": 0.2,
      "system": AI_SYSTEM_PROMPT,
      "messages": [{"role": "user", "content": json.dumps(payload, ensure_ascii=False)}],
  }
  headers = {
      "x-api-key": key,
      "anthropic-version": ANTHROPIC_VERSION,
      "content-type": "application/json",
  }
  if transport is not None:
    raw = transport(url, headers, req_body, timeout)
  else:
    req = urllib.request.Request(url, data=json.dumps(req_body).encode("utf-8"), headers=headers, method="POST")
    try:
      with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
      detail = ""
      try:
        detail = e.read().decode("utf-8", "replace")[:300]
      except OSError:
        pass
      raise AIProviderError(f"Anthropic trả HTTP {e.code}: {detail or e.reason}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
      raise AIProviderError(f"Không nối được Anthropic: {e}") from None
    except ValueError as e:
      raise AIProviderError(f"Phản hồi Anthropic không phải JSON: {e}") from None

  blocks = raw.get("content") if isinstance(raw, dict) else None
  text = "".join(b.get("text", "") for b in (blocks or []) if isinstance(b, dict) and b.get("type") == "text")
  if not text:
    raise AIProviderError("Model không trả nội dung văn bản nào.")
  try:
    parsed = _extract_json_object(text)
  except ValueError as e:
    raise AIProviderError(f"Model không trả đúng JSON gợi ý: {e}") from None
  usage = raw.get("usage") if isinstance(raw.get("usage"), dict) else {}
  return {
      "suggestions": parsed.get("suggestions") if isinstance(parsed.get("suggestions"), list) else [],
      "usage": {"input_tokens": usage.get("input_tokens"), "output_tokens": usage.get("output_tokens")},
  }


def run_tier2(payload, leak, corpus, editable_docs=None, cache_dir=None, force=False, env=None, transport=None):
  """Execute Tier 2 AI analysis (or return cached result), enforcing Leak Guard before AND after."""
  cfg = ai_config(env)
  if not cfg["configured"]:
    return {"status": 503, "body": {"error": cfg["reason"], "ai": cfg}}
  if not leak.get("ok"):
    return {"status": 400, "body": {"error": "Leak Guard chặn dữ liệu gửi lên model; chưa gọi AI.", "leak": leak}}

  provider, model = cfg["provider"], cfg["model"]
  key = cache_key_for(payload, provider, model)
  if not force and cache_dir:
    hit = read_cache(cache_dir, key)
    if hit and isinstance(hit.get("suggestions"), list):
      # Re-scan cached output against the current corpus so newly added statements/graders are always respected
      acc, rej = filter_ai_suggestions(hit["suggestions"], corpus, editable_docs=editable_docs)
      all_rej = list(hit.get("rejected") or []) + rej
      return {
          "status": 200,
          "body": {
              "cached": True, "cache_key": key, "provider": hit.get("provider") or provider,
              "model": hit.get("model") or model, "created": hit.get("created") or "",
              "usage": hit.get("usage") or {}, "suggestions": acc, "rejected": all_rej,
          },
      }

  try:
    if provider == "mock":
      raw = _mock_synthesize(payload)
    elif provider == "anthropic":
      raw = _anthropic_call(model, payload, os.environ if env is None else env, transport=transport)
    else:
      raise AIProviderError(f"Nhà cung cấp {provider!r} chưa được hỗ trợ.")
  except AIProviderError as e:
    return {"status": 502, "body": {"error": str(e)}}

  acc, rej = filter_ai_suggestions(raw.get("suggestions") or [], corpus, editable_docs=editable_docs)
  result = {
      "cached": False,
      "cache_key": key,
      "provider": provider,
      "model": model,
      "created": time.strftime("%Y-%m-%d %H:%M:%S"),
      "usage": raw.get("usage") or {},
      "suggestions": acc,
      "rejected": rej,
  }
  if cache_dir:
    write_cache(cache_dir, key, result)
  return {"status": 200, "body": result}
