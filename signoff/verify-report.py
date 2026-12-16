#!/usr/bin/env python3
"""Verify this block's committed ``klt signoff`` records against the live tree.

Four independent checks, all PDK-free (``klt signoff --manifest`` grades
committed JSON envelopes; it never runs DRC/LVS/sim gates, so this needs no
PDK, xschem, or ngspice):

1.  Run ``klt signoff --manifest signoff/block-manifest.json --tiers-doc
    signoff/design-evidence-tiers.md --format json``. Exit 0 = block graded
    T1; exit 3 = graded below T1 (data, not failure -- this block has unmet
    items by design until its sub-issues land); any other exit is a real
    error and fails here.
2.  Compare the fresh block-level fields plus per-item grades (id, title,
    status, reason) against the committed verdict of record,
    ``signoff/signoff-report.json``. Any drift fails: a manifest or evidence
    envelope that changed without re-grading and re-committing the report
    rots loudly instead of passing -- this is the anti-rot gate for the part
    the grader itself does not check.
3.  Re-hash the committed artifacts each citation's PINNED_ARTIFACTS row
    names and compare against the hashes recorded in the cited envelope
    AND in the manifest, so a citation whose artifact has since changed
    fails rather than rotting. For items 2/3/11 the artifact, the manifest
    pin, and the envelope's ``provenance.input.content_hash`` are all the
    same sha256 (the GDS); item 4's LVS envelope instead pins the derived,
    uncommitted extracted netlist in ``provenance.input``, so its row
    verifies the committed reference netlist against the envelope's
    ``environment.reference_sha256`` (see PINNED_ARTIFACTS below -- the
    manifest pin is still compared against ``provenance.input`` exactly as
    the grader does).
4.  Check the grader used the vendored 11-item rulebook: the fresh grade's
    ``source_doc`` must name ``signoff/design-evidence-tiers.md`` -- anything
    else (notably the released wheel's own bundled copy,
    ``docs/design-evidence-tiers.md``) means the grade did not run against
    the vendored rulebook. Grading without the ``--tiers-doc`` flag silently
    falls back to the 10-item checklist the released klt 0.5.0 bundles (item
    11 shipped after that release, klayout-tools#2025), which disagrees with
    the verdict of record on ``t1_item_count`` -- this check names that
    failure mode explicitly. Where a report carries
    ``source_doc_content_hash`` (klayout-tools#2191), it must equal the
    rulebook pin below.

0.  Before anything else (and before klt is even looked up), the vendored
    rulebook's bytes must match the committed sha256 pin in
    ``signoff/design-evidence-tiers.md.sha256`` -- the single shared check
    in ``signoff/check_rulebook_pin.py`` that ``signoff/regenerate.sh`` also
    runs (issue #168). The check-2 drift comparison only sees the rendered
    item table (ids, titles, statuses, reasons), so a prose-only rulebook
    edit would otherwise pass; a missing rulebook or pin fails clearly and
    nothing falls back to the grader's bundled copy.

5.  Run both deterministic derived-evidence wrappers' ``--check`` commands
    (``signoff/make_item5_envelope.py`` and ``signoff/make_item8_envelope.py``,
    issue #111). Each rebuilds its envelope from the cited source records and
    fails if the committed envelope differs, so an edited source record, a
    hand-edited envelope value, or a changed narrative report is caught even
    when the design netlist pin (check 3) is unchanged. Nothing is
    regenerated: drift is reported and the author refreshes the citations and
    the grade together (signoff/README.md, "Wrapper drift vs grade drift").

Run from anywhere inside the repository:

    python3 signoff/verify-report.py

The grader is the klt named by ``$KLT``, else the one beside the running
interpreter, else the one on PATH; use ``$KLT`` to name the pinned release
when the klt on PATH is a different build.

CI runs exactly this command (``.github/workflows/signoff.yml``), after
installing the pinned grader (``klayout-tools==0.8.0``, the PyPI registry
wheel -- the same distribution ``signoff/regenerate.sh`` grades with; see
that script's header for why the distribution identity matters). Before
committing a refreshed report locally, run this too -- if the freshly graded
report is not what got committed, or an artifact drifted, it fails.

``--preflight`` runs only the grader lookup above plus its release-identity
check, and prints the verdict as one line (exit 1 when no klt is found or the
one found is not the pinned release). It is the needs-klt gate of
``scripts/run-pdk-free-tests.sh``'s ``regrade`` step (#485), and it shares
this file's resolver (#535), so the executable the gate accepts is the one
the step then grades with:

    python3 signoff/verify-report.py --preflight

Refresh contract: every citation ``signoff/block-manifest.json`` makes must
have a row in PINNED_ARTIFACTS below. Adding a citation (e.g. the item-4
LVS entry issue #68 added, or a future compound entry) means adding the
pinned-artifact row here in the same change -- an unlisted citation fails
this verifier by name rather than passing unverified.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
MANIFEST = REPO_ROOT / "signoff" / "block-manifest.json"
COMMITTED_REPORT = REPO_ROOT / "signoff" / "signoff-report.json"
sys.path.insert(0, str(REPO_ROOT / "signoff"))

# The grader pin's single source and its regex (issue #128): the preflight
# reads the version signoff/regenerate.sh pins from there.
import check_klt_pin as KLT_PIN  # noqa: E402

# The single shared rulebook identity check (check 0, issue #168); the
# expected hash lives only in its pin file, never here.
import check_rulebook_pin as RULEBOOK_PIN  # noqa: E402

# Per-citation pin re-verification (check 3). Keyed by T1 item id:
#   (evidence envelope the manifest entry cites,
#    committed artifact whose sha256 must still equal the value the cited
#    envelope records for it,
#    the envelope field that records that value -- a path of nested keys).
#
# Items 2/3/11 cite envelopes whose ``provenance.input`` pins the committed
# GDS (``role: "layout"``): the artifact bytes, the manifest pin, and the
# envelope's recorded input hash are all the same sha256, so all three
# citations pin ``layout/comparator.gds`` via ``provenance.input``.
#
# Item 4 (LVS) pins differently, and the difference is load-bearing. The
# LVS envelope's ``provenance.input`` carries ``role: "netlist"`` and the
# sha256 of the *extracted* layout netlist (``layout/lvs/
# comparator.extracted.spice``) -- a derived scratch file the repo
# deliberately never commits (see `.gitignore` and `layout/run_lvs.py`'s
# header), so no committed artifact can ever hash to the manifest pin. The
# run's committed inputs are recorded elsewhere in the same envelope: the
# reference netlist under ``environment.reference_sha256``
# (`design/comparator.spice`), and the GDS the extraction consumed under
# item 2's own citation (whose row below re-verifies those bytes). This
# row therefore verifies the reference netlist against
# ``environment.reference_sha256``; the manifest pin itself is still
# compared against ``provenance.input.content_hash`` in verify_pins() --
# exactly the staleness gate ``klt signoff`` applies at grade time.
#
# The artifact mapping lives here -- not in the envelopes -- because the
# committed layout envelopes record the paths they were generated from,
# which do not resolve from any other checkout. That is also why these are
# exactly the citations block-manifest.json makes: adding a citation means
# adding a row here, and signoff/README.md's refresh contract says so.
PINNED_ARTIFACTS = {
    # Items 1 and 10 (issue #322) cite `klt signoff --attest` envelopes; the
    # pinned artifact is the attestation inventory the envelope binds, whose
    # raw-byte sha256 is the envelope's provenance.input.content_hash.
    "1": (
        REPO_ROOT / "signoff" / "envelopes" / "item-1.json",
        REPO_ROOT / "signoff" / "inventory" / "item-1.json",
        ("provenance", "input", "content_hash"),
    ),
    "2": (
        REPO_ROOT / "layout" / "lvs" / "comparator.extract.json",
        REPO_ROOT / "layout" / "comparator.gds",
        ("provenance", "input", "content_hash"),
    ),
    "3": (
        REPO_ROOT / "layout" / "drc" / "comparator.drc.json",
        REPO_ROOT / "layout" / "comparator.gds",
        ("provenance", "input", "content_hash"),
    ),
    "4": (
        REPO_ROOT / "layout" / "lvs" / "comparator.lvs.json",
        REPO_ROOT / "design" / "comparator.spice",
        ("environment", "reference_sha256"),
    ),
    "9": (
        REPO_ROOT / "signoff" / "envelopes" / "item-9.json",
        REPO_ROOT / "signoff" / "inventory" / "item-9.json",
        ("provenance", "input", "content_hash"),
    ),
    "10": (
        REPO_ROOT / "signoff" / "envelopes" / "item-10.json",
        REPO_ROOT / "signoff" / "inventory" / "item-10.json",
        ("provenance", "input", "content_hash"),
    ),
    "11": (
        REPO_ROOT / "layout" / "erc" / "comparator.erc.json",
        REPO_ROOT / "layout" / "comparator.gds",
        ("provenance", "input", "content_hash"),
    ),
    # Item 8 (issue #80) cites a *generic* evidence envelope -- the one T1
    # item the grader accepts a hand-rolled ``"kind": "generic"`` wrapper
    # for (klayout-tools#1152; every other item renders ``wrong_kind`` on
    # one). ``signoff/make_item8_envelope.py`` writes it deterministically
    # from the committed narrative report, pinning the report's sha256 in
    # ``provenance.input.content_hash`` -- the same field
    # ``MANIFEST_PIN_FIELD`` names below and the grader's staleness gate
    # compares, so this row re-hashes ``characterization-report.md`` the
    # same way the layout rows re-hash the GDS: a report that changed
    # without re-wrapping, re-pinning and re-grading fails here.
    # Item 5: the klt-sim-shaped corner-matrix envelope wraps committed
    # records (signoff/make_item5_envelope.py; its --check also re-hashes the
    # four source records). Its provenance.input pins the DUT netlist.
    # Cites scoring revision 6 (issue #288: kickback record re-minted on the pinned open_pdks; rev 5, issue #303: positive-node-only kickback fallback recorded as incomplete coverage; rev 4, issue #204: kickback scored on the both-node record; rev 3, issue #200: offset scored on the whole-comparator record; rev 2, issue #108: average power recorded as
    # incomplete coverage); the revision-1 file stays committed as history.
    "5": (
        REPO_ROOT / "sim/corner-matrix/item5-corner-matrix-20260910-124917-4805118-20260910-125200-4805118-20260910-125206-4805118-20261011-195826615490-7e20c78-20261010-021500046481-d84e59d-r6.json",
        REPO_ROOT / "design" / "comparator.spice",
        ("provenance", "input", "content_hash"),
    ),
    # Item 7 (issue #81) cites the `klt pex` report. `klt pex` drives its own
    # extraction of the committed GDS, so its ``provenance.input`` pins the
    # layout stream exactly like items 2/3/11 (layout/pex/run_pex.py).
    "7": (
        REPO_ROOT / "layout" / "pex" / "comparator.pex.json",
        REPO_ROOT / "layout" / "comparator.gds",
        ("provenance", "input", "content_hash"),
    ),
    "8": (
        REPO_ROOT / "measurements" / "characterization-report.item8.json",
        REPO_ROOT / "measurements" / "characterization-report.md",
        ("provenance", "input", "content_hash"),
    ),
}

# Item 6 cites a `klt yield` report, which (unlike the layout envelopes
# above) carries no `provenance` block: `klt signoff` pins the sha256 of the
# *samples document* the report names in its `samples` field (the path is
# recorded relative to the repo root, the cwd the report was produced and is
# graded from). verify_yield_pin() re-hashes that document; item 6 is
# therefore deliberately not a PINNED_ARTIFACTS row.
YIELD_ITEM = "6"
YIELD_SAMPLES_PATH = (
    "sim/comparator-offset-mc/yield/samples-20260910-124917-4805118.json"
)

#: The envelope field every citation's manifest pin is compared against --
#: the same field `klt signoff`'s staleness gate reads. Kept separate from
#: the per-row artifact field above because they differ for the LVS
#: citation (see PINNED_ARTIFACTS' item-4 note).
MANIFEST_PIN_FIELD = ("provenance", "input", "content_hash")

BLOCK_LEVEL_FIELDS = (
    "schema_version",
    "block",
    "kind",
    "tier",
    "t1_item_count",
    "t1_met_count",
    "source_doc",
)
# The doc path the grader records for a run against the vendored rulebook
# (relative, as regenerate.sh passes it). Byte identity of that doc is
# check 0 (check_rulebook_pin.py); a report's source_doc_content_hash, when
# present, is cross-checked against the same pin in verify_vendored_doc().
VENDORED_DOC_PATH = "signoff/design-evidence-tiers.md"
ITEM_FIELDS = ("tier", "id", "title", "status", "reason")


# ---- grader selection: one resolver for both callers (#485, #535) ----------
# The fresh grade below and scripts/run-pdk-free-tests.sh's `regrade`
# preflight (--preflight) select the grader here and nowhere else, so the
# preflight cannot accept one executable while the report verifier grades with
# another. Candidate order: $KLT when set (then the only candidate -- never a
# fall-through to another klt), the klt beside the running interpreter (CI's
# venv layout), then PATH.


class KltResolutionError(Exception):
    """No grader could be selected. ``override`` is the unusable ``$KLT``
    value, or None when ``$KLT`` was unset or empty and no klt sits beside
    ``interpreter`` or on PATH; each caller words its own diagnostic."""

    def __init__(self, override: str | None, interpreter: str) -> None:
        super().__init__(override, interpreter)
        self.override = override
        self.interpreter = interpreter

    def __str__(self) -> str:
        if self.override is not None:
            return f"$KLT={self.override} is not an executable file"
        return f"no klt found (looked at $KLT, beside $PY={self.interpreter} and on PATH)"


class KltIdentityError(Exception):
    """The selected grader is not the released registry wheel the regrade step
    needs; the message names the executable, how it was selected and the
    observation that rejected it."""


def resolve_klt() -> tuple[str, str]:
    """Select the grader and report ``(path, how)`` -- ``how`` is ``from
    $KLT``, ``beside $PY`` or ``on PATH`` -- or raise KltResolutionError when
    there is no grader to grade with."""
    env = os.environ.get("KLT")
    if env:
        override = Path(env).absolute()
        if override.is_file() and os.access(override, os.X_OK):
            return str(override), "from $KLT"
        raise KltResolutionError(env, sys.executable)
    beside_interpreter = Path(sys.executable).parent / "klt"
    if beside_interpreter.is_file():
        return str(beside_interpreter), "beside $PY"
    on_path = shutil.which("klt")
    if on_path:
        return on_path, "on PATH"
    raise KltResolutionError(None, sys.executable)


def find_klt() -> str:
    """Resolve the grader for the fresh grade: the ``$KLT`` override when set
    (then the only candidate -- a ``$KLT`` that is not an executable file is
    an error, never a silent fall-through to another klt), else the klt
    installed alongside this script's interpreter (CI's venv layout), else any
    klt on PATH. Absent all, there is nothing to verify with -- fail with the
    install version CI pins."""
    try:
        return resolve_klt()[0]
    except KltResolutionError as exc:
        if exc.override is not None:
            sys.exit(str(exc))
        sys.exit(
            "no klt binary found (looked at $KLT, next to "
            f"{exc.interpreter} and on PATH) -- install the pinned grader per "
            "signoff/README.md, e.g.\n"
            "  python -m pip install klayout-tools==0.8.0"
        )


def pinned_klt_version() -> str:
    """The klayout-tools version ``signoff/regenerate.sh`` pins (its
    ``KLT_VERSION`` is the single source). When it cannot be read, exit 1 with
    the reason on stdout -- the preflight's contract with the runner, which
    captures stdout to quote the reason."""
    source = KLT_PIN.SOURCE
    try:
        pin = KLT_PIN.SOURCE_RE.search((REPO_ROOT / source).read_text())
    except OSError as exc:
        print(f"cannot read the grader pin in {source} ({exc})")
        sys.exit(1)
    if not pin:
        print(f'no KLT_VERSION="..." assignment in {source}')
        sys.exit(1)
    return pin.group(1)


def release_identity(klt: str, how: str, want: str) -> None:
    """Assert the grader at ``klt`` is the released ``want`` registry wheel --
    the identity signoff/regenerate.sh asserts of the wheel it grades with,
    since a same-version dev snapshot grades differently and makes the
    committed report drift. Raise KltIdentityError on any other answer to
    ``klt version --format json``."""
    cmd = f"`{klt} version --format json`"
    try:
        proc = subprocess.run(
            [klt, "version", "--format", "json"],
            capture_output=True, encoding="utf-8", stdin=subprocess.DEVNULL, timeout=120,
            check=False,
        )
    except UnicodeDecodeError as exc:
        raise KltIdentityError(
            f"{cmd} produced invalid UTF-8 from the klt at {klt} ({how}): {exc}"
        ) from exc
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise KltIdentityError(f"klt at {klt} ({how}) could not be run: {exc}") from exc
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip()[-300:]
        raise KltIdentityError(
            f"{cmd} exited {proc.returncode} for the klt at {klt} ({how}): {detail}"
        )
    try:
        info = json.loads(proc.stdout)
    except ValueError:
        info = None
    if not isinstance(info, dict):
        raise KltIdentityError(
            f"{cmd} printed invalid JSON from the klt at {klt} ({how}): {proc.stdout.strip()[:200]!r}"
        )
    if (
        info.get("package_version") != want
        or info.get("git_tag") != f"v{want}"
        or info.get("is_release") is not True
    ):
        raise KltIdentityError(
            f"klt at {klt} ({how}) reports package_version={info.get('package_version')} "
            f"git_tag={info.get('git_tag')} is_release={info.get('is_release')}"
        )


def preflight() -> None:
    """The needs-klt gate of scripts/run-pdk-free-tests.sh (#485): print one
    line -- the klt accepted, or the reason it is not usable -- and exit 0 or
    1. Everything goes to stdout because the runner captures it to quote in
    its SKIP line or CI error. Only the grader is examined: the rulebook pin
    (check 0) is the runner's own ``rulebook-pin`` step, and nothing is
    graded."""
    want = pinned_klt_version()
    try:
        klt, how = resolve_klt()
        release_identity(klt, how, want)
    except (KltResolutionError, KltIdentityError) as exc:
        print(
            f"{exc}; this step needs the released klayout-tools=={want} registry wheel "
            f"(package_version={want}, git_tag=v{want}, is_release=true) -- set $KLT to that klt"
        )
        sys.exit(1)
    print(f"klt {klt} ({how}) is the released klayout-tools=={want} registry wheel")


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fail(problems: list[str]) -> None:
    for line in problems:
        print(f"FAIL: {line}", file=sys.stderr)
    sys.exit(f"{len(problems)} signoff verification problem(s) -- see above")


#: Derived-evidence wrappers whose ``--check`` is part of the freshness
#: contract (issue #111): (item, script path relative to the repo root).
WRAPPER_CHECKS = (
    ("5", "signoff/make_item5_envelope.py"),
    ("8", "signoff/make_item8_envelope.py"),
)


def verify_wrappers(root: Path = REPO_ROOT) -> list[str]:
    """Check 5: run each wrapper's ``--check`` (read-only, PDK-free) and turn
    a non-zero exit into a clearly attributed problem. ``root`` lets tests
    point at a temporary copy of the tree; committed evidence is never
    written."""
    problems: list[str] = []
    for item, rel in WRAPPER_CHECKS:
        script = root / rel
        if not script.is_file():
            problems.append(f"item {item} wrapper {rel} is missing")
            continue
        proc = subprocess.run(
            [sys.executable, str(script), "--check"],
            capture_output=True,
            text=True,
            cwd=root,
        )
        if proc.returncode != 0:
            detail = " | ".join(
                line.strip() for line in (proc.stderr + proc.stdout).splitlines() if line.strip()
            ) or "no output"
            problems.append(
                f"item {item} wrapper drift: `python3 {rel} --check` exited "
                f"{proc.returncode}: {detail} -- the committed envelope no "
                "longer matches its source records; refresh per "
                "signoff/README.md (wrapper drift vs grade drift)"
            )
    return problems


def fresh_signoff(manifest: Path) -> dict:
    """Run the grader against the vendored rulebook and return its report.
    Exit 0 (T1) and exit 3 (below T1, unmet items exist) are both valid
    outcomes; anything else -- or a non-JSON payload -- is an error.

    The --tiers-doc argument is the repo-relative path (the same literal
    signoff/regenerate.sh passes), run with cwd=REPO_ROOT, so the grader
    records the same ``source_doc`` the committed report carries; an absolute
    path here would drift that field against the verdict of record."""
    completed = subprocess.run(
        [
            find_klt(),
            "signoff",
            "--manifest",
            "signoff/block-manifest.json",
            "--tiers-doc",
            VENDORED_DOC_PATH,
            "--format",
            "json",
        ],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=300,
    )
    if completed.returncode not in (0, 3):
        print(completed.stdout[-2000:], file=sys.stderr)
        print(completed.stderr[-2000:], file=sys.stderr)
        sys.exit(f"klt signoff exited {completed.returncode} (expected 0 or 3)")
    try:
        return json.loads(completed.stdout)
    except ValueError:
        sys.exit("klt signoff stdout did not parse as JSON")


def grade_drift(fresh: dict, committed: dict) -> list[str]:
    """Block-level + per-item comparison of the fresh grade against the
    committed verdict of record. Returns a list of drift descriptions."""
    problems = []
    for field in BLOCK_LEVEL_FIELDS:
        if fresh.get(field) != committed.get(field):
            problems.append(
                f"block-level field {field!r} drifted: committed report has "
                f"{committed.get(field)!r}, fresh grade has {fresh.get(field)!r} "
                "(re-grade and commit a fresh signoff/signoff-report.json via "
                "./signoff/regenerate.sh, or restore the evidence/manifest)"
            )
    fresh_rows = [
        tuple(item.get(field) for field in ITEM_FIELDS) for item in fresh.get("items", [])
    ]
    committed_rows = [
        tuple(item.get(field) for field in ITEM_FIELDS)
        for item in committed.get("items", [])
    ]
    if fresh_rows != committed_rows:
        fresh_by_key = {(t[0], t[1]): t for t in fresh_rows}
        committed_by_key = {(t[0], t[1]): t for t in committed_rows}
        for key in sorted(
            set(fresh_by_key) | set(committed_by_key),
            key=lambda k: (str(k[0]), -1 if k[1] is None else k[1]),
        ):
            if fresh_by_key.get(key) != committed_by_key.get(key):
                problems.append(
                    f"item {key} drifted: committed report has "
                    f"{committed_by_key.get(key)}, fresh grade has "
                    f"{fresh_by_key.get(key)}"
                )
    return problems


def verify_vendored_doc(committed: dict, fresh: dict, root: Path = REPO_ROOT) -> list[str]:
    """Check 4: both the committed report and the fresh grade must have been
    rendered from the vendored 11-item rulebook -- their ``source_doc`` must
    name VENDORED_DOC_PATH, not the wheel's own bundled copy
    (docs/design-evidence-tiers.md, the older 10-item checklist)."""
    problems = []
    committed_doc = committed.get("source_doc") or ""
    if committed_doc != VENDORED_DOC_PATH:
        problems.append(
            f"committed report records source_doc {committed_doc!r}, not the "
            f"vendored rulebook {VENDORED_DOC_PATH!r} -- re-grade with "
            "./signoff/regenerate.sh so the verdict of record is reproducible "
            "from the committed rulebook"
        )
    fresh_doc = fresh.get("source_doc") or ""
    if fresh_doc != VENDORED_DOC_PATH:
        problems.append(
            f"fresh grade ran against {fresh_doc!r}, not the vendored "
            f"{VENDORED_DOC_PATH!r} -- grade with --tiers-doc "
            "signoff/design-evidence-tiers.md (the released klt 0.5.0 bundles "
            "the older 10-item checklist and disagrees with the verdict of "
            "record on t1_item_count)"
        )
    pin = RULEBOOK_PIN.pinned_hash(root)
    for label, report in (("committed report", committed), ("fresh grade", fresh)):
        recorded = report.get("source_doc_content_hash")
        if recorded is None or pin is None:
            continue
        if str(recorded).removeprefix("sha256:") != pin:
            problems.append(
                f"rulebook hash mismatch: {label} records source_doc_content_hash "
                f"{recorded!r} but {RULEBOOK_PIN.PIN_FILE} pins sha256:{pin} -- "
                "re-grade with ./signoff/regenerate.sh after a deliberate "
                "re-vendor so the verdict of record names the pinned rulebook"
            )
    return problems


def verify_rulebook_pin(root: Path = REPO_ROOT) -> list[str]:
    """Check 0: the vendored rulebook's bytes match the committed pin."""
    return RULEBOOK_PIN.check(root)


def _recorded_hash(envelope: dict, field: tuple[str, ...]) -> str:
    """Read ``field`` (a path of nested keys) out of ``envelope`` and return
    its value minus any ``sha256:`` prefix. Missing keys read as the empty
    string, which every comparison below then reports as a mismatch."""
    value: Any = envelope
    for key in field:
        if not isinstance(value, dict):
            return ""
        value = value.get(key, "")
    return str(value).removeprefix("sha256:")


def verify_yield_pin(entry: Any) -> list[str]:
    """Check 3 for item 6: the cited `klt yield` report must name the
    committed samples document, and the manifest pin must equal that
    document's current sha256 (the same hash `klt signoff` computes)."""
    label = f"item {YIELD_ITEM} citation"
    if not isinstance(entry, dict) or "file" not in entry or "content_hash" not in entry:
        return [
            f"{label} is expected to cite a `klt yield` report file with a "
            "content_hash pin (sha256 of the samples document it names)"
        ]
    envelope = json.loads((REPO_ROOT / entry["file"]).read_text())
    named = envelope.get("samples")
    if named != YIELD_SAMPLES_PATH:
        return [
            f"{label}: {entry['file']} names samples document {named!r}, "
            f"expected {YIELD_SAMPLES_PATH!r}"
        ]
    actual = sha256_of(REPO_ROOT / named)
    pin = entry["content_hash"].removeprefix("sha256:")
    if pin != actual:
        return [
            f"{label}: manifest pin {pin[:16]}... but {named} currently "
            f"hashes to {actual[:16]}... (samples changed since the report "
            "was produced -- re-run klt yield, re-pin and re-grade)"
        ]
    return []


def verify_pins(manifest: dict) -> list[str]:
    """Check 3: every pinned citation's manifest pin == the cited envelope's
    recorded input hash (the same staleness gate `klt signoff` applies), and
    the committed artifact each row names still hashes to the value the
    envelope records for it; every manifest citation must have a
    PINNED_ARTIFACTS row (refresh contract)."""
    problems: list[str] = []
    evidence = manifest.get("evidence", {})
    for item in sorted(set(list(evidence.keys()) + list(PINNED_ARTIFACTS.keys())), key=str):
        if item == YIELD_ITEM:
            problems += verify_yield_pin(evidence.get(item))
            continue
        label = f"item {item} citation"
        row = PINNED_ARTIFACTS.get(item)
        envelope_path, artifact_path, artifact_field = row if row else (None, None, None)
        entry = evidence.get(item)
        if entry is None:
            problems.append(
                f"{label} was removed (or renamed) -- signoff/README.md's "
                "refresh contract says a citation change means updating "
                "verify-report.py's PINNED_ARTIFACTS in the same change; "
                "either restore the citation or drop the stale row and "
                "re-grade via ./signoff/regenerate.sh"
            )
            continue
        if envelope_path is None:
            problems.append(
                f"{label} exists in block-manifest.json but has no "
                "PINNED_ARTIFACTS row here -- see signoff/README.md's "
                "refresh contract (a new citation needs the pin-verification "
                "row added in the same change)"
            )
            continue
        if item == "11" and isinstance(entry, list):
            # Item 11 is graded as a compound entry (erc + the item-4 LVS
            # report); the erc part is the one this row pins, the LVS part
            # must stay identical to item 4's own citation.
            if evidence.get("4") not in entry:
                problems.append(
                    f"{label}: the compound entry must also cite item 4's "
                    "LVS report verbatim (the item-11 LVS-supply leg)"
                )
            erc_parts = [
                e for e in entry
                if isinstance(e, dict) and e.get("file") == str(envelope_path.relative_to(REPO_ROOT))
            ]
            entry = erc_parts[0] if erc_parts else None
        if not isinstance(entry, dict) or "content_hash" not in entry:
            problems.append(
                f"{label} is expected to carry a content_hash pin -- a "
                "manifest entry with no pinned hash cannot have its freshness "
                "verified at all, which is the one thing this file exists to "
                "check"
            )
            continue
        manifest_pin = entry["content_hash"].removeprefix("sha256:")
        envelope = json.loads(envelope_path.read_text())
        recorded_input = _recorded_hash(envelope, MANIFEST_PIN_FIELD)
        actual = sha256_of(artifact_path)
        if manifest_pin != recorded_input:
            problems.append(
                f"{label}: manifest pin {manifest_pin[:16]}... does not match "
                f"the input hash recorded in {envelope_path.name} "
                f"({recorded_input[:16] if recorded_input else 'absent'}...)"
            )
        recorded_artifact = _recorded_hash(envelope, artifact_field)
        if recorded_artifact != actual:
            problems.append(
                f"{label}: envelope {envelope_path.name} records "
                f"{'.'.join(artifact_field)} = "
                f"{(recorded_artifact or 'no hash')[:16] if recorded_artifact else 'no hash'}... but "
                f"{artifact_path.name} currently hashes to {actual[:16]}... "
                f"({artifact_path.name} changed since the evidence was "
                "generated -- refresh the evidence, then re-pin and re-grade "
                "per signoff/README.md's refresh contract)"
            )
    return problems


def main(argv: list[str] | None = None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    if "--preflight" in argv:
        preflight()
        return
    if not MANIFEST.is_file():
        sys.exit(f"missing {MANIFEST.relative_to(REPO_ROOT)}")
    if not COMMITTED_REPORT.is_file():
        sys.exit(
            "missing signoff/signoff-report.json (the committed verdict of "
            "record) -- generate it with ./signoff/regenerate.sh and commit "
            "it alongside the manifest"
        )
    # Check 0 first: never grade (or even look for klt) under an unpinned
    # rulebook, and never fall back to the grader's bundled copy.
    rulebook_problems = verify_rulebook_pin()
    if rulebook_problems:
        fail(rulebook_problems)
    manifest = json.loads(MANIFEST.read_text())
    committed = json.loads(COMMITTED_REPORT.read_text())

    problems: list[str] = verify_wrappers()

    fresh = fresh_signoff(MANIFEST)

    problems += grade_drift(fresh, committed)
    problems += verify_pins(manifest)
    problems += verify_vendored_doc(committed, fresh)
    if problems:
        fail(problems)

    t1_met = fresh["t1_met_count"]
    t1_total = fresh["t1_item_count"]
    tier = fresh["tier"] or f"below T1 ({t1_met}/{t1_total} T1 items met)"
    print(
        f"OK: {VENDORED_DOC_PATH} is byte-identical to its pin in "
        f"{RULEBOOK_PIN.PIN_FILE}"
    )
    print("OK: item-5 and item-8 wrapper --check commands match their source records")
    print("OK: fresh klt signoff grade == committed signoff/signoff-report.json")
    print("OK: every pinned citation's content_hash matches the current artifact bytes")
    print("OK: graded under the vendored 11-item rulebook (signoff/design-evidence-tiers.md)")
    print(
        f"OK: {t1_total} T1 items under {VENDORED_DOC_PATH} -> {tier}"
    )


if __name__ == "__main__":
    main()
