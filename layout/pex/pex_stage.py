"""Run comparator PEX ladder stages and verify their archived measurement evidence."""

from __future__ import annotations

import concurrent.futures
import hashlib
import json
import random
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))

import pex_measure as pm  # noqa: E402
from harness import corners as hc  # noqa: E402

EXTRACTED_DUT = HERE / "artifacts" / "preamp-noise" / "comparator.dut-layout.cir"
CITED_REPORT = HERE / "comparator.pex.json"
CITED_MEASURE = HERE / "artifacts" / "measure"
SCHEMATIC_DUT = REPO / "design" / "comparator.spice"

#: The two worst failing corners named by issue #229. Both are 125 C / 2.97 V,
#: so one probe request (process tt + ss) covers both.
TEMP_C = 125.0
VDD_V = 2.97
PROCESSES = ("tt", "ss")
CORNER_IDS = {p: pm.corner_id(p, TEMP_C, VDD_V) for p in PROCESSES}

#: Control acceptance: the control must reproduce the cited value to the
#: report's own printed precision (6 significant digits of seconds, i.e.
#: ~1e-5 ns at 1-2 ns). 1e-4 ns is 10x that; anything larger invalidates
#: the study.
CONTROL_TOL_NS = 1e-4

#: The tb.json fields `pex_measure.py`'s re-expression consumes (`options`,
#: `analyses`, `offset_probe.analyses`), hashed as canonical JSON, at the
#: cited commit (9e58676, issue #81). `pex_measure.TB_JSON_DECK_SHA256` pins
#: exactly these fields (not the whole file, whose claim/description text and
#: extra rows never reach a deck or a request), so this study reuses it; the
#: two SPICE fragments are checked by the same `pex_measure._check_pins`
#: preflight, and the control's decks are checked byte-for-byte against the
#: cited reports.
TB_JSON_CONSUMED_SHA256 = pm.TB_JSON_DECK_SHA256

#: A launch the fleet refuses for capacity (its shared instance cap, which
#: other sweeps also draw on, or a Spot shortage) ran nothing; it is retried
#: after a randomized wait for up to CAPACITY_WAIT_S. Any other failure is
#: recorded, never retried and never replaced by a local run.
CAPACITY_REFUSALS = ("BATCH_MAX_CONCURRENT_INSTANCES", "InsufficientInstanceCapacity",
                     "capacity-not-available")
CAPACITY_RETRY_S = 60
CAPACITY_WAIT_S = 4 * 3600

file_sha = pm._sha256
tb_consumed_sha256 = pm._tb_deck_sha256
trip_from_probe = pm._trip_from_probe


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def load_extracted() -> str:
    text = EXTRACTED_DUT.read_text()
    want = json.loads((CITED_MEASURE / "extracted" / "summary.json").read_text())["dut_netlist_sha256"]
    got = sha(text)
    if got != want:
        sys.exit(f"{EXTRACTED_DUT.relative_to(REPO)} sha256 {got} is not the cited extracted "
                 f"leg's dut_netlist_sha256 {want}")
    return text


def cited_vos(side: str) -> dict[tuple[str, float, float], float]:
    """The cited probe's trip point at every PVT point (pex_measure's rule)."""
    probe = json.loads((CITED_MEASURE / side / "probe.report.json").read_text())
    return {k: x for k, x in trip_from_probe(probe).items() if x is not None}


# --------------------------------------------------------------------------- #
# Decks and requests
# --------------------------------------------------------------------------- #

def probe_deck(dut: str) -> str:
    return pm._flatten(dut, pm._probe_body(), [])


def failing_points() -> list[tuple[str, float, float]]:
    """The cited report's td_od50_ns delta rows over 1.5 ns (expected: 7)."""
    rep = json.loads(CITED_REPORT.read_text())
    pts = [hc.parse_corner_id(r["corner_id"]) for r in rep["delta"]
           if r["spec_row"] == "td_od50_ns" and r["extracted_value"] > pm.SPEC_TD_OD50_NS_MAX]
    return sorted(pts)


