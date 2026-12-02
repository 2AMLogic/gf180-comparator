"""Layout-flow facts shared by `run_drc.py`, `run_lvs.py` and
`run_extract_sim.py`: paths, deck/top cell, the interface pin contract, the
single `klt extract` invocation, and the SPICE netlist line/subcircuit-header
readers every layout-side parser shares (#487). Defined once here so the
scripts cannot drift.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(HERE)
GDS = os.path.join(HERE, "comparator.gds")

DECK = "gf180mcu"
TOP = "COMPARATOR"

#: `sim/dut/README.md`'s interface contract for `comparator_dut`, in its own
#: declared ORDER. Passed to `klt extract --pins` so the extracted layout
#: netlist exposes exactly this interface at the top cell (every other
#: labelled net stays an internal net, keeping its name), instead of promoting
#: all labelled nets to top-level pins. `run_lvs.check_interface_contract()`
#: re-asserts the result against this same tuple (a clean LVS run does not by
#: itself prove pin order); `sim/harness/dut.py` deliberately keeps an
#: independent textual copy as a drift check.
INTERFACE_PINS = ("vinp", "vinn", "clk", "ibias", "dout", "doutb", "vdd", "vss")


_TOKEN_RE = re.compile(r"""(?:[^\s'"]|'[^']*'|"[^"]*")+""")


def split_tokens(line: str) -> list[str]:
    """`line` split on whitespace, except inside a single- or double-quoted
    run: `gain='2 * 1.65'` stays one token."""
    return _TOKEN_RE.findall(line)


def strip_eol_comment(line: str) -> str:
    """`line` without its SPICE end-of-line comment: from a `;`, or from a
    `$` that follows whitespace (so an instance name such as `M$1` survives),
    to the end. Quoted runs are left alone."""
    quote = ""
    for i, ch in enumerate(line):
        if quote:
            if ch == quote:
                quote = ""
        elif ch in "'\"":
            quote = ch
        elif ch == ";" or (ch == "$" and i > 0 and line[i - 1].isspace()):
            return line[:i].rstrip()
    return line


def logical_lines(text: str) -> list[str]:
    """`text` as SPICE logical lines: stripped, with blank and `*` comment
    lines dropped, end-of-line comments (`;`, ` $`) removed and every `+`
    continuation appended to the card it continues (whether or not the `+`
    is indented)."""
    out: list[str] = []
    for raw in text.splitlines():
        stripped = strip_eol_comment(raw.strip())
        if not stripped or stripped.startswith("*"):
            continue
        if stripped.startswith("+") and out:
            out[-1] += " " + stripped[1:].strip()
        else:
            out.append(stripped)
    return out


def declared_subckts(text: str) -> dict[str, tuple[str, ...]]:
    """`{subckt name (lowercase): (pins...)}` for every `.subckt` header in
    `text`, in each header's own declared pin ORDER.

    Read off `logical_lines`, so an indented, mixed-case or `+`-continued
    header parses the same as a plain one. A later redeclaration of a name
    wins. `name=value` default-parameter tokens are dropped (they are not
    pins); pin tokens keep their declared case, so a caller that compares
    case-insensitently says so itself.
    """
    out: dict[str, tuple[str, ...]] = {}
    for line in logical_lines(text):
        tokens = split_tokens(line)
        if len(tokens) < 2 or tokens[0].lower() != ".subckt":
            continue
        out[tokens[1].lower()] = tuple(t for t in tokens[2:] if "=" not in t)
    return out


def run_extract(netlist: str, report_path: str, parasitics: bool = False) -> dict:
    """Run `klt extract` on `GDS`, write the netlist to `netlist` and the JSON
    report to `report_path`, and return the report.

    Runs with cwd=REPO_ROOT and repo-relative paths so the committed report's
    own `file`/`netlist_path` fields stay host-independent (no absolute path
    baked into the signoff evidence).
    """
    cmd = [
        "klt", "extract", os.path.relpath(GDS, REPO_ROOT),
        "--deck", DECK,
        "--top", TOP,
        "--pins", ",".join(INTERFACE_PINS),
    ]
    if parasitics:
        cmd.append("--parasitics")
    cmd += [
        "-o", os.path.relpath(netlist, REPO_ROOT),
        "--format", "json",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, cwd=REPO_ROOT)
    if proc.returncode != 0:
        sys.stderr.write(proc.stderr)
        what = "klt extract --parasitics" if parasitics else "klt extract"
        sys.exit(f"{what} failed (exit {proc.returncode})")
    report = json.loads(proc.stdout)
    with open(report_path, "w") as f:
        json.dump(report, f, indent=2, sort_keys=True)
        f.write("\n")
    return report
