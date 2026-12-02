#!/usr/bin/env python3
"""Write the generic evidence envelope for T1 item 8 (issue #80).

T1 item 8 ("Characterization report") names no `klt` verb: its natural
evidence is the hand-written narrative report
``measurements/characterization-report.md``, so the ingestion path is the
opt-in **generic evidence envelope** (``"kind": "generic"`` --
klayout-tools#1152, the only T1 item that may cite one; every other item
renders ``wrong_kind`` on a generic citation). This script writes that
envelope: a minimal, hand-rolled JSON wrapper pinning the report's sha256 in
its ``provenance.input.content_hash`` -- the exact field ``klt signoff
--manifest``'s staleness gate compares against the manifest's pinned
``content_hash`` (a generic envelope with no ``provenance`` block can never
satisfy a pinned citation: it grades ``stale_evidence``, never a false
pass). Stdlib only, deterministic: same report bytes in, same envelope
bytes out.

``status`` semantics (the one judgement call, stated here so it is
auditable): the envelope asserts ``"pass"`` for **item 8's claim** -- that
one aggregated, current characterization record, scored against the ratified
DR-0002 table with every verdict citing its evidence record, exists and is
committed. It does **not** assert every spec row meets its target: the
report honestly scores two rows as misses (decision-time stretch at
``ss_125c_2.97v``; kickback target and stretch), and the envelope's
``summary`` names both, so the misses travel with the citation instead of
being laundered into a bare pass. ``signoff/README.md``'s item-8 section
records this reading.

The source manifest (#275) pins each record and declares the sections that
must cite it. Record IDs and scored summary keys must be unique. The wrapper
checks each record's scope, corner coverage and DUT identity (#296). Only
current records can supply a summary. Fleet sources must meet item 5's
citability rule. Legacy local sources qualify through their committed context.

The summary counts use the DR-0002 bounds from item 5. Each scored source
must also back a scored narrative claim in ``spec/claim-registry.json``.
``scripts/check_claim_drift.py`` checks registered nominals, extrema, binding
corners and counts against the pinned records (#293). Average power stays
UNSCORED. Invalid evidence produces named ``evidence-chain:`` diagnostics
before the wrapper writes an envelope.

Usage (from the repo root):

    python3 signoff/make_item8_envelope.py           # write the envelope
    python3 signoff/make_item8_envelope.py --check   # exit 1 if the
        committed envelope is not what this script would write (e.g. it was
        hand-edited, or the report changed without re-running this)

Refresh contract (see signoff/README.md): if the report changes, re-run this
script (and re-pin changed records in the sources manifest), re-pin the new sha256 in ``signoff/block-manifest.json``'s item-8
entry, and re-grade via ``./signoff/regenerate.sh`` -- in one change. An
unchanged report must reproduce the committed envelope byte-for-byte.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "sim"))
sys.path.insert(0, str(REPO_ROOT / "scripts"))
sys.path.insert(0, str(REPO_ROOT / "signoff"))

import check_claim_drift as ccd  # noqa: E402
import make_item5_envelope as m5  # noqa: E402
from harness import corners  # noqa: E402

REPORT = REPO_ROOT / "measurements" / "characterization-report.md"
ENVELOPE = REPO_ROOT / "measurements" / "characterization-report.item8.json"

SOURCES = REPO_ROOT / "measurements" / "characterization-report.sources.json"

# Repo-relative, exactly as the manifest cites it (the grader resolves
# file-backed evidence paths against the repo root it is invoked from).
SOURCE = "measurements/characterization-report.md"

# Each summary names its record field and uses its bench's DR-0002 bounds.
SCORED = {
    "offset": ("derived", m5.OFFSET_TRAN_SCORED, *m5.ROW_BOUNDS[m5.OFFSET_TRAN_BENCH]),
    "noise": ("points", "vn_in_uv", *m5.ROW_BOUNDS["comparator-preamp-noise"]),
    "decision_schematic": ("points", "td_od50_ns", *m5.ROW_BOUNDS["comparator-regeneration"]),
    "decision_extracted": ("points", "td_od50_ns", *m5.ROW_BOUNDS["comparator-regeneration"]),
    "kickback_schematic_both": ("derived", m5.KICKBACK_FIELD, *m5.ROW_BOUNDS[m5.KICKBACK_BENCH]),
    "kickback_schematic_pnode": ("points", m5.KICKBACK_FIELD, *m5.ROW_BOUNDS[m5.KICKBACK_BENCH]),
    "kickback_extracted": ("points", m5.KICKBACK_FIELD, *m5.ROW_BOUNDS[m5.KICKBACK_BENCH]),
}
EXPECTED_POINTS = 45
_sha_file = m5._sha


def authoritative_grid() -> dict[str, tuple[str, float, float]]:
    """corner_id -> (corner, temp_c, vdd) of the ratified full grid: the default
    ``mos`` corner set x default temperatures x ``supply_points()``."""
    pts = corners.build_grid(corners.resolve_corners([corners.DEFAULT_CORNER_SET]),
                             corners.DEFAULT_TEMPERATURES_C, corners.supply_points())
    return {p.corner_id: (p.corner.name, p.temp_c, p.vdd) for p in pts}


def expected_grid(ent: dict, rid: str) -> tuple[set[str] | None, list[str]]:
    """Resolve a manifest entry's ``expected_grid`` against the authoritative grid.

    Either ``{"corners": [...], "temps_c": [...], "supplies_v": [...]}`` (must
    be exactly the authoritative full grid) or ``{"corner_ids": [...]}`` (a
    declared reduced subset of it). Its size must equal the entry's ``points``.
    """
    probs: list[str] = []
    decl = ent.get("expected_grid")
    if not isinstance(decl, dict):
        return None, [f"record {rid}: manifest declares no expected_grid"]
    auth = authoritative_grid()
    if decl.keys() == {"corner_ids"}:
        ids = decl["corner_ids"]
        if not (isinstance(ids, list) and all(isinstance(i, str) for i in ids)):
            return None, [f"record {rid}: expected_grid.corner_ids malformed"]
        if len(set(ids)) != len(ids):
            probs.append(f"record {rid}: expected_grid declares duplicate corner ids")
        for i in sorted(set(ids) - set(auth)):
            probs.append(f"record {rid}: expected_grid id {i!r} is not in the authoritative grid (sim/harness/corners.py)")
        want = set(ids)
    elif decl.keys() == {"corners", "temps_c", "supplies_v"}:
        cn, tc, sv = decl["corners"], decl["temps_c"], decl["supplies_v"]
        if not (all(isinstance(axis, list) for axis in (cn, tc, sv))
                and all(isinstance(c, str) for c in cn)
                and all(m5._finite(t) for t in tc) and all(m5._finite(v) for v in sv)):
            return None, [f"record {rid}: expected_grid axes malformed"]
        want = {corners.corner_id(c, t, v) for c in cn for t in tc for v in sv}
        if len(want) != len(cn) * len(tc) * len(sv):
            probs.append(f"record {rid}: expected_grid axes contain duplicates")
        if want != set(auth):
            probs.append(f"record {rid}: expected_grid axes do not equal the authoritative full grid "
                         f"({len(auth)} points, sim/harness/corners.py)")
    else:
        return None, [f"record {rid}: expected_grid has invalid keys {sorted(decl)}"]
    if len(want) != ent.get("points"):
        probs.append(f"record {rid}: expected_grid has {len(want)} points, manifest points is {ent.get('points')!r}")
    return want, probs


def _norm_id(cid: object, fields: dict | None, where: str) -> tuple[str | None, str | None]:
    """Normalize one identity; returns (id, problem).

    ``parse_corner_id`` is strict (issue #406): it already rejects
    non-canonical ids by re-formatting through ``corner_id`` itself, so no
    duplicate canonical re-check here -- its message is surfaced verbatim to
    keep non-canonical distinguishable from malformed.
    """
    try:
        corner, temp, vdd = corners.parse_corner_id(cid)
    except ValueError as e:
        return None, f"malformed identity {cid!r} at {where} ({e})"
    if fields is not None:
        fc, ft, fv = fields.get("corner"), fields.get("temp_c"), fields.get("vdd")
        if not (fc == corner and m5._finite(ft) and m5._finite(fv)
                and f"{float(ft):g}" == f"{temp:g}" and f"{float(fv):.2f}" == f"{vdd:.2f}"):
            return None, (f"identity {cid!r} at {where} disagrees with explicit fields "
                          f"corner={fc!r} temp_c={ft!r} vdd={fv!r}")
    return cid, None


def check_coverage(rec: dict, want: set[str], rid: str) -> list[str]:
    """Duplicate / missing / unexpected / malformed / inconsistent identities."""
    probs: list[str] = []
    ids: list[str] = []
    malformed = False
    pts = rec.get("points")
    if isinstance(pts, list):  # list-based point record
        raw = [(pt.get("corner_id") if isinstance(pt, dict) else None, pt if isinstance(pt, dict) else {},
                f"points[{i}]") for i, pt in enumerate(pts)]
    elif isinstance(rec.get("derived"), dict):  # keyed derived record
        raw = [(k, None, f"derived key {k!r}") for k in rec["derived"]]
    else:
        return [f"record {rid}: no corner identities found ('points' list or 'derived' dict)"]
    for cid, fields, where in raw:
        n, prob = _norm_id(cid, fields, where)
        if prob:
            malformed = True
            probs.append(f"record {rid}: {prob}")
        else:
            ids.append(n)
    for cid in sorted({i for i in ids if ids.count(i) > 1}):
        probs.append(f"record {rid}: duplicate corner {cid} ({ids.count(cid)}x)")
    if not malformed:  # only report set differences once identities are well-formed
        for cid in sorted(want - set(ids)):
            probs.append(f"record {rid}: missing expected corner {cid}")
        for cid in sorted(set(ids) - want):
            probs.append(f"record {rid}: unexpected corner {cid}")
    return probs


# Source qualification (issue #296). A SHA pin proves which record bytes were
# read; these checks prove they are eligible for the current claim.

#: The role a manifest entry declares for its record. Only ``current`` records
#: may carry the ``summary_key`` a scored summary row is derived from;
#: ``historical``/``diagnostic`` records stay citable as context only.
ROLES = ("current", "historical", "diagnostic")

#: Top-level fields whose presence marks a record as minted by the fleet
#: (``klt``-record) schema. Legacy local records carry none of them and
#: qualify through their committed context instead -- never demand fleet
#: fields of a legacy record.
FLEET_FIELDS = ("citable", "reference", "not_citable_reasons")

DUT_REGISTRY = "sim/dut.json"


def _fleet_schema(rec: dict) -> bool:
    """Whether the record's own bytes follow the fleet (klt-record) schema."""
    return "source_bundle" in rec or any(k in rec for k in FLEET_FIELDS)


def fleet_problems(rec: dict, rid: str) -> list[str]:
    """Explain why a current fleet source fails the shared qualification rule."""
    if m5.is_qualified_fleet_record(rec):
        return []
    return [
        f"record {rid}: fleet-schema source not qualified for a current claim: "
        f"citable={rec.get('citable')!r}, reference={rec.get('reference')!r}, "
        f"not_citable_reasons={rec.get('not_citable_reasons')!r} "
        "(a SHA pin proves which bytes were read, not that they are citable)"
    ]


def _record_dut_fields(rec: dict) -> dict:
    """The DUT identity fields the record's own bytes declare (fleet `dut`
    dict or legacy `context`; neither schema is assumed a priori)."""
    dut = rec.get("dut") if isinstance(rec.get("dut"), dict) else {}
    ctx = rec.get("context") if isinstance(rec.get("context"), dict) else {}
    if ("dut_provenance" in dut and "dut_provenance" in ctx
            and dut["dut_provenance"] != ctx["dut_provenance"]):
        raise ValueError(f"conflicting dut_provenance: dut={dut['dut_provenance']!r}, "
                         f"context={ctx['dut_provenance']!r}")
    return {k: dut.get(k) or ctx.get(k)
            for k in ("dut_id", "dut_provenance", "dut_netlist", "dut_netlist_sha256")}


def _read_object(path: Path) -> dict:
    data = json.loads(path.read_text())
    if not isinstance(data, dict):
        raise TypeError("expected a JSON object")
    return data


def extraction_problems(root: Path, ent: dict, rid: str, current_role: bool = True) -> list[str]:
    """Bind extraction through the report's input layout pin. Current records
    also require matching committed layout bytes. The scratch adapted netlist
    is unnecessary for either check."""
    rep_rel = ent.get("extraction_report")
    if not isinstance(rep_rel, str) or not rep_rel:
        return [f"record {rid}: extracted manifest entry declares no "
                "extraction_report; cannot bind it to committed extraction provenance"]
    rep_path = root / rep_rel
    if not rep_path.is_file():
        return [f"record {rid}: declared extraction report {rep_rel} is missing"]
    try:
        rep = _read_object(rep_path)
    except (OSError, TypeError, ValueError):
        return [f"record {rid}: declared extraction report {rep_rel} is not a JSON object"]
    prov = rep.get("provenance") if isinstance(rep.get("provenance"), dict) else {}
    inp = prov.get("input") if isinstance(prov.get("input"), dict) else {}
    layout_rel, pinned = rep.get("file"), inp.get("content_hash")
    # klayout-tools >= 0.9 writes the input as an object
    # {"path": ..., "scope": ...}; older reports wrote a bare repo-relative
    # string. Accept both -- the identity claim is the path (issue #374:
    # the regenerated comparator.extract-rc.json uses the object form).
    if isinstance(layout_rel, dict):
        layout_rel = layout_rel.get("path")
    if not isinstance(layout_rel, str) or not layout_rel:
        return [f"record {rid}: declared extraction report {rep_rel} names no input "
                "layout file; committed metadata cannot establish the DUT identity"]
    if not isinstance(pinned, str) or not pinned:
        return [f"record {rid}: declared extraction report {rep_rel} pins no input "
                "content_hash; committed metadata cannot establish the DUT identity"]
    if not current_role:
        return []
    layout = root / layout_rel
    if not layout.is_file():
        return [f"record {rid}: extracted layout {layout_rel} is missing; "
                f"cannot verify the declared extraction report {rep_rel}"]
    current = _sha_file(layout)
    if pinned != current:
        return [f"record {rid}: declared extraction report {rep_rel} pins input "
                f"{pinned}, but the committed {layout_rel} bytes hash {current} "
                "(the layout changed since extraction; re-extract, re-run, register the new record)"]
    return []


def _load_dut_registry(root: Path) -> dict:
    try:
        duts = _read_object(root / DUT_REGISTRY).get("duts")
        if not isinstance(duts, dict):
            raise TypeError("expected duts to be an object")
        return duts
    except (OSError, TypeError, ValueError) as e:
        raise EvidenceChainError([f"{DUT_REGISTRY} is missing or malformed; cannot bind DUT identity"]) from e


def dut_binding_problems(root: Path, rec: dict, ent: dict, want: str, rid: str,
                         current_role: bool = True, duts: dict | None = None) -> list[str]:
    """Bind every role to the registry's DUT ID, provenance and netlist path.
    Current records must also match today's schematic or extracted layout
    bytes. Historical and diagnostic records retain their original pins."""
    probs: list[str] = []
    try:
        f = _record_dut_fields(rec)
    except ValueError as e:
        return [f"record {rid}: {e}"]
    if f["dut_provenance"] != ent.get("dut_provenance"):
        probs.append(f"record {rid}: scope dut_provenance is {f['dut_provenance']!r}, "
                     f"expected {ent.get('dut_provenance')!r}")
    if not f["dut_id"]:
        return probs + [f"record {rid}: bytes declare no DUT identity (no dut.dut_id / "
                        f"context.dut_id); cannot bind them to the declared DUT {want!r}"]
    if f["dut_id"] != want:
        probs.append(f"record {rid}: dut id {f['dut_id']!r} != manifest-declared {want!r}")
    if duts is None:
        try:
            duts = _load_dut_registry(root)
        except EvidenceChainError as e:
            return probs + e.problems
    entry = duts.get(want)
    if not isinstance(entry, dict):
        return probs + [f"record {rid}: declared DUT {want!r} is not an entry of the "
                        f"live {DUT_REGISTRY} registry"]
    if entry.get("provenance") != ent.get("dut_provenance"):
        probs.append(f"record {rid}: declared DUT {want!r} has provenance "
                     f"{entry.get('provenance')!r} in {DUT_REGISTRY}, manifest declares "
                     f"{ent.get('dut_provenance')!r}")
    netlist_rel = entry.get("netlist")
    if not isinstance(netlist_rel, str) or not netlist_rel:
        return probs + [f"record {rid}: declared DUT {want!r} binds no netlist in {DUT_REGISTRY}"]
    netlist = (root / "sim" / netlist_rel).resolve()
    if not f["dut_netlist"]:
        probs.append(f"record {rid}: bytes declare no DUT netlist path; cannot bind "
                     f"them to declared DUT {want!r}")
    elif (root / str(f["dut_netlist"])).resolve() != netlist:
        probs.append(f"record {rid}: DUT netlist {f['dut_netlist']!r} != the netlist "
                     f"declared DUT {want!r} binds ({netlist_rel})")
    if entry.get("provenance") == "extracted":
        return probs + extraction_problems(root, ent, rid, current_role)
    if not f["dut_netlist_sha256"]:
        return probs + [f"record {rid}: bytes declare no dut_netlist_sha256; cannot bind "
                        f"them to the {netlist_rel} bytes they ran against"]
    if not current_role:
        return probs
    if not netlist.is_file():
        return probs + [f"record {rid}: declared DUT netlist {netlist_rel} is missing; "
                        "cannot verify the schematic refresh contract"]
    # Records stamp the bare hex digest (the same convention
    # make_item5_envelope.py's validate_offset_tran compares against).
    current = _sha_file(netlist).split(":", 1)[1]
    if f["dut_netlist_sha256"] != current:
        probs.append(f"record {rid}: dut_netlist_sha256 {f['dut_netlist_sha256']} != "
                     f"the current {netlist_rel} bytes (sha256:{current}) -- refresh contract: "
                     "the design changed; re-run, register the new record as current, "
                     "re-role this one historical/diagnostic")
    return probs


class EvidenceChainError(Exception):
    """The characterization evidence chain is incomplete or inconsistent."""

    def __init__(self, problems: list[str]):
        self.problems = problems
        super().__init__("; ".join(problems))


def check_narrative_claims(root: Path, records: dict) -> list[str]:
    """Registered report claims vs the manifest's pinned records (named diagnostics)."""
    reg = root / ccd.REGISTRY
    try:
        claims = json.loads(reg.read_text())["claims"]
        mine = [c for c in claims if isinstance(c, dict) and c.get("doc") == ccd.REPORT_DOC]
    except (OSError, ValueError, KeyError, TypeError):
        return [f"narrative claim registry {ccd.REGISTRY} missing or unreadable"]
    probs: list[str] = []
    by_path = {e.get("path"): rid for rid, e in records.items()}
    covered: set[str] = set()
    for c in mine:
        rid = by_path.get(c.get("record"))
        if rid is None:
            probs.append(f"narrative claim {c.get('id')}: record {c.get('record')} is not in the source manifest")
        elif c.get("scope") == "scored":
            covered.add(rid)
    for rid, ent in records.items():
        if ent.get("summary_key") and rid not in covered:
            probs.append(f"narrative claims: no scored claim registered against summary record {rid} "
                         f"({ent['summary_key']})")
    probs += [f"narrative {e}" for e in ccd.check_claims(root, mine)]
    return probs


def _sections(text: str) -> dict[str, str]:
    """heading line -> body up to the next heading of any level."""
    out: dict[str, list[str]] = {}
    cur = None
    for line in text.splitlines():
        if line.startswith("#"):
            cur = line.rstrip()
            out.setdefault(cur, [])
        elif cur is not None:
            out[cur].append(line)
    return {h: "\n".join(b) for h, b in out.items()}


def _record_values(rec: dict, key: str) -> list[float] | str:
    where, field, *_ = SCORED[key]
    vals: list[float] = []
    if where == "derived":
        d = rec.get("derived")
        if not isinstance(d, dict):
            return "'derived' missing"
        items = list(d.values())
    else:
        pts = rec.get("points")
        if not isinstance(pts, list):
            return "'points' missing"
        items = []
        for pt in pts:
            if not (isinstance(pt, dict) and pt.get("status") == "ok"
                    and isinstance(pt.get("measurements"), dict)):
                return "a point is not status 'ok' with measurements"
            items.append(pt["measurements"])
    for it in items:
        v = it.get(field) if isinstance(it, dict) else None
        if not m5._finite(v):
            return f"field {field} missing or non-finite at a point"
        vals.append(float(v))
    return vals


def _load_manifest(path: Path) -> tuple[dict, dict]:
    """Index manifest records only after checking their IDs and summary keys."""
    try:
        man = _read_object(path)
        if type(man.get("schema_version")) is not int or man["schema_version"] != 1:
            raise ValueError("expected schema_version 1")
        sections = man.get("sections")
        if not isinstance(sections, list) or not sections or not all(isinstance(s, dict) for s in sections):
            raise ValueError("sections must be a nonempty list of objects")
        if not isinstance(man.get("records"), list):
            raise TypeError("records must be a list")
        records = {}
        summary_keys: set[str] = set()
        for ent in man["records"]:
            rid = ent.get("id") if isinstance(ent, dict) else None
            if not isinstance(rid, str) or not rid:
                raise ValueError("records must be objects with a nonempty string id")
            if rid in records:
                raise ValueError(f"duplicate record id {rid!r}")
            key = ent.get("summary_key")
            if key is not None:
                if not isinstance(key, str) or key not in SCORED:
                    raise ValueError(f"record {rid}: unknown summary_key {key!r}")
                if key in summary_keys:
                    raise ValueError(f"record {rid}: duplicate summary_key {key!r}")
                summary_keys.add(key)
            records[rid] = ent
        return man, records
    except FileNotFoundError as e:
        raise EvidenceChainError([f"source manifest {path.name} not found"]) from e
    except (OSError, TypeError, ValueError) as e:
        raise EvidenceChainError([f"source manifest malformed: {e}"]) from e


def validate_chain(root: Path = REPO_ROOT) -> tuple[dict, dict[str, tuple[int, int, int]]]:
    """Return the manifest and each summary's (points, within target, within stretch) counts."""
    problems: list[str] = []
    man, records = _load_manifest(root / "measurements/characterization-report.sources.json")
    sections = man["sections"]
    report = root / SOURCE
    if man.get("report") != SOURCE or not report.is_file():
        raise EvidenceChainError([f"manifest report {man.get('report')!r} is not {SOURCE} or is missing"])
    text = report.read_text()
    if not text.strip():
        raise EvidenceChainError(["report is empty"])
    body = _sections(text)

    # 1. Required sections exist, cite their declared records, carry required text.
    for sec in sections:
        sid, head = sec.get("id"), sec.get("heading")
        if head not in body:
            problems.append(f"required section {sid!r} ({head!r}) is absent from the report")
            continue
        for rid in sec.get("cites", []):
            if rid not in records:
                problems.append(f"section {sid!r} declares record {rid} not in the manifest registry")
            elif rid not in body[head]:
                problems.append(f"section {sid!r} does not cite required record {rid}")
        for needle in man.get("required_text", {}).get(sid, []):
            if needle not in body[head]:
                problems.append(f"section {sid!r} lacks required text {needle!r}")

    # 2. Every registered record exists, is unchanged and has the declared scope.
    counts: dict[str, tuple[int, int, int]] = {}
    duts = _load_dut_registry(root)
    cited = {rid for sec in sections for rid in sec.get("cites", [])}
    for rid, ent in records.items():
        if rid not in cited:
            problems.append(f"record {rid} is registered but required by no section")
        role = ent.get("role")
        if role not in ROLES:
            problems.append(f"record {rid}: manifest declares role {role!r}, not one of "
                            f"{'/'.join(ROLES)} (source qualification, issue #296)")
            role = None
        want_dut = ent.get("dut_id")
        if not isinstance(want_dut, str) or not want_dut:
            problems.append(f"record {rid}: manifest declares no dut_id "
                            "(source qualification, issue #296)")
            want_dut = None
        key = ent.get("summary_key")
        if key is not None and role != "current":
            problems.append(f"record {rid}: role {role!r} cannot carry summary_key "
                            f"{key!r} -- only a current record may back a scored summary row")
            key = None
        path = root / ent.get("path", "")
        if not path.is_file():
            problems.append(f"record {rid}: {ent.get('path')} is missing")
            continue
        if _sha_file(path) != ent.get("sha256"):
            problems.append(f"record {rid}: sha256 differs from the manifest pin (record changed)")
            continue
        try:
            rec = _read_object(path)
        except (OSError, TypeError, ValueError) as e:
            problems.append(f"record {rid}: cannot read JSON object: {e}")
            continue
        ctx = rec.get("context") if isinstance(rec.get("context"), dict) else {}
        bench = rec.get("bench") or path.parent.parent.name
        npts = len(rec["points"]) if isinstance(rec.get("points"), list) else rec.get("points")
        dirty = rec.get("dirty") if "dirty" in rec else ctx.get("dirty")
        for what, got, want in (("record_id", rec.get("record_id"), rid),
                                ("bench", bench, ent.get("bench")),
                                ("points", npts, ent.get("points")),
                                ("dirty", dirty, False)):
            if got != want:
                problems.append(f"record {rid}: scope {what} is {got!r}, expected {want!r}")
        if role == "current" and _fleet_schema(rec):
            problems.extend(fleet_problems(rec, rid))
        # A malformed role is held to the current record's freshness checks.
        if want_dut is not None:
            problems.extend(dut_binding_problems(root, rec, ent, want_dut, rid,
                                                 current_role=role in ("current", None), duts=duts))
        # Coverage (distinct expected PVT corners) before any summary is derived.
        want, gprobs = expected_grid(ent, rid)
        problems.extend(gprobs)
        cprobs = check_coverage(rec, want, rid) if want is not None else []
        problems.extend(cprobs)
        if key is None or want is None or cprobs:
            continue
        vals = _record_values(rec, key)
        if isinstance(vals, str):
            problems.append(f"record {rid}: {vals}")
        elif len(vals) != EXPECTED_POINTS:
            problems.append(f"record {rid}: {len(vals)} scored points, expected {EXPECTED_POINTS}")
        else:
            _, _, tmax, smax = SCORED[key]
            counts[key] = (len(vals), sum(v <= tmax for v in vals), sum(v <= smax for v in vals))
    for key in SCORED:
        if key not in counts and not any(p.startswith("record ") for p in problems):
            problems.append(f"no record registered for summary_key {key!r}")
    if not problems:  # claims are checked against records already proven pinned
        problems.extend(check_narrative_claims(root, records))
    if problems:
        raise EvidenceChainError(problems)
    return man, counts


def build_summary(counts: dict[str, tuple[int, int, int]]) -> str:
    def f(key: str) -> str:
        n, t, s = counts[key]
        return f"target {t}/{n}, stretch {s}/{n}"

    return (
        "T1 item 8: aggregated narrative characterization report, scored against "
        "the DR-0002 target-spec table (ratified by the two-key PR #74), every "
        "verdict citing its committed sim/ evidence record. The pass asserts the "
        "record's existence, currency and evidence chain (validated against "
        "measurements/characterization-report.sources.json: required sections, "
        "pinned records and scope) -- not all-rows-met. Rows within bounds, "
        "derived from the pinned records: "
        f"offset (whole comparator, schematic) {f('offset')}; "
        f"noise {f('noise')}; "
        f"decision time schematic {f('decision_schematic')}, "
        f"extracted {f('decision_extracted')}; "
        f"kickback schematic both-node {f('kickback_schematic_both')} "
        f"(positive-node record {f('kickback_schematic_pnode')}), "
        f"extracted {f('kickback_extracted')}; "
        "average power is UNSCORED (clock rate TBD, #125; static "
        "power is diagnostic only). Misses stand as recorded, not absorbed."
    )


def build_envelope(root: Path = REPO_ROOT) -> dict:
    _, counts = validate_chain(root)
    return {
        "schema_version": 1,
        "kind": "generic",
        "status": "pass",
        "summary": build_summary(counts),
        "source": SOURCE,
        "provenance": {"input": {"content_hash": _sha_file(root / SOURCE)}},
    }


def _render_envelope(root: Path) -> tuple[str, str]:
    envelope = build_envelope(root)
    return json.dumps(envelope, indent=2) + "\n", envelope["provenance"]["input"]["content_hash"]


def envelope_text(root: Path = REPO_ROOT) -> str:
    text, _ = _render_envelope(root)
    return text


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not REPORT.is_file():
        print(f"FATAL: {REPORT.relative_to(REPO_ROOT)} not found", file=sys.stderr)
        return 1
    try:
        text, content_hash = _render_envelope(REPO_ROOT)
    except EvidenceChainError as e:
        for p in e.problems:
            print(f"FAIL evidence-chain: {p}", file=sys.stderr)
        print("FAIL: item-8 evidence chain invalid; nothing written", file=sys.stderr)
        return 1
    if "--check" in argv:
        if not ENVELOPE.is_file():
            print(
                f"FATAL: {ENVELOPE.relative_to(REPO_ROOT)} not found -- run "
                "python3 signoff/make_item8_envelope.py and commit it",
                file=sys.stderr,
            )
            return 1
        if ENVELOPE.read_text() != text:
            print(
                "FAIL: committed envelope is not what make_item8_envelope.py "
                "would write (hand-edited, or the report changed) -- re-run "
                "the script, re-pin block-manifest.json's item-8 "
                "content_hash, and re-grade via ./signoff/regenerate.sh",
                file=sys.stderr,
            )
            return 1
        print(f"OK: envelope matches the current report ({content_hash[:23]}...)")
        return 0
    ENVELOPE.write_text(text)
    print(f"wrote {ENVELOPE.relative_to(REPO_ROOT)} pinning {SOURCE} {content_hash}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