def budget_points(which: str) -> list[tuple[str, float, float]]:
    if which == "two":
        return [(p, TEMP_C, VDD_V) for p in PROCESSES]
    if which == "seven":
        pts = failing_points()
        if len(pts) != 7:
            raise ValueError(f"expected 7 failing delay corners in the cited report, found {len(pts)}")
        return pts
    raise ValueError(which)


def pid(pt) -> str:
    return pm.corner_id(*pt)


def _narrow_to(req: dict, temp_c: float, vdd: float) -> dict:
    req["corners"]["temperature_c"] = [temp_c]
    req["corners"]["supply_v"] = {k: [vdd] for k in req["corners"]["supply_v"]}
    return req


def tv_groups(points) -> dict[tuple[float, float], list[str]]:
    g: dict[tuple[float, float], list[str]] = {}
    for p, t, v in points:
        g.setdefault((t, v), []).append(p)
    return g


def tv_tag(t: float, v: float) -> str:
    return f"{t:g}c_{v:.2f}v"


def budget_probe_request(tag: str, processes, t: float, v: float) -> dict:
    return _narrow_to(pm._request(f"{tag}.spice", list(processes), pm.PROBE_MEAS,
                                  "100n 80u 0 100n", pm.TIMEOUT_PROBE_S, ["vsup"]), t, v)


def budget_ladder_request(tag: str, pt) -> dict:
    p, t, v = pt
    return _narrow_to(pm._request(f"{tag}.spice", [p], pm.MAIN_MEAS, "5p 60n",
                                  pm.TIMEOUT_MAIN_S, ["vsup", "vsupa"]), t, v)


def budget_ladder_deck(dut: str, side: str, process: str, centre: str,
                       vos_at: dict[tuple[float, float], float | None]) -> str:
    """The cited ladder deck; the (T, V) points in `vos_at` carry this
    variant's centring (probed trip point, or 0 V), every other point keeps
    the cited value. For the two #229 points this is `ladder_deck` exactly."""
    keys = [(t, v) for t in pm.TEMPERATURES_C for v in pm.SUPPLIES_V]
    if side == "extracted":
        base = cited_vos("extracted")
        table = {k: base[(process, *k)] for k in keys}
    else:
        table = {k: 0.0 for k in keys}
    for k, x in vos_at.items():
        if centre == "zero":
            table[k] = 0.0
        else:
            if x is None:
                raise ValueError("probed centring needs a probed trip point")
            table[k] = x
    return pm._flatten(dut, pm._main_body(), [pm._vos_source(table)])


def probe_tag(t, v):
    return f"probe-{tv_tag(t, v)}"


def ladder_tag(pt) -> str:
    return f"ladder-{pid(pt)}"


def check_bench() -> None:
    """The bench this study re-expresses is the cited one (see
    TB_JSON_CONSUMED_SHA256)."""
    pm._check_pins(check_grading=False, deck_pin=TB_JSON_CONSUMED_SHA256)
    pm._check_meas_against_manifest()


# --------------------------------------------------------------------------- #
# Running
# --------------------------------------------------------------------------- #

def _report_ok(path: Path, deck_sha: str) -> dict | None:
    if not path.exists():
        return None
    try:
        rep = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    if not rep.get("corners") or (rep.get("environment") or {}).get("netlist_sha256") != deck_sha:
        return None
    return rep


def _stage_client(capacity_wait_s):
    # Native --wait-for-capacity is available in the newer released wheel.
    return pm._klt("0.9.2") if capacity_wait_s is not None else pm._klt()


