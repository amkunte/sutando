#!/usr/bin/env python3
"""The vault probe must distinguish "fetched" from "committed".

On 2026-09-26 the workspace repo had no `user.email`. Every commit in
`sync-workspace.sh:_commit_local_pre_pull` failed with "unable to auto-detect
email address", the script pushed anyway (a no-op) and printed "pushed to
<branch>". `check_memory_sync` reads `.git/FETCH_HEAD` mtime, and fetching kept
working, so it reported ok for 14.1h while 6 files sat staged and nothing was
backed up.

These cases drive the probe against real throwaway git repos. The false-positive
control matters as much as the detection one: the tree is legitimately dirty
between a write and the next */5 tick, so a probe that warns on any dirt is
noise and would be muted.

Plain style (assertions run at import) so `python3 <file>` executes them.
"""
import importlib.util
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "src"))
spec = importlib.util.spec_from_file_location("hc", REPO / "src" / "health-check.py")
hc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hc)

failures = []


def check(name, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else f" — {detail}"))
    if not cond:
        failures.append(name)


def _repo(email=None, dirty=None, dirty_age_h=0.0):
    """A throwaway git repo with one commit, optionally dirty."""
    d = Path(tempfile.mkdtemp(prefix="vaultprobe-"))
    run = lambda *a: subprocess.run(["git", "-C", str(d), *a],
                                    capture_output=True, text=True)
    run("init", "-q")
    # Seed identity so the SEED commit can be made, then clear it if the case
    # under test is the unset-identity one.
    run("config", "user.email", "seed@example.com")
    run("config", "user.name", "Seed")
    (d / "seed.txt").write_text("seed\n")
    run("add", "-A")
    run("commit", "-qm", "seed")
    if email is None:
        run("config", "--unset", "user.email")
    else:
        run("config", "user.email", email)
    if dirty:
        f = d / dirty
        f.write_text("changed\n")
        if dirty_age_h:
            old = time.time() - dirty_age_h * 3600
            os.utime(f, (old, old))
    return d


def _probe(d):
    orig = hc.WORKSPACE_DIR
    hc.WORKSPACE_DIR = d
    try:
        return hc.check_workspace_vault_commit()
    finally:
        hc.WORKSPACE_DIR = orig


# 1. THE ACTUAL FAILURE: identity unset. Must warn even with a clean tree,
#    because the next write cannot be committed either.
r = _probe(_repo(email=None))
check("unset user.email warns", r["status"] == "warn", r)
check("unset user.email names the remedy", "user.email" in r["detail"], r["detail"])

# 2. Healthy: identity set, tree clean.
r = _probe(_repo(email="a@b.com"))
check("clean tree with identity is ok", r["status"] == "ok", r)

# 3. Detection: dirty far longer than the sync period.
r = _probe(_repo(email="a@b.com", dirty="seed.txt",
                 dirty_age_h=hc.WORKSPACE_DIRTY_WARN_HOURS + 1))
check("long-dirty tree warns", r["status"] == "warn", r)
check("the warn says these are not backed up",
      "NOT backed up" in r["detail"], r["detail"])

# 4. FALSE-POSITIVE CONTROL: dirty just now is the normal window between ticks.
r = _probe(_repo(email="a@b.com", dirty="seed.txt", dirty_age_h=0.0))
check("freshly-dirty tree is ok (no noise between sync ticks)",
      r["status"] == "ok", r)

# 5. A non-git workspace must not warn — plenty of installs never sync.
d = Path(tempfile.mkdtemp(prefix="vaultprobe-nogit-"))
r = _probe(d)
check("non-git workspace is ok", r["status"] == "ok", r)

# 6. The threshold must exceed the */5 sync period, or case 4 is luck.
check("threshold comfortably exceeds the 5-minute sync period",
      hc.WORKSPACE_DIRTY_WARN_HOURS >= 1,
      f"{hc.WORKSPACE_DIRTY_WARN_HOURS}h")

TOTAL = 8
print(f"\nworkspace-vault-commit: {TOTAL - len(failures)}/{TOTAL} passed"
      + (f" — {len(failures)} FAILED" if failures else ""))
sys.exit(1 if failures else 0)
