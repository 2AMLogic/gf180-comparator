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
CANDIDATE = os.path.join(HERE, "candidate")
CANDIDATE_GDS = os.path.join(CANDIDATE, "comparator.gds")

DECK = "gf180mcu"
TOP = "COMPARATOR"


def require_layout_tools() -> None:
    """The candidate cells and the dated DRC evidence use one released deck."""
    info = json.loads(subprocess.check_output(["klt", "version", "--format", "json"]))
    if (info.get("package_version") != "0.10.10" or not info.get("is_release")
            or info.get("klayout_version") != "0.30.14"):
        raise SystemExit("requires klayout-tools==0.10.10 and klayout==0.30.14")


#: `sim/dut/README.md`'s interface contract for `comparator_dut`, in its own
#: declared ORDER. Passed to `klt extract --pins` so the extracted layout
#: netlist exposes exactly this interface at the top cell (every other
#: labelled net stays an internal net, keeping its name), instead of promoting
#: all labelled nets to top-level pins. `run_lvs.check_interface_contract()`
#: re-asserts the result against this same tuple (a clean LVS run does not by
#: itself prove pin order); `sim/harness/dut.py` deliberately keeps an
#: independent textual copy as a drift check.
INTERFACE_PINS = ("vinp", "vinn", "clk", "ibias", "dout", "doutb", "vdd", "vss")


# Only whitespace outside a quoted or braced value separates fields. Spaces
# immediately around '=' belong to the assignment, e.g. "gain = {2 * vdd}".
_FIELD_DELIMITERS = re.compile(r"""'[^']*'|"[^"]*"|[{}]|\s*=\s*|\s+""")


def split_tokens(line: str) -> list[str]:
    """Split a logical card into fields, keeping literal assignments intact."""
    fields = []
    start = depth = 0
    for match in _FIELD_DELIMITERS.finditer(line):
        delimiter = match.group()
        if delimiter == "{":
            depth += 1
        elif delimiter == "}" and depth:
            depth -= 1
        elif not depth and delimiter.isspace():
            if match.start() > start:
                fields.append(line[start:match.start()])
            start = match.end()
    if start < len(line):
        fields.append(line[start:])
    return fields


def strip_eol_comment(line: str) -> str:
    """Strip unquoted ';', '//' and '$' comments, preserving names like M$1."""
    quote = ""
    for i, ch in enumerate(line):
        if quote:
            if ch == quote:
                quote = ""
        elif ch in "'\"":
            quote = ch
        elif ch == ";" or line.startswith("//", i):
            return line[:i].rstrip()
        elif ch == "$" and (i == 0 or line[i - 1].isspace()):
            return line[:i].rstrip()
    return line


def logical_lines(text: str) -> list[str]:
    """`text` as SPICE logical lines: stripped, with blank and `*` comment
    lines dropped, end-of-line comments (`;`, `//`, `$`) removed and every `+`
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


def subckt_header(line: str) -> tuple[str, tuple[str, ...]] | None:
    """Read a logical .subckt card's name and ordered pins with their original case."""
    head = line.split(None, 1)
    if len(head) != 2 or head[0].lower() != ".subckt":
        return None
    name, *fields = split_tokens(head[1])
    pins = []
    for field in fields:
        if field.lower() == "params:":
            break
        if "=" not in field:
            pins.append(field)
    return name, tuple(pins)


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
        header = subckt_header(line)
        if header is not None:
            name, pins = header
            out[name.lower()] = pins
    return out


def run_extract(netlist: str, report_path: str, parasitics: bool = False,
                *, gds: str = GDS) -> dict:
    """Run `klt extract` on `gds`, write the netlist to `netlist` and the JSON
    report to `report_path`, and return the report.

    Runs with cwd=REPO_ROOT and repo-relative paths so the committed report's
    own `file`/`netlist_path` fields stay host-independent (no absolute path
    baked into the signoff evidence).
    """
    cmd = [
        "klt", "extract", os.path.relpath(gds, REPO_ROOT),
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
    if gds == CANDIDATE_GDS:
        # klt 0.10.10 includes host-dependent extraction runtimes.
        # Keep every measurement and provenance field reproducible.
        report.pop("timing", None)
    with open(report_path, "w") as f:
        json.dump(report, f, indent=2, sort_keys=True)
        f.write("\n")
    return report