def submit(vdir: Path, tag: str, deck: str, request: dict, backend: str,
           capacity_wait_s: int | None = None) -> dict:
    """Write the deck + request, run `klt sim`, keep the report. Never exits:
    a failure is returned and recorded."""
    deck_path = vdir / request["netlist"]
    deck_path.write_text(deck)
    req_path = vdir / f"{tag}.request.json"
    req_path.write_text(json.dumps(request, indent=2) + "\n")
    rep_path = vdir / f"{tag}.report.json"
    done = _report_ok(rep_path, sha(deck))
    if done is not None:
        return {"tag": tag, "ok": True, "report": done, "resumed": True}
    deadline = time.monotonic() + CAPACITY_WAIT_S
    wait_args = [] if capacity_wait_s is None else ["--wait-for-capacity", str(capacity_wait_s)]
    attempts = 0
    while True:
        attempts += 1
        proc = subprocess.run([*_stage_client(capacity_wait_s), "sim", req_path.name, "--backend", backend,
                               *wait_args, "--format", "json"], capture_output=True, text=True, cwd=vdir)
        try:
            ok = proc.returncode in (0, 4) and bool(json.loads(proc.stdout).get("corners"))
        except ValueError:
            ok = False
        refused = not ok and any(s in proc.stdout + proc.stderr for s in CAPACITY_REFUSALS)
        if ok or capacity_wait_s is not None or not refused or time.monotonic() > deadline:
            break
        # The fleet's shared instance cap (other sweeps share it) refused the
        # launch before anything ran: wait and resubmit the same request.
        time.sleep(CAPACITY_RETRY_S + random.uniform(0, CAPACITY_RETRY_S))
    rep_path.write_text(proc.stdout)
    if not ok:
        (vdir / f"{tag}.stderr.txt").write_text(proc.stdout[-4000:] + proc.stderr[-8000:])
        return {"tag": tag, "ok": False, "rc": proc.returncode, "attempts": attempts,
                "stderr": (proc.stdout + proc.stderr)[-2000:]}
    stale = vdir / f"{tag}.stderr.txt"
    if stale.exists():
        stale.unlink()
    rep = json.loads(proc.stdout)
    return {"tag": tag, "ok": True, "report": rep, "resumed": False, "attempts": attempts}


def run_budget_variant(v: dict, outdir: Path, backend: str, points, capacity_wait_s=None,
                       validate_probe=None, probe_tag=probe_tag, ladder_tag=ladder_tag) -> dict:
    """Run one variant: a probe per (T, V) group of `points` when it is
    probe-centred, then one ladder per point, each written under its tag
    (`probe_tag(t, v)` / `ladder_tag(pt)`, the stage names by default)."""
    vdir = outdir / v["id"]
    vdir.mkdir(parents=True, exist_ok=True)
    log = {"id": v["id"], "jobs": {}}
    trips: dict[tuple[str, float, float], float | None] = {}
    if v["centre"] == "probed":
        for (t, vv), procs in tv_groups(points).items():
            tag = probe_tag(t, vv)
            request = budget_probe_request(tag, procs, t, vv)
            r = submit(vdir, tag, probe_deck(v["dut"]), request, backend, capacity_wait_s)
            if r["ok"] and validate_probe is not None:
                try:
                    validate_probe(r["report"], request, f"{v['id']}/{tag}")
                except ValueError as exc:
                    r = {**r, "ok": False, "stderr": str(exc)}
            log["jobs"][tag] = {k: r[k] for k in ("ok", "rc", "stderr", "attempts") if k in r}
            if r["ok"]:
                trips.update(trip_from_probe(r["report"]))
        if any(not j.get("ok") for j in log["jobs"].values()):
            return log
    for pt in points:
        tag = ladder_tag(pt)
        if v["centre"] == "probed" and trips.get(pt) is None:
            log["jobs"][tag] = {"ok": False, "stderr": "probe found no trip point"}
            continue
        vos_at = {(t, vv): trips.get((p, t, vv)) for (p, t, vv) in points if p == pt[0]}
        deck = budget_ladder_deck(v["dut"], v["side"], pt[0], v["centre"], vos_at)
        r = submit(vdir, tag, deck, budget_ladder_request(tag, pt), backend, capacity_wait_s)
        log["jobs"][tag] = {k: r[k] for k in ("ok", "rc", "stderr", "attempts") if k in r}
    return log


def count_requests(plan: list[dict], points) -> int:
    """`klt sim` requests a stage submits: one probe per (T, V) group for a
    probed variant, one ladder per point for every variant."""
    groups = len(tv_groups(points))
    return sum((groups if v["centre"] == "probed" else 0) + len(points) for v in plan)


