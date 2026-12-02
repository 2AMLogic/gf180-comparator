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
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import statistics
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
SIM = HERE.parent
REPO = SIM.parent
sys.path.insert(0, str(SIM))

from harness import corners as hc  # noqa: E402
from harness import dut as hdut  # noqa: E402
from harness.report import scalar_bound_failures  # noqa: E402
from harness import testbench as htb  # noqa: E402
from harness import toolchain as htc  # noqa: E402

sys.path.insert(0, str(HERE))
import mk_klt_request as mk  # noqa: E402

LEGS = {
    "comparator-kickback": ["main"],
    "comparator-regeneration": ["main"],
    "comparator-preamp-noise": ["noise", "ac"],
    "comparator-offset-mc": ["main"],
    "comparator-offset-tran": ["main"],
    "comparator-avg-power": ["main"],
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
CHECK_GUARDED_BENCHES = ("comparator-avg-power",)

#: Cross-run agreement policy for comparator-avg-power (issue #372): the
#: first local-vs-fleet tolerance stated in this repo, asserted explicitly
#: rather than inherited. The charge-based headline quantities are window
#: integrals of hash-identical staged sources run by two ngspice builds:
#: 1 % relative -- the manifest's own form-agreement plumbing bound
#: (`p_avg_form_delta_pct`, max 1 %) is the closest in-repo precedent for
#: "the same number" on an energy figure, and executor numeric drift is a
#: smaller effect of the same kind. `q_half_mismatch_pct` is a
#: near-cancelling settledness ratio (~0.002 % locally), so a relative
#: band is meaningless; its absolute band is 5 % of the manifest's own
#: 1.0 % settledness bound. A delta outside the band is a FINDING: the
#: record still mints, marked OUT_OF_BAND, never silently.
AVG_POWER_CROSS_RUN = {
    "p_avg_uw": ("rel", 0.01),
    "e_dec_fj": ("rel", 0.01),
    "i_static_ua": ("rel", 0.01),
    "q_half_mismatch_pct": ("abs", 0.05),
}
#: Counterparty identity in `cross_run_agreement` (issue #384): /2 adds the
#: local record's sha256 (full 64 hex) and its repo-relative `path` next to
#: the `local_record` basename, so an asserted cross-run agreement is
#: auditable against the exact bytes it compared. The one committed /1
#: record cites its counterparty by name only and stays as minted
#: (append-only); nothing reads this string, so the bump is free.
CROSS_RUN_SCHEMA = "cross-run-agreement/2"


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


def collect(report: dict, vdd: float) -> tuple[dict, list]:
    """report -> ({corner_id: {sample: {name: value}}}, bad statuses)."""
    out: dict = {}
    bad = []
    for c in report["corners"]:
        cid, sample = corner_id(c["corner_id"], vdd)
        if c["status"] != "pass":
            bad.append((c["corner_id"], c["status"]))
            continue
        out.setdefault(cid, {})[sample] = {
            m["name"]: m["value"] for m in c["measurements"] if m.get("value") is not None
        }
    return out, bad


def _finite(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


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


def collect_checked(report: dict, request: dict, vdd: float, tag: str = "") -> tuple[dict, list, list]:
    """report + its saved request -> (collected, bad statuses, coverage issues).

    Unlike `collect`, nothing is overwritten or silently dropped. Every issue is
    a string led by a named diagnostic code: DUPLICATE_UNIT, MISSING_UNIT,
    UNEXPECTED_UNIT, FAILED_UNIT, MC_DECLARATION_MISMATCH, NONFINITE_INGREDIENT,
    DUPLICATE_INGREDIENT, MALFORMED_CORNER_ID. Duplicates are judged on the
    normalized (corner_id, sample) key, so aliases such as tt/27C and tt/27.0C
    collide; neither copy of a repeated unit is trusted, whatever the order."""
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
        if c["status"] != "pass":
            bad.append((raw, c["status"]))
            failed.add((cid, sample))
            issues.append(f"{pre}FAILED_UNIT: {raw} -> {c['status']}")
            continue
        names = [m.get("name") for m in c["measurements"]]
        repeated = [n for n in ingredients if names.count(n) > 1]
        for name in repeated:
            issues.append(f"{pre}DUPLICATE_INGREDIENT: {raw} {name} appears {names.count(name)} times")
        if repeated:
            failed.add(key)
            continue
        vals = {m["name"]: m["value"] for m in c["measurements"] if m.get("value") is not None}
        invalid = [name for name in ingredients if not _finite(vals.get(name))]
        for name in invalid:
            issues.append(f"{pre}NONFINITE_INGREDIENT: {raw} {name} = {vals.get(name)!r}")
        if invalid:
            failed.add((cid, sample))  # reported above; not also MISSING_UNIT
            continue
        out.setdefault(cid, {})[sample] = vals
    for cid, smp in want.items():
        for s in sorted(smp):
            if (cid, s) not in failed and s not in out.get(cid, {}):
                issues.append(f"{pre}MISSING_UNIT: {cid}{'/' + s if s else ''} has no result")
    return out, bad, issues


ARITH_ERRORS = (ArithmeticError, ValueError)  # ZeroDivision/Overflow are ArithmeticError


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
    failure or a non-finite result drops that corner with a named problem."""
    problems: list[str] = []
    for leg, (_, bad) in legs.items():
        problems += [f"leg {leg}: {cid} -> {st}" for cid, st in bad]
    every = set.union(*(set(v[0]) for v in legs.values())) if legs else set()
    ids = sorted(set.intersection(*(set(v[0]) for v in legs.values())) if legs else set())
    for leg, (c, _) in legs.items():
        for cid in sorted(every - set(c)):
            problems.append(f"MISSING_LEG_CORNER: leg {leg} has no result for {cid}")
    res: dict = {}
    if bench in ("comparator-kickback", "comparator-regeneration", "comparator-avg-power"):
        raw = legs["main"][0]
        omitted = FLEET_OMITTED_MEASURES.get(bench, ())
        guarded = bench in CHECK_GUARDED_BENCHES
        for cid in ids:
            env = dict(MATH, **raw[cid][""])
            thunks = {
                name: (lambda expr=expr: eval(expr.replace("^", "**"), {"__builtins__": {}}, env))
                for name, expr in tb.measure.items() if name not in omitted
            }
            d = _eval_outputs(cid, thunks, problems)
            if d is None:
                continue
            if guarded:
                guard = scalar_bound_failures(getattr(tb, "checks", None) or {}, d)
                if guard:
                    problems += [f"GUARD_FAILED: {cid} {g}" for g in guard]
                    continue
            res[cid] = d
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


def node_coverage(derived: dict) -> str:
    """Kickback records: 'both' when every corner carries both input nodes' peaks.

    Records minted before issue #160 derived `kick_1k_peak_mv` from the
    positive node only; they have no `kick_1k_nnode_peak_mv` and are partial
    node coverage ('positive-only'). Anything in between is 'partial'."""
    has = [("kick_1k_nnode_peak_mv" in d and "kick_1k_pnode_peak_mv" in d) for d in derived.values()]
    if has and all(has):
        return "both"
    return "partial" if any(has) else "positive-only"


def node_coverage_line(derived: dict) -> str:
    cov = node_coverage(derived)
    if cov != "both":
        return ("`positive-only` -- PARTIAL node coverage: `kick_1k_peak_mv` here covers the positive "
                "input node alone; the negative node was not measured.")
    n_neg = sum(d["kick_1k_nnode_peak_mv"] > d["kick_1k_pnode_peak_mv"] for d in derived.values())
    return (f"`both` -- `kick_1k_peak_mv` is the maximum of the positive-node (`kick_1k_pnode_peak_mv`) and "
            f"negative-node (`kick_1k_nnode_peak_mv`) peaks; the negative node sets it at {n_neg}/{len(derived)} corners.")


def compare_local_record(path: str, derived: dict,
                         local_provenance: str | None = None) -> dict:
    """Signed deltas of the headline quantities, fleet run vs a committed
    LOCAL harness record (issue #372). Only corners present on both sides
    are compared; a headline quantity absent on either side is a named gap,
    never a silently skipped row. The asserted band lives in
    AVG_POWER_CROSS_RUN; an exceeded band flips `status` to OUT_OF_BAND (a
    finding the record states, not a rounding note) but mints nothing
    differently -- the record's coverage/identity gates are independent.
    The band is a LOCAL-vs-FLEET executor-drift tolerance for the SAME
    binding: `local_provenance` (this run's DUT provenance) must match the
    local record's, or the comparison is refused (issue #374) -- an
    extracted-vs-schematic delta is a real physical difference, and pointing
    the band at it would manufacture a spurious OUT_OF_BAND finding.

    The counterparty is pinned by content (issue #384): its sha256 and
    repo-relative `path` are recorded alongside the human-facing
    `local_record` basename, so the asserted agreement stays auditable
    against the exact bytes it compared."""
    local = json.loads(Path(path).read_text())
    if local_provenance is not None:
        lp = ((local.get("context") or {}).get("dut_provenance")
              or (local.get("dut") or {}).get("dut_provenance"))
        if lp != local_provenance:
            refuse("CROSS_BINDING_COMPARISON",
                   f"--compare-local {Path(path).name} is a {lp!r}-provenance record but this "
                   f"run is {local_provenance!r}: AVG_POWER_CROSS_RUN is a local-vs-fleet "
                   "executor-drift band for the SAME binding (issue #372), not an "
                   "extracted-vs-schematic agreement band (issue #374)")
    lpts = {p["corner_id"]: p.get("measurements", {}) for p in local.get("points", [])}
    out = {"schema": CROSS_RUN_SCHEMA, "local_record": Path(path).name,
           "sha256": mk.sha256_file(Path(path)),
           "path": mk.repo_rel(Path(path)) or str(Path(path).resolve()),
           "policy_source": "sim/tools/klt_record.py AVG_POWER_CROSS_RUN (issue #372)",
           "per_quantity": {}, "gaps": [], "status": "within_band"}
    for cid in sorted(derived):
        lm = lpts.get(cid)
        if lm is None:
            out["gaps"].append(f"{cid}: no matching corner in the local record")
            continue
        for name, (kind, tol) in AVG_POWER_CROSS_RUN.items():
            fv, lv = derived[cid].get(name), lm.get(name)
            if fv is None or lv is None:
                out["gaps"].append(f"{cid}/{name}: absent on the "
                                   + ("fleet side" if fv is None else "local side"))
                continue
            delta = fv - lv
            if kind == "rel":
                band, move = tol * 100.0, delta / abs(lv) * 100.0
                band_text = f"within {band:g} % relative (fleet vs local)"
            else:
                band, move = tol, delta  # the quantity is already a percentage
                band_text = f"within {band:g} percentage points absolute (a relative band is meaningless on a near-cancelling ratio)"
            ok = abs(move) <= band
            out["per_quantity"][f"{cid}/{name}"] = {
                "fleet": fv, "local": lv, "delta": delta, "move": move,
                "band_text": band_text,
                "status": "within_band" if ok else "OUT_OF_BAND"}
            if not ok:
                out["status"] = "OUT_OF_BAND"
    if out["gaps"] and out["status"] == "within_band":
        out["status"] = "INCOMPLETE_COMPARISON"
    return out


def cross_run_lines(cmp: dict) -> list[str]:
    """Markdown for `compare_local_record`, rendered only from that structure."""
    out = [f"- **Cross-run agreement vs the committed local record** `{cmp['local_record']}` "
           f"(sha256 `{cmp['sha256'][:16]}`, at `{cmp['path']}`; issue #372; the first "
           f"local-vs-fleet tolerance stated in this repo; band policy: "
           f"`{cmp['policy_source']}`): signed deltas, fleet minus local."]
    for key, e in cmp["per_quantity"].items():
        out.append(f"  - `{key}`: fleet {fmt(e['fleet'])} vs local {fmt(e['local'])} -> delta "
                   f"{fmt(e['delta'])} ({'+' if e['move'] >= 0 else ''}{e['move']:.4g}); asserted "
                   f"{e['band_text']} -- {e['status']}.")
    if cmp["gaps"]:
        out += [f"  - not compared: {g}." for g in cmp["gaps"]]
    if cmp["status"] == "OUT_OF_BAND":
        out.append("  - OUT OF BAND: a delta outside the asserted band is a finding, not a rounding note -- "
                   "investigate before trusting fleet records for the 45-corner campaign.")
    elif cmp["status"] == "INCOMPLETE_COMPARISON":
        out.append("  - INCOMPLETE COMPARISON: some headline quantity had no counterpart on one side; "
                   "the comparison does not claim agreement it cannot see.")
    return out


def power_uw(bench: str, cid: str, d: dict) -> float | None:
    if bench != "comparator-regeneration":
        return None
    return d["i_static_ua"] * float(cid.rsplit("_", 1)[1].rstrip("v"))


#: Reverse-polarity supplement (issue #158): rung -> (forward measure, reverse
#: measure, reverse-minus-forward delta). SUPPLEMENTAL ONLY -- never scored;
#: SPEC above keeps scoring the forward `td_od50_ns`.
REVERSE_RUNGS = (
    ("50 mV", "td_od50_ns", "td_od50_rev_ns", "dtd_od50_rev_ps"),
    ("1 mV", "td_od1_ns", "td_od1_rev_ns", "dtd_od1_rev_ps"),
    ("0.1 mV", "td_od01_ns", "td_od01_rev_ns", "dtd_od01_rev_ps"),
)
REVERSE_PROOF_FIRST = ("dout_od50_rev_first", "dout_od1_rev_first", "dout_od01_rev_first")
REVERSE_PROOF_END = ("dout_od50_rev_end", "dout_od1_rev_end", "dout_od01_rev_end")


def reverse_polarity_summary(derived: dict) -> dict | None:
    """Per-direction binding corners and direction deltas (issue #158).

    `derived` is {corner_id: {measure: value}}. Returns None when the
    record's bench carries no reverse ladder (records minted before #158),
    so older work dirs ingest exactly as before. The binding corner of a
    direction is the PVT point with the LONGEST delay at that rung; the
    delta is reverse minus forward in ps (positive = reverse slower). The
    polarity proof lists every corner whose mirrored sequence did not go
    HIGH (first strobe, >= 0.9) then LOW (second strobe, <= 0.1) -- such a
    corner's reverse delay is not a HIGH->LOW decision time."""
    rows = [d for d in derived.values() if "td_od50_rev_ns" in d]
    if not rows:
        return None
    rungs = []
    for label, fwd, rev, delta in REVERSE_RUNGS:
        f = {cid: d[fwd] for cid, d in derived.items() if fwd in d}
        r = {cid: d[rev] for cid, d in derived.items() if rev in d}
        dl = {cid: d[delta] for cid, d in derived.items() if delta in d}
        if not (f and r and dl):
            continue
        fw, rw = max(f, key=f.get), max(r, key=r.get)
        lo, hi = min(dl, key=dl.get), max(dl, key=dl.get)
        rungs.append({
            "rung": label, "forward": fwd, "reverse": rev, "delta": delta,
            "forward_binding": {"corner": fw, "ns": f[fw]},
            "reverse_binding": {"corner": rw, "ns": r[rw]},
            "delta_ps": {"min": dl[lo], "min_corner": lo, "max": dl[hi], "max_corner": hi},
            "slower_direction_at_binding": "reverse" if r[rw] > f[fw] else "forward",
        })
    bad = sorted(
        cid for cid, d in derived.items()
        if any(d.get(k, 0.0) < 0.9 for k in REVERSE_PROOF_FIRST)
        or any(d.get(k, 1.0) > 0.1 for k in REVERSE_PROOF_END)
    )
    tau = {cid: d["tau_rev_ps"] for cid, d in derived.items() if "tau_rev_ps" in d}
    out = {"scored": False, "rungs": rungs, "polarity_proof_failing_corners": bad}
    if tau:
        w = max(tau, key=tau.get)
        out["tau_rev_binding"] = {"corner": w, "ps": tau[w]}
    return out


def reverse_polarity_lines(summary: dict | None) -> list[str]:
    """Markdown bullets for the supplemental reverse-polarity section."""
    if summary is None:
        return []
    lines = [
        "- **Supplemental: reverse-polarity (HIGH->LOW) decision time** (issue #158) -- "
        "CHARACTERIZATION ONLY, NOT SCORED: the score line above reads the forward "
        "(LOW->HIGH) `td_od50_ns` exactly as before; no spec row, signoff envelope or "
        "DR-0005 metric reads these columns.",
    ]
    for r in summary["rungs"]:
        lines.append(
            f"  - {r['rung']}: forward binding `{r['forward']}` {r['forward_binding']['ns']:.6g} ns "
            f"@ `{r['forward_binding']['corner']}`; reverse binding `{r['reverse']}` "
            f"{r['reverse_binding']['ns']:.6g} ns @ `{r['reverse_binding']['corner']}`; "
            f"`{r['delta']}` (reverse - forward) {r['delta_ps']['min']:.4g} ps "
            f"@ `{r['delta_ps']['min_corner']}` .. {r['delta_ps']['max']:.4g} ps "
            f"@ `{r['delta_ps']['max_corner']}`; slower direction at binding: {r['slower_direction_at_binding']}."
        )
    if "tau_rev_binding" in summary:
        t = summary["tau_rev_binding"]
        lines.append(f"  - `tau_rev_ps` max {t['ps']:.6g} ps @ `{t['corner']}`.")
    bad = summary["polarity_proof_failing_corners"]
    lines.append(
        "  - Reverse-sequence polarity proof (`dout_*_rev_first` >= 0.9 then "
        f"`dout_*_rev_end` <= 0.1 at all three rungs): failing corners: {bad or 'none'}."
    )
    return lines


#: Issue #273: the latch-decision polarity measurements each bench REQUIRES
#: to be evaluated before a record may claim functional correctness. Only the
#: NAMES live here; the thresholds always come from the generation-time
#: (bundled, staged) manifest's `checks`, so they are the ratified manifest
#: bounds the record was minted against, never a copy hard-coded in this tool.
#: A required name with no `min`/`max` bound in that manifest cannot pass.
#: Any further `dout_*` bound in the manifest is evaluated as well.
DECISION_CHECKS = {
    # tb.json: the second-strobe (end) answer must be positive AND the
    # first-strobe answer negative -- together they prove the latch flipped.
    "comparator-regeneration": ("dout_od50_first", "dout_od1_first", "dout_od01_first",
                                "dout_od50_end", "dout_od1_end", "dout_od01_end"),
    # tb.json: every instance must still decide correctly while kicked.
    "comparator-kickback": ("dout_1k_end", "dout_float_small_end", "dout_float_big_end"),
}
DECISION_SCHEMA = "decision-correctness/1"


def _decision_phase(name: str) -> str:
    return "first" if name.endswith("_first") else "end" if name.endswith("_end") else "other"


def decision_correctness(bench: str, tb, derived: dict, expected_ids) -> dict | None:
    """Structured latch-decision correctness (issue #273), or None for a bench
    with no decision checks.

    Evaluates every `DECISION_CHECKS[bench]` measurement (plus any other
    `dout_*` bound) of every EXPECTED corner against the generation-time
    manifest's `min`/`max`, with `report.point_check_outcome`'s semantics
    (value < min or value > max is wrong). Per check the status is `pass`,
    `fail` (a finite value on the wrong side of its bound: a wrong decision)
    or `missing` (absent / non-finite value, a corner that derived no result,
    or a required check with no bound). A corner is `fail` if any check fails,
    else `missing` if any is missing, else `pass`. The rollup is `fail` if any
    corner has a wrong decision, else `incomplete` if anything is missing,
    else `pass` -- so absent evidence can never roll up to `pass`.

    This is FUNCTIONAL correctness only; it is independent of coverage /
    provenance (`complete`, `citable`, `reference`) and of target compliance
    (`within_target`), and it does not change any of them."""
    required = DECISION_CHECKS.get(bench)
    if required is None:
        return None
    extra = sorted(n for n in tb.checks if n.startswith("dout_") and n not in required)
    names = list(required) + extra
    bounds = {n: {k: (tb.checks.get(n) or {})[k] for k in ("min", "max") if k in (tb.checks.get(n) or {})}
              for n in names}
    per_corner: dict = {}
    failures: list = []
    missing: list = []
    for cid in sorted(set(expected_ids) | set(derived)):
        d = derived.get(cid)
        if d is None:
            per_corner[cid] = {"status": "missing", "checks": {}}
            missing.append({"corner": cid, "measurement": None,
                            "reason": "no derived result for this corner (see problems)"})
            continue
        checks: dict = {}
        for n in names:
            b, v = bounds[n], d.get(n)
            entry = {"phase": _decision_phase(n), "value": v if _finite(v) else None, **b}
            if not b:
                entry["status"], reason = "missing", "no min/max bound in the generation-time manifest"
            elif not _finite(v):
                entry["status"], reason = "missing", "measurement absent or non-finite"
            else:
                wrong = ("min" in b and v < b["min"]) or ("max" in b and v > b["max"])
                entry["status"], reason = ("fail", "wrong decision") if wrong else ("pass", "")
            checks[n] = entry
            if entry["status"] == "fail":
                failures.append({"corner": cid, "measurement": n, "phase": entry["phase"], "value": v, **b})
            elif entry["status"] == "missing":
                missing.append({"corner": cid, "measurement": n, "reason": reason})
        sts = {c["status"] for c in checks.values()}
        per_corner[cid] = {"status": "fail" if "fail" in sts else "missing" if "missing" in sts or not checks else "pass",
                           "checks": checks}
    n_pass = sum(c["status"] == "pass" for c in per_corner.values())
    status = "fail" if failures else "incomplete" if (missing or not per_corner) else "pass"
    return {
        "schema": DECISION_SCHEMA,
        "status": status,
        "bounds_source": "generation-time testbench manifest `checks` (record `testbench.manifest_sha256`)",
        "checks": {n: dict(bounds[n], phase=_decision_phase(n), required=n in required) for n in names},
        "corners_expected": len(set(expected_ids)),
        "corners_evaluated": sum(bool(c["checks"]) for c in per_corner.values()),
        "corners_pass": n_pass,
        "corners_fail": sum(c["status"] == "fail" for c in per_corner.values()),
        "failures": failures,
        "missing": missing,
        "per_corner": per_corner,
    }


def _bound_text(e: dict) -> str:
    return " and ".join(f"{op} {e[k]:g}" for k, op in (("min", ">="), ("max", "<=")) if k in e) or "no bound"


def decision_lines(dc: dict, bench: str) -> list[str]:
    """Markdown for `decision_correctness`, rendered ONLY from that structure
    (so the record's JSON and Markdown cannot disagree)."""
    title = {"comparator-regeneration": "Decision correctness (first strobe negative, second strobe positive)",
             "comparator-kickback": "Decision correctness while kicked"}.get(bench, "Decision correctness")
    rule = "; ".join(f"`{n}` {_bound_text(c)}" for n, c in dc["checks"].items())
    out = [f"- **{title}** (`decision_correctness.status` = `{dc['status']}`; bounds from the generation-time manifest: "
           f"{rule}): {dc['corners_pass']}/{dc['corners_expected']} expected corners pass, "
           f"{dc['corners_fail']} with a wrong decision, {len(dc['missing'])} missing check(s)."]
    if dc["status"] == "fail":
        out.append("  - FUNCTIONAL FAILURE: the delay/kickback numbers at the corners below were taken on a "
                   "wrong decision and do not establish functional verification, whatever their target score.")
    out += [f"  - wrong decision: `{f['corner']}` `{f['measurement']}` = {fmt(f['value'])} (required {_bound_text(f)})"
            for f in dc["failures"][:60]]
    out += [f"  - missing: `{m['corner']}`" + (f" `{m['measurement']}`" if m["measurement"] else "") + f" -- {m['reason']}"
            for m in dc["missing"][:60]]
    return out


def git_state() -> tuple[str, bool]:
    """INGEST-time checkout: (full 40-char commit, derivation tooling dirty?).

    Full SHA so it compares like-for-like with the bundle's origin commit
    (mk_klt_request.git_state, `rev-parse HEAD`); callers abbreviate it for
    the record's existing short-SHA fields (issue #272).

    Only the code that turns raw values into the record (sim/tools,
    sim/harness) matters here; the simulated sources' identity and dirty
    state come from the source bundle (see mk_klt_request.git_state)."""
    sha = subprocess.check_output(["git", "-C", str(REPO), "rev-parse", "HEAD"], text=True).strip()
    dirty = bool(subprocess.check_output(["git", "-C", str(REPO), "status", "--porcelain", "--untracked-files=all", "--", "sim/tools", "sim/harness"], text=True).strip())
    return sha, dirty


def git_blob(commit: str, path: str) -> bytes | None:
    """`path` as committed at `commit`, or None if this clone cannot read it."""
    try:
        return subprocess.check_output(["git", "-C", str(REPO), "cat-file", "blob", f"{commit}:{path}"],
                                       stderr=subprocess.DEVNULL)
    except (subprocess.CalledProcessError, OSError):
        return None


def klt_version() -> str:
    return subprocess.check_output(["klt", "--version"], text=True).strip()


def refuse(code: str, msg: str):
    """Abort BEFORE anything is published, with a named diagnostic."""
    raise SystemExit(f"{code}: {msg}")


def _staged_path(work: Path, rel: str) -> Path:
    p = Path(rel)
    if p.is_absolute() or ".." in p.parts:
        refuse("SOURCE_BUNDLE_INCONSISTENT", f"staged path {rel!r} escapes the work dir")
    return work / p


def load_bundle(work: Path, bench: str) -> dict:
    """work dir -> its source bundle (refuses a legacy / foreign bundle)."""
    path = work / mk.BUNDLE_NAME
    if not path.is_file():
        refuse("LEGACY_WORKDIR_UNBOUND",
               f"{work} has no {mk.BUNDLE_NAME}: it predates source binding (issue #151), so the "
               "sources that produced its reports cannot be established and no reference record "
               "can be minted from it. Re-run from a clean commit, or pass --legacy-diagnostic "
               "for a NON-CITABLE printout (nothing is written).")
    try:
        b = json.loads(path.read_text())
    except json.JSONDecodeError as e:
        refuse("SOURCE_BUNDLE_UNSUPPORTED", f"{path} is not valid JSON: {e}")
    if b.get("schema") != mk.BUNDLE_SCHEMA or b.get("version") != mk.BUNDLE_VERSION:
        refuse("SOURCE_BUNDLE_UNSUPPORTED",
               f"{path}: schema {b.get('schema')!r} version {b.get('version')!r}; this tool reads "
               f"{mk.BUNDLE_SCHEMA!r} version {mk.BUNDLE_VERSION}")
    if b.get("bench") != bench:
        refuse("BENCH_MISMATCH", f"{path} was generated for {b.get('bench')!r}, not {bench!r}")
    return b


def check_dut_selection(b: dict, dut_arg: str | None) -> None:
    """`--dut` at ingest, if given, must name the bundle's selection."""
    if dut_arg is None:
        return
    d = b["dut"]
    ok = dut_arg in (d.get("selector"), d.get("dut_id"), d.get("key"))
    if not ok and Path(dut_arg).is_file():
        p = Path(dut_arg).resolve()
        ok = (mk.repo_rel(p, REPO) or str(p)) == d.get("binding_config")
    if not ok:
        refuse("DUT_SELECTION_MISMATCH",
               f"--dut {dut_arg!r} but the work dir was generated for DUT {d.get('dut_id')!r} "
               f"(selector {d.get('selector')!r}); a report cannot be re-attributed to another DUT")


def verify_staged(work: Path, b: dict, names: dict) -> None:
    """Re-hash every staged input and cross-check the bundle's own fields."""
    staged = b.get("staged") or {}
    for rel, want in sorted(staged.items()):
        f = _staged_path(work, rel)
        if not f.is_file():
            refuse("STAGED_SOURCE_MISSING", f"{rel} is listed in the source bundle but absent")
        got = mk.sha256_file(f)
        if got != want:
            refuse("STAGED_SOURCE_TAMPERED",
                   f"{rel} sha256 {got[:16]} != {want[:16]} recorded at request generation")
    d, t = b["dut"], b["testbench"]
    expect = {
        d["staged_netlist"]: d["netlist_sha256"],
        f"{t['staged_dir']}/{t['netlist']}": t["netlist_sha256"],
        f"{t['staged_dir']}/{htb.MANIFEST_NAME}": t["manifest_sha256"],
    }
    for n, r in (b.get("requests") or {}).items():
        expect[r["request"]] = r["request_sha256"]
        expect[r["netlist"]] = r["netlist_sha256"]
    for rel, want in expect.items():
        if staged.get(rel) != want:
            refuse("SOURCE_BUNDLE_INCONSISTENT",
                   f"{rel}: bundle identity sha256 {str(want)[:16]} is not the staged sha256 "
                   f"{str(staged.get(rel))[:16]}")
    binding = json.loads(_staged_path(work, d["staged_binding"]).read_text())
    if (binding.get("key") != d.get("key") or mk.canonical_sha256(binding.get("entry")) != d["binding_entry_sha256"]):
        refuse("SOURCE_BUNDLE_INCONSISTENT", "staged DUT binding entry does not match the bundle's binding hash")
    if sorted(b.get("requests") or {}) != sorted(names):
        refuse("SOURCE_BUNDLE_INCONSISTENT",
               f"bundle requests {sorted(b.get('requests') or {})} != expected legs {sorted(names)}")
    sources = {rel: h for rel, h in staged.items() if rel.startswith(f"{mk.SOURCES_DIR}/")}
    for n, (leg, v) in names.items():
        r = b["requests"][n]
        req = json.loads((work / r["request"]).read_text())
        if req.get("netlist") != r["netlist"] or r.get("leg") != leg or abs(float(r.get("vdd")) - v) > 1e-9:
            refuse("SOURCE_BUNDLE_INCONSISTENT", f"request {n} does not name its bundled body netlist / leg / supply")
        # The body must declare every staged source's sha256: that is what
        # makes the body hash a report quotes bind the included CONTENT (a
        # report without a netlist_closure is linked through it alone).
        declared = mk.declared_source_shas((work / r["netlist"]).read_text())
        if declared != sources:
            diff = sorted(set(declared.items()) ^ set(sources.items()))
            refuse("SOURCE_BUNDLE_INCONSISTENT",
                   f"{r['netlist']} source-sha256 lines do not match the staged sources: {diff[:4]}")


def _report_netlist_sha(report: dict) -> str | None:
    env = report.get("environment") or {}
    if env.get("netlist_sha256"):
        return env["netlist_sha256"]
    h = ((report.get("provenance") or {}).get("input") or {}).get("content_hash") or ""
    return h.split(":", 1)[1] if h.startswith("sha256:") else None


def check_engine_floor(b: dict, reports: dict, allow_drift: bool = False) -> dict:
    """Enforce the ngspice minimum major on every ingested report (issue #269).

    The floor is the one SNAPSHOTTED into the source bundle at generation
    (`b["toolchain"]`), so a later sim/toolchain.json change does not alter
    what an originating bundle means. A LEGACY bundle (written before this
    gate, no `toolchain` key) has no recorded floor; the conservative policy
    is to apply today's checkout floor and stamp the record
    `floor_source = "ingest-checkout (legacy bundle)"`. Existing committed
    records are never re-derived.

    Missing / malformed / wrong-engine / below-floor / mixed-version reports
    are violations. Without `allow_drift` they refuse BEFORE anything is
    written. With it (`--allow-engine-drift`, never inferred) ingestion
    proceeds as an explicitly NON-CITABLE diagnostic and the override and
    violations are stamped into the record.
    -> {"ngspice_min_major", "floor_source", "observed", "violations",
    "override", "noncite"}"""
    snap = b.get("toolchain")
    if isinstance(snap, dict) and snap.get("ngspice_min_major") is not None:
        floor, source = int(snap["ngspice_min_major"]), "source-bundle"
    elif isinstance(snap, dict):
        floor, source = None, "source-bundle (no ngspice floor pinned)"
    else:
        floor = htc.load_pins().get("ngspice_min_major")
        floor = None if floor is None else int(floor)
        source = "ingest-checkout (legacy bundle)"
    violations: list[str] = []
    observed: dict[str, str | None] = {}
    majors = set()
    for n, rep in sorted(reports.items()):
        env = rep.get("environment") or {}
        eng, ver = env.get("engine"), env.get("engine_version")
        observed[n] = None if ver is None else str(ver)
        if eng is not None and str(eng).lower() != "ngspice":
            violations.append(f"report-{n}.json: engine {eng!r}, not ngspice")
            continue
        if ver is None or ver == "":
            violations.append(f"report-{n}.json: no environment.engine_version")
            continue
        major = htc.engine_major(ver)
        if major is None:
            violations.append(f"report-{n}.json: unparseable engine_version {ver!r}")
            continue
        majors.add(major)
        if floor is not None and major < floor:
            violations.append(f"report-{n}.json: ngspice major {major} is below the floor {floor}")
    if len(set(v for v in observed.values())) > 1:
        violations.append(f"mixed engine versions across reports: {sorted({str(v) for v in observed.values()})}")
    if violations and not allow_drift:
        refuse("ENGINE_FLOOR_VIOLATION",
               f"ngspice floor {floor} ({source}): " + "; ".join(violations[:6])
               + " -- no record written. Pass --allow-engine-drift to retain a NON-CITABLE diagnostic.")
    noncite = [f"engine floor override: {v}" for v in violations]
    return {"ngspice_min_major": floor, "floor_source": source,
            "observed": sorted({v for v in observed.values() if v is not None}),
            "violations": violations, "override": bool(violations and allow_drift), "noncite": noncite}


_OPEN_PDKS_VERSION = re.compile(r"open_pdks\s+([0-9a-fA-F]{40})")
_SHA256 = re.compile(r"(?:sha256:)?([0-9a-fA-F]{64})")


def report_pdk_identity(rep: dict) -> tuple[str | None, str | None, list[str]]:
    """-> (variant, open_pdks revision, problems) from one report's EXECUTOR
    metadata (`provenance.pdk`). Anything not exactly the observed shape
    (`{"name": "gf180mcuD", "version": "open_pdks <40-hex>"}`) is a problem,
    never a guess."""
    pdk = (rep.get("provenance") or {}).get("pdk")
    if not isinstance(pdk, dict):
        return None, None, ["no provenance.pdk identity"]
    problems = []
    name, ver = pdk.get("name"), pdk.get("version")
    if not isinstance(name, str) or not name:
        name = None
        problems.append("no provenance.pdk.name")
    rev = None
    if not isinstance(ver, str) or not ver:
        problems.append("no provenance.pdk.version")
    else:
        m = _OPEN_PDKS_VERSION.fullmatch(ver.strip())
        if m:
            rev = m.group(1).lower()
        else:
            problems.append(f"unparseable provenance.pdk.version {ver!r}")
    return name, rev, problems


def check_pdk_identity(work: Path, b: dict, reports: dict, allow_drift: bool = False) -> dict:
    """Qualify every ingested leg against the exact open_pdks revision and PDK
    variant (issue #283). Required identity is the bundle's snapshot; a legacy
    bundle falls back to the ingest checkout's pin and the variant its own
    requests select, stamped as such. Observed identity is only what the
    EXECUTOR reported. Violations refuse before any write unless
    `allow_drift` (explicit `--allow-pdk-drift`), which keeps a NON-CITABLE
    diagnostic. Model-library hashes are recorded for traceability only.
    -> {"required", "required_source", "observed", "model_lib_sha256",
    "violations", "override", "noncite"}"""
    snap = b.get("toolchain")
    if isinstance(snap, dict) and snap.get("open_pdks"):
        req_rev, req_var, source = str(snap["open_pdks"]).lower(), snap.get("pdk_variant"), "source-bundle"
    elif isinstance(snap, dict) and "open_pdks" in snap:
        req_rev, req_var, source = None, snap.get("pdk_variant"), "source-bundle (no open_pdks pinned)"
    else:
        pin = htc.load_pins().get("open_pdks")
        req_rev, req_var, source = (str(pin).lower() if pin else None), None, "ingest-checkout (legacy bundle)"
    if req_var is not None:
        # The snapshot variant and the variant each bundled (hash-verified)
        # request selects are both the bundle's own claims: a disagreement is
        # a contradiction, not executor drift, so no override applies.
        for n, r in sorted((b.get("requests") or {}).items()):
            try:
                got = (json.loads((work / r["request"]).read_text()).get("models") or {}).get("pdk")
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                got = None
            if got != req_var:
                refuse("SOURCE_BUNDLE_INCONSISTENT",
                       f"toolchain snapshot pdk_variant {req_var!r}, but request {n} selects models.pdk {got!r}")
    if req_var is None:
        variants = set()
        for r in (b.get("requests") or {}).values():
            try:
                variants.add((json.loads((work / r["request"]).read_text()).get("models") or {}).get("pdk"))
            except (OSError, ValueError, KeyError, TypeError):
                variants.add(None)
        req_var = variants.pop() if len(variants) == 1 else None
    violations: list[str] = []
    if not req_rev:
        violations.append("no required open_pdks revision is pinned for this bundle")
    if not req_var:
        violations.append("required PDK variant cannot be established from the bundle")
    seen: dict[str, tuple] = {}
    hashes: dict[str, str | None] = {}
    for n, rep in sorted(reports.items()):
        name, rev, problems = report_pdk_identity(rep)
        v = [f"report-{n}.json: {p}" for p in problems]
        if name is not None and req_var and name != req_var:
            v.append(f"report-{n}.json: PDK variant {name!r}, required {req_var!r}")
        if rev is not None and req_rev and rev != req_rev:
            v.append(f"report-{n}.json: open_pdks {rev}, required {req_rev}")
        deck = ((rep.get("provenance") or {}).get("deck") or {}).get("content_hash")
        envh = (rep.get("environment") or {}).get("models_lib_sha256")
        dm, em = (_SHA256.fullmatch(x) if isinstance(x, str) else None for x in (deck, envh))
        if dm and em and dm.group(1).lower() != em.group(1).lower():
            v.append(f"report-{n}.json: contradictory model hashes (provenance.deck {dm.group(1)[:12]} vs "
                     f"environment.models_lib_sha256 {em.group(1)[:12]})")
        # provenance.deck.content_hash is the MODEL-LIBRARY hash (sm141064.ngspice),
        # not the netlist hash: verified equal to environment.models_lib_sha256
        # in committed fleet reports (e.g. report-main-v3.30.json).
        hashes[n] = (em or dm).group(1).lower() if (em or dm) else None
        seen[n] = (name, rev)
        violations += v
    if len({s for s in seen.values()}) > 1:
        violations.append(f"mixed PDK identities across legs: {sorted({str(s) for s in seen.values()})}")
    if len({h for h in hashes.values() if h}) > 1:
        violations.append("mixed model-library hashes across legs")
    if violations and not allow_drift:
        refuse("PDK_QUALIFICATION_FAILED",
               f"required {req_var} / open_pdks {req_rev} ({source}): " + "; ".join(violations[:6])
               + " -- no record written. Pass --allow-pdk-drift to retain a NON-CITABLE diagnostic.")
    return {"required": {"open_pdks": req_rev, "pdk_variant": req_var}, "required_source": source,
            "observed": [{"pdk_variant": s[0], "open_pdks": s[1]} for s in sorted({s for s in seen.values()}, key=str)],
            "model_lib_sha256": sorted({h for h in hashes.values() if h}),
            "violations": violations, "override": bool(violations and allow_drift),
            "noncite": [f"PDK qualification override: {x}" for x in violations]}


def verify_reports(work: Path, b: dict, names: dict, reports: dict) -> list[str]:
    """Link each report to its submitted request/body -> informational notes."""
    notes = []
    for n in names:
        r, rep = b["requests"][n], reports[n]
        got = _report_netlist_sha(rep)
        if not got:
            refuse("REPORT_UNLINKED",
                   f"report-{n}.json carries no environment.netlist_sha256 / provenance.input "
                   "content hash; it cannot be tied to the submitted body netlist")
        if got != r["netlist_sha256"]:
            refuse("REPORT_SOURCE_MISMATCH",
                   f"report-{n}.json simulated netlist sha256 {got[:16]}, but the bundled "
                   f"{r['netlist']} is {r['netlist_sha256'][:16]}: the report was not produced "
                   "from this request set")
        env = rep.get("environment") or {}
        closure = env.get("netlist_closure")
        if isinstance(closure, list):
            shas = {e.get("sha256") for e in closure if isinstance(e, dict)}
            # The probe leg (issue #374) includes the PROBE fragment, not the
            # bench's main one: its closure must carry the probe deck's own
            # staged sha instead.
            if r.get("leg") == "probe" and b.get("probe"):
                frag = ("probe fragment",
                        (b.get("staged") or {})
                        .get(f"{b['testbench']['staged_dir']}/{b['probe']['probe_deck']}"))
                if frag[1] is None:
                    refuse("SOURCE_BUNDLE_INCONSISTENT",
                           f"{b['probe']['probe_deck']} is not in the bundle's staged tree")
            else:
                frag = ("testbench fragment", b["testbench"]["netlist_sha256"])
            for what, h in (("DUT netlist", b["dut"]["netlist_sha256"]), frag):
                if h not in shas:
                    refuse("REPORT_SOURCE_MISMATCH",
                           f"report-{n}.json include closure has no file with the bundled {what} "
                           f"sha256 {str(h)[:16]}")
        else:
            notes.append(f"report-{n}.json has no netlist_closure; included sources are bound "
                         "through the body netlist hash, whose source-sha256 lines name every "
                         "staged source's content")
        req = json.loads((work / r["request"]).read_text())
        want_m = sorted(m["name"] for m in req.get("measurements", []))
        if isinstance(rep.get("measurements"), list):
            got_m = sorted(m.get("name") for m in rep["measurements"])
            if got_m != want_m:
                refuse("REPORT_REQUEST_MISMATCH",
                       f"report-{n}.json measures {got_m}, the submitted request {want_m}")
        mc_req, mc_rep = req.get("monte_carlo"), env.get("monte_carlo")
        if mc_req and mc_rep:
            for k in ("n", "seed", "vary"):
                if k in mc_req and k in mc_rep and mc_req[k] != mc_rep[k]:
                    refuse("REPORT_REQUEST_MISMATCH",
                           f"report-{n}.json monte_carlo {k} = {mc_rep[k]!r}, request {mc_req[k]!r}")
    return notes


def verify_origin_commit(b: dict) -> list[str]:
    """A bundle that claims a CLEAN commit: its staged bytes must be that
    commit's files. -> reasons the claim cannot be checked (non-citable);
    refuses outright on a contradiction.

    DR-0008 pinned sources (origin.pinned_sources: gitignored file sources
    staged into the record) are checked by the class's own legs instead of an
    origin-commit lookup, which cannot succeed for them by construction --
    the generation path is not a blob at the origin commit (it is ignored),
    and the committed copy of the staged bytes is a blob only of the record's
    OWN later commit, which does not exist until the record lands. The staged
    copy's identity is therefore verified at ingest by the legs available
    there -- staged bytes present and sha256-matched (verify_staged),
    referenced by every deck including the probe decks (verify_staged) --
    while the committed leg is structural: _archive_record copies the staged
    tree beside the record, and a reader of a committed record reads those
    bytes from that record's own commit. The one origin-side leg that REMAINS
    here is the contradiction guard: a pinned path that IS a blob at the
    origin commit is a tracked file git vouches for, and the class must not
    override that -- its staged copy has to match, else refuse."""
    o = b["origin"]
    if o.get("dirty"):
        return []
    d, t = b["dut"], b["testbench"]
    pinned = sorted(o.get("pinned_sources") or [])
    for rel in pinned:
        if Path(rel).is_absolute() or ".." in Path(rel).parts:
            refuse("SOURCE_BUNDLE_INCONSISTENT",
                   f"pinned source {rel!r} is not a repo-relative path; the DR-0008 class "
                   "covers gitignored sources inside the repository only")
        if rel not in (d["netlist"], d["binding_config"]):
            refuse("SOURCE_BUNDLE_INCONSISTENT",
                   f"pinned source {rel!r} is neither the DUT netlist nor its binding config; "
                   "the DR-0008 class covers the staged sources only")
    unverified = []
    checks = {path: h for path, h in (
        (d["netlist"], d["netlist_sha256"]),
        (f"{t['dir']}/{t['netlist']}", t["netlist_sha256"]),
        (f"{t['dir']}/{htb.MANIFEST_NAME}", t["manifest_sha256"]),
    ) if path not in pinned}
    # stage_sources copies EVERY file in the testbench dir (e.g. the
    # tb_vosprobe.spice offset-probe fragments), and the bundle hashes each.
    # They are not .included by the body netlist, but a clean-commit claim
    # covers the whole staged testbench, so check them against the commit too.
    stdir = t["staged_dir"].rstrip("/") + "/"
    for rel, h in sorted((b.get("staged") or {}).items()):
        if rel.startswith(stdir):
            checks.setdefault(f"{t['dir']}/{rel[len(stdir):]}", h)
    for path, want in checks.items():
        data = git_blob(o["commit"], path)
        got = None if data is None else mk.sha256_bytes(data)
        if got is None:
            unverified.append(f"{path} @ {o['commit'][:7]} not readable from this clone")
        elif got != want:
            refuse("SOURCE_COMMIT_MISMATCH",
                   f"bundle claims clean commit {o['commit'][:7]}, but {path} there is "
                   f"{got[:16]}, staged {want[:16]}")
    for rel in pinned:
        blob = git_blob(o["commit"], rel)
        if blob is None:
            continue  # absent at the origin commit: exactly the DR-0008 shape
        if rel == d["binding_config"]:
            # The staged binding copy is a derived document, not a copy of
            # the config's bytes: compare the committed config's selected
            # entry with the staged binding, like the non-pinned leg below.
            doc = json.loads(blob)
            entry = doc["duts"].get(d["key"]) if "duts" in doc else doc
            if mk.canonical_sha256(entry) != d["binding_entry_sha256"]:
                refuse("SOURCE_COMMIT_MISMATCH",
                       f"{rel} is committed at {o['commit'][:7]} (a tracked file git vouches "
                       f"for), but its {d['key']!r} entry differs from the staged binding: "
                       "the DR-0008 pinned-source class does not apply")
            continue
        if mk.sha256_bytes(blob) != (b.get("staged") or {}).get(d["staged_netlist"]):
            refuse("SOURCE_COMMIT_MISMATCH",
                   f"{rel} is committed at {o['commit'][:7]} (a tracked file git vouches "
                   f"for), but its staged copy differs: the DR-0008 pinned-source class "
                   "does not apply")
    if d["binding_config"] not in pinned:
        blob = git_blob(o["commit"], d["binding_config"])
        if blob is None:
            unverified.append(f"{d['binding_config']} @ {o['commit'][:7]} not readable from this clone")
        else:
            doc = json.loads(blob)
            entry = doc["duts"].get(d["key"]) if "duts" in doc else doc
            if mk.canonical_sha256(entry) != d["binding_entry_sha256"]:
                refuse("SOURCE_COMMIT_MISMATCH",
                       f"bundle claims clean commit {o['commit'][:7]}, but its {d['binding_config']} "
                       f"entry {d['key']!r} differs from the staged binding")
    # else: the pinned loop above compares the committed config's selected
    # entry with the staged binding; nothing to add here.
    unverified += _verify_toolchain_snapshot(o["commit"], b.get("toolchain"))
    return unverified


# Snapshot fields that must equal the pin file at the origin commit. Each is
# only compared when the snapshot carries it (pre-#283 bundles lack open_pdks).
_SNAPSHOT_PINS = ("open_pdks", "ngspice_min_major")


def _verify_toolchain_snapshot(commit: str, snap) -> list[str]:
    """The toolchain snapshot (ngspice floor #269, open_pdks pin #283) is
    bound to the CLEAN origin commit: its pin file there must hash to the
    recorded sha256 and parse to the recorded pins. Unreadable -> a reason the
    record is non-citable; a contradiction refuses SOURCE_COMMIT_MISMATCH.
    Legacy bundles without a snapshot are qualified against the ingest
    checkout instead (stamped so), so there is nothing to bind here."""
    if not isinstance(snap, dict):
        return []
    path, want = snap.get("file"), snap.get("sha256")
    if not path or not want:
        return [f"toolchain snapshot names no pin file/sha256 to verify at {commit[:7]}"]
    if snap.get("commit") and not _same_commit(str(snap["commit"]), commit):
        refuse("SOURCE_COMMIT_MISMATCH",
               f"toolchain snapshot was taken at {str(snap['commit'])[:7]}, but the bundle claims "
               f"clean commit {commit[:7]}")
    blob = git_blob(commit, path)
    if blob is None:
        return [f"{path} @ {commit[:7]} not readable from this clone"]
    got = mk.sha256_bytes(blob)
    if got != want:
        refuse("SOURCE_COMMIT_MISMATCH",
               f"bundle claims clean commit {commit[:7]}, but {path} there is {got[:16]}, "
               f"toolchain snapshot {str(want)[:16]}")
    try:
        pins = json.loads(blob)
    except ValueError:
        pins = None
    if not isinstance(pins, dict):
        refuse("SOURCE_COMMIT_MISMATCH", f"{path} @ {commit[:7]} is not a pin object")
    for k in _SNAPSHOT_PINS:
        if k in snap and snap[k] != pins.get(k):
            refuse("SOURCE_COMMIT_MISMATCH",
                   f"toolchain snapshot {k} = {snap[k]!r}, but {path} @ {commit[:7]} pins {pins.get(k)!r}")
    return []


def checkout_drift(b: dict, repo: Path | None = None) -> list[str]:
    """What in TODAY's checkout differs from the bundle's sources (named)."""
    repo = Path(repo or REPO)
    d, t = b["dut"], b["testbench"]
    drift = []

    def sha(p: Path) -> str | None:
        return mk.sha256_file(p) if p.is_file() else None

    if sha(repo / t["dir"] / t["netlist"]) != t["netlist_sha256"]:
        drift.append(f"testbench fragment `{t['dir']}/{t['netlist']}`")
    if sha(repo / t["dir"] / htb.MANIFEST_NAME) != t["manifest_sha256"]:
        drift.append(f"testbench manifest `{t['dir']}/{htb.MANIFEST_NAME}`")
    cfg = Path(d["binding_config"])
    cfg = cfg if cfg.is_absolute() else repo / cfg
    try:
        doc = json.loads(cfg.read_text())
        if "duts" in doc:
            key = d["selector"] if d.get("selector") and d["selector"] in doc["duts"] else doc.get("active")
            entry = doc["duts"].get(key)
        else:
            key, entry = None, doc
    except (OSError, ValueError, AttributeError) as e:
        return drift + [f"DUT binding `{d['binding_config']}` unreadable ({e})"]
    if key != d.get("key"):
        drift.append(f"selected DUT (`{d['binding_config']}` now selects {key!r}, generated for {d.get('key')!r})")
    if entry is None:
        return drift + [f"DUT binding entry {key!r} missing"]
    if mk.canonical_sha256(entry) != d["binding_entry_sha256"]:
        drift.append(f"DUT binding entry {key!r} (params/netlist/provenance)")
    net = (repo / "sim" / str(entry.get("netlist", ""))).resolve()
    if sha(net) != d["netlist_sha256"]:
        drift.append(f"DUT netlist `{mk.repo_rel(net, repo) or net}`")
    return drift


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
    deck = _staged_path(work, f"{b['testbench']['staged_dir']}/{sec['probe_deck']}")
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
                                     "--from-probe", str(work / mk.PROBE_RESULTS_NAME)])


def verify_probe_provenance(work: Path, b: dict, names: dict, requests: dict,
                            reports: dict) -> tuple[dict, list[str]]:
    """Re-derive every point's dut_vos from the ARCHIVED probe reports and
    cross-check it against what the main bodies baked (bundle `probe`).

    This closes the provenance loop at ingest: the record's `dut_vos_v`
    column is established by the probe evidence the record archives, not by
    the generator's claim about it. -> (vos_by_corner, problems)."""
    sec = b["probe"]
    problems: list[str] = []
    deck = _staged_path(work, f"{b['testbench']['staged_dir']}/{sec['probe_deck']}")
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
    out.append(
        "- **NOT comparable with the schematic records, and no cross-run band was applied**: "
        "extracted and schematic are different DUTs whose same-named quantities legitimately "
        "differ; `AVG_POWER_CROSS_RUN`/`--compare-local` is a local-vs-fleet executor-drift band "
        "for the SAME binding (issue #372) and is not a bridge across bindings (issue #374). The "
        "post-layout delta against the schematic campaign waits on that campaign's own 45-point "
        "schematic record (issue #373); the worst-corner figures below are this record's alone.")
    return out


def fmt(v) -> str:
    return f"{v:.6g}" if isinstance(v, float) else str(v)


def _collect_checked_legs(bench: str, names: dict, reports: dict, requests: dict) -> tuple[dict, list, int]:
    """#152's coverage-checked collection over every leg/supply request.

    -> (legs for `derive`, coverage issues, expected PVT points). The expected
    count is derived from the requests' own grids (first leg only: the other
    legs of a bench are the same PVT points)."""
    legs_c: dict = {leg: ({}, []) for leg in LEGS[bench]}
    coverage: list[str] = []
    expected = 0
    for n, (leg, v) in names.items():
        ok, _bad, issues = collect_checked(reports[n], requests[n], v, tag=n)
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
    snap.write_text(_staged_path(work, b["dut"]["staged_netlist"]).read_text()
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


def _same_commit(a: str, b: str) -> bool:
    """Full SHAs compare exactly; if one side is abbreviated (a record without
    a full ingest SHA), it matches when it is a prefix of the other."""
    if not a or not b:
        return False
    if len(a) == len(b):
        return a == b
    short, full = sorted((a, b), key=len)
    return len(short) >= 7 and full.startswith(short)


def reproduce_line(bench: str, b: dict, r: dict, tb) -> str:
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
    if not _same_commit(origin_commit, ingest_commit):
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
    return b, htb.load(_staged_path(work, b["testbench"]["staged_dir"]))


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
    a = ap.parse_args()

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
            subprocess.check_call([sys.executable, str(HERE / "mk_klt_request.py"), a.bench, str(work), "--mc-n", str(a.mc_n)] + (["--dut", a.dut] if a.dut else []) + sensitivity_flags)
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
    legs_c, coverage, expected = _collect_checked_legs(a.bench, main_names, reports, requests)
    derived, problems = derive(a.bench, tb, legs_c)
    problems = coverage + probe_problems + problems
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
    if spec is not None:
        claim_line = (f"- **Claim**: {claim} against the ratified {label} row "
                      f"(README.md#target-specification-ratified-via-dr-0002; target <= {tgt:g} {unit}, "
                      f"stretch <= {stretch:g} {unit}). Scored, not relaxed.")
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
        f"- **DUT**: `{d['dut_id']}` -- **{d['provenance']}** -- `{d['netlist']}` (sha256 `{d['netlist_sha256'][:16]}`), binding `{d['binding_config']}` entry `{d['key']}` (sha256 `{d['binding_entry_sha256'][:16]}`), params {json.dumps(d['params'], sort_keys=True)}",
        f"- **Testbench**: `{t['dir']}/{t['netlist']}` (sha256 `{t['netlist_sha256'][:16]}`), manifest sha256 `{t['manifest_sha256'][:16]}`",
        f"- **Commit**: `{sha}` (originating commit, from the source bundle `corners/{rid}/{mk.BUNDLE_NAME}` sha256 `{bundle_sha[:16]}`; sources staged at request generation and verified at ingest)"
        + (f" -- **NOT CITABLE until re-minted from a clean commit**: {'; '.join(noncite)}" if noncite else ""),
        f"- **Ingested**: at commit `{ingest_sha}` by `sim/tools/klt_record.py`; report-to-request linkage verified (netlist sha256" + (", include closure" if not link_notes else "") + ", measurements)",
        f"- **Source drift since generation** (today's checkout vs this record's sources; the record cites the generation-time sources): {', '.join(drift) if drift else 'none'}",
        f"- **Executor**: `klt sim` ({klt_version()}), backend `{os.environ.get('KLT_SIM_BACKEND', '?')}`; remote/batch descriptor(s): `{json.dumps(rem)}`; ngspice engine_version(s) reported: {ng}",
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
    cols = list(next(iter(derived.values())).keys())
    dcol = decisions is not None
    scored = spec is not None
    lines += ["- **Result**:", "", "  | corner-id | " + " | ".join(f"`{n}`" for n in cols)
              + (" | vs target |" if scored else " |") + (" decisions |" if dcol else ""),
              "  |---|" + "---|" * (len(cols) + (1 if scored else 0) + (1 if dcol else 0))]
    for cid, dd in derived.items():
        lines.append(f"  | `{cid}` | " + " | ".join(fmt(dd[n]) for n in cols)
                     + (f" | {'PASS' if dd[key] <= tgt else 'FAIL'} |" if scored else " |")
                     + (f" {decisions['per_corner'][cid]['status'].upper()} |" if dcol else ""))
    lines += [""]
    if scored:
        lines.append(f"- **Score vs ratified bounds** (`{key}`): within target {n_t}/{len(vals)}, within stretch {n_s}/{len(vals)}; min {vals[best_cid]:.6g} @ `{best_cid}`, max {vals[worst_cid]:.6g} @ `{worst_cid}` ({unit}).")
    if b.get("probe"):
        # Issue #374: the extracted record's referral provenance, then its
        # own worst corners -- stated separately from the schematic
        # campaign's numbers, never merged with them.
        lines += probe_referral_lines(b["probe"], derived, tb, names, condition)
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
            "comparator-avg-power": "`reset_margin_ns` (its `t_rst` `.meas` needs the `let i_rst_thr` threshold defined between the run and the measurements, and the fleet request schema has no position for a `let`; the pair is omitted from the request together). The checked backstop for reset completion, `dec_cycles_correct` = 16, IS requested and IS checked.",
        }[a.bench],
        reproduce_line(a.bench, b, r, tb),
        "",
    ]
    (exp / "records" / f"{rid}.md").write_text("\n".join(lines))
    (exp / "records" / f"{rid}.json").write_text(json.dumps({
        **_provenance(r, a.bench, b, drift, link_notes),
        **({"spec_row": {"label": label, "measure": key, "target_max": tgt, "stretch_max": stretch, "unit": unit},
            "within_target": n_t, "within_stretch": n_s} if spec is not None else {"scored": False}),
        "complete": complete, "outcome": "complete" if complete else "incomplete", "expected_points": expected,
        "reference": reference,
        "points": len(derived), "problems": problems,
        **({"condition": condition} if condition else {}),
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
