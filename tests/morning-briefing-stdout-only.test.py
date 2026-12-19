#!/usr/bin/env python3
"""`--stdout-only` must suppress the results/ deliverable, nothing else.

The /morning-briefing skill composes ONE #dailybriefings post and its own doc
says not to write any `results/proactive-*` copy, because both bridges poll that
prefix and deliver it as a second DM. But the script the skill tells you to run
first wrote `results/proactive-morning-<ts>.txt` unconditionally, so the owner
received a short script-only DM alongside the full channel post. Observed
2026-09-25; previously reported as unfixable, which was wrong —
`friction-detector.py:307` already carries exactly this flag for exactly this
reason, and the fix is to mirror it.

Default behaviour is unchanged: without the flag the file is still written.

Plain style (assertions run at import) so `python3 <file>` executes them: CI does
not install pytest, and a pytest-style file reports green having run nothing.
"""
import ast
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "src" / "morning-briefing.py"

failures = []


def check(name, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else f" — {detail}"))
    if not cond:
        failures.append(name)


src = SCRIPT.read_text()
tree = ast.parse(src)

main = next((n for n in tree.body
             if isinstance(n, ast.FunctionDef) and n.name == "main"), None)
check("main() exists", main is not None)

body = ast.dump(main) if main else ""

check("main() reads the --stdout-only flag",
      '--stdout-only' in src and "stdout_only" in body,
      "flag not parsed inside main()")

# The whole point: the deliverable write must be GUARDED, not unconditional.
writes = [n for n in ast.walk(main) if isinstance(n, ast.Call)
          and isinstance(n.func, ast.Attribute) and n.func.attr == "write_text"]
guarded = []
for w in writes:
    # Walk up by re-scanning: a write is guarded if some If in main() contains it
    # and that If tests stdout_only.
    for node in ast.walk(main):
        if not isinstance(node, ast.If):
            continue
        if any(w is c for c in ast.walk(node)) and "stdout_only" in ast.dump(node.test):
            guarded.append(w)
            break

# result_file.write_text is the deliverable; the sentinel write is intentionally
# NOT guarded (the briefing really was generated today either way).
deliverable = [w for w in writes
               if isinstance(w.func.value, ast.Name) and w.func.value.id == "result_file"]
check("the deliverable write exists and is unique",
      len(deliverable) == 1, f"found {len(deliverable)} of {len(writes)} write_text calls")
check("the deliverable write is guarded by stdout_only",
      deliverable and deliverable[0] in guarded,
      "results/proactive-morning-*.txt is written unconditionally — the duplicate DM survives")

# Positive control: the sentinel must NOT be guarded, or --stdout-only would make
# the run repeatable and the briefing could go out twice.
sentinel = [w for w in writes
            if isinstance(w.func.value, ast.Name) and w.func.value.id == "sentinel"]
check("the sentinel write is NOT guarded (control)",
      sentinel and sentinel[0] not in guarded,
      "guarding the sentinel would let the briefing regenerate and double-deliver")

# Default path must be untouched: the flag defaults to absent.
check("flag defaults to off (membership test against sys.argv)",
      '"--stdout-only" in sys.argv' in src,
      "flag must default to off so existing callers are unaffected")

TOTAL = 6
print(f"\nmorning-briefing-stdout-only: {TOTAL - len(failures)}/{TOTAL} passed"
      + (f" — {len(failures)} FAILED" if failures else ""))
sys.exit(1 if failures else 0)