def common_source_sha256(text: str) -> dict:
    """Source and input hashes shared by the budget, combo and lever manifests."""
    return {
        "extracted_dut": sha(text),
        "schematic_dut": file_sha(SCHEMATIC_DUT),
        "cited_report": file_sha(CITED_REPORT),
        "tb_json_consumed_fields": TB_JSON_CONSUMED_SHA256,
        "pex_measure_py": file_sha(HERE / "pex_measure.py"),
        "parasitic_attribution_py": file_sha(HERE / "parasitic_attribution.py"),
        "pex_netlist_py": file_sha(HERE / "pex_netlist.py"),
        "pex_stage_py": file_sha(HERE / "pex_stage.py"),
    }


_SIBLING_SOURCE_KEYS = {"pex_netlist_py", "pex_stage_py"}


def resume_exempt_source_keys(man: dict) -> set[str]:
    """The original attribution harness and the study named by generated_by.

    An unusable command leaves only the historical harness exemption.
    The two shared implementation hashes gate resume once recorded.
    """
    keys = {"parasitic_attribution_py"}
    gen = man.get("generated_by")
    tokens = gen.split() if isinstance(gen, str) else []
    if tokens and tokens[0].endswith(".py"):
        keys.add(Path(tokens[0]).name.replace(".", "_"))
    return keys - _SIBLING_SOURCE_KEYS


def append_only_conflict(committed: dict, regenerated: dict) -> bool:
    """Compare plans and measurement inputs before dispatching into an existing stage."""
    old, new = json.loads(json.dumps(committed)), json.loads(json.dumps(regenerated))
    for man in (old, new):
        sources = man["source_sha256"]
        if len(_SIBLING_SOURCE_KEYS.intersection(sources)) == 1:
            return True
        for key in resume_exempt_source_keys(man):
            sources.pop(key, None)

    # A pre-split archive has neither sibling hash. Its next run can resume
    # against the same inputs and plan without modifying the archived manifest.
    if _SIBLING_SOURCE_KEYS.isdisjoint(old["source_sha256"]):
        for key in _SIBLING_SOURCE_KEYS:
            new["source_sha256"].pop(key, None)
    return old != new


def run_stage(outdir: Path, man: dict | None, plan: list[dict], points, backend: str, jobs: int,
              issue: int, *, capacity_wait_s=None, validate_probe=None,
              probe_tag=probe_tag, ladder_tag=ladder_tag,
              log_name: str = "run-log.json") -> int:
    """Write (or check, append-only) stage.json (none when `man` is None, as
    for #229), submit every request of the plan, write `log_name`."""
    outdir.mkdir(parents=True, exist_ok=True)
    mpath = outdir / "stage.json"
    if man is None:
        pass
    elif mpath.exists():
        old = json.loads(mpath.read_text())
        if append_only_conflict(old, man):
            sys.exit(f"{mpath} exists with a different plan; stage directories are append-only")
    else:
        mpath.write_text(json.dumps(man, indent=2, sort_keys=True) + "\n")
    client = pm._klt_identity(_stage_client(capacity_wait_s))
    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
        logs = list(pool.map(lambda x: run_budget_variant(
            x, outdir, backend, points, capacity_wait_s, validate_probe,
            probe_tag, ladder_tag), plan))
    failed = [(l["id"], t) for l in logs for t, j in l["jobs"].items() if not j.get("ok")]
    (outdir / log_name).write_text(json.dumps({
        "issue": issue, "backend": backend, "klt_sim_client": client,
        "started_utc": started,
        "finished_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "variants": [l["id"] for l in logs], "failed_jobs": failed,
        "job_errors": {f"{l['id']}/{t}": j.get("stderr") for l in logs
                       for t, j in l["jobs"].items() if not j.get("ok")},
    }, indent=2, sort_keys=True) + "\n")
    print(f"{len(logs)} variants, {len(failed)} failed jobs -> {outdir}")
    for vid, tag in failed:
        print(f"  FAILED {vid}/{tag}")
    return 1 if failed else 0


