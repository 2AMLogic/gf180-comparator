"""Source and executor qualification shared by the evidence tools (issue #507).

The checks `sim/tools/klt_record.py` runs before anything is written under
sim/ live here: loading a work dir's source bundle (issue #151), re-hashing
the staged request set, linking each report to its submitted body, the ngspice
floor (issue #269), open_pdks qualification (issue #283), origin-commit and
toolchain-snapshot verification (DR-0008), and checkout-drift inspection. The
sibling evidence tools (layout/pex/preamp_noise_pvt.py,
layout/pex/design_lever_study.py, sim/tools/extracted_tran_feasibility.py,
sim/tools/cm_tolerance_probe.py) import these helpers by their public names
instead of reaching into the recorder CLI; `klt_record.py` re-exports every
name, so existing `klt_record.*` callers (and the DR-0008 citations) are
unchanged. The diagnostic codes are the ones klt_record.py's docstring lists.

This module imports only the standard library, `harness.testbench`,
`harness.toolchain` and mk_klt_request: it never loads `klt_record`.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SIM = HERE.parent
REPO = SIM.parent
sys.path.insert(0, str(SIM))
sys.path.insert(0, str(HERE))

from harness import testbench as htb  # noqa: E402
from harness import toolchain as htc  # noqa: E402
import mk_klt_request as mk  # noqa: E402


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


def refusal(code: str, msg: str) -> SystemExit:
    """The named diagnostic `refuse` aborts with."""
    return SystemExit(f"{code}: {msg}")


def refuse(code: str, msg: str):
    """Abort BEFORE anything is published, with a named diagnostic."""
    raise refusal(code, msg)


def same_commit(a: str, b: str) -> bool:
    """Full SHAs compare exactly; if one side is abbreviated (a record without
    a full ingest SHA), it matches when it is a prefix of the other."""
    if not a or not b:
        return False
    if len(a) == len(b):
        return a == b
    short, full = sorted((a, b), key=len)
    return len(short) >= 7 and full.startswith(short)


def staged_path(work: Path, rel: str, refusal=refusal) -> Path:
    p = Path(rel)
    if p.is_absolute() or ".." in p.parts:
        raise refusal("SOURCE_BUNDLE_INCONSISTENT", f"staged path {rel!r} escapes the work dir")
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


def verify_staged_integrity(work: Path, staged: dict, refusal=refusal) -> None:
    """Every staged file stays inside `work`, is present, and hashes to the
    sha256 recorded at request generation. Shared by the fleet and paired-noise
    validators (issue #537); `refusal` builds the stop each one raises, so the
    codes are the same and only the exception type is the caller's."""
    for rel, want in sorted(staged.items()):
        f = staged_path(work, rel, refusal)
        if not f.is_file():
            raise refusal("STAGED_SOURCE_MISSING", f"{rel} is listed in the source bundle but absent")
        got = mk.sha256_file(f)
        if got != want:
            expected = want[:16] if isinstance(want, str) else "<non-string digest>"
            raise refusal("STAGED_SOURCE_TAMPERED",
                          f"{rel} sha256 {got[:16]} != {expected} recorded at request generation")


def verify_staged(work: Path, b: dict, names: dict) -> None:
    """Re-hash every staged input and cross-check the bundle's own fields."""
    staged = b.get("staged") or {}
    verify_staged_integrity(work, staged)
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
    binding = json.loads(staged_path(work, d["staged_binding"]).read_text())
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


def report_netlist_sha(report: dict) -> str | None:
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
        got = report_netlist_sha(rep)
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
        elif got != want and path == _widened_probe_deck(b, t):
            # Issue #556 --probe-span: the staged probe deck is the committed
            # one with its ramp widened by the recorded factor, nothing else.
            # The committed blob re-widened must hash to the staged bytes.
            widened = mk.widen_probe_deck(data.decode("utf-8"), float(b["probe"]["span_widening"]["vspan_v"]))[0]
            if mk.sha256_bytes(widened.encode("utf-8")) != want:
                refuse("SOURCE_COMMIT_MISMATCH",
                       f"bundle claims clean commit {o['commit'][:7]}, but the staged {path} is "
                       f"neither that commit's deck nor that deck widened to "
                       f"+-{b['probe']['span_widening']['vspan_v']:g} V (staged {want[:16]})")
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
    if snap.get("commit") and not same_commit(str(snap["commit"]), commit):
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


def _widened_probe_deck(b: dict, t: dict) -> str | None:
    """The repo path of the probe deck a bundle's `probe.span_widening` names
    (issue #556), or None for a bundle whose staged deck is the committed one."""
    wid = (b.get("probe") or {}).get("span_widening")
    return f"{t['dir']}/{b['probe']['probe_deck']}" if wid else None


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
