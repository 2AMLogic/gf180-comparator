#!/usr/bin/env python3
"""Dispatch a bench's `klt sim` legs and mint an append-only evidence record.

    python3 sim/tools/klt_record.py BENCH [--work DIR] [--from-report DIR]
        [--dut ID|BINDING.json] [--label TEXT]

1. (unless --from-report) generates the requests with mk_klt_request.py and
   submits every leg with `klt sim`. The grid goes to the Spot fleet through
   KLT_SIM_BACKEND=batch; this script REFUSES to run a multi-unit grid on a
   local backend (shared dispatch worker: no hand-rolled ngspice grids).
2. computes each tb.json `measure` quantity from the raw per-leg values;
3. writes sim/<bench>/{records,corners,netlist-snapshots}/<record-id>.* --
   never overwriting an existing file (sim/ is append-only evidence).

The derived values are scored against the RATIFIED bounds (README.md target
table, DR-0002); nothing is relaxed. The record states pass/fail per row and
per corner.

Source identity (issue #151). A record is minted from the work dir's
`source-bundle.json` (written by mk_klt_request.py at request time), NEVER
from the checkout at ingest time: the DUT/testbench identity, the `measure`
expressions, the commit and the dirty state all come from the bundle. Before
anything is written under sim/, ingestion verifies, and refuses with a named
diagnostic on failure:

    LEGACY_WORKDIR_UNBOUND     no bundle (pre-#151 work dir): provenance
                               unknown. `--legacy-diagnostic` prints a
                               NON-CITABLE table instead; nothing is written.
    SOURCE_BUNDLE_UNSUPPORTED  unknown bundle schema/version
    OVERRIDE_MISMATCH          a flag (--vcm, --stair-scale, avg-power
                               overrides) contradicts the bundle
    BENCH_MISMATCH / DUT_SELECTION_MISMATCH
                               the bundle was generated for another bench /
                               DUT than the one named on the command line
    STAGED_SOURCE_MISSING / STAGED_SOURCE_TAMPERED
                               a staged request, body, PDK include copy or
                               source copy is gone or no longer matches
    SOURCE_BUNDLE_INCONSISTENT the bundle's own identity fields disagree
                               with the staged bytes / request set
    REPORT_UNLINKED            a report carries no netlist hash to link it
    REPORT_SOURCE_MISMATCH     a report's simulated netlist (or its include
                               closure) is not this bundle's body/DUT/fragment
    REPORT_REQUEST_MISMATCH    a report's measurements / Monte Carlo
                               declaration differ from the submitted request
    SOURCE_COMMIT_MISMATCH     the bundle claims a clean commit whose files
                               differ from the staged bytes

`comparator-offset-cm-window` (issue #182) is refused outright with
UNSUPPORTED_EXECUTOR_CAPABILITY: the fleet runner cannot address its nested
sweep's six points. `collect_cm_window` / `derive_cm_window` validate the
specified same-draw contract against synthetic reports only.

Differences between the bundle and today's checkout (fragment, manifest,
binding entry, selected DUT, DUT netlist) are reported as source drift; the
record still cites the bundle's (originating) sources, never today's.

A record is citable REFERENCE evidence (`"reference": true`) only when BOTH
gates pass: exact PVT/MC coverage of the bundled requests (#152, `complete`;
otherwise exit 1) and verified, clean source identity (#151, `citable`).

Pinned sources (DR-0008, operator ruling on #398): a gitignored file source
staged into the request set -- the extracted-DUT-netlist shape -- does not
block citability. The bundle classifies it (origin.pinned_sources, written
only when nonempty) and ingest accepts it only under the class's conjunctive
legs: staged into the record, committed (as part of the landed record's own
tree), sha256-matched, and referenced by every deck. Each leg refused on its
own failure; a modified tracked source, an untracked-but-not-ignored source,
and any source outside the repository stay dirty. The record's
`source_bundle.origin_pinned_sources` names the class members, so a reader
can tell a class record from a genuinely clean tree.

ngspice floor (issue #269): every ingested report's `environment.engine` /
`engine_version` is checked against the floor snapshotted into the source
bundle (`toolchain.ngspice_min_major`, bound to the generation commit). Below
floor, missing, malformed, wrong-engine or mixed-version reports are refused
before anything is written; `--allow-engine-drift` retains them as NON-CITABLE
diagnostics with the override recorded in `ingest.engine_floor`. Legacy
bundles (no `toolchain` key) are checked against the ingest checkout's floor,
stamped `ingest-checkout (legacy bundle)`.

Functional correctness (issue #273) is a SEPARATE axis. For
comparator-regeneration and comparator-kickback the record carries
`decision_correctness` (schema `decision-correctness/1`): every latch-decision
polarity check (`dout_*_first` / `dout_*_end`) of every expected corner,
evaluated against the generation-time manifest's `min`/`max`, with a rollup
`status` of `pass`, `fail` (a wrong decision; `failures` names the corner and
measurement) or `incomplete` (a missing corner / measurement / bound; never
`pass`). A faithfully executed design with a wrong decision is still recorded
and may still be `reference` evidence -- `reference` keeps its coverage +
provenance meaning -- but it is not functionally verified, whatever its
`within_target` count. See sim/README.md "Fleet record correctness fields".

Unscored benches (issue #372): a bench absent from SPEC mints a record with
no target/stretch verdict at all (no `spec_row`, no PASS/FAIL column --
`"scored": false`). comparator-avg-power additionally gates its corners on
the manifest `checks` (CHECK_GUARDED_BENCHES) and omits the quantities in
FLEET_OMITTED_MEASURES; `--compare-local` states its signed deltas against a
committed local record under `cross_run_agreement` (AVG_POWER_CROSS_RUN),
pinning that counterparty by its sha256 and repo-relative path (issue #384,
schema `cross-run-agreement/2`; the single committed /1 record keeps its
name-only counterparty -- `sim/` evidence is append-only).

PDK qualification (issue #283): the exact open_pdks revision (sim/toolchain.json
`open_pdks`) IS the device models, so every ingested leg's executor-reported
`provenance.pdk.{name,version}` must equal the revision and variant snapshotted
into the source bundle (`toolchain.open_pdks` / `pdk_variant`). Missing,
malformed, wrong, contradictory (deck hash vs environment model hash) or mixed
identities are refused before anything is written; `--allow-pdk-drift` retains
them as NON-CITABLE diagnostics with the override in `ingest.pdk_qualification`.
The submitting host's PDK is never taken as proof. Bundles without
`toolchain.open_pdks` (legacy) are qualified against the ingest checkout's pin
and the request-selected variant, stamped `ingest-checkout (legacy bundle)`.
The snapshot itself is source identity: for a clean origin, the pin file at
the origin commit must hash to the snapshot's sha256 and carry the same
`open_pdks` / `ngspice_min_major` (else SOURCE_COMMIT_MISMATCH; unreadable ->
non-citable), and the snapshot variant must equal every bundled request's
`models.pdk` (else SOURCE_BUNDLE_INCONSISTENT).

Module layout (issue #507): the source-bundle, report, engine, PDK and
origin-commit qualification above lives in `sim/tools/klt_qualify.py`, the
record-level summaries (cross-run agreement, reverse polarity, decision
correctness, node coverage) and their Markdown renderers in
`sim/tools/klt_summary.py`. This module keeps the collection and derivation
paths, the two-phase dispatch, the append-only archive and this CLI, and
re-exports every moved name (also as `_staged_path`,
`_report_netlist_sha` and `_same_commit`, the names they carried before the
split), so `klt_record.*` callers and the DR-0008 citations are unchanged.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import math
import os
import re
import shlex
import shutil
import statistics
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
SIM = HERE.parent
sys.path.insert(0, str(SIM))

from harness import corners as hc  # noqa: E402
from harness import dut as hdut  # noqa: E402
from harness.report import scalar_bound_failures  # noqa: E402
from harness import testbench as htb  # noqa: E402

sys.path.insert(0, str(HERE))
import mk_klt_request as mk  # noqa: E402
from klt_qualify import (  # noqa: E402
    REPO, check_dut_selection, check_engine_floor, check_pdk_identity, checkout_drift, git_blob, git_state,
    klt_version, load_bundle, refuse, report_pdk_identity, report_netlist_sha, same_commit, staged_path,
    verify_origin_commit, verify_reports, verify_staged)
from klt_summary import (  # noqa: E402
    AVG_POWER_CROSS_RUN, CROSS_RUN_SCHEMA, DECISION_CHECKS, DECISION_SCHEMA, REVERSE_PROOF_END,
    REVERSE_PROOF_FIRST, REVERSE_RUNGS, _finite, compare_local_record, cross_run_lines,
    decision_correctness, decision_lines, fmt, node_coverage, node_coverage_line, power_uw,
    gate_reverse, reverse_polarity_lines, reverse_polarity_summary)

_staged_path = staged_path
_report_netlist_sha = report_netlist_sha
_same_commit = same_commit

LEGS = {
    "comparator-kickback": ["main"],
    "comparator-regeneration": ["main"],
    "comparator-preamp-noise": ["noise", "ac"],
    "comparator-offset-mc": ["main"],
    "comparator-offset-tran": ["main"],
    "comparator-avg-power": ["main"],
    "comparator-kickback-10k": ["main"],
}

#: Ratified TARGET / STRETCH bounds (README.md table, DR-0002). Read-only.
#: key -> (label, derived measure name, target max, stretch max, unit)
SPEC = {
    "comparator-kickback": ("Kickback", "kick_1k_peak_mv", 5.0, 2.0, "mV"),
    "comparator-regeneration": ("Decision time @ 50 mV", "td_od50_ns", 1.5, 0.8, "ns"),
    "comparator-preamp-noise": ("Input-referred noise", "vn_in_uv", 1000.0, 600.0, "uV rms"),
    "comparator-offset-mc": ("Offset 3-sigma", "vos_3sig_mv", 15.0, 8.0, "mV"),
    # Scored on the CONSERVATIVE derived total (simulated whole-comparator
    # sigma + hand-budgeted load-R term at the conservative coefficient), so
    # the verdict is the pessimistic one; the cited-coefficient total and the
    # purely simulated value are reported alongside it (issue #157).
    "comparator-offset-tran": ("Offset 3-sigma (whole-comparator, incl. derived load-R budget)",
                               "vos_3sig_total_cons_mv", 15.0, 8.0, "mV"),
}
POWER_TARGET_UW = 1000.0  # <= 1 mW static, README.md supply/power row

MATH = {"abs": abs, "max": max, "min": min, "sqrt": math.sqrt, "ln": math.log, "log": math.log10}

#: tb.measure quantities the fleet path cannot reproduce, per bench (issue
#: #372): the fleet request schema has no position for an interactive `let`
#: between the run and the `.meas` cards, so mk_klt_request.py drops the
#: `let i_rst_thr` / `meas tran t_rst` pair together and `reset_margin_ns`
#: -- t_rst's only consumer, with no manifest check on it -- is omitted from
#: fleet records. The derive path skips the expression here (a plain eval
#: would NameError past ARITH_ERRORS and drop the corner), and every fleet
#: record names the omission under "Not computed by this executor".
FLEET_OMITTED_MEASURES = {"comparator-avg-power": ("reset_margin_ns",)}

#: Benches whose manifest `checks` bound the derived outputs at ingest: a
#: violated floor is a named GUARD_FAILED problem and the corner is dropped
#: (the derive_offset_tran mismatch-guard pattern), so a fleet record can
#: only claim `complete` when every manifest check passed on every point.
CHECK_GUARDED_BENCHES = ("comparator-avg-power", mk.KICK_10K_BENCH)


def corner_id(raw: str, vdd: float) -> tuple[str, str]:
    """'tt/27C[/mcN]' + the request's supply -> ('tt_27c_3.30v', 'mcN' or '').

    The supply is not in klt's corner id: it is baked into each request's
    body netlist (one request per supply point, see mk_klt_request.py)."""
    if not isinstance(raw, str):
        raise ValueError(f"corner id {raw!r} is not a string")
    parts = raw.split("/")
    proc = parts[0]
    try:
        temp = next(float(x[:-1]) for x in parts[1:] if x.endswith("C"))
    except StopIteration:
        raise ValueError(f"corner id {raw!r} has no temperature part") from None
    except ValueError:
        raise ValueError(f"corner id {raw!r} has an unparsable temperature") from None
    if not proc or not math.isfinite(temp):
        raise ValueError(f"corner id {raw!r} has no process or a non-finite temperature")
    sample = next((x for x in parts[1:] if x.startswith("mc")), "")
    return hc.corner_id(proc, temp, vdd), sample


def _requested_pvt_points(request: dict, vdd: float) -> list[tuple[str, float, float]]:
    """Physical PVT coordinates of one supply leg, before corner-ID formatting."""
    corners = request["corners"]
    return [(p["name"], float(t), vdd) for p in corners["process"] for t in corners["temperature_c"]]


def expected_units(request: dict, vdd: float) -> dict[str, set[str]]:
    """Saved request -> {corner_id: expected sample ids} (the requested grid).

    Process x temperature from the request's `corners`, the supply from the
    body netlist it was minted for, and the draws from `monte_carlo.n`
    (sample ids `mc0`..`mc{n-1}`; a plain corner has the single id "")."""
    n = (request.get("monte_carlo") or {}).get("n")
    samples = {f"mc{i}" for i in range(n)} if isinstance(n, int) and n > 0 else {""}
    return {hc.corner_id(*point): set(samples) for point in _requested_pvt_points(request, vdd)}


def unreached_null_names(request: dict) -> set[str]:
    """Measurements the request declares `on_unreached: "null"` (klt #3108)."""
    return {m["name"] for m in request.get("measurements", []) if m.get("on_unreached") == "null"}


def _engine_clean(corner: dict) -> bool:
    return corner.get("engine_exit_code") == 0 and not corner.get("engine_killed_by_signal")


def _solely_unreached(corner: dict, names: set[str]) -> bool:
    """Whether klt graded this unit `error` ONLY for a card the request declares
    `on_unreached: "null"` whose target the completed analysis never reached.

    This is klt's own `on_unreached: "null"` rule (sim_measurement_results:
    graded `not_reached` instead of `error` only when no other diagnostic is
    error-severity), applied to a report produced before the request declared
    it (issue #556). Every error-severity diagnostic must be klt's
    `measurement` code for one of `names` with its "out of interval ... not a
    simulator failure" classification, that card's value must be absent, and
    the engine must have exited cleanly. Anything else keeps the unit failed."""
    if not _engine_clean(corner):
        return False
    absent = {m.get("name") for m in corner.get("measurements", []) if m.get("value") is None}
    if not absent or not absent <= names:
        return False
    # Every other grade klt gave the unit is preserved: only the unreached
    # card's own `error` grade is reclassified.
    if any(m.get("status") != ("error" if m.get("value") is None else "pass")
           for m in corner.get("measurements", [])):
        return False
    errors = [d for d in corner.get("diagnostics", []) if d.get("severity") == "error"]
    explained = set()
    for d in errors:
        msg = d.get("message") or ""
        if d.get("code") != "measurement" or "out of interval" not in msg \
                or "not a simulator failure" not in msg:
            return False
        card = re.match(r"measurement '([^']+)' produced no value\b", msg)
        if not card:
            return False
        explained.add(card[1])
    return explained == absent


def collect_checked(report: dict, request: dict, vdd: float, tag: str = "", *,
                    regrade=False) -> tuple[dict, list, list]:
    """report + its saved request -> (collected, bad statuses, coverage issues).

    Nothing is overwritten or silently dropped. Every issue is
    a string led by a named diagnostic code: DUPLICATE_UNIT, MISSING_UNIT,
    UNEXPECTED_UNIT, FAILED_UNIT, MC_DECLARATION_MISMATCH, NONFINITE_INGREDIENT,
    DUPLICATE_INGREDIENT, MALFORMED_CORNER_ID. Duplicates are judged on the
    normalized (corner_id, sample) key, so aliases such as tt/27C and tt/27.0C
    collide; neither copy of a repeated unit is trusted, whatever the order.

    A card the request declares `on_unreached: "null"` may be absent without
    failing its unit. A legacy error needs a verified regrade (issue #556). Its collected value
    is None, so `derive` can distinguish it from an unexpected missing input."""
    pre = f"{tag}: " if tag else ""
    issues: list[str] = []
    want = expected_units(request, vdd)
    declared = request.get("monte_carlo")
    got_mc = (report.get("environment") or {}).get("monte_carlo")
    if (declared is None) != (not got_mc):
        issues.append(f"{pre}MC_DECLARATION_MISMATCH: request declares {declared!r}, report declares {got_mc!r}")
    elif declared:
        for k in ("n", "seed", "vary"):
            if k in declared and got_mc.get(k) != declared[k]:
                issues.append(f"{pre}MC_DECLARATION_MISMATCH: {k} requested {declared[k]!r}, report says {got_mc.get(k)!r}")
    ingredients = [m["name"] for m in request.get("measurements", []) if "name" in m]
    nullable = unreached_null_names(request)
    out: dict = {}
    bad: list = []
    seen: dict = {}
    failed: set = set()
    for c in report["corners"]:
        raw = c.get("corner_id")
        try:
            cid, sample = corner_id(raw, vdd)
        except ValueError as e:
            issues.append(f"{pre}MALFORMED_CORNER_ID: {e}")
            continue
        key = (cid, sample)
        if key in seen:
            issues.append(f"{pre}DUPLICATE_UNIT: {raw} appears more than once"
                          f" (same unit as {seen[key]}, normalized {cid}{'/' + sample if sample else ''})")
            out.get(cid, {}).pop(sample, None)  # neither copy is trusted
            if cid in out and not out[cid]:
                del out[cid]
            failed.add(key)
            continue
        seen[key] = raw
        if cid not in want or sample not in want[cid]:
            issues.append(f"{pre}UNEXPECTED_UNIT: {raw} is not in the requested grid")
            continue
        unreached: set = set()
        if c["status"] != "pass":
            if regrade and c["status"] == "error" and nullable and _solely_unreached(c, nullable):
                unreached = {m.get("name") for m in c.get("measurements", []) if m.get("value") is None}
            else:
                bad.append((raw, c["status"]))
                failed.add((cid, sample))
                issues.append(f"{pre}FAILED_UNIT: {raw} -> {c['status']}")
                continue
        elif nullable:
            # klt graded the declared card `not_reached` itself (klt #3108).
            gone = [m for m in c.get("measurements", [])
                    if m.get("value") is None and m.get("name") in nullable]
            unreached = {m.get("name") for m in gone}
            if gone and not (_engine_clean(c) and all(m.get("status") == "not_reached" for m in gone)):
                bad.append((raw, c["status"]))
                failed.add(key)
                issues.append(f"{pre}FAILED_UNIT: {raw} -> absent {sorted(unreached)} without klt's "
                              "`not_reached` grade and a clean engine exit")
                continue
        names = [m.get("name") for m in c["measurements"]]
        repeated = [n for n in ingredients if names.count(n) > 1]
        for name in repeated:
            issues.append(f"{pre}DUPLICATE_INGREDIENT: {raw} {name} appears {names.count(name)} times")
        if repeated:
            failed.add(key)
            continue
        vals = {m["name"]: m["value"] for m in c["measurements"] if m.get("value") is not None}
        invalid = [name for name in ingredients if name not in unreached and not _finite(vals.get(name))]
        for name in invalid:
            issues.append(f"{pre}NONFINITE_INGREDIENT: {raw} {name} = {vals.get(name)!r}")
        if invalid:
            failed.add((cid, sample))  # reported above; not also MISSING_UNIT
            continue
        vals.update(dict.fromkeys(unreached))
        out.setdefault(cid, {})[sample] = vals
    for cid, smp in want.items():
        for s in sorted(smp):
            if (cid, s) not in failed and s not in out.get(cid, {}):
                issues.append(f"{pre}MISSING_UNIT: {cid}{'/' + s if s else ''} has no result")
    return out, bad, issues


ARITH_ERRORS = (ArithmeticError, ValueError)  # ZeroDivision/Overflow are ArithmeticError


def _expr_names(expr: str) -> set[str]:
    """Every identifier a tb.json `measure` expression reads (a number
    literal's exponent, `1e9`, is not a name)."""
    return {n.id for n in ast.walk(ast.parse(expr.replace("^", "**"), mode="eval")) if isinstance(n, ast.Name)}


def _eval_outputs(cid: str, thunks: dict, problems: list) -> dict | None:
    """Evaluate each derived output of one corner/unit `cid`.

    Returns {name: value}, or None if any output raised an arithmetic error
    or came out non-finite (a named DERIVE_ERROR / NONFINITE_DERIVED problem
    per output is appended; every output is still tried so no diagnostic is
    lost). A corner with a bad output yields no result: it cannot count
    towards complete reference evidence."""
    out: dict = {}
    ok = True
    for name, thunk in thunks.items():
        try:
            v = thunk()
        except ARITH_ERRORS as e:
            problems.append(f"DERIVE_ERROR: {cid} {name}: {type(e).__name__}: {e}")
            ok = False
            continue
        if not _finite(v):
            problems.append(f"NONFINITE_DERIVED: {cid} {name} = {v!r}")
            ok = False
            continue
        out[name] = v
    return out if ok else None

#: Raw per-draw `.meas` ingredients of comparator-offset-tran (tb.json `analyses`).
TRAN_INGREDIENTS = ("t_trip", "dn_start", "dn_end", "dd_start", "dd_end", "ap_start")


def derive_offset_tran(tb, raw: dict, ids: list[str], problems: list[str]) -> dict:
    """Whole-comparator transient-MC statistics per PVT point (issue #157).

    Per draw (all quantities from ONE Monte-Carlo draw):
      cycle c   = floor((t_trip - t0)/T)           the clock period whose decision flipped
      level k   = c - lead                          index into the staircase
      V_trip    = v0 + k*step - step/2              midpoint of the one-step bracket
      A_v       = (dd_end - dd_start)/(v_end - v0)  preamp gain, end-of-reset samples
      V_os_pre  = v_end - dd_end/A_v                DC-equivalent preamp offset (same draw)
      V_lat     = V_trip - V_os_pre                 decision-stage contribution
    Population statistics over the draws are then fed to tb.json's `measure`
    expressions. The staircase quantises V_trip by a uniform +-step/2, so
    its variance step^2/12 is subtracted in quadrature (`q2`); the raw sigma
    is reported too. Any out-of-range or malformed draw is a named problem
    and its whole PVT point is dropped (never silently clipped)."""
    P = tb.params
    t0, period, high = P["stair_t0_ns"] * 1e-9, P["stair_period_ns"] * 1e-9, P["stair_clk_high_ns"] * 1e-9
    v0, step = P["stair_v0_mv"] * 1e-3, P["stair_step_mv"] * 1e-3
    levels, lead = int(P["stair_levels"]), int(P["stair_lead_cycles"])
    v_end = v0 + (levels - 1) * step
    pstd = statistics.pstdev
    res: dict = {}
    for cid in ids:
        vdd = float(cid.rsplit("_", 1)[1].rstrip("v"))
        trips, pres, lats, avs, vdrops = [], [], [], [], []
        bad = []
        for key, s in raw[cid].items():
            # collect_checked already drops non-finite ingredients; re-checked
            # here so a hand-built `raw` can never reach math.floor(nan).
            if not all(_finite(s.get(n)) for n in TRAN_INGREDIENTS):
                bad.append(f"NONFINITE_INGREDIENT: {cid}/{key} "
                           + ", ".join(f"{n}={s.get(n)!r}" for n in TRAN_INGREDIENTS))
                continue
            c = math.floor((s["t_trip"] - t0) / period)
            phase = (s["t_trip"] - t0) - c * period
            k = c - lead
            gain = (s["dd_end"] - s["dd_start"]) / (v_end - v0)
            err = None
            if s["dn_start"] > 0.1 or s["dn_end"] < 0.9:
                err = f"BAD_ENDPOINT_DECISION: {cid}/{key} dn_start={s['dn_start']:.3g} dn_end={s['dn_end']:.3g}"
            elif not 1 <= k <= levels - 1:
                err = f"TRIP_OUT_OF_RANGE: {cid}/{key} flipped in cycle {c} (level {k}) outside 1..{levels - 1}"
            elif phase > high + 1e-9:
                err = f"LATE_FLIP: {cid}/{key} output crossed {phase * 1e9:.2f} ns after the clock rise"
            elif gain <= 0:
                err = f"ZERO_GAIN: {cid}/{key} preamp gain = {gain!r}"
            if err:
                bad.append(err)
                continue
            trip = v0 + k * step - step / 2
            pre = v_end - s["dd_end"] / gain
            trips.append(trip)
            pres.append(pre)
            lats.append(trip - pre)
            avs.append(gain)
            vdrops.append((vdd - s["ap_start"]) / gain)
        if bad:
            problems += bad
            continue
        env = dict(MATH, **P)
        env.update({
            "n": len(trips), "q2": step * step / 12,
            "s_trip": pstd(trips), "m_trip": statistics.fmean(trips),
            "s_pre": pstd(pres), "m_pre": statistics.fmean(pres),
            "s_lat": pstd(lats), "m_lat": statistics.fmean(lats),
            "m_av": statistics.fmean(avs),
            "vdrop_over_av": statistics.fmean(vdrops),
        })
        d = _eval_outputs(cid, {
            name: (lambda expr=expr: eval(expr.replace("^", "**"), {"__builtins__": {}}, env))
            for name, expr in tb.measure.items()
        }, problems)
        if d is not None:
            # Manifest `checks` floors (mismatch-on guards): a collapsed
            # population is a named problem and the point is dropped, so it
            # cannot count towards complete reference evidence (issue #309).
            guard = scalar_bound_failures(getattr(tb, "checks", None) or {}, d)
            if guard:
                problems += [f"GUARD_FAILED: {cid} {g}" for g in guard]
                continue
            res[cid] = d
    return res


def drop_incomplete_populations(names: dict, reports: dict, requests: dict, legs: dict) -> tuple[dict, list[str]]:
    """Remove every offset-tran PVT point that did not return all its draws.

    A draw that trips beyond the staircase never crosses, so its `t_trip` is
    missing and the unit fails. Those are the LARGEST offsets, so a sigma over
    the draws that did return would be too small (issue #556). -> ({corner_id:
    {requested, usable, trip_below_range, trip_above_range, other}}, problems)
    for the removed points; the two range counts read the endpoint decisions."""
    dropped: dict = {}
    problems: list[str] = []
    for n, (leg, v) in names.items():
        got = legs[leg][0]
        lost: dict = {}
        for c in reports[n]["corners"]:
            try:
                cid, _sample = corner_id(c.get("corner_id"), v)
            except ValueError:
                continue  # already a MALFORMED_CORNER_ID issue
            vals = {m.get("name"): m.get("value") for m in c.get("measurements") or []}
            if c.get("status") == "pass" or _finite(vals.get("t_trip")):
                continue
            kind = ("trip_above_range" if _finite(vals.get("dn_end")) and vals["dn_end"] < 0.1 else
                    "trip_below_range" if _finite(vals.get("dn_start")) and vals["dn_start"] > 0.9 else None)
            if kind:
                lost.setdefault(cid, {}).setdefault(kind, 0)
                lost[cid][kind] += 1
        for cid, want in expected_units(requests[n], v).items():
            have = len(want & set(got.get(cid, {})))
            if have == len(want):
                continue
            got.pop(cid, None)
            below, above = (lost.get(cid, {}).get(k, 0) for k in ("trip_below_range", "trip_above_range"))
            dropped[cid] = {"requested": len(want), "usable": have, "trip_below_range": below,
                            "trip_above_range": above, "other": len(want) - have - below - above}
            problems.append(f"INCOMPLETE_POPULATION: {cid} returned {have} of {len(want)} draws "
                            f"({below} tripped below the staircase, {above} above); no sigma is derived from the rest")
    return dropped, problems


# ---------------------------------------------------------------------------
# Consumer-window common-mode feasibility adapter (issue #182). PDK-free
# validation of the six-point same-draw contract specified by
# mk_klt_request.cm_window_leg. It mints nothing: `main` refuses the bench
# (UNSUPPORTED_EXECUTOR_CAPABILITY) until a fleet runner with
# `measurements[].expr` is established, and full 45-point coverage is pending.
# ---------------------------------------------------------------------------

CM_WINDOW_COMMON_MODES = ("dn", "mid", "up")
#: Coordinate read-back tolerance (V): the stimulus sources are ideal, so a
#: read-back off by more than this names a different sweep point.
CM_COORD_TOL_V = 1e-6


def _check_cm_request(req: dict, *, dc_args: str, sweep: str, measurements, key: str,
                      forbidden: str, forbidden_why: str, enforce: bool = False) -> list[str]:
    """The request-shape checks shared by both common-mode adapters: ONE dc
    analysis over a mismatch draw set whose 18 measurements are exactly the
    fixed six-point set, each reading its own point through `key` (`expr` for
    the nested sweep, `spice` for the index cards) and never through the
    other adapter's form."""
    issues = []
    if req.get("analysis") != {"kind": "dc", "args": dc_args}:
        issues.append(f"REQUEST_SHAPE_INVALID: analysis {req.get('analysis')!r} is not the one {sweep} "
                      f"`dc {dc_args}`")
    mc = req.get("monte_carlo") or {}
    if mc.get("vary") != "mismatch" or not isinstance(mc.get("n"), int) or mc["n"] < 1:
        issues.append(f"REQUEST_SHAPE_INVALID: monte_carlo {req.get('monte_carlo')!r} is not a mismatch draw set")
    want = {m["name"]: m[key] for m in measurements()}
    got = req.get("measurements") or []
    names = [m.get("name") for m in got]
    if sorted(map(str, names)) != sorted(want):
        issues.append(f"REQUEST_SHAPE_INVALID: measurements {sorted(map(str, names))} != the six-point set")
    for m in got:
        if forbidden in m:
            issues.append(f"REQUEST_SHAPE_INVALID: {m.get('name')!r} {forbidden_why}")
        elif m.get("name") in want and m.get(key) != want[m["name"]]:
            issues.append(f"REQUEST_SHAPE_INVALID: {m['name']!r} reads {m.get(key)!r}, its point is "
                          f"{want[m['name']]!r}")
    if enforce and (req.get("batch") or {}).get("runner_version_check") != "enforce":
        issues.append("REQUEST_SHAPE_INVALID: batch.runner_version_check must be 'enforce' (an older runner "
                      "must refuse before simulating, not be detected afterwards)")
    return issues


def check_cm_window_request(req: dict) -> list[str]:
    """REQUEST_SHAPE_INVALID issues; [] only for ONE dc analysis per draw whose
    18 values all index that one solve with the fixed label -> point mapping."""
    return _check_cm_request(
        req, dc_args=mk.CM_WINDOW_DC_ARGS, sweep="nested sweep", measurements=mk.cm_window_measurements,
        key="expr", forbidden="spice",
        forbidden_why="is a `.meas` card; `at=` on the nested sweep cannot select the outer common-mode coordinate",
        enforce=True)


def check_cm_index_request(req: dict) -> list[str]:
    """REQUEST_SHAPE_INVALID issues; [] only for ONE monotonic-index dc analysis
    per draw whose 18 raw `.meas dc ... at=<k>` cards are exactly the fixed
    label -> index mapping (issue #218). No `expr` entry is accepted."""
    return _check_cm_request(
        req, dc_args=mk.CM_INDEX_DC_ARGS, sweep="monotonic index sweep", measurements=mk.cm_index_measurements,
        key="spice", forbidden="expr", forbidden_why="is an `expr` entry; the index bench uses raw `.meas` cards")


def _fleet_runners(report: dict) -> list | None:
    """The fleet runner descriptors a report names (`environment.remote`):
    the `fleet` shard list when present, else the single remote descriptor.
    None when the report names no runner list at all."""
    remote = (report.get("environment") or {}).get("remote")
    runners = (remote.get("fleet") or [remote]) if isinstance(remote, dict) else remote
    return runners if isinstance(runners, list) and runners else None


def check_cm_index_executor(report: dict) -> list[str]:
    """The report must name the fleet runner that produced it (executor
    identity). No `expr` capability is needed, so no version gate."""
    runners = _fleet_runners(report)
    if not runners or not all(isinstance(r, dict) and r.get("runner_klt_version") for r in runners):
        return ["UNSUPPORTED_EXECUTOR_CAPABILITY: report names no fleet runner (environment.remote)"]
    return []


def collect_cm_index(report: dict, request: dict, vdd: float) -> tuple[dict, list[str]]:
    """Index-stimulus counterpart of `collect_cm_window`: same identity,
    coordinate read-back and finiteness checks over the 18 `.meas` values."""
    return collect_cm_window(report, request, vdd, index=True)


def check_cm_window_executor(report: dict) -> list[str]:
    """UNSUPPORTED_EXECUTOR_CAPABILITY unless every runner that produced the
    report is a version-matched klt with `expr` (environment.remote)."""
    runners = _fleet_runners(report)
    if not runners:
        return ["UNSUPPORTED_EXECUTOR_CAPABILITY: report names no fleet runner (environment.remote)"]
    issues = []
    for r in runners:
        r = r if isinstance(r, dict) else {}
        gap = mk.cm_window_capability_gap(r.get("runner_klt_version"))
        if gap:
            issues.append(f"UNSUPPORTED_EXECUTOR_CAPABILITY: {gap}")
        elif r.get("runner_compatibility") != "match":
            issues.append(f"UNSUPPORTED_EXECUTOR_CAPABILITY: runner_compatibility "
                          f"{r.get('runner_compatibility')!r}, not 'match'")
    return issues


def pair_cm_window_reports(reports: list[dict]) -> dict:
    """The ONE report that may carry a supply point's draws.

    A draw's six points must come from one analysis of one instance. Values
    pooled from separate requests are refused even when their monte_carlo
    seeds are equal: a shared seed reproduces a sequence of separately
    randomized decks; it does not make two decks the same draw."""
    if len(reports) != 1:
        seeds = {json.dumps(((r.get("environment") or {}).get("monte_carlo") or {}).get("seed")) for r in reports}
        refuse("SEPARATE_REQUEST_PAIRING",
               f"{len(reports)} reports offered for one supply point"
               + (" (all with the same monte_carlo seed)" if len(seeds) == 1 and reports else "")
               + "; seed equality across requests is not draw identity")
    return reports[0]


def collect_cm_window(report: dict, request: dict, vdd: float, index: bool = False) -> tuple[dict, list[str]]:
    """-> ({corner_id: {mcN: {label: dv}}}, issues), keyed by identity, never
    by position. A sample contributes only when it carries every one of the
    18 named values, finite, with both coordinate read-backs matching its
    labels; anything else is a named issue and the sample is excluded."""
    issues = (check_cm_index_request(request) + check_cm_index_executor(report) if index
              else check_cm_window_request(request) + check_cm_window_executor(report))
    declared, got_mc = request.get("monte_carlo") or {}, (report.get("environment") or {}).get("monte_carlo") or {}
    for k in ("n", "seed", "vary"):
        if got_mc.get(k) != declared.get(k):
            issues.append(f"MC_DECLARATION_MISMATCH: {k} requested {declared.get(k)!r}, report says {got_mc.get(k)!r}")
    want = expected_units(request, vdd)
    names = {m["name"] for m in (mk.cm_index_measurements() if index else mk.cm_window_measurements())}
    out: dict = {}
    seen: set = set()
    for c in report.get("corners", []):
        raw = c.get("corner_id")
        cid, sample = corner_id(raw, vdd)
        if (cid, sample) in seen:
            issues.append(f"DUPLICATE_SAMPLE: {raw} appears more than once")
            out.get(cid, {}).pop(sample, None)  # neither copy is trusted
            continue
        seen.add((cid, sample))
        if not sample.startswith("mc") or cid not in want or sample not in want[cid]:
            issues.append(f"UNEXPECTED_SAMPLE: {raw} is not a requested draw")
            continue
        if (c.get("monte_carlo") or {}).get("sample_index") != int(sample[2:]):
            issues.append(f"SAMPLE_IDENTITY_MISMATCH: {raw} carries monte_carlo {c.get('monte_carlo')!r}")
            continue
        if c.get("status") != "pass":
            issues.append(f"FAILED_SAMPLE: {raw} -> {c.get('status')}")
            continue
        vals: dict = {}
        bad = []
        for m in c.get("measurements", []):
            if m.get("name") in vals:
                bad.append(f"DUPLICATE_VALUE: {raw} {m.get('name')}")
            vals[m.get("name")] = m.get("value")
        bad += [f"UNEXPECTED_VALUE: {raw} {n!r} is not a six-point label" for n in sorted(set(vals) - names, key=str)]
        bad += [f"INCOMPLETE_SAMPLE: {raw} has no {n}" for n in sorted(names - set(vals))]
        bad += [f"NONFINITE_VALUE: {raw} {n} = {vals[n]!r}" for n in sorted(names & set(vals)) if not _finite(vals[n])]
        if not bad:
            for label, (vcmd, vd, _) in mk.CM_WINDOW_POINTS.items():
                if abs(vals[f"xcm_{label}"] - vcmd) > CM_COORD_TOL_V or abs(vals[f"xvd_{label}"] - vd) > CM_COORD_TOL_V:
                    bad.append(f"COORDINATE_MISMATCH: {raw} {label} read back vcmd={vals[f'xcm_{label}']!r} "
                               f"vd={vals[f'xvd_{label}']!r}, labelled vcmd={vcmd!r} vd={vd!r}")
        if bad:
            issues += bad
            continue
        out.setdefault(cid, {})[sample] = {label: vals[f"dv_{label}"] for label in mk.CM_WINDOW_POINTS}
    for cid, smp in want.items():
        for s in sorted(smp):
            if (cid, s) not in seen:
                issues.append(f"MISSING_SAMPLE: {cid}/{s} has no result")
    return out, issues


def derive_cm_window_draw(dv: dict) -> dict:
    """ONE draw's six differential outputs -> per common mode p the gain
    A_p = (dv_p(2m) - dv_p(0))/0.002 and offset V_os,p = -dv_p(0)/A_p, plus
    the paired deltas V_os,dn - V_os,mid and V_os,up - V_os,mid of that same
    draw. Raises ValueError(code, detail) on a non-positive/non-finite gain."""
    d: dict = {}
    for p in CM_WINDOW_COMMON_MODES:
        v0, v1 = dv[f"{p}_0"], dv[f"{p}_2m"]
        gain = (v1 - v0) / mk.CM_WINDOW_VD_STEP_V
        if not _finite(gain) or gain <= 0:
            raise ValueError("INVALID_GAIN", f"{p} gain = {gain!r}")
        vos = -v0 / gain
        if not _finite(vos):
            raise ValueError("NONFINITE_DERIVED", f"{p} offset = {vos!r}")
        d[f"av_{p}"], d[f"vos_{p}"] = gain, vos
    d["dvos_dn"] = d["vos_dn"] - d["vos_mid"]
    d["dvos_up"] = d["vos_up"] - d["vos_mid"]
    return d


def derive_cm_window(samples: dict) -> tuple[dict, list[str]]:
    """Population statistics per PVT point, named as the bench's tb.json
    `measure` (population sigma, as everywhere in this tool). Any invalid
    draw drops its whole PVT point with a named problem."""
    pstd, mean = statistics.pstdev, statistics.fmean
    res: dict = {}
    problems: list[str] = []
    for cid in sorted(samples):
        draws, bad = [], []
        for key in sorted(samples[cid], key=lambda s: int(s[2:])):
            try:
                draws.append(derive_cm_window_draw(samples[cid][key]))
            except ValueError as e:
                bad.append(f"{e.args[0]}: {cid}/{key} {e.args[1]}")
        if bad or not draws:
            problems += bad or [f"EMPTY_POINT: {cid} has no draws"]
            continue
        col = {k: [d[k] for d in draws] for k in draws[0]}
        out = _eval_outputs(cid, {
            "n_samples": lambda: len(draws),
            "sig_vos_mid_mv": lambda: pstd(col["vos_mid"]) * 1e3,
            "mean_vos_mid_uv": lambda: mean(col["vos_mid"]) * 1e6,
            "mean_dvos_dn_uv": lambda: mean(col["dvos_dn"]) * 1e6,
            "sig_dvos_dn_uv": lambda: pstd(col["dvos_dn"]) * 1e6,
            "mean_dvos_up_uv": lambda: mean(col["dvos_up"]) * 1e6,
            "sig_dvos_up_uv": lambda: pstd(col["dvos_up"]) * 1e6,
            "av_dn_mean": lambda: mean(col["av_dn"]),
            "av_mid_mean": lambda: mean(col["av_mid"]),
            "av_up_mean": lambda: mean(col["av_up"]),
            "av_sigma_pct": lambda: pstd(col["av_mid"]) / mean(col["av_mid"]) * 100,
        }, problems)
        if out is not None:
            res[cid] = out
    return res, problems


def derive(bench: str, tb, legs: dict[str, dict]) -> tuple[dict, list]:
    """-> ({corner_id: {derived name: value}}, problems).

    Derived outputs are validated like the raw ingredients: an arithmetic
    failure or a non-finite result drops that corner with a named problem.
    Only missing inputs accepted by the collector for that corner allow an
    output to be skipped. An unexpected missing input still fails evaluation."""
    problems: list[str] = []
    for leg, (_, bad) in legs.items():
        problems += [f"leg {leg}: {cid} -> {st}" for cid, st in bad]
    every = set.union(*(set(v[0]) for v in legs.values())) if legs else set()
    ids = sorted(set.intersection(*(set(v[0]) for v in legs.values())) if legs else set())
    for leg, (c, _) in legs.items():
        for cid in sorted(every - set(c)):
            problems.append(f"MISSING_LEG_CORNER: leg {leg} has no result for {cid}")
    res: dict = {}
    if bench in ("comparator-kickback", "comparator-regeneration", "comparator-avg-power", mk.KICK_10K_BENCH):
        raw = legs["main"][0]
        omitted = FLEET_OMITTED_MEASURES.get(bench, ())
        guarded = bench in CHECK_GUARDED_BENCHES
        for cid in ids:
            inputs = raw[cid][""]
            unreached = {name for name, value in inputs.items() if value is None}
            env = dict(MATH, **{name: value for name, value in inputs.items() if name not in unreached})
            thunks = {}
            for name, expr in tb.measure.items():
                if name in omitted:
                    continue
                if unreached:
                    missing = _expr_names(expr) - env.keys()
                    if missing and missing <= unreached:
                        continue
                thunks[name] = (lambda expr=expr: eval(expr.replace("^", "**"), {"__builtins__": {}}, env))
            d = _eval_outputs(cid, thunks, problems)
            if d is None:
                continue
            if guarded:
                guard = scalar_bound_failures(getattr(tb, "checks", None) or {}, d)
                if guard:
                    problems += [f"GUARD_FAILED: {cid} {g}" for g in guard]
                    continue
            res[cid] = gate_reverse(d)
        return res, problems
    if bench == "comparator-preamp-noise":
        for cid in ids:
            n, a = legs["noise"][0][cid][""], legs["ac"][0][cid][""]
            if not _finite(a.get("av_dc")) or a["av_dc"] == 0:
                problems.append(f"ZERO_GAIN: {cid} av_dc = {a.get('av_dc')!r}")
                continue
            d = _eval_outputs(cid, {
                "av_dc": lambda: a["av_dc"],
                "onoise_uv": lambda: n["onoise_total"] * 1e6,
                "vn_in_uv": lambda: n["onoise_total"] / a["av_dc"] * 1e6,
                "inoise_band_uv": lambda: n["inoise_total"] * 1e6,
            }, problems)
            if d is not None:
                res[cid] = d
        return res, problems
    if bench == "comparator-offset-tran":
        return derive_offset_tran(tb, legs["main"][0], ids, problems), problems
    # offset-mc: population statistics over the draws. Per draw, gain from the
    # 0 mV and +2 mV points of one dc sweep (same draw), voa = -dv0/gain --
    # the bench's `voa` at vcmd = 0.
    pstd = statistics.pstdev
    for cid in ids:
        smp = list(legs["main"][0][cid].values())
        try:
            ava = [(s["dv1"] - s["dv0"]) / 2e-3 for s in smp]
            if not all(_finite(g) for g in ava):
                problems.append(f"NONFINITE_DERIVED: {cid} per-draw gain")
                continue
            zero = [k for k, g in zip(legs["main"][0][cid], ava) if g == 0]
            if zero:
                problems += [f"ZERO_GAIN: {cid}/{k} gain = 0" for k in zero]
                continue
            voa = [-s["dv0"] / g for s, g in zip(smp, ava)]
            sig = pstd(voa)
            if not all(_finite(v) for v in voa):
                problems.append(f"NONFINITE_DERIVED: {cid} per-draw voa")
                continue
        except ARITH_ERRORS as e:
            problems.append(f"DERIVE_ERROR: {cid} per-draw gain/voa: {type(e).__name__}: {e}")
            continue
        d = _eval_outputs(cid, {
            "n_samples": lambda: len(smp),
            "sig_vos_mv": lambda: sig * 1e3,
            "vos_3sig_mv": lambda: 3 * sig * 1e3,
            "mean_vos_uv": lambda: statistics.fmean(voa) * 1e6,
            "av_mean": lambda: statistics.fmean(ava),
            "av_sigma_pct": lambda: pstd(ava) / statistics.fmean(ava) * 100,
        }, problems)
        if d is not None:
            res[cid] = d
    return res, problems


def regrade_provenance(work: Path, b: dict, manifest: Path, bundle: Path) -> dict:
    """Bind the reports and each regraded request to the archived execution."""
    if not (bundle.is_file() and manifest.is_file()):
        refuse("REGRADE_MISMATCH", "the original execution manifest and source bundle must both be files")
    entries = json.loads(manifest.read_text())["entries"]
    bundle_sha = mk.sha256_file(bundle)
    bundle_names = [e["name"] for e in entries if e["sha256"] == bundle_sha
                    and Path(e["name"]).name == mk.BUNDLE_NAME]
    if len(bundle_names) != 1:
        refuse("REGRADE_MISMATCH", f"{bundle} must match one source bundle in {manifest}")
    original = json.loads(bundle.read_text())
    directory = Path(bundle_names[0]).parent
    archived = {e["name"]: e["sha256"] for e in entries}

    def digest(path: Path, leaf: str) -> str:
        sha = mk.sha256_file(path) if path.is_file() else None
        if not sha or archived.get((directory / leaf).as_posix()) != sha:
            refuse("REGRADE_MISMATCH", f"{path} does not match {directory / leaf} in {manifest}")
        return sha

    if original["requests"].keys() != b["requests"].keys():
        refuse("REGRADE_MISMATCH", "request set differs from original execution")
    for field in ("bench", "phase", "dut", "testbench", "parameters", "probe"):
        if original.get(field) != b.get(field):
            refuse("REGRADE_MISMATCH", f"{field} differs from original execution")
    if original["staged"]["design.ngspice"] != b["staged"]["design.ngspice"]:
        refuse("REGRADE_MISMATCH", "design.ngspice differs from original execution")

    reports = {}
    for n, current in b["requests"].items():
        old = original["requests"][n]
        # The packed main phases overwrote their probe body filenames. The
        # per-request body digest survives in the original bundle for both.
        if any(current[k] != old[k] for k in ("leg", "vdd", "netlist_sha256")):
            refuse("REGRADE_MISMATCH", f"{n}: leg, supply or simulated body changed")
        original_request = staged_path(bundle.parent, old["request"])
        if digest(original_request, old["request"]) != old["request_sha256"]:
            refuse("REGRADE_MISMATCH", f"{n}: original request disagrees with its bundle")
        before = json.loads(original_request.read_text())
        after = json.loads(staged_path(work, current["request"]).read_text())
        if before["netlist"] != old["netlist"]:
            refuse("REGRADE_MISMATCH", f"{n}: original request names a different body")
        before["netlist"] = current["netlist"]
        if old["leg"] == "main" and b["dut"]["provenance"] == "extracted":
            nullable = mk.UNREACHED_NULL_MEASURES.get(b["bench"], ())
            for prior, new in zip(before["measurements"], after["measurements"]):
                if prior["name"] in nullable and "on_unreached" not in prior and new.get("on_unreached") == "null":
                    prior["on_unreached"] = "null"
        if mk.canonical_sha256(before) != mk.canonical_sha256(after):
            refuse("REGRADE_MISMATCH", f"{n}: regrade request differs from the executed request")
        leaf = f"report-{n}.json"
        sha = digest(work / leaf, leaf)
        rep = json.loads((work / leaf).read_text())
        reports[leaf] = {"sha256": sha, "klt_version": (rep.get("provenance") or {}).get("klt_version")}
    return {"original_manifest": mk.repo_rel(manifest.resolve()) or str(manifest),
            "original_bundle_name": bundle_names[0], "original_bundle_sha256": bundle_sha,
            "original_bundle_origin_commit": original["origin"]["commit"],
            "original_reports": reports}


def regrade_lines(g: dict, tool: str) -> list[str]:
    versions = sorted({str(r["klt_version"]) for r in g["original_reports"].values()})
    return [
        f"- **Regrade, no simulation executed**: the recorder regraded archived reports (installed CLI: {tool}). "
        "**Commit** above is the regrade request bundle's commit, not the commit that was simulated.",
        f"- **Original execution**: manifest `{g['original_manifest']}` (its summary names the probe-request and "
        f"main-request commits); original main source bundle sha256 `{g['original_bundle_sha256']}`, commit "
        f"`{g['original_bundle_origin_commit']}`; klt version(s) the {len(g['original_reports'])} reports "
        f"carry: {', '.join(f'`{v}`' for v in versions)} (per report in the JSON twin, `regrade`).",
    ]


def column_union(tb, derived: dict) -> list[str]:
    """Result-table columns: every quantity ANY corner derived, in manifest
    order (extras, e.g. `dut_vos_v`, last), independent of corner order."""
    seen: dict = {}
    for d in derived.values():
        seen.update(dict.fromkeys(d))
    return [n for n in tb.measure if n in seen] + [n for n in seen if n not in tb.measure]


def dispatch(work: Path, names: list[str], *, backend=None, sim_command=("klt", "sim")) -> None:
    """Submit every request concurrently (each is a batch job on the fleet)."""
    if backend is None:
        backend = os.environ.get("KLT_SIM_BACKEND", "")
    if backend not in ("batch", "remote"):
        raise SystemExit(
            f"KLT_SIM_BACKEND={backend!r}: refusing to run a multi-unit grid on a "
            "local backend (shared dispatch worker). Export KLT_SIM_BACKEND=batch."
        )
    procs = {}
    for n in names:
        # The child inherits its own copy of each fd, so the parent closes its handles at once.
        # `--backend <env>` is passed EXPLICITLY: without it `klt sim` keeps
        # single-unit requests local on its own policy, and the extracted
        # flow's per-PVT-point main requests (one unit each, issue #374)
        # would silently become a 45-way local ngspice grid on a shared
        # dispatch worker instead of fleet jobs.
        with (work / f"report-{n}.json").open("w") as out, (work / f"stderr-{n}.txt").open("w") as err:
            procs[n] = subprocess.Popen(
                [*sim_command, "--backend", backend, "-o", str(work / f"out-{n}"),
                 str(work / f"request-{n}.json"), "--format", "json"],
                stdout=out,
                stderr=err,
            )
    for n, pr in procs.items():
        rc = pr.wait()
        if not (work / f"report-{n}.json").read_text().strip():
            raise SystemExit(f"klt sim request {n} failed (rc={rc}):\n{(work / f'stderr-{n}.txt').read_text()}")
        print(f"request {n}: klt sim rc={rc}", flush=True)


# --- extracted binding: the two-phase dut_vos referral (issue #374) -------- #

def names_from_bundle(b: dict, leg: str | None = None) -> dict:
    """A bundle's request-SET naming: {name: (leg, vdd)} from its own request
    entries. Used for the extracted flow, whose naming is per-supply (probe
    leg) and per-PVT-point (main leg) instead of the schematic path's
    per-supply-per-LEGS pattern; verify_staged re-hashes the bundle against
    the staged files before anything trusts it."""
    out = {}
    for n, r in (b.get("requests") or {}).items():
        if leg is not None and r.get("leg") != leg:
            continue
        out[n] = (r["leg"], float(r["vdd"]))
    return out


def vos_from_tflip(t_flip: float, vspan: float, tramp: float) -> float:
    """Invert the probe's linear ramp: vrmp is `pwl(0 -vspan tramp +vspan)`,
    so the ramp value at the flip is exactly this line -- the same inversion
    `layout/pex/pex_measure.py` ships (issue #164). A flip beyond the ramp
    inverts outside +-vspan; the caller refuses such a point rather than
    trust a crossing the clamped ramp produced."""
    return -vspan + 2.0 * vspan * t_flip / tramp


def derive_probe_results(work: Path, b: dict, probe_names: dict) -> dict:
    """Phase-1 probe reports -> the workdir's probe-results file (issue #374).

    Every probe unit must come back clean (`collect_checked`, the same
    coverage codes as the main legs); any gap or missing `t_flip` aborts the
    campaign HERE, loudly and by name, before a single main-leg unit burns
    fleet time -- never a silent fall back to `dut_vos = 0`, which would
    measure a different operating condition than DR-0006 defines. A point
    whose inverted vos reaches the ramp span has had the ramp clamp before
    its decision flipped and is refused for the same reason."""
    sec = b["probe"]
    deck = staged_path(work, f"{b['testbench']['staged_dir']}/{sec['probe_deck']}")
    vspan, tramp, _, _ = mk.probe_deck_spans(deck.read_text())
    if abs(vspan - sec["vspan_v"]) > 1e-12 or abs(tramp - sec["tramp_s"]) > 1e-12:
        raise SystemExit(f"PROBE_SPAN_MISMATCH: staged deck vspan/tramp {vspan!r}/{tramp!r} vs "
                         f"bundle {sec['vspan_v']!r}/{sec['tramp_s']!r}")
    vos: dict[str, float] = {}
    for n in sorted(probe_names):
        leg, v = probe_names[n]
        req = json.loads((work / b["requests"][n]["request"]).read_text())
        rep = json.loads((work / f"report-{n}.json").read_text())
        ok, _bad, issues = collect_checked(rep, req, v, tag=n)
        if issues:
            raise SystemExit("PROBE_LEG_INCOMPLETE: the offset probe did not return every unit "
                             "cleanly; failing the campaign here, before any main-leg fleet "
                             "time:\n  " + "\n  ".join(issues[:40]))
        for cid, smp in ok.items():
            t_flip = smp[""].get("t_flip")
            if not _finite(t_flip):
                raise SystemExit(f"PROBE_NO_TRIP_POINT: {cid} has no finite t_flip -- failing the "
                                 "campaign here, never falling back to dut_vos = 0")
            value = vos_from_tflip(t_flip, vspan, tramp)
            if not math.isfinite(value) or abs(value) >= vspan:
                raise SystemExit(f"PROBE_VOS_OUT_OF_SPAN: {cid} t_flip {t_flip!r} inverts to "
                                 f"{value!r} (vspan {vspan!r}) -- the ramp had clamped before the "
                                 "decision flipped; the point fails")
            vos[cid] = value
    results = {
        "schema": mk.PROBE_RESULTS_SCHEMA,
        "bench": b["bench"],
        "dut": b["dut"]["dut_id"],
        "vspan_v": vspan, "tramp_s": tramp,
        "vos_formula": mk.PROBE_VOS_FORMULA,
        "vos_by_corner": vos,
        "probe_reports": {n: mk.sha256_file(work / f"report-{n}.json")
                          for n in sorted(probe_names)},
    }
    (work / mk.PROBE_RESULTS_NAME).write_text(
        json.dumps(results, indent=1, allow_nan=False) + "\n")
    return results


def operating_point_args(a) -> list[str]:
    """`--vcm` / `--stair-scale` / `--probe-span` for mk_klt_request.py (issue #556)."""
    return ((["--vcm", a.vcm] if a.vcm is not None else [])
            + (["--stair-scale", repr(float(a.stair_scale))] if a.stair_scale is not None else [])
            + (["--probe-span", repr(float(a.probe_span))] if a.probe_span is not None else []))


def verify_probe_span(work: Path, b: dict, a) -> None:
    """A `--probe-span` flag and the bundle's recorded widening must agree
    (issue #556): the bundle is the authority, and a bundle whose staged probe
    deck was widened cannot be ingested by a command that does not say so."""
    sec = b.get("probe") or {}
    got = (sec.get("span_widening") or {}).get("vspan_v")
    if a.probe_span is not None and got is None:
        refuse("OVERRIDE_MISMATCH", "--probe-span was given but this bundle's probe deck carries the "
               "committed ramp; the bundle is the authority")
    if got is not None and (a.probe_span is None or abs(float(a.probe_span) - float(got)) > 1e-12):
        refuse("OVERRIDE_MISMATCH", f"--probe-span {a.probe_span!r} against the bundle's widened ramp of "
               f"+-{got!r} V; the bundle is the authority; re-generate or pass the flag")


def verify_operating_point(work: Path, b: dict, a) -> dict:
    """The bundle's `operating_point`, checked against the CLI flags and against
    the `dut_vcm` every generated body simulates (issue #556). A bundle without
    one must have simulated the DUT binding's own common mode."""
    op = (b.get("parameters") or {}).get("operating_point") or {}
    binding_vcm = b["dut"]["params"].get("dut_vcm")
    if b["bench"] in mk.VCM_BENCHES:
        rails = [float(v) for v in (b.get("parameters") or {}).get("supply_v") or []]
        if a.vcm is not None or a.stair_scale is not None:
            asked = mk.resolve_operating_point(b["bench"], binding_vcm, a.vcm, a.stair_scale, rails)
            for key in ("dut_vcm_v", "stair_scale"):
                if asked.get(key) != op.get(key):
                    refuse("OVERRIDE_MISMATCH", f"{key}: the flags ask for {asked.get(key)!r}, the bundle was "
                                                f"generated with {op.get(key)!r}; the bundle is the authority")
        for n, r in sorted((b.get("requests") or {}).items()):
            want = op["dut_vcm_v"][f"{float(r['vdd']):.2f}"] if "vcm" in op else binding_vcm
            got = mk.body_vcm(staged_path(work, r["netlist"]).read_text())
            if abs(got - want) > 1e-12:
                refuse("SOURCE_BUNDLE_INCONSISTENT",
                       f"request {n}: body simulates dut_vcm {got!r}, the bundle states {want!r}")
    elif op:
        refuse("SOURCE_BUNDLE_INCONSISTENT", f"bench {b['bench']!r} takes no operating_point override")
    return op


def operating_point_line(op: dict) -> str:
    parts = []
    if "vcm" in op:
        parts.append(f"input common mode `{op['vcm']}` = "
                     + ", ".join(f"{x:g} V at {v} V supply" for v, x in op["dut_vcm_v"].items())
                     + f", NOT the binding's {op['binding_dut_vcm_v']:g} V")
    if "stair_scale" in op:
        parts.append(f"staircase widened {op['stair_scale']:g}x to +-{5.04 * op['stair_scale']:.4g} mV in "
                     f"{0.16 * op['stair_scale']:.3g} mV steps")
    return "- **Operating point** (issue #556): " + "; ".join(parts) + "."


def dropped_point_lines(dropped: dict) -> list[str]:
    if not dropped:
        return []
    return ["- **Points with no complete population** (issue #556): no sigma is reported and none of these passes any "
            "bound. A trip beyond the staircase is at least that far from zero.", "",
            "  | corner-id | requested | usable | below range | above range | other |", "  |---|---|---|---|---|---|",
            *(f"  | `{c}` | {d['requested']} | {d['usable']} | {d['trip_below_range']} | {d['trip_above_range']} "
              f"| {d['other']} |" for c, d in sorted(dropped.items())), ""]


def run_two_phase(a, work: Path) -> None:
    """The extracted binding's two-phase driver (issue #374).

    Phase 1: `mk_klt_request.py --emit probe` writes the offset_probe
    requests (one per supply point, full process x temperature grid); they
    are verified and dispatched, and their reports are distilled into
    `<work>/probe-results.json` -- aborting there if any probe unit failed or
    produced no trip point. Phase 2: `--emit main --from-probe` regenerates
    the request set with the probed centres baked in. The caller then runs
    the ordinary verify/dispatch/ingest path over the phase-2 bundle, whose
    request set carries BOTH phases."""
    mk_args = [sys.executable, str(HERE / "mk_klt_request.py"), a.bench, str(work),
               "--mc-n", str(a.mc_n)] + (["--dut", a.dut] if a.dut else [])
    # Issue #452: a sensitivity's overrides and corner subset ride along on
    # BOTH phases -- the probe grid must cover exactly the subset the main
    # requests will ask `load_probe_results` for.
    for key, val in (("v-od", a.v_od), ("c-load", a.c_load), ("t-per", a.t_per)):
        if val is not None:
            mk_args += [f"--{key}", repr(float(val))]
    if a.corner_points:
        mk_args += ["--corner-points", *a.corner_points]
    mk_args += operating_point_args(a)
    subprocess.check_call(mk_args + ["--emit", "probe"])
    b1 = load_bundle(work, a.bench)
    probe_names = names_from_bundle(b1, leg="probe")
    if not probe_names:
        raise SystemExit(f"{work / mk.BUNDLE_NAME}: phase 1 produced no probe-leg requests")
    verify_staged(work, b1, probe_names)
    dispatch(work, list(probe_names))
    results = derive_probe_results(work, b1, probe_names)
    print(f"probe phase: {len(results['vos_by_corner'])} points referred "
          f"(vos {min(results['vos_by_corner'].values()):.6g} .. "
          f"{max(results['vos_by_corner'].values()):.6g} V)", flush=True)
    subprocess.check_call(mk_args + ["--emit", "main",
                                     "--from-probe", str(work / mk.PROBE_RESULTS_NAME)]
                          + (["--pack-vos"] if a.pack_vos else []))


def verify_probe_provenance(work: Path, b: dict, names: dict, requests: dict,
                            reports: dict) -> tuple[dict, list[str]]:
    """Re-derive every point's dut_vos from the ARCHIVED probe reports and
    cross-check it against what the main bodies baked (bundle `probe`).

    This closes the provenance loop at ingest: the record's `dut_vos_v`
    column is established by the probe evidence the record archives, not by
    the generator's claim about it. -> (vos_by_corner, problems)."""
    sec = b["probe"]
    problems: list[str] = []
    deck = staged_path(work, f"{b['testbench']['staged_dir']}/{sec['probe_deck']}")
    vspan, tramp, _, _ = mk.probe_deck_spans(deck.read_text())
    if abs(vspan - sec["vspan_v"]) > 1e-12 or abs(tramp - sec["tramp_s"]) > 1e-12:
        problems.append(f"PROBE_SPAN_MISMATCH: staged deck vspan/tramp {vspan!r}/{tramp!r} vs "
                        f"bundle {sec['vspan_v']!r}/{sec['tramp_s']!r}")
    vos: dict[str, float] = {}
    for n in sorted(names):
        leg, v = names[n]
        if leg != "probe":
            continue
        ok, _bad, issues = collect_checked(reports[n], requests[n], v, tag=n)
        problems += [f"probe {i}" for i in issues]
        for cid, smp in ok.items():
            t_flip = smp[""].get("t_flip")
            if _finite(t_flip):
                vos[cid] = vos_from_tflip(t_flip, vspan, tramp)
    for cid, want in sorted((sec.get("vos_by_corner") or {}).items()):
        if cid not in vos:
            problems.append(f"PROBE_VOS_MISSING: {cid} has no probe-derived dut_vos")
        elif abs(vos[cid] - float(want)) > 1e-12:
            problems.append(f"PROBE_VOS_MISMATCH: {cid} probe reports give {vos[cid]!r}, "
                            f"the bundle's baked vos is {want!r}")
    # `--pack-vos` requests (issue #556): the body only declares a default, so
    # what each point ran with is the params value its report echoes.
    for n, (leg, v) in names.items():
        if leg == "probe" or mk.VOS_PARAM not in (requests[n]["corners"].get("params") or {}):
            continue
        for c in reports[n]["corners"]:
            try:
                cid, _ = corner_id(c.get("corner_id"), v)
            except ValueError:
                continue  # collect_checked names it
            ran = (c.get("params") or {}).get(mk.VOS_PARAM)
            if not _finite(ran) or cid not in vos or abs(ran - vos[cid]) > 1e-12:
                problems.append(f"PROBE_VOS_MISMATCH: {cid} ran with dut_vos {ran!r}, "
                                f"probe reports give {vos.get(cid)!r}")
    for n, want in sorted((sec.get("probe_reports") or {}).items()):
        f = work / f"report-{n}.json"
        got = mk.sha256_file(f) if f.is_file() else None
        if got != want:
            problems.append(f"PROBE_REPORT_SHA_MISMATCH: report-{n}.json "
                            f"{str(got)[:16]} != the recorded {str(want)[:16]}")
    return vos, problems


def probe_referral_lines(sec: dict, derived: dict, tb, names: dict,
                         condition: dict | None = None) -> list[str]:
    """The extracted record's dut_vos referral section (issue #374)."""
    vos = {cid: dd["dut_vos_v"] for cid, dd in derived.items() if "dut_vos_v" in dd}
    probe_requests = sorted(n for n, (leg, _) in names.items() if leg == "probe")
    out = [
        f"- **dut_vos referral** (issue #374): every point's overdrive is referred to the DUT's "
        f"own probed trip point -- `{sec['vos_formula']}` from the phase-1 probe reports "
        f"({', '.join(probe_requests)}), ramp vspan {sec['vspan_v']:g} V / tramp "
        f"{sec['tramp_s']:g} s parsed from the staged `{sec['probe_deck']}`."
        + (f" Probed at all {len(vos)} points: range {min(vos.values()):.6g} V "
           f"(`{min(vos, key=vos.get)}`) to {max(vos.values()):.6g} V (`{max(vos, key=vos.get)}`)."
           if vos else " (no probe-derived dut_vos survived verification -- see problems)")
    ]
    wid = sec.get("span_widening")
    if wid:
        out.append(
            f"  - Widened probe ramp (issue #556): the staged deck's ramp is +-{wid['vspan_v']:g} V over "
            f"{wid['tramp_s']:g} s, {wid['factor']:g}x the committed deck's +-{wid['deck_vspan_v']:g} V over "
            f"{wid['deck_tramp_s']:g} s, at the same slew; the committed `{sec['probe_deck']}` is unchanged.")
    # Issue #459: the probe legs of a t_per-overridden bundle ran under the
    # effective clock, so the referral must quote the bundle-derived period
    # (the condition stamp's t_per_s), never the staged manifest's nominal
    # one. A corner-only condition carries no t_per override and keeps the
    # staged-manifest attribution.
    t_per = None
    period_source = "tb.json `t_per`"
    overrides = (condition or {}).get("overrides", {})
    if "t_per" in overrides:
        t_per = condition["t_per_s"]
        period_source = "the bundle's `t_per` override"
    else:
        t_per = tb.params.get("t_per")
    if t_per:
        slope = 2 * sec["vspan_v"] / sec["tramp_s"]
        v_od = overrides.get("v_od", tb.params.get("v_od", 0.0))
        out.append(
            f"  - Probe resolution: the ramp moves {slope:.4g} V/s and the decision updates once "
            f"per {float(t_per) * 1e9:.4g} ns ({period_source}), so the trip point is resolved to "
            f"about {slope * float(t_per) * 1e6:.4g} uV -- against the "
            f"{float(v_od) * 1e3:.4g} mV overdrive it refers.")
    if tb.name != mk.AVG_POWER_BENCH:
        return out
    out.append(
        "- **NOT comparable with the schematic records, and no cross-run band was applied**: "
        "extracted and schematic are different DUTs whose same-named quantities legitimately "
        "differ; `AVG_POWER_CROSS_RUN`/`--compare-local` is a local-vs-fleet executor-drift band "
        "for the SAME binding (issue #372) and is not a bridge across bindings (issue #374). The "
        "post-layout delta against the schematic campaign waits on that campaign's own 45-point "
        "schematic record (issue #373); the worst-corner figures below are this record's alone.")
    return out



def _collect_checked_legs(bench: str, names: dict, reports: dict, requests: dict, *,
                          regrade=False) -> tuple[dict, list, int]:
    """#152's coverage-checked collection over every leg/supply request.

    -> (legs for `derive`, coverage issues, expected PVT points). The expected
    count is derived from the requests' own grids (first leg only: the other
    legs of a bench are the same PVT points)."""
    legs_c: dict = {leg: ({}, []) for leg in LEGS[bench]}
    coverage: list[str] = []
    expected = 0
    for n, (leg, v) in names.items():
        ok, _bad, issues = collect_checked(reports[n], requests[n], v, tag=n, regrade=regrade)
        coverage += issues
        expected += len(expected_units(requests[n], v)) if leg == LEGS[bench][0] else 0
        for cid, smp in ok.items():
            legs_c[leg][0].setdefault(cid, {}).update(smp)
        # failed units are already named FAILED_UNIT in `coverage`
    mcs = {json.dumps(r.get("monte_carlo"), sort_keys=True) for r in requests.values()}
    if len(mcs) > 1:
        coverage.append(f"MC_DECLARATION_MISMATCH: requests disagree on monte_carlo: {sorted(mcs)}")
    return legs_c, coverage, expected


def expected_corner_ids(bench: str, names: dict, requests: dict) -> set[str]:
    """The requested PVT corner ids (first leg, as `_collect_checked_legs` counts them)."""
    ids: set[str] = set()
    for n, (leg, v) in names.items():
        if leg == LEGS[bench][0]:
            ids |= set(expected_units(requests[n], v))
    return ids


def legacy_diagnostic(bench: str, work: Path) -> int:
    """A pre-#151 work dir: print, never publish. Exit 3 (not a record)."""
    tb = htb.load(HERE.parent / bench)  # today's manifest: interpretation aid only
    vdds = hc.supply_points(tb.nominal_supply_v, tb.supply_tolerance)
    names = {f"{leg}-v{v:.2f}": (leg, v) for leg in LEGS[bench] for v in vdds}
    reports = {n: json.loads((work / f"report-{n}.json").read_text()) for n in names}
    requests = {n: json.loads((work / f"request-{n}.json").read_text()) for n in names}
    legs_c, coverage, expected = _collect_checked_legs(bench, names, reports, requests)
    derived, problems = derive(bench, tb, legs_c)
    problems = coverage + problems
    key = SPEC[bench][1] if bench in SPEC else sorted(tb.measure)[0]  # unscored bench: no SPEC row
    print(f"NON-CITABLE DIAGNOSTIC (LEGACY_WORKDIR_UNBOUND): {work} has no {mk.BUNDLE_NAME}; the DUT, "
          "testbench and commit that produced these reports are UNKNOWN. Derived with TODAY's "
          f"sim/{bench}/testbench/tb.json. Not reference evidence; nothing written under sim/.")
    for p in problems[:60]:
        print(f"  problem: {p}")
    for cid, d in derived.items():
        print(f"  {cid}  {key} = {fmt(d[key])}")
    print(f"  ({len(derived)} of {expected} requested PVT points derived)")
    return 3


def _archive_record(bench: str, work: Path, b: dict, tb, vdds, names: dict, unverified: list[str],
                    engine: dict, pdk: dict) -> dict:
    """Record identity, citability and the append-only archive, shared by both
    record writers (issue #254). Call only once a nonempty result is derived and
    every verification has passed. The corner dir is created exclusively (an
    existing record id raises); it receives the bundle, design include, bodies,
    requests, reports and staged-source tree, plus the netlist snapshot."""
    origin = b["origin"]
    ts = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S%f")
    ingest_full, tools_dirty = git_state()
    ingest_sha = ingest_full[:7]  # existing fields stay short, matching historical records
    noncite = []
    if origin["dirty"]:
        noncite.append(f"sources uncommitted at request generation: {', '.join(origin['dirty_paths'])}")
    noncite += [f"origin unverifiable: {u}" for u in unverified]
    noncite += engine["noncite"] + pdk["noncite"]
    if tools_dirty:
        noncite.append(f"derivation tooling (sim/tools, sim/harness) dirty at ingest commit {ingest_sha}")
    sha = origin["commit"][:7]
    r = {"rid": f"{ts}-{sha}", "sha": sha, "exp": SIM / bench, "bundle_sha": mk.sha256_file(work / mk.BUNDLE_NAME),
         "ingest_sha": ingest_sha, "ingest_commit_full": ingest_full, "tools_dirty": tools_dirty, "noncite": noncite,
         "citable": not noncite,
         "engine_floor": {k: v for k, v in engine.items() if k != "noncite"},
         "pdk_qualification": {k: v for k, v in pdk.items() if k != "noncite"}}  # == not (origin dirty or origin unverified or tooling dirty)
    for sub in ("records", "corners", "netlist-snapshots"):
        (r["exp"] / sub).mkdir(exist_ok=True)
    cdir = r["exp"] / "corners" / r["rid"]
    cdir.mkdir()  # exclusive: raises if the id exists
    # Bodies come from the bundle's own request entries: the schematic path
    # names one body per supply point, the extracted two-phase flow (issue
    # #374) additionally carries the probe-phase bodies and one body per
    # PVT point.
    bodies = sorted({req["netlist"] for req in (b.get("requests") or {}).values()})
    for f in [mk.BUNDLE_NAME, "design.ngspice"] + bodies \
            + [f"request-{n}.json" for n in names] + [f"report-{n}.json" for n in names] \
            + ([mk.PROBE_RESULTS_NAME] if (work / mk.PROBE_RESULTS_NAME).is_file() else []):
        shutil.copy2(work / f, cdir / f)
    shutil.copytree(work / mk.SOURCES_DIR, cdir / mk.SOURCES_DIR)
    snap = r["exp"] / "netlist-snapshots" / f"{r['rid']}.spice"
    snap.write_text(staged_path(work, b["dut"]["staged_netlist"]).read_text()
                    + "\n* ---- testbench fragment ----\n" + tb.netlist.read_text())
    return r


def _provenance(r: dict, bench: str, b: dict, drift: list[str], link_notes: list[str]) -> dict:
    """The record JSON fields common to both writers (identity, DUT, testbench,
    source bundle, ingest); each caller composes its own fields around them."""
    d, t, origin = b["dut"], b["testbench"], b["origin"]
    return {
        "record_id": r["rid"], "bench": bench, "commit": r["sha"], "dirty": bool(origin["dirty"]),
        "citable": r["citable"], "not_citable_reasons": r["noncite"],
        "dut": {
            "dut_id": d["dut_id"], "dut_provenance": d["provenance"], "dut_netlist": d["netlist"],
            "dut_netlist_sha256": d["netlist_sha256"], "dut_params": d["params"],
            "dut_selector": d.get("selector"), "dut_binding_config": d["binding_config"],
            "dut_binding_entry_sha256": d["binding_entry_sha256"],
        },
        "testbench": {"dir": t["dir"], "netlist": t["netlist"], "netlist_sha256": t["netlist_sha256"],
                      "manifest_sha256": t["manifest_sha256"]},
        "source_bundle": {"file": f"corners/{r['rid']}/{mk.BUNDLE_NAME}", "sha256": r["bundle_sha"],
                          "schema": b["schema"], "version": b["version"],
                          "origin_commit": origin["commit"], "origin_dirty_paths": origin["dirty_paths"],
                          "origin_pinned_sources": sorted(origin.get("pinned_sources") or [])},
        "ingest": {"commit": r["ingest_sha"], "commit_full": r.get("ingest_commit_full"), "tools_dirty": r["tools_dirty"], "source_drift": drift,
                   "linkage_notes": link_notes, "engine_floor": r["engine_floor"],
                   "pdk_qualification": r["pdk_qualification"]},
    }



def reproduce_line(bench: str, b: dict, r: dict, tb, *, supplemental=False, regrade=None) -> str:
    """Shared `Reproduce` bullet for both record writers (issue #272).

    Built from the verified source bundle (MC count, DUT selector, grid) and
    the ingestion identity -- never from today's CLI defaults, so a non-default
    N or DUT cannot silently regenerate as N=200 / the default DUT. Names the
    full origin and ingest commits; when they differ, explains that the request
    set is regenerated from the origin sources while the derivation runs on
    the ingest tooling. A bundled grid that differs from the CLI defaults is
    replayed from the archived requests rather than by a default command."""
    origin_commit = b["origin"]["commit"]
    ingest_commit = r.get("ingest_commit_full") or r["ingest_sha"]  # full SHA; short only if unavailable
    params, sel = b.get("parameters") or {}, b["dut"].get("selector")
    args = bench
    if params.get("mc_n") is not None:
        args += f" --mc-n {params['mc_n']}"
    if sel:
        args += f" --dut {sel}"
    # Issue #452: a sensitivity run's selection flags ride on the Reproduce
    # line itself (the #362 rule) -- the overrides and corner subset are part
    # of the run's identity, and at --from-report ingest they are validated
    # against the bundle (an OVERRIDE_MISMATCH refuses), so this command both
    # states and replays the condition.
    if bench == mk.AVG_POWER_BENCH:
        for key in mk.AVG_POWER_OVERRIDE_PARAMS:
            if key in (params.get("overrides") or {}):
                args += f" --{key.replace('_', '-')} {params['overrides'][key]!r}"
        if params.get("corner_points"):
            args += " --corner-points " + " ".join(params["corner_points"])
    op = params.get("operating_point") or {}
    args += (f" --vcm {op['vcm']}" if "vcm" in op else "") + (
        f" --stair-scale {op['stair_scale']!r}" if "stair_scale" in op else "")
    args += " --pack-vos" if (b.get("probe") or {}).get("pack_vos") else ""
    wid = (b.get("probe") or {}).get("span_widening")
    args += f" --probe-span {wid['vspan_v']!r}" if wid else ""
    if supplemental:
        args += " --supplemental"
    if regrade:
        rid = r["rid"]
        manifest = f"manifests/artifacts/{bench}-{rid}.manifest.json"
        original = shlex.quote(regrade["original_manifest"])
        return (f"- **Reproduce**: From the checkout containing these manifests, restore the two archives "
                f"with `KLT_ARTIFACT_BROKER` set. Use the recorder from ingest commit `{ingest_commit}`. "
                "The first archive supplies the regrade requests and reports. The second supplies the "
                "original source bundle and executed requests. Incomplete coverage produces a record and exit 1.\n\n"
                "```sh\nset -e\narchive=$(mktemp -d)\n"
                f'klt artifact get {manifest} --all -o "$archive"\n'
                f'klt artifact get {original} --all -o "$archive"\n'
                f'python3 sim/tools/klt_record.py {args} '
                f'--from-report "$archive/sim/{bench}/records/{rid}/corners" '
                f'--regrade-of {original} --regrade-bundle "$archive"/'
                f'{shlex.quote(regrade["original_bundle_name"])}\n```')
    cmd = f"KLT_SIM_BACKEND=batch python3 sim/tools/klt_record.py {args}"
    bundled = {k: params.get(k) for k in ("corners", "temperatures_c", "supply_tolerance")}
    bundled["temperatures_c"] = [float(t) for t in bundled["temperatures_c"] or []]
    try:
        bundled["supply_v"] = _bundled_vdds(b, tb)
        default_grid = {"corners": [c.name for c in hc.resolve_corners(list(tb.corners))],
                        "temperatures_c": [float(t) for t in tb.temperatures_c],
                        "supply_tolerance": tb.supply_tolerance,
                        "supply_v": hc.supply_points(tb.nominal_supply_v, tb.supply_tolerance)}
    except Exception:  # unresolvable defaults: do not claim a default command reproduces it
        default_grid = None
    rid = r["rid"]
    out = f"- **Reproduce**: origin commit `{origin_commit}`; ingested at commit `{ingest_commit}`. "
    if default_grid is not None and bundled == default_grid:
        out += f"At the origin commit: `{cmd}`."
    else:
        out += (f"The bundled grid ({json.dumps(bundled, sort_keys=True)}) differs from the CLI defaults, so no default "
                f"command reproduces it: replay the archived requests `corners/{rid}/request-*.json` (with their "
                f"`body-*.spice` and `{mk.SOURCES_DIR}/`) through `klt sim`, then ingest with "
                f"`python3 sim/tools/klt_record.py {args} --from-report <workdir>`; copy the whole "
                f"`corners/{rid}/` directory as `<workdir>`, since `--from-report` also needs its "
                f"`{mk.BUNDLE_NAME}` and `design.ngspice`.")
    q = r.get("pdk_qualification")
    if q:
        req = q["required"]
        out += (f" PDK qualification: required `{req['pdk_variant']}` / open_pdks `{req['open_pdks']}` "
                f"({q['required_source']}); executor-reported {json.dumps(q['observed'])}"
                + ("; DIAGNOSTIC OVERRIDE (`--allow-pdk-drift`), not citable." if q["override"]
                   else "; every leg matched. Replaying needs an executor reporting this exact revision."))
    if not same_commit(origin_commit, ingest_commit):
        out += (f" The origin commit (`{origin_commit}`) produced the requests and sources; the derivation tooling ran at "
                f"the ingest commit (`{ingest_commit}`). To replay, check out the origin commit for the simulation sources "
                f"(or use the archived requests above), then derive with the ingest-commit `sim/tools` and `sim/harness`.")
    return out


def _load_bundle_context(work: Path, bench: str, dut_arg: str | None) -> tuple[dict, htb.Testbench]:
    """The source bundle and its STAGED manifest (originating manifest +
    `measure`): every identity below comes from the bundle written at request
    time -- not from today's checkout (issue #151). Shared pre-derivation step
    of both record writers; it stops at `load_bundle`, so a bundleless work
    dir refuses before any other ingest flag is read."""
    b = load_bundle(work, bench)
    check_dut_selection(b, dut_arg)
    return b, htb.load(staged_path(work, b["testbench"]["staged_dir"]))


def _bundled_vdds(b: dict, tb) -> list[float]:
    """The supply rails of a request set. The supply split is the one grid
    dimension that lives in the request-SET naming (one request per supply
    point, the rail baked into each body), so unlike process/temperature it
    cannot be read back from a single request: take it from the bundle's own
    recorded grid (#152: the expected grid comes from the bundled requests,
    never a hard-coded count), so a set generated with --supply-v /
    --supply-tolerance restricts -- the case reproduce_line's replay guidance
    already describes -- instead of refusing; full-rail bundles (every
    committed record) are unaffected. The staged manifest's nominal +/-
    tolerance rails serve a bundle that records none."""
    bundled = (b.get("parameters") or {}).get("supply_v")
    return ([float(v) for v in bundled] if bundled
            else hc.supply_points(tb.nominal_supply_v, tb.supply_tolerance))


def _qualify_reports(work: Path, b: dict, names: dict, a) -> tuple:
    """Load a finished work dir's reports and bundled (hash-verified) requests
    and run the qualification sequence both record writers share -- report
    linkage, ngspice floor, PDK identity, origin commit, source drift --
    -> (reports, requests, link_notes, engine, pdk, unverified, drift). One
    copy of the sequence, so a qualification check cannot land in one writer
    and be missed in the other."""
    reports = {n: json.loads((work / f"report-{n}.json").read_text()) for n in names}
    link_notes = verify_reports(work, b, names, reports)
    engine = check_engine_floor(b, reports, a.allow_engine_drift)
    pdk = check_pdk_identity(work, b, reports, a.allow_pdk_drift)
    unverified = verify_origin_commit(b)
    drift = checkout_drift(b)
    # The expected grid comes from the bundled requests, never from a
    # hard-coded count (#152).
    requests = {n: json.loads((work / b["requests"][n]["request"]).read_text()) for n in names}
    return reports, requests, link_notes, engine, pdk, unverified, drift


def mint_cm_index(a) -> int:
    """Issue #218: append-only record for the monotonic-index common-mode
    bench. UNSCORED: no ratified bound exists, so there is no target/stretch
    verdict and the consumer's rejection verdict stays Unknown. Full coverage
    is claimed only when every requested PVT point is complete (`complete`)
    AND the derived points are exactly the staged manifest's full PVT grid
    AND the source identity is citable; a --corners / --temps / --supply-v /
    --supply-tolerance restricted bundle mints a complete record of its own
    points with `full_coverage` and `reference` false. Draws are joined by
    identity inside one report (`collect_cm_index`), never pooled across
    requests."""
    bench = a.bench
    work = Path(a.from_report or a.work or f"/tmp/klt-{bench}").resolve()
    if not a.from_report:
        work.mkdir(parents=True, exist_ok=True)
        subprocess.check_call([sys.executable, str(HERE / "mk_klt_request.py"), bench, str(work),
                               "--mc-n", str(a.mc_n)] + (["--dut", a.dut] if a.dut else []))
    b, tb = _load_bundle_context(work, bench, a.dut)
    d, t = b["dut"], b["testbench"]
    vdds = _bundled_vdds(b, tb)
    names = {f"main-v{v:.2f}": ("main", v) for v in vdds}
    verify_staged(work, b, names)
    if not a.from_report:
        dispatch(work, list(names))
    reports, requests, link_notes, engine, pdk, unverified, drift = _qualify_reports(work, b, names, a)
    samples: dict = {}
    issues: list[str] = []
    requested_grid = set()
    for n, request in requests.items():
        v = float(b["requests"][n]["vdd"])
        pair_cm_window_reports([reports[n]])  # one report per supply point, by construction
        got, iss = collect_cm_index(reports[n], request, v)
        issues += [f"{n}: {i}" for i in iss]
        requested_grid.update(_requested_pvt_points(request, v))
        for cid, smp in got.items():
            samples.setdefault(cid, {}).update(smp)
    expected = len(requested_grid)
    mcs = {json.dumps(r.get("monte_carlo"), sort_keys=True) for r in requests.values()}
    if len(mcs) > 1:
        issues.append(f"MC_DECLARATION_MISMATCH: requests disagree on monte_carlo: {sorted(mcs)}")
    derived, dprob = derive_cm_window(samples)
    problems = issues + dprob
    complete = not problems and len(derived) == expected
    # Display IDs round voltage and temperature. Compare the verified physical
    # coordinates before granting full-grid reference status (issue #480).
    try:
        manifest_grid = {(p.corner.name, p.temp_c, p.vdd) for p in hc.build_grid(
            hc.resolve_corners(list(tb.corners)), tb.temperatures_c,
            hc.supply_points(tb.nominal_supply_v, tb.supply_tolerance))}
    except Exception:
        manifest_grid = None
    full_grid = requested_grid == manifest_grid
    if not derived:
        print("\n".join(["no complete PVT point: nothing derived, no record written"] + problems[:60]), file=sys.stderr)
        raise SystemExit(f"EMPTY_RESULT: {bench} produced no complete PVT point; refusing to publish a record")
    r = _archive_record(bench, work, b, tb, vdds, names, unverified, engine, pdk)
    rid, sha, exp, bundle_sha, ingest_sha, citable, noncite = (
        r[k] for k in ("rid", "sha", "exp", "bundle_sha", "ingest_sha", "citable", "noncite"))
    reference = complete and citable and full_grid
    full = reference
    rem = [rep["environment"].get("remote") for rep in reports.values()]
    ng = sorted({str(rep["environment"].get("engine_version")) for rep in reports.values()})
    mc = next(iter(reports.values()))["environment"].get("monte_carlo", {})
    draws = {cid: d_["n_samples"] for cid, d_ in derived.items()}
    cols = list(next(iter(derived.values())).keys())
    if reference:
        claim = ("COMPLETE: every requested PVT point returned every draw with verified coordinates; "
                 "FULL COVERAGE of the documented 1.55/1.65/1.75 V window, as schematic preamp DC characterization")
    elif not complete:
        claim = "NON-COMPLETE DIAGNOSTIC (full coverage NOT claimed; see INCOMPLETE / FAILED UNITS)" + ("; also NOT CITABLE, see Commit" if not citable else "")
    elif not citable:
        claim = "NOT-CITABLE DIAGNOSTIC (full coverage NOT claimed; source identity not citable, see Commit)"
    else:
        claim = f"Requested PVT points complete ({len(derived)} of {expected}). "
        if manifest_grid is None:
            claim += "Staged manifest coverage could not be determined"
        else:
            overlap = len(requested_grid & manifest_grid)
            claim += (f"Staged manifest points covered ({overlap} of {len(manifest_grid)}). "
                      f"Additional off-grid points ({expected - overlap})")
        claim += ". Exact manifest grid required for reference evidence (full coverage NOT claimed)"
    lines = [
        f"# Record {rid}", "",
        f"- **Record ID**: {rid}",
        f"- **Experiment**: `sim/{bench}/` (klt sim requests, one per supply point: {', '.join(names)})",
        f"- **Topology label**: {a.label or d['dut_id']}",
        f"- **Claim**: {claim}. UNSCORED: no ratified common-mode rejection bound exists; the consumer's rejection verdict stays **Unknown**. Schematic preamp DC only -- not whole-comparator transient, not extracted-layout.",
        f"- **DUT**: `{d['dut_id']}` -- **{d['provenance']}** -- `{d['netlist']}` (sha256 `{d['netlist_sha256']}`), binding `{d['binding_config']}` entry `{d['key']}` (sha256 `{d['binding_entry_sha256'][:16]}`), params {json.dumps(d['params'], sort_keys=True)}",
        f"- **Testbench**: `{t['dir']}/{t['netlist']}` (sha256 `{t['netlist_sha256']}`), manifest sha256 `{t['manifest_sha256'][:16]}`",
        f"- **Commit**: `{sha}` (originating commit, from the source bundle `corners/{rid}/{mk.BUNDLE_NAME}` sha256 `{bundle_sha[:16]}`)"
        + (f" -- **NOT CITABLE until re-minted from a clean commit**: {'; '.join(noncite)}" if noncite else ""),
        f"- **Ingested**: at commit `{ingest_sha}` by `sim/tools/klt_record.py`; report-to-request linkage verified",
        f"- **Source drift since generation**: {', '.join(drift) if drift else 'none'}",
        f"- **Executor**: `klt sim` ({klt_version()}), backend `{os.environ.get('KLT_SIM_BACKEND', '?')}`; remote/batch descriptor(s): `{json.dumps(rem)}`; ngspice engine_version(s) reported: {ng}",
        f"- **Coverage**: {len(derived)} of {expected} PVT points complete; draws per point min {min(draws.values())} / max {max(draws.values())} (requested {mc.get('n')}).",
        f"- **Monte Carlo**: seed {mc.get('seed')}, n = {mc.get('n')} draws requested per PVT point, vary = {mc.get('vary')}. One draw is one `corners[]` entry of one report (one analysis `dc {mk.CM_INDEX_DC_ARGS}` of one instance), joined by `monte_carlo.sample_index`; both coordinate read-backs checked within {CM_COORD_TOL_V:g} V. Seed equality across requests is not used as pairing.",
        "- **Definitions**: per draw, `A_p = (dv_p(2 mV) - dv_p(0))/2 mV`, `Vos_p = -dv_p(0)/A_p`; `dvos_dn/up` = endpoint minus midpoint offset change within the same draw (reported in uV). No rejection ratio is defined. Sigmas are population.",
    ]
    lines += [f"  - linkage note: {n}" for n in link_notes]
    if problems:
        lines += ["- **INCOMPLETE / FAILED UNITS**:"] + [f"  - {p}" for p in problems[:60]]
    lines += ["- **Result**:", "", "  | corner-id | " + " | ".join(f"`{n}`" for n in cols) + " |", "  |---|" + "---|" * len(cols)]
    for cid, dd in derived.items():
        lines.append(f"  | `{cid}` | " + " | ".join(fmt(dd[n]) for n in cols) + " |")
    lines += [
        "",
        reproduce_line(bench, b, r, tb),
        "",
    ]
    (exp / "records" / f"{rid}.md").write_text("\n".join(lines))
    meta = _provenance(r, bench, b, drift, link_notes)
    ingest = meta.pop("ingest")  # this schema places executor/monte_carlo before ingest
    (exp / "records" / f"{rid}.json").write_text(json.dumps({
        **meta,
        "executor": {"remote": rem, "engine_versions": ng, "backend": os.environ.get("KLT_SIM_BACKEND", "?")},
        "monte_carlo": {"n": mc.get("n"), "seed": mc.get("seed"), "vary": mc.get("vary"), "draws_per_point": draws},
        "ingest": ingest,
        "scored": False, "verdict": "Unknown",
        "complete": complete, "outcome": "complete" if complete else "incomplete", "expected_points": expected,
        "full_coverage": full, "reference": reference, "points": len(derived), "problems": problems,
        "derived": derived,
    }, indent=1, allow_nan=False) + "\n")
    print(f"record {rid}: {len(derived)} of {expected} points, complete={complete}, citable={citable}"
          + ("" if citable else " -- NOT CITABLE: " + "; ".join(noncite)))
    if not complete:
        print(f"INCOMPLETE: {len(problems)} problem(s); non-complete diagnostic, full coverage not claimed", file=sys.stderr)
        return 1
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("bench", choices=sorted(LEGS) + [mk.CM_WINDOW_BENCH, mk.CM_INDEX_BENCH])
    ap.add_argument("--work", default=None, help="scratch dir for requests/reports")
    ap.add_argument("--from-report", default=None, help="ingest a finished work dir, skip dispatch")
    ap.add_argument("--mc-n", type=int, default=200)
    ap.add_argument("--dut", default=None, help="DUT binding id/path (e.g. a control netlist), as run_corners.py --dut")
    ap.add_argument("--label", default="", help="free-text topology label stamped in the record")
    ap.add_argument("--allow-engine-drift", action="store_true",
                    help="retain a report set whose ngspice engine/version fails the bundled floor as an "
                         "explicitly NON-CITABLE diagnostic (override recorded); default is to refuse")
    ap.add_argument("--allow-pdk-drift", action="store_true",
                    help="retain a report set whose executor-reported PDK variant / open_pdks revision fails "
                         "qualification as an explicitly NON-CITABLE diagnostic (override recorded); default is to refuse")
    ap.add_argument("--legacy-diagnostic", action="store_true",
                    help="for a --from-report dir with no source bundle: print a NON-CITABLE table, write nothing")
    ap.add_argument("--compare-local", default=None, metavar="LOCAL_RECORD_JSON",
                    help="comparator-avg-power only: signed deltas of the headline quantities against a "
                         "committed local record (cross-run agreement, issue #372); the asserted band "
                         "policy is stated in the minted record")
    ap.add_argument("--v-od", type=float, default=None,
                    help="comparator-avg-power only (issue #452): override tb.json's nominal v_od "
                         "for a DR-0006 item-4 sensitivity record; the record is stamped "
                         "SENSITIVITY-ONLY and can never be read as the nominal condition")
    ap.add_argument("--c-load", type=float, default=None,
                    help="comparator-avg-power only (issue #452): override tb.json's nominal c_load (farad)")
    ap.add_argument("--t-per", type=float, default=None,
                    help="comparator-avg-power only (issue #452): override tb.json's nominal t_per (second) "
                         "-- a clock-rate override; the whole .meas schedule and the period-coupled "
                         "quantities are re-derived from the effective period")
    ap.add_argument("--corner-points", nargs="*", default=None, metavar="CORNER_ID",
                    help="comparator-avg-power only (issue #452): an explicit non-cartesian PVT-point "
                         "subset as ratified corner ids, e.g. tt_27c_3.30v ff_125c_3.63v ss_125c_2.97v")
    ap.add_argument("--vcm", default=None, metavar="V|vdd-V",
                    help="offset-tran and regeneration only (issue #556): input common mode instead of the DUT "
                         "binding's, in volts or as `vdd-<volts>`; stamped into the bundle and the record")
    ap.add_argument("--supplemental", action="store_true",
                    help="record a scored bench's run as supplemental: bounds are shown for comparison only")
    ap.add_argument("--regrade-of", default=None, metavar="MANIFEST",
                    help="with --from-report/re-ingest: the artifact manifest of the original execution; "
                         "every report must match it by sha256")
    ap.add_argument("--regrade-bundle", default=None, metavar="FILE",
                    help="the archived source-bundle.json, with its original request files alongside")
    ap.add_argument("--pack-vos", action="store_true",
                    help="extracted DUT only (issue #556): run the main phase as one fleet job per supply "
                         "(see mk_klt_request.py --pack-vos)")
    ap.add_argument("--stair-scale", type=float, default=None,
                    help="comparator-offset-tran only (issue #556): widen the input staircase by this factor")
    ap.add_argument("--probe-span", type=float, default=None, metavar="VOLTS",
                    help="extracted DUT only (issue #556): widen the trip-point probe's ramp to +-VOLTS "
                         "(see mk_klt_request.py --probe-span); validated against the bundle at ingest")
    a = ap.parse_args()

    if a.regrade_of or a.regrade_bundle:
        if not (a.from_report and a.regrade_of and a.regrade_bundle):
            refuse("BAD_ARGUMENT", "a regrade requires --from-report, --regrade-of and --regrade-bundle")
        if a.bench in (mk.CM_INDEX_BENCH, mk.CM_WINDOW_BENCH) or a.legacy_diagnostic:
            refuse("BAD_ARGUMENT", "a regrade requires a source-bound measurement record")
    if (a.vcm is not None and a.bench not in mk.VCM_BENCHES) or (
            a.stair_scale is not None and a.bench != mk.STAIR_BENCH):
        refuse("BAD_ARGUMENT", f"--vcm is defined for {', '.join(mk.VCM_BENCHES)} and --stair-scale for "
                               f"{mk.STAIR_BENCH} (issue #556)")
    if a.compare_local and a.bench != "comparator-avg-power":
        refuse("BAD_ARGUMENT", "--compare-local is defined for comparator-avg-power only (issue #372)")
    sensitivity_cli = (a.v_od is not None or a.c_load is not None or a.t_per is not None
                       or a.corner_points is not None)
    if sensitivity_cli and a.bench != "comparator-avg-power":
        refuse("BAD_ARGUMENT", "--v-od / --c-load / --t-per / --corner-points are defined for "
                               "comparator-avg-power only (issue #452, DR-0006 item-4 sensitivities)")
    if a.compare_local:
        # Issue #384: the minted record pins its counterparty by sha256, so
        # the target must be a readable record under this bench's records/
        # -- refused here, before any dispatch or ingest, not inside
        # compare_local_record (whose unit tests pass tempdir paths).
        target = Path(a.compare_local).resolve()
        records = (SIM / a.bench / "records").resolve()
        if not target.is_relative_to(records):
            refuse("BAD_ARGUMENT",
                   f"--compare-local must name a committed record under {records} "
                   f"(issue #384: the record pins its counterparty by sha256); "
                   f"resolved target {target} is outside it")
        try:
            target.read_text()
        except OSError as e:
            refuse("BAD_ARGUMENT", f"--compare-local: counterparty record {target} is not readable: {e}")
    if a.bench == mk.CM_INDEX_BENCH:
        return mint_cm_index(a)
    if a.bench == mk.CM_WINDOW_BENCH:
        # Issue #182: refused before any dispatch or ingest, so no evidence
        # record can be minted for it. Even with a capable runner there is no
        # record path yet: full 45-point consumer-window coverage is pending.
        refuse("UNSUPPORTED_EXECUTOR_CAPABILITY",
               mk.cm_window_capability_gap(mk.FLEET_RUNNER_KLT_OBSERVED)
               or f"{a.bench} has no record-minting path yet (full 45-point coverage pending, issue #182)")
    work = Path(a.from_report or a.work or f"/tmp/klt-{a.bench}").resolve()
    # Sensitivity pass-through (issue #452): the flags ride to
    # mk_klt_request.py at generation; at --from-report ingest the bundle is
    # the authority and the same flags are validated AGAINST it below.
    sensitivity_flags: list[str] = []
    for key, val in (("v-od", a.v_od), ("c-load", a.c_load), ("t-per", a.t_per)):
        if val is not None:
            sensitivity_flags += [f"--{key}", repr(float(val))]
    if a.corner_points:
        sensitivity_flags += ["--corner-points", *a.corner_points]
    two_phase = False
    if not a.from_report:
        work.mkdir(parents=True, exist_ok=True)
        if mk.resolve_dut(a.dut).provenance == "extracted":
            # Issue #374: phase 1 (probe requests, dispatch, distillation)
            # then phase 2 (main requests with the probed centres baked).
            # The dispatches happen inside the driver; the flow below only
            # ingests the phase-2 bundle.
            run_two_phase(a, work)
            two_phase = True
        else:
            subprocess.check_call([sys.executable, str(HERE / "mk_klt_request.py"), a.bench, str(work), "--mc-n", str(a.mc_n)] + (["--dut", a.dut] if a.dut else []) + sensitivity_flags + operating_point_args(a))
    elif a.legacy_diagnostic and not (work / mk.BUNDLE_NAME).is_file():
        return legacy_diagnostic(a.bench, work)

    # Every identity below comes from the source bundle written at request
    # time -- not from today's checkout (issue #151).
    b, tb = _load_bundle_context(work, a.bench, a.dut)
    d, t = b["dut"], b["testbench"]
    # Sensitivity condition (issue #452): the BUNDLE's overrides and corner
    # subset govern -- they are what the requests were generated under. CLI
    # flags on an ingest are only a cross-check and a mismatch refuses, so a
    # mis-pasted Reproduce command cannot quietly mint under the wrong
    # condition. apply_avg_power_overrides rescales the period-coupled check
    # bounds and window-baked uW expressions on the loaded STAGED manifest
    # (never the committed tb.json).
    bundle_params = b.get("parameters") or {}
    condition = None
    if bundle_params.get("overrides") or bundle_params.get("corner_points"):
        if a.bench != "comparator-avg-power":
            refuse("SOURCE_BUNDLE_INCONSISTENT",
                   f"{work / mk.BUNDLE_NAME}: carries avg-power sensitivity parameters "
                   f"for bench {a.bench!r}")
        ov = {k: float(v) for k, v in (bundle_params.get("overrides") or {}).items()}
        for key, val in (("v_od", a.v_od), ("c_load", a.c_load), ("t_per", a.t_per)):
            if val is None:
                continue
            flag = key.replace("_", "-")
            if key not in ov:
                refuse("OVERRIDE_MISMATCH",
                       f"--{flag} was given but this bundle carries no {key} override -- the "
                       "bundle is the authority; it was generated without that override")
            if ov[key] != float(val):
                refuse("OVERRIDE_MISMATCH",
                       f"--{flag} {float(val)!r} contradicts the bundle's override "
                       f"{ov[key]!r} -- the bundle is the authority; re-generate or drop the flag")
        condition = (mk.apply_avg_power_overrides(tb, ov) if ov
                     else {"sensitivity_only": True, "overrides": {}})
        if bundle_params.get("corner_points"):
            condition["corner_points"] = list(bundle_params["corner_points"])
    if a.pack_vos and not (b.get("probe") or {}).get("pack_vos"):
        refuse("BAD_ARGUMENT", "--pack-vos packs an extracted DUT's probed dut_vos values, and this request set has "
                               "none packed (a schematic DUT has no probe phase)")
    op = verify_operating_point(work, b, a)
    verify_probe_span(work, b, a)
    tb.params = mk.stair_params(tb.params, op)
    vdds = _bundled_vdds(b, tb)
    if b.get("probe"):
        # Extracted two-phase bundle (issue #374): the request set covers both
        # phases -- per-supply probe requests plus per-PVT-point main
        # requests -- so the naming comes from the hash-verified bundle.
        names = names_from_bundle(b)
        if not any(leg in LEGS[a.bench] for leg, _ in names.values()):
            refuse("PHASE1_BUNDLE_ONLY",
                   f"{work / mk.BUNDLE_NAME} is a phase-1 (probe) bundle: it carries no "
                   "record-minting main leg. Run the phase 2 generation over this workdir "
                   "(mk_klt_request.py --emit main --from-probe), then ingest that.")
    else:
        names = {f"{leg}-v{v:.2f}": (leg, v) for leg in LEGS[a.bench] for v in vdds}
    verify_staged(work, b, names)
    if not a.from_report:
        if two_phase:
            # The probe phase dispatched inside run_two_phase (its reports
            # are already on disk); only the main legs submit here.
            dispatch(work, [n for n in names if names[n][0] in LEGS[a.bench]])
        else:
            dispatch(work, list(names))

    reports, requests, link_notes, engine, pdk, unverified, drift = _qualify_reports(work, b, names, a)
    # The probe leg (issue #374): re-derive every point's dut_vos from the
    # archived probe reports and cross-check what the main bodies baked,
    # BEFORE the derive path runs -- a mismatch here is a provenance problem,
    # not a measurement.
    probe_vos, probe_problems = (None, [])
    if b.get("probe"):
        probe_vos, probe_problems = verify_probe_provenance(work, b, names, requests, reports)
    main_names = {n: nv for n, nv in names.items() if nv[0] in LEGS[a.bench]}
    regrade = (regrade_provenance(work, b, Path(a.regrade_of), Path(a.regrade_bundle))
               if a.regrade_of else None)
    legs_c, coverage, expected = _collect_checked_legs(a.bench, main_names, reports, requests,
                                                      regrade=regrade is not None)
    dropped, population = (drop_incomplete_populations(main_names, reports, requests, legs_c)
                           if a.bench == mk.STAIR_BENCH else ({}, []))
    derived, problems = derive(a.bench, tb, legs_c)
    problems = coverage + probe_problems + population + problems
    if probe_vos:
        # The probed referral is a per-point provenance column of the record
        # (like the local harness's dut_vos_v stamp), not a graded row: it is
        # added after derive's manifest-check guard has run on the measured
        # quantities alone.
        for cid, dd in derived.items():
            if cid in probe_vos:
                dd["dut_vos_v"] = probe_vos[cid]
    complete = not coverage and not problems and len(derived) == expected
    if not derived:
        print("\n".join(["no scorable corner: nothing derived, no record written"] + problems[:60]), file=sys.stderr)
        raise SystemExit(f"EMPTY_RESULT: {a.bench} produced no complete PVT point; refusing to publish a record")

    # Issue #273: functional (latch-decision) correctness, evaluated against
    # the generation-time manifest; separate from coverage, provenance and
    # target compliance, and never folded into `complete` / `reference`.
    decisions = decision_correctness(a.bench, tb, derived, expected_corner_ids(a.bench, names, requests))

    # Cross-run agreement (issue #372): compare against the committed local
    # record BEFORE minting, so the outcome is part of the record itself.
    # The band is same-binding only: an extracted run may not point it at a
    # schematic local record (issue #374's CROSS_BINDING_COMPARISON refusal).
    comparison = (compare_local_record(a.compare_local, derived,
                                       local_provenance=d["provenance"])
                  if a.compare_local else None)

    spec = SPEC.get(a.bench)
    if spec is not None:
        label, key, tgt, stretch, unit = spec
        vals = {cid: dd[key] for cid, dd in derived.items()}
        worst_cid = max(vals, key=vals.get)
        best_cid = min(vals, key=vals.get)
        n_t = sum(v <= tgt for v in vals.values())
        n_s = sum(v <= stretch for v in vals.values())
    else:
        # UNSCORED (issue #372): comparator-avg-power deliberately has no
        # SPEC row -- DR-0006 is proposed, not ratified, and nothing here
        # performs the DR-0002 ratification ceremony.
        label = key = unit = None
    r = _archive_record(a.bench, work, b, tb, vdds, names, unverified, engine, pdk)
    rid, sha, exp, bundle_sha, ingest_sha, citable, noncite = (
        r[k] for k in ("rid", "sha", "exp", "bundle_sha", "ingest_sha", "citable", "noncite"))

    rem = [rep["environment"].get("remote") for rep in reports.values()]
    ng = [rep["environment"].get("engine_version") for rep in reports.values()]
    # Citable REFERENCE evidence needs BOTH gates: exact PVT/MC coverage
    # (#152, `complete`) and verified source identity (#151, `citable`).
    reference = complete and citable
    if reference:
        claim = "REFERENCE"
    elif not complete:
        claim = "NON-COMPLETE DIAGNOSTIC (NOT reference evidence; coverage incomplete, see INCOMPLETE / FAILED UNITS" + ("; also NOT CITABLE, see Commit" if not citable else "") + ")"
    else:
        claim = "NOT-CITABLE DIAGNOSTIC (NOT reference evidence; source identity not citable, see Commit)"
    if decisions is not None and decisions["status"] != "pass":
        claim += (" -- FUNCTIONAL DECISION CHECKS " + {"fail": "FAILED", "incomplete": "INCOMPLETE"}[decisions["status"]]
                  + " (`decision_correctness`, see Decision correctness): NOT functionally verified")
    if spec is not None and a.supplemental:
        claim_line = (f"- **Claim**: {claim}. SUPPLEMENTAL AND UNSCORED: this record scores no row. The {label} "
                      f"row's {tgt:g} {unit} target and {stretch:g} {unit} stretch are used below for comparison "
                      "only; the existing scored citation is unchanged.")
    elif spec is not None and "vcm" in op:
        claim_line = (f"- **Claim**: {claim}. UNSCORED: this input common mode is not the ratified {label} row's "
                      f"{op['binding_dut_vcm_v']:g} V operating point, and no bound is ratified here. The row's {tgt:g} "
                      f"{unit} target and {stretch:g} {unit} stretch are used below for comparison only.")
    elif spec is not None:
        claim_line = (f"- **Claim**: {claim} against the ratified {label} row "
                      f"(README.md#target-specification-ratified-via-dr-0002; target <= {tgt:g} {unit}, "
                      f"stretch <= {stretch:g} {unit}). Scored, not relaxed.")
    elif a.bench == mk.KICK_10K_BENCH:
        claim_line = (f"- **Claim**: {claim}. SUPPLEMENTAL AND UNSCORED: the ratified Kickback row is a 1 kohm source "
                      "and one decision edge (`sim/comparator-kickback/`) and is not scored here. This record gives the "
                      "settled input error before each decision, and the largest disturbance in a settled cycle, with "
                      "10 kohm sources and an 8 MHz strobe.")
    else:
        claim_line = (f"- **Claim**: {claim}. SUPPLEMENTAL AND UNSCORED: this bench scores no row of README.md's "
                      "target specification -- spec/claim-registry.json registers no average-power row, DR-0006 "
                      "stays `proposed -- not ratified`, and nothing here performs the DR-0002 ratification "
                      "ceremony. The manifest's checks are functional decision reads, measurement plumbing and "
                      "DR-0006's own same-run settledness criterion -- none is a spec verdict.")
    if condition:
        # Issue #452: the sensitivity stamp. The overrides and subset are the
        # record's own condition statement -- a reader must not have to open
        # the bundle to learn this is not the nominal DR-0006 condition.
        ov_txt = ", ".join(f"`{k}` = {v!r}" for k, v in sorted(condition["overrides"].items()))
        subset = (", ".join(f"`{p}`" for p in condition["corner_points"])
                  if condition.get("corner_points") else "the full 45-point grid")
        scaled = ""
        if "t_per" in condition["overrides"]:
            scaled = (f" Every period-coupled schedule time (integration window, half split, per-cycle "
                      f"decision reads, quiescent probe, reset-search anchor, transient stop) was "
                      f"re-rendered from the effective `t_per` = {condition['t_per_s']!r} s "
                      f"(window {condition['t_win_s']!r} s vs the nominal 1.000 us), the `clk_period_ns` "
                      f"check bounds were rescaled to it, and the uW window expressions carry the "
                      f"{condition['uw_scale']!r} window scale their `1e12` factor needs at this rate. "
                      f"The input-setup margin scales with the period (`t_setup` = "
                      f"{condition['t_setup_s']!r} s vs the nominal 2e-08 s): DR-0006's literal "
                      f"\">= 20 ns before the next rising edge\" clause is stated for 16 MHz and does "
                      f"not bind at a non-nominal rate -- the deviation is named here, not hidden.")
        condition_line = (
            f"- **Condition**: SENSITIVITY-ONLY, NON-NOMINAL (issue #452, DR-0006 feasibility item 4). "
            f"Overrides: {ov_txt or 'none (corner subset only)'} against the committed nominal `tb.json` "
            f"condition; corner subset: {subset}.{scaled} UNSCORED: this record is sensitivity evidence "
            f"for the ratification reviewers and can never be read as the nominal DR-0006 condition, a "
            f"scored row, or 45-point-grid coverage.")
    n_probe = sum(1 for leg, _ in names.values() if leg == "probe")
    exp_line = (
        f"- **Experiment**: `sim/{a.bench}/` (klt sim requests, two phases -- issue #374: "
        f"{n_probe} probe requests, one per supply point over the full process x temperature "
        f"grid, then {len(names) - n_probe} main requests, one per PVT point with that point's "
        "probed dut_vos baked in)"
        if n_probe else
        f"- **Experiment**: `sim/{a.bench}/` (klt sim requests, one per supply point: {', '.join(names)})")
    lines = [
        f"# Record {rid}",
        "",
        f"- **Record ID**: {rid}",
        exp_line,
        f"- **Topology label**: {a.label or d['dut_id']}",
        claim_line,
        *([condition_line] if condition else []),
        *([operating_point_line(op)] if op else []),
        f"- **DUT**: `{d['dut_id']}` -- **{d['provenance']}** -- `{d['netlist']}` (sha256 `{d['netlist_sha256'][:16]}`), binding `{d['binding_config']}` entry `{d['key']}` (sha256 `{d['binding_entry_sha256'][:16]}`), params {json.dumps(d['params'], sort_keys=True)}",
        f"- **Testbench**: `{t['dir']}/{t['netlist']}` (sha256 `{t['netlist_sha256'][:16]}`), manifest sha256 `{t['manifest_sha256'][:16]}`",
        f"- **Commit**: `{sha}` (originating commit, from the source bundle `corners/{rid}/{mk.BUNDLE_NAME}` sha256 `{bundle_sha[:16]}`; sources staged at request generation and verified at ingest)"
        + (f" -- **NOT CITABLE until re-minted from a clean commit**: {'; '.join(noncite)}" if noncite else ""),
        f"- **Ingested**: at commit `{ingest_sha}` by `sim/tools/klt_record.py`; report-to-request linkage verified (netlist sha256" + (", include closure" if not link_notes else "") + ", measurements)",
        f"- **Source drift since generation** (today's checkout vs this record's sources; the record cites the generation-time sources): {', '.join(drift) if drift else 'none'}",
        *(regrade_lines(regrade, klt_version()) if regrade else
          [f"- **Executor**: `klt sim` ({klt_version()}), backend `{os.environ.get('KLT_SIM_BACKEND', '?')}`; remote/batch descriptor(s): `{json.dumps(rem)}`; ngspice engine_version(s) reported: {ng}"]),
        f"- **Corner matrix**: {len(derived)} of {expected} PVT points with every leg passing (process {'/'.join(dict.fromkeys(p['name'] for r in requests.values() for p in r['corners']['process']))} x {'/'.join(f'{t:g}' for t in dict.fromkeys(t for r in requests.values() for t in r['corners']['temperature_c']))} C x {'/'.join(f'{v:.2f}' for v in vdds)} V)",
    ]
    lines += [f"  - linkage note: {n}" for n in link_notes]
    if a.bench == "comparator-offset-tran":
        mc = next(iter(reports.values()))["environment"].get("monte_carlo", {})
        lines += [
            f"- **Monte Carlo**: seed {mc.get('seed')}, n = {mc.get('n')} draws requested per PVT point{'' if complete else ' (NOT achieved: see INCOMPLETE / FAILED UNITS; achieved draws per point in the n_samples column)'}, vary = {mc.get('vary')} (`.param sw_stat_mismatch=1` set by the fragment); the seed is the one `sim/comparator-offset-mc/` uses, common to every PVT point. One clocked staircase transient per draw; `sigma` = population standard deviation over the draws of the per-draw trip point, with the staircase's uniform quantisation variance (step^2/12) subtracted in quadrature (`sig_vos_tran_raw_mv` is the uncorrected value); stats are computed by `sim/tools/klt_record.py` from the raw `.meas` values in `corners/{rid}/report-main-v*.json`.",
            "- **Derived, NOT simulated**: `sig_rload_mv`, `sig_rload_cons_mv`, `sig_vos_total_mv`, `vos_3sig_total_mv`, `vos_3sig_total_cons_mv`. The PDK models no `ppolyf_u_1k` mismatch (`mis_r` absent/zero), so the load-pair term is a hand budget: sigma(dR/R) = A_R/sqrt(W*L) (pair difference; A_R from the foundry's commented-out `ppolyf_u` mismatch coefficient in the PDK model file, see the bench README), input-referred as (I_D*R / A_v) * sigma(dR/R), where I_D*R / A_v is the measured per-corner load drop over the measured same-draw gain (`vdrop_over_av_mv`), added in quadrature to the simulated sigma. The `_cons` quantities use a 3x larger A_R. The scored column is the conservative total.",
        ]
    if a.bench == "comparator-offset-mc":
        mc = next(iter(reports.values()))["environment"].get("monte_carlo", {})
        lines += [
            f"- **Monte Carlo**: seed {mc.get('seed')}, n = {mc.get('n')} draws requested per PVT point{'' if complete else ' (NOT achieved: see INCOMPLETE / FAILED UNITS; achieved draws per point in the n_samples column)'}, vary = {mc.get('vary')} (`.param sw_stat_mismatch=1` set by the fragment). sigma = population standard deviation of the per-draw input-referred offset `voa` (= -dv/gain, same draw), 3-sigma = 3 x sigma; stats are computed by `sim/tools/klt_record.py` from the raw per-draw values in `corners/{rid}/report-main-v*.json`.",
        ]
    if problems:
        lines += ["- **INCOMPLETE / FAILED UNITS**:"] + [f"  - {p}" for p in problems[:60]]
    lines += dropped_point_lines(dropped)
    cols = column_union(tb, derived)
    dcol = decisions is not None
    scored = spec is not None
    lines += ["- **Result**:", "", "  | corner-id | " + " | ".join(f"`{n}`" for n in cols)
              + ((" | vs target (comparison only) |" if a.supplemental else " | vs target |") if scored else " |") + (" decisions |" if dcol else ""),
              "  |---|" + "---|" * (len(cols) + (1 if scored else 0) + (1 if dcol else 0))]
    for cid, dd in derived.items():
        lines.append(f"  | `{cid}` | " + " | ".join(fmt(dd[n]) if n in dd else "n/a" for n in cols)
                     + (f" | {'PASS' if dd[key] <= tgt else 'FAIL'} |" if scored else " |")
                     + (f" {decisions['per_corner'][cid]['status'].upper()} |" if dcol else ""))
    lines += [""]
    if scored:
        lines.append(f"- **{'Comparison with the ratified-row bounds' if 'vcm' in op or a.supplemental else 'Score vs ratified bounds'}** (`{key}`): within target {n_t}/{len(vals)}, within stretch {n_s}/{len(vals)}; min {vals[best_cid]:.6g} @ `{best_cid}`, max {vals[worst_cid]:.6g} @ `{worst_cid}` ({unit})."
                     + (f" {expected - len(vals)} of {expected} requested points have no scorable result and count as not passing."
                        if len(vals) < expected else ""))
    if b.get("probe"):
        # Issue #374: the extracted record's referral provenance, then its
        # own worst corners -- stated separately from the schematic
        # campaign's numbers, never merged with them.
        lines += probe_referral_lines(b["probe"], derived, tb, names, condition)
    if b.get("probe") and a.bench == mk.AVG_POWER_BENCH:
        pw = {cid: dd["p_avg_uw"] for cid, dd in derived.items()}
        qm = {cid: dd["q_half_mismatch_pct"] for cid, dd in derived.items()}
        lines.append(
            f"- **Worst corners (this record alone)**: max `p_avg_uw` {max(pw.values()):.6g} uW "
            f"@ `{max(pw, key=pw.get)}`; worst `q_half_mismatch_pct` {max(qm.values()):.6g} % "
            f"@ `{max(qm, key=qm.get)}`.")
    if comparison is not None:
        lines += cross_run_lines(comparison)
    if a.bench == "comparator-regeneration":
        pw = {cid: power_uw(a.bench, cid, dd) for cid, dd in derived.items()}
        lines.append(f"- **Static power** (`i_static_ua` x vdd): min {min(pw.values()):.4g} uW, max {max(pw.values()):.4g} uW; within the {POWER_TARGET_UW:g} uW target at {sum(p <= POWER_TARGET_UW for p in pw.values())}/{len(pw)} corners.")
    if decisions is not None:
        lines += decision_lines(decisions, a.bench)
    if a.bench == "comparator-regeneration":
        lines += reverse_polarity_lines(reverse_polarity_summary(derived))
    if a.bench == "comparator-kickback":
        lines.append(f"- **Input-node coverage** (issue #160): {node_coverage_line(derived)}")
    lines += [
        "- **Not computed by this executor** (single-analysis `klt sim` requests): "
        + {
            "comparator-preamp-noise": "`vn_in_hf_uv`, `onoise_hf_uv`, `flicker_frac_pct`, `white_nv_rthz`, `enbw_mhz`, `vbias_anchor_mv` (they need a second `.noise` plot / the `.op` in the same run). `vn_in_uv` is the row-facing quantity.",
            "comparator-offset-mc": "`sig_dvos_dn_uv`/`sig_dvos_up_uv` (the +-50 mV CM-step points), `mean_dvos_*`, `mean_vos_sem`, `vbias_anchor_mv` and the in-run `sig_rpair_uv` null control: the 0.5.0 fleet runner cannot express the nested `vcmd` sweep as `.meas` cards, so only the vcmd = 0 offset point (`voa`) is measured.",
            "comparator-offset-tran": "the +-50 mV common-mode dependence (`sig_dvos_*`), the in-run `sig_rpair_uv` null control (it stays in the DC bench's record) and per-draw `vbias_anchor_mv`; the fleet runner's `.meas` cards give the trip time and the end-of-reset preamp samples, and everything else is derived from them.",
            "comparator-kickback": "nothing (all `.meas` ingredients are requested; `.meas` precision is the executor's `measureprec=12`).",
            "comparator-regeneration": "nothing.",
            mk.KICK_10K_BENCH: "nothing.",
            "comparator-avg-power": "`reset_margin_ns` (its `t_rst` `.meas` needs the `let i_rst_thr` threshold defined between the run and the measurements, and the fleet request schema has no position for a `let`; the pair is omitted from the request together). The checked backstop for reset completion, `dec_cycles_correct` = 16, IS requested and IS checked.",
        }[a.bench],
        reproduce_line(a.bench, b, r, tb, supplemental=a.supplemental, regrade=regrade),
        "",
    ]
    (exp / "records" / f"{rid}.md").write_text("\n".join(lines))
    (exp / "records" / f"{rid}.json").write_text(json.dumps({
        **_provenance(r, a.bench, b, drift, link_notes),
        **({"spec_row": {"label": label, "measure": key, "target_max": tgt, "stretch_max": stretch, "unit": unit},
            "within_target": n_t, "within_stretch": n_s} if spec is not None and not a.supplemental else {"scored": False}),
        **({"comparison_only": {"purpose": "supplemental, unscored", "spec_row": {"label": label, "measure": key,
            "target_max": tgt, "stretch_max": stretch, "unit": unit}, "within_target": n_t,
            "within_stretch": n_s}} if spec is not None and a.supplemental else {}),
        **({"regrade": regrade} if regrade else {}),
        "complete": complete, "outcome": "complete" if complete else "incomplete", "expected_points": expected,
        "reference": reference,
        "points": len(derived), "problems": problems,
        **({"condition": condition} if condition else {}),
        **({"operating_point": op} if op else {}),
        **({"dropped_points": dropped} if dropped else {}),
        **({"supplemental_reverse_polarity": rev} if (rev := reverse_polarity_summary(derived)) else {}),
        "derived": derived,
        **({"dut_vos_referral": {**b["probe"],
                                 "probe_requests": sorted(n for n, (leg, _) in names.items()
                                                          if leg == "probe")}}
           if b.get("probe") else {}),
        **({"cross_run_agreement": comparison} if comparison is not None else {}),
        **({"input_node_coverage": node_coverage(derived)} if a.bench == "comparator-kickback" else {}),
        **({"decision_correctness": decisions} if decisions is not None else {}),
    }, indent=1, allow_nan=False) + "\n")  # strict JSON: no NaN/Infinity tokens
    if spec is not None:
        print(f"record {rid}: {len(derived)} points, {key} within target {n_t}/{len(vals)}, stretch {n_s}/{len(vals)}, worst {vals[worst_cid]:.6g} @ {worst_cid}"
              + ("" if citable else " -- NOT CITABLE: " + "; ".join(noncite)))
    else:
        print(f"record {rid}: {len(derived)} points (unscored bench)"
              + ("" if citable else " -- NOT CITABLE: " + "; ".join(noncite)))
    if comparison is not None:
        print(f"cross-run agreement vs {comparison['local_record']}: {comparison['status']}")
        if comparison["status"] == "OUT_OF_BAND":
            print("CROSS-RUN AGREEMENT OUT OF BAND: a delta outside the asserted band is a finding, "
                  "not a rounding note -- see the record's Cross-run agreement section", file=sys.stderr)
    if decisions is not None:
        print(f"decision correctness: {decisions['status']} ({decisions['corners_pass']}/{decisions['corners_expected']} corners pass, "
              f"{len(decisions['failures'])} wrong decision(s), {len(decisions['missing'])} missing)")
    if drift:
        print(f"source drift since generation (record cites the generation-time sources): {', '.join(drift)}")
    if not complete:
        print(f"INCOMPLETE: {len(problems)} coverage/validation problem(s); record is a non-complete diagnostic, not reference evidence", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