def stage_values(vdir: Path, points, probe_tag=probe_tag, ladder_tag=ladder_tag) -> dict:
    """Each point's ladder report, derived, plus its probed trip point and
    the fleet job ids (the ladder's own, and the probes' separately). Reports
    are read under the same tags `run_budget_variant` wrote them."""
    out = {}
    probes = {}
    probe_jobs: set[str] = set()
    for t, vv in tv_groups(points):
        path = vdir / f"{probe_tag(t, vv)}.report.json"
        if path.exists() and path.read_text().strip():
            prep = json.loads(path.read_text())
            probes.update(trip_from_probe(prep))
            probe_jobs.add(((prep.get("environment") or {}).get("remote") or {}).get("job_id"))
    for pt in points:
        path = vdir / f"{ladder_tag(pt)}.report.json"
        if not path.exists() or not path.read_text().strip():
            continue
        rep = json.loads(path.read_text())
        (corner,) = [c for c in rep["corners"] if c["process"] == pt[0]]
        d = pm._derive(pm._values(corner))
        d["dut_vos_v"] = probes.get(pt)
        d["job_ids"] = sorted({(rep.get("environment") or {}).get("remote", {}).get("job_id")}
                              - {None})
        d["probe_job_ids"] = sorted(probe_jobs - {None})
        d["ladder_netlist_sha256"] = rep["environment"]["netlist_sha256"]
        out[pt] = d
    return out


#: The overdrive rungs a ladder report resolves a decision time at. How many
#: of them came back None is what every study records as its unresolved key.
LADDER_RUNG_KEYS = ("td_od50_ns", "td_od1_ns", "td_od01_ns")


def unresolved_rungs(r: dict) -> int:
    """How many ladder rungs of `r` failed to resolve a decision time."""
    return sum(r[k] is None for k in LADDER_RUNG_KEYS)


def corner_cell(r: dict, c: dict | None, extra: dict, *,
                dout_od50_end: bool = True) -> dict:
    """Score one resolved ladder measurement against the 1.5 ns limit.

    The control at the same corner supplies the offset reference when available.
    Each study supplies its unresolved-rung fields and handles missing reports
    itself so its analysis retains the field names used in its archives.
    """
    cell = {"td_od50_ns": r["td_od50_ns"], "td_od1_ns": r["td_od1_ns"],
            "td_od01_ns": r["td_od01_ns"], "tau_ps": r["tau_ps"]}
    if dout_od50_end:
        cell["dout_od50_end"] = r["dout_od50_end"]
    cell.update(extra)
    cell.update({
        "dut_vos_v": r["dut_vos_v"],
        "dut_vos_shift_v": (None if not c or None in (r["dut_vos_v"], c["dut_vos_v"])
                            else r["dut_vos_v"] - c["dut_vos_v"]),
        "margin_to_1p5ns_ns": pm.SPEC_TD_OD50_NS_MAX - r["td_od50_ns"],
        "meets_1p5ns": r["td_od50_ns"] <= pm.SPEC_TD_OD50_NS_MAX,
        "job_ids": r["job_ids"], "probe_job_ids": r["probe_job_ids"],
        "ladder_netlist_sha256": r["ladder_netlist_sha256"]})
    return cell


def cell_ok(x) -> bool:
    return bool(x and x.get("td_od50_ns") is not None and x["meets_1p5ns"]
                and x.get("decision_ok", True) and not x.get("decision_failures"))


def stage_controls(res: dict, points) -> tuple[dict, bool]:
    """`ctrl` / `sch` rerun vs the cited report at every stage point. The
    study is valid only if every control decision time reproduces within
    CONTROL_TOL_NS."""
    cited = {(r["corner_id"], r["spec_row"]): r
             for r in json.loads(CITED_REPORT.read_text())["delta"]}
    controls = {}
    for pt in points:
        cid = pid(pt)
        for vid, key in (("ctrl", "extracted_value"), ("sch", "schematic_value")):
            want = cited[(cid, "td_od50_ns")][key]
            got = res.get(vid, {}).get(pt, {}).get("td_od50_ns")
            controls[f"{vid}@{cid}"] = {
                "cited_td_od50_ns": want, "rerun_td_od50_ns": got,
                "abs_diff_ns": None if got is None else abs(got - want),
                "reproduces": got is not None and abs(got - want) <= CONTROL_TOL_NS}
        want_vos = cited[(cid, "dut_vos_v")]["extracted_value"]
        controls[f"ctrl@{cid}"]["cited_dut_vos_v"] = want_vos
        controls[f"ctrl@{cid}"]["rerun_dut_vos_v"] = res.get("ctrl", {}).get(pt, {}).get("dut_vos_v")
    valid = bool(controls) and all(c["reproduces"] for c in controls.values())
    return controls, valid


