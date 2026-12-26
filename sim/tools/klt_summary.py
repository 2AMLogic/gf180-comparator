"""Record-level summaries and their Markdown sections (issue #507).

Pure derivations over an already-derived {corner_id: {measure: value}} result:
the comparator-avg-power cross-run agreement (issues #372, #384), the
supplemental reverse-polarity section (issue #158), the latch-decision
correctness rollup (issue #273), the kickback input-node coverage (issue
#160) and the static-power column, with the `_finite` predicate and `fmt`
formatter they share with the recorder's collection and derivation paths
(`klt_record.py` imports both back). Nothing here reads a work dir, runs a
command or mints a record, and every Markdown renderer draws only from the
structure its summary returns, so a record's JSON and Markdown cannot
disagree.

This module imports only the standard library, mk_klt_request (`sha256_file`,
`repo_rel`) and `klt_qualify.refuse`: it never loads `klt_record`.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SIM = HERE.parent
sys.path.insert(0, str(SIM))
sys.path.insert(0, str(HERE))

import mk_klt_request as mk  # noqa: E402
from klt_qualify import refuse  # noqa: E402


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


def _finite(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def fmt(v) -> str:
    return f"{v:.6g}" if isinstance(v, float) else str(v)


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


def reverse_proven(d: dict, i: int) -> bool:
    """Whether rung `i` of REVERSE_RUNGS went HIGH then LOW: its own proof."""
    return d.get(REVERSE_PROOF_FIRST[i], 0.0) >= 0.9 and d.get(REVERSE_PROOF_END[i], 1.0) <= 0.1


#: Reverse-ladder quantities that are a HIGH->LOW decision time (or derived
#: from one) only if the listed rungs (REVERSE_RUNGS indices) are proven.
REVERSE_GATED = {
    "td_od50_rev_ns": (0,), "dtd_od50_rev_ps": (0,),
    "td_od1_rev_ns": (1,), "dtd_od1_rev_ps": (1,),
    "td_od01_rev_ns": (2,), "dtd_od01_rev_ps": (2,),
    "tau_rev_ps": (1, 2), "dtau_rev_ps": (1, 2),
}


def gate_reverse(d: dict) -> dict:
    """Drop every reverse quantity whose rung lacks its polarity proof."""
    return {k: v for k, v in d.items()
            if all(reverse_proven(d, i) for i in REVERSE_GATED.get(k, ()))}


def reverse_polarity_summary(derived: dict) -> dict | None:
    """Per-direction binding corners and direction deltas (issue #158).

    `derived` is {corner_id: {measure: value}}. Returns None when the
    record's bench carries no reverse ladder (records minted before #158),
    so older work dirs ingest exactly as before. The binding corner of a
    direction is the PVT point with the LONGEST delay at that rung; the
    delta is reverse minus forward in ps (positive = reverse slower). The
    polarity proof lists every corner whose mirrored sequence did not go
    HIGH (first strobe, >= 0.9) then LOW (second strobe, <= 0.1) -- such a
    corner's reverse delay is not a HIGH->LOW decision time.

    Per rung, `established` counts the corners whose reverse delay was
    timed and `unavailable` names the rest (issue #556): a rung whose card
    the completed analysis never reached is a rung not established at that
    corner, and no delay is inferred for it."""
    rows = [d for d in derived.values() if "dout_od50_rev_first" in d]
    if not rows:
        return None
    rungs = []
    for i, (label, fwd, rev, delta) in enumerate(REVERSE_RUNGS):
        f = {cid: d[fwd] for cid, d in derived.items() if fwd in d}
        r = {cid: d[rev] for cid, d in derived.items() if rev in d and reverse_proven(d, i)}
        dl = {cid: d[delta] for cid, d in derived.items() if delta in d and cid in r}
        unavailable = sorted(set(derived) - set(r))
        if not (f and r and dl):
            rungs.append({"rung": label, "forward": fwd, "reverse": rev, "delta": delta,
                          "established": len(r), "expected": len(derived), "unavailable": unavailable})
            continue
        fw, rw = max(f, key=f.get), max(r, key=r.get)
        lo, hi = min(dl, key=dl.get), max(dl, key=dl.get)
        rungs.append({
            "rung": label, "forward": fwd, "reverse": rev, "delta": delta,
            "forward_binding": {"corner": fw, "ns": f[fw]},
            "reverse_binding": {"corner": rw, "ns": r[rw]},
            "delta_ps": {"min": dl[lo], "min_corner": lo, "max": dl[hi], "max_corner": hi},
            "slower_direction_at_binding": "reverse" if r[rw] > f[fw] else "forward",
            "established": len(r), "expected": len(derived), "unavailable": unavailable,
        })
    bad = sorted(
        cid for cid, d in derived.items()
        if any(d.get(k, 0.0) < 0.9 for k in REVERSE_PROOF_FIRST)
        or any(d.get(k, 1.0) > 0.1 for k in REVERSE_PROOF_END)
    )
    tau = {cid: d["tau_rev_ps"] for cid, d in derived.items()
           if "tau_rev_ps" in d and reverse_proven(d, 1) and reverse_proven(d, 2)}
    out = {"scored": False, "rungs": rungs, "polarity_proof_failing_corners": bad}
    if tau:
        w = max(tau, key=tau.get)
        out["tau_rev_binding"] = {"corner": w, "ps": tau[w], "established": len(tau),
                                  "expected": len(derived)}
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
        est, exp, una = r["established"], r["expected"], r["unavailable"]
        if not est or "forward_binding" not in r:
            lines.append(f"  - {r['rung']}: not established at any of the {exp} corners "
                         f"(`{r['reverse']}` never reached or its HIGH-then-LOW proof failed); "
                         "no reverse delay is inferred.")
            continue
        lines.append(
            f"  - {r['rung']}: forward binding `{r['forward']}` {r['forward_binding']['ns']:.6g} ns "
            f"@ `{r['forward_binding']['corner']}`; reverse binding `{r['reverse']}` "
            f"{r['reverse_binding']['ns']:.6g} ns @ `{r['reverse_binding']['corner']}`; "
            f"`{r['delta']}` (reverse - forward) {r['delta_ps']['min']:.4g} ps "
            f"@ `{r['delta_ps']['min_corner']}` .. {r['delta_ps']['max']:.4g} ps "
            f"@ `{r['delta_ps']['max_corner']}`; slower direction at binding: {r['slower_direction_at_binding']}."
            f" Established at {est} of {exp} corners."
            + (f" Unavailable at {len(una)}: {', '.join(f'`{c}`' for c in una)}."
               f" At each, `{r['reverse']}` was never reached inside the window or the rung's "
               "HIGH-then-LOW proof failed, so no HIGH->LOW delay is inferred there." if una else "")
        )
    if "tau_rev_binding" in summary:
        t = summary["tau_rev_binding"]
        lines.append(f"  - `tau_rev_ps` max {t['ps']:.6g} ps @ `{t['corner']}`, "
                     f"at {t['established']} of {t['expected']} corners.")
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
    "comparator-kickback-10k": ("dout_100f_end", "dout_5p_end"),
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
    # The reverse-polarity proof pairs (issue #158) are rung-establishment
    # proofs of the supplemental ladder, not DUT functional checks: a rung
    # whose mirrored instance never went HIGH has no HIGH->LOW decision to
    # time, and `reverse_polarity_summary` names it (issue #164). On an
    # extracted DUT the strobed trip point sits above the probed one, so the
    # 0.1 mV rung's first strobe can legitimately decide LOW (issue #556).
    supplemental = set(REVERSE_PROOF_FIRST) | set(REVERSE_PROOF_END)
    extra = sorted(n for n in tb.checks if n.startswith("dout_") and n not in required and n not in supplemental)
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
             "comparator-kickback": "Decision correctness while kicked",
             "comparator-kickback-10k": "Decision correctness in the settled cycle"}.get(bench, "Decision correctness")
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
