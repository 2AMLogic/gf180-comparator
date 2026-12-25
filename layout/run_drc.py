#!/usr/bin/env python3
"""Reproduce the dated item-3 report on the delivered layout/comparator.gds.

`python3 layout/run_drc.py` writes the 0.10.10 report even on violations
(exit 3). Preserve the 0.5.0 report as history. Candidate generation uses
the same invocation with its own GDS and report paths.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys

from layout_common import DECK, GDS, HERE, REPO_ROOT, TOP, require_layout_tools

OUTDIR = os.path.join(HERE, "drc")
REPORT = os.path.join(OUTDIR, "comparator.2026-12-25.drc.json")


def run_drc(path: str = GDS) -> tuple[dict, int]:
    """Run `klt drc` on `path` against this block's deck/top cell and return
    `(report, klt_exit_code)`.

    This is the single source of truth for the `klt drc` invocation --
    `layout/route_nets.py`'s inline post-routing sanity re-check calls it too
    (issue #42), so the deck, the top cell, and the exit-code contract below
    only ever have to change in one place. Pure invocation: writing the
    committed JSON evidence is `write_report()`'s job, so a caller that only
    wants the numbers does not get the side effect.
    """
    cmd = [
        "klt", "drc", os.path.relpath(path, REPO_ROOT),
        "--deck", DECK,
        "--top", TOP,
        "--format", "json",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, cwd=REPO_ROOT)
    # klt drc exits 0 (clean) or 3 (violations) with the JSON payload still
    # on stdout for both -- only exit 1/2 mean no payload was produced.
    if proc.returncode not in (0, 3):
        sys.stderr.write(proc.stderr)
        sys.exit(f"klt drc failed (exit {proc.returncode})")
    return json.loads(proc.stdout), proc.returncode


def write_report(report: dict, path: str = REPORT) -> None:
    """Write the committed DRC evidence artifact (`layout/drc/*.drc.json`)."""
    with open(path, "w") as f:
        json.dump(report, f, indent=2, sort_keys=True)
        f.write("\n")


def main() -> int:
    os.makedirs(OUTDIR, exist_ok=True)
    report, exit_code = run_drc()
    write_report(report)
    print(f"klt drc: status={report['status']} "
          f"violation_count={report.get('violation_count')} "
          f"rule_counts={report.get('rule_counts')}")
    print(f"deck={report['provenance']['deck']['name']} "
          f"content_hash={report['provenance']['deck']['content_hash']} "
          f"klt_version={report['provenance']['klt_version']}")
    # Fail closed: any non-clean status is a non-zero exit, even if klt
    # itself exited 0 (#184).
    return 0 if report["status"] == "clean" else (exit_code or 1)


if __name__ == "__main__":
    require_layout_tools()
    sys.exit(main())