def write_stage_analysis(outdir: str | Path, stem: str, analyze_fn, table_fn, *,
                         has_manifest: bool = True, on_summary=None) -> int:
    """`has_manifest=False` is the #229 stage, which has no stage.json;
    `on_summary` replaces the default `a["outcome"]` line."""
    outdir = Path(outdir).resolve()
    a = analyze_fn(outdir)
    man = json.loads((outdir / "stage.json").read_text()) if has_manifest else None
    (outdir / f"{stem}.json").write_text(json.dumps(a, indent=2, sort_keys=True) + "\n")
    (outdir / f"{stem}-table.md").write_text(
        f"<!-- GENERATED by {a['generated_by']} -- do not edit -->\n" + table_fn(a, man))
    print(f"study_valid={a['study_valid']} missing={len(a['missing'])}")
    if on_summary is None:
        print(a["outcome"])
    else:
        on_summary(a)
    return 0 if a["study_valid"] and not a["missing"] else 1


#: stage.json `source_sha256` keys that are provenance but do not name a
#: Python source file: a hash of code *constants* rather than of a data input.
BUDGET_PROVENANCE_CONSTANT_KEYS = ("tb_json_consumed_fields",)


def is_provenance_source_key(key: str) -> bool:
    """Read-only verification reports drift in Python sources and bench constants.
    Every other source hash identifies a data input that must match the archive.
    """
    return key.endswith("_py") or key in BUDGET_PROVENANCE_CONSTANT_KEYS


#: Narrative manifest fields written from code constants; provenance as well.
BUDGET_PROVENANCE_FIELDS = ("generated_by", "scope")


def budget_manifest_diff(committed: dict, regenerated: dict) -> tuple[list[str], list[str]]:
    """Compare a committed stage.json with the regenerated manifest.

    Returns (errors, drift). Errors: anything that defines the plan or its
    data inputs (issue, nets, points, variants with their DUT / probe-deck /
    retained-C values, and the extracted / schematic DUT, cited report and
    #229 attribution hashes). Drift: the `source_sha256` keys
    `is_provenance_source_key` classifies as code, plus
    BUDGET_PROVENANCE_FIELDS, whose working-tree value differs from the
    recorded one -- informational only. Every other `source_sha256` key is
    compared strictly, so a key neither side classifies is a gate by
    default."""
    a = json.loads(json.dumps(committed))
    b = json.loads(json.dumps(regenerated))
    drift = []
    sa, sb = a.get("source_sha256", {}), b.get("source_sha256", {})
    for k in sorted(k for k in set(sa) | set(sb) if is_provenance_source_key(k)):
        x, y = sa.pop(k, None), sb.pop(k, None)
        if x != y:
            drift.append(f"source_sha256.{k}: recorded {x}, working tree {y}")
    for k in BUDGET_PROVENANCE_FIELDS:
        x, y = a.pop(k, None), b.pop(k, None)
        if x != y:
            drift.append(f"{k}: recorded text differs from the current code's")
    errors = []
    for k in sorted(set(a) | set(b)):
        if k == "source_sha256":
            sa, sb = a.get(k, {}), b.get(k, {})
            for s in sorted(set(sa) | set(sb)):
                if sa.get(s) != sb.get(s):
                    errors.append(f"stage.json source_sha256.{s} differs from the regenerated "
                                  f"manifest ({sa.get(s)} vs {sb.get(s)})")
        elif a.get(k) != b.get(k):
            errors.append(f"stage.json {k} differs from the regenerated manifest")
    return errors, drift


