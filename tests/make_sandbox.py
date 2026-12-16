#!/usr/bin/env python3
"""Builds a sandbox copy of the parts of the hackathon project that the Skill & Tool page may WRITE, so that saving a
profile, applying it to the harness and rolling back can be tried in the browser without touching the real harness.

  wsl -d Ubuntu-24.04 -u root -- python3 /mnt/d/Local/Projects/Active/run-insights/tests/make_sandbox.py [--reset]

Layout (everything under /tmp/ri-sandbox, nothing else is written):
  hackathon/skills/            copy of hackathon/skills/*.md        (the page may write here)
  hackathon/prompts/           copy of hackathon/prompts/*.md       (the page may write here)
  hackathon/hermes-harness/submission.yaml   copy                   (the page may write its env block)
  hackathon/hermes-harness/plugins  -> symlink to the real plugins folder (listed, never written)
  hackathon/results, hackathon/docs -> symlinks to the real folders (read only)
  profiles/, cache/            empty folders for RI_PROFILES_DIR and RI_CACHE_DIR
Then start a second server on it (the app's launch config run-insights-live-demo does this):
  PORT=8796 API_TRACE_ROOT=/tmp/ri-live HACKATHON_DIR=/tmp/ri-sandbox/hackathon RI_PROFILES_DIR=/tmp/ri-sandbox/profiles \
  RI_CACHE_DIR=/tmp/ri-sandbox/cache RI_AI_PROVIDER=mock python3 server.py
An existing sandbox is kept (so a test can be repeated on what the last one wrote) unless --reset is given.
"""
import os
import shutil
import sys

REAL = os.environ.get("REAL_HACKATHON", "/mnt/d/Local/Projects/Active/hackathon")
BOX = os.environ.get("SANDBOX_DIR", "/tmp/ri-sandbox")


def main():
  if not os.path.isdir(REAL):
    sys.exit(f"no hackathon folder at {REAL}")
  if "--reset" in sys.argv and os.path.isdir(BOX):
    shutil.rmtree(BOX)
  hack = os.path.join(BOX, "hackathon")
  os.makedirs(os.path.join(hack, "hermes-harness"), exist_ok=True)
  for name in ("profiles", "cache"):
    os.makedirs(os.path.join(BOX, name), exist_ok=True)
  for sub in ("results", "docs"):
    link = os.path.join(hack, sub)
    if not os.path.lexists(link):
      os.symlink(os.path.join(REAL, sub), link)
  link = os.path.join(hack, "hermes-harness", "plugins")
  if not os.path.lexists(link):
    os.symlink(os.path.join(REAL, "hermes-harness", "plugins"), link)
  copied = 0
  for sub in ("skills", "prompts"):
    dst = os.path.join(hack, sub)
    if os.path.isdir(dst):
      continue
    os.makedirs(dst)
    for name in sorted(os.listdir(os.path.join(REAL, sub))):
      src = os.path.join(REAL, sub, name)
      if os.path.isfile(src) and name.endswith(".md"):
        shutil.copy2(src, os.path.join(dst, name))
        copied += 1
  dst = os.path.join(hack, "hermes-harness", "submission.yaml")
  if not os.path.exists(dst):
    shutil.copy2(os.path.join(REAL, "hermes-harness", "submission.yaml"), dst)
    copied += 1
  print(f"sandbox: {BOX} ({copied} files copied now; real hackathon untouched)")
  print(f"start: PORT=8796 API_TRACE_ROOT=/tmp/ri-live HACKATHON_DIR={hack} RI_PROFILES_DIR={BOX}/profiles "
        f"RI_CACHE_DIR={BOX}/cache RI_AI_PROVIDER=mock python3 server.py")


if __name__ == "__main__":
  main()