def verify_stage(outdir: str | Path, label: str, stem: str, plan_fn, manifest_fn,
                 analyze_fn, table_fn, *, points=None, probe_tag=probe_tag,
                 ladder_tag=ladder_tag) -> int:
    """Rebuild the plan, requests, decks and analysis from the committed stage.
    Source-code hash drift is informational. Data and report mismatches fail verification.
    `manifest_fn=None` is the #229 stage: no stage.json, so `points` are given."""
    outdir = Path(outdir).resolve()
    check_bench()
    text = load_extracted()
    errors = []
    if manifest_fn is None:
        man = None
        plan = plan_fn(man, text)
    else:
        man = json.loads((outdir / "stage.json").read_text())
        points = [hc.parse_corner_id(c) for c in man["points"]]
        plan = plan_fn(man, text)
        errors, drift = budget_manifest_diff(man, manifest_fn(text, plan, points, man))
        for d in drift:
            print(f"NOTE provenance drift (not an error): {d}")
    errors += verify_stage_reports(outdir, plan, points, probe_tag, ladder_tag)
    committed = outdir / f"{stem}.json"
    if not committed.exists():
        errors.append(f"{committed.name} missing")
    else:
        a = analyze_fn(outdir)
        command = a["generated_by"].split()[-1]
        if json.loads(committed.read_text()) != json.loads(json.dumps(a)):
            errors.append(f"{committed.name} is not what `{command}` derives from the reports")
        table = outdir / f"{stem}-table.md"
        if not table.exists() or table.read_text().partition("\n")[2] != table_fn(a, man):
            errors.append(f"{table.name} is not what `{command}` generates")
    for e in errors:
        print(f"FAIL {e}")
    print(f"{label}: {len(errors)} error(s)")
    return 1 if errors else 0


def _request_error(path: Path, generated: dict) -> str | None:
    """Why the request at `path` is not the one generated here, or None when
    it is. Never raises: a missing, unreadable or unparsable file is reported."""
    if not path.exists():
        return "no request"
    try:
        same = json.loads(path.read_text()) == generated
    except (OSError, ValueError):
        same = False
    return None if same else "request differs from the generated one"


def verify_stage_reports(outdir: Path, plan: list[dict], points, probe_tag=probe_tag,
                         ladder_tag=ladder_tag) -> list[str]:
    """Every probe / ladder report of the plan ran the deck regenerated here
    from the committed inputs, from the request generated here. A missing
    report, a missing or edited request, or a ladder whose probed trip point
    is gone is a FAIL line naming the variant and its tag -- verification
    reports, it never raises."""
    errors = []
    for v in plan:
        vdir = outdir / v["id"]
        if not vdir.is_dir():
            errors.append(f"{v['id']}: no evidence directory")
            continue
        vals = stage_values(vdir, points, probe_tag, ladder_tag)
        if v["centre"] == "probed":
            for (t, vv), procs in tv_groups(points).items():
                tag = probe_tag(t, vv)
                rp = vdir / f"{tag}.report.json"
                if not rp.exists():
                    errors.append(f"{v['id']}/{tag}: no report")
                elif json.loads(rp.read_text())["environment"]["netlist_sha256"] != \
                        sha(probe_deck(v["dut"])):
                    errors.append(f"{v['id']}/{tag}: report ran a different deck")
                e = _request_error(vdir / f"{tag}.request.json",
                                   budget_probe_request(tag, procs, t, vv))
                if e:
                    errors.append(f"{v['id']}/{tag}: {e}")
        for pt in points:
            tag = ladder_tag(pt)
            if pt not in vals:
                errors.append(f"{v['id']}/{tag}: no report")
            else:
                vos_at = {(t, vv): vals.get((p, t, vv), {}).get("dut_vos_v")
                          for (p, t, vv) in points if p == pt[0]}
                if v["centre"] == "probed" and any(x is None for x in vos_at.values()):
                    errors.append(f"{v['id']}/{tag}: no probed trip point")
                elif vals[pt]["ladder_netlist_sha256"] != sha(
                        budget_ladder_deck(v["dut"], v["side"], pt[0], v["centre"], vos_at)):
                    errors.append(f"{v['id']}/{tag}: report ran a different deck")
            e = _request_error(vdir / f"{tag}.request.json", budget_ladder_request(tag, pt))
            if e:
                errors.append(f"{v['id']}/{tag}: {e}")
    return errors
