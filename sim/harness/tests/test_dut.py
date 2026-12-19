"""Unit tests for the multi-entry DUT binding and its post-layout support.

Issue #23 (post-layout simulation) made ``sim/dut.json`` a multi-entry
document (``{"active": <id>, "duts": {...}}``) with a second,
``extracted``-provenance entry for the parasitic-extracted netlist. These
tests pin the load-time contract that change relies on:

* entry selection (active by default, ``select`` for ``--dut <id>``, a clear
  error naming what IS available otherwise),
* the provenance-conditional subckt requirement (a flat extraction defines
  only ``comparator_dut``; a schematic binding must still define all three),
* the interface header read as SPICE logical cards (issue #510): the same
  reader the layout adapter uses, so a pin moved onto a ``+`` line is a
  drift and a ``PARAMS:``/comment-carrying header is not -- pinned through
  ``dut.load`` in-process and again from a fresh interpreter started the
  way ``sim/run_corners.py`` is launched directly,
* ``Dut.provides`` and the fragment-compatibility scan it feeds
  (``Dut.missing_fragment_subckt``) plus the two wrappers that report it --
  the CLI's bench/DUT compatibility check and the fleet request builder's
  guard, which keep the analog-partition benches off the flat binding,
* the record's post-layout delta section against a committed
  schematic-provenance counterpart.

Everything runs against temp files (an absolute ``netlist`` path in a
binding resolves as-is, which is what the fixtures exploit) -- no PDK,
ngspice, or repo-tree mutation involved.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from harness import dut as dut_mod  # noqa: E402
from harness import report as report_mod  # noqa: E402


SCHEMATIC_NETLIST = """* fixture: full two-level hierarchy
.subckt comparator_dut vinp vinn clk ibias dout doutb vdd vss
XA vinp vinn ibias aop aon vdd vss comparator_dut_analog
XL aop aon clk dout doutb vdd vss comparator_dut_latch
.ends
.subckt comparator_dut_analog vinp vinn ibias aop aon vdd vss
XM1 aop vinn atail vss nfet_03v3 L=2u W=30u
.ends
.subckt comparator_dut_latch inp inn clk dout doutb vdd vss
XM2 dout inn tail vss nfet_03v3 L=0.5u W=2u
.ends
"""

EXTRACTED_NETLIST = """* fixture: flat post-layout extraction
.SUBCKT COMPARATOR clk dout doutb ibias vdd vinn vinp vss
M$1 sp qp vss vss2 nfet_03v3 L=0.5U W=2U
.ENDS COMPARATOR
* ---- interface wrapper ----
.subckt comparator_dut vinp vinn clk ibias dout doutb vdd vss
Xlayout_dut vinp vinn clk ibias dout doutb vdd vss COMPARATOR
.ends
"""

#: Issue #510's header matrix over the ``comparator_dut`` interface, in
#: contract order. A conforming netlist may spread the pins over ``+`` lines
#: and carry ``PARAMS:`` defaults or a ``;`` comment; the comparison against
#: ``REQUIRED_SUBCKTS`` ignores case.
CONTRACT_PINS = dut_mod.REQUIRED_SUBCKTS["comparator_dut"]
_CONFORMING_HEADERS = (
    ("header as shown", f".subckt comparator_dut {' '.join(CONTRACT_PINS)}"),
    ("final four pins on a `+` line",
     f".subckt comparator_dut {' '.join(CONTRACT_PINS[:4])}\n"
     f"+ {' '.join(CONTRACT_PINS[4:])}"),
    ("PARAMS: default after the pins",
     f".subckt comparator_dut {' '.join(CONTRACT_PINS)} PARAMS: gain=2"),
    ("semicolon comment after the pins",
     f".subckt comparator_dut {' '.join(CONTRACT_PINS)} ; trailing comment"),
    ("mixed case",
     f".SUBCKT COMPARATOR_DUT {' '.join(p.upper() for p in CONTRACT_PINS)}"),
)
#: (label, header, what the refusal must name)
_DRIFTED_HEADERS = (
    ("ninth pin on a `+` line",
     f".subckt comparator_dut {' '.join(CONTRACT_PINS)}\n+ extra", "extra"),
    (".subcktX directive",
     f".subcktX comparator_dut {' '.join(CONTRACT_PINS)}", "must define"),
    ("first two pins swapped",
     ".subckt comparator_dut "
     + " ".join(CONTRACT_PINS[1:2] + CONTRACT_PINS[:1] + CONTRACT_PINS[2:]),
     "pin order"),
)

#: Run by a fresh interpreter with ``sim/`` as its only non-stdlib entry on
#: ``sys.path`` -- the shape ``python3 sim/run_corners.py`` starts with. The
#: premise is asserted before ``harness.dut`` is imported; the module has to
#: put ``layout/`` on the path itself.
_FRESH_INTERPRETER_PROBE = """\
import sys

assert not any(p.rstrip("/").endswith("/layout") for p in sys.path), sys.path
from harness import dut  # noqa: E402

try:
    dut.load(sys.argv[1])
except dut.DutError as exc:
    print("REFUSED:", exc)
else:
    print("LOADED")
"""


def _extracted_netlist(header: str) -> str:
    """A flat extracted-style netlist whose only subckt header is ``header``."""
    return (
        "* fixture: flat post-layout extraction\n"
        f"{header}\nM1 d g s vss nfet_03v3 L=0.5U W=2U\n.ends\n"
    )


class _Fixture(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.schematic = self.root / "schematic.spice"
        self.schematic.write_text(SCHEMATIC_NETLIST)
        self.extracted = self.root / "extracted.spice"
        self.extracted.write_text(EXTRACTED_NETLIST)

    def binding(self, entry: dict, extra: dict | None = None) -> Path:
        doc = {"duts": {"the-dut": entry}, "active": "the-dut"}
        doc.update(extra or {})
        path = self.root / "binding.json"
        path.write_text(json.dumps(doc))
        return path


class MultiEntryLoadTest(_Fixture):
    def test_active_entry_loads_by_default(self):
        path = self.binding(
            {
                "netlist": str(self.schematic),
                "id": "the-dut",
                "provenance": "schematic",
            }
        )
        dut = dut_mod.load(path)
        self.assertEqual(dut.dut_id, "the-dut")
        self.assertEqual(dut.available_ids, ("the-dut",))

    def test_select_picks_the_named_entry(self):
        path = self.root / "binding.json"
        path.write_text(
            json.dumps(
                {
                    "active": "schem",
                    "duts": {
                        "schem": {
                            "netlist": str(self.schematic),
                            "id": "schem",
                            "provenance": "schematic",
                        },
                        "lay": {
                            "netlist": str(self.extracted),
                            "id": "lay",
                            "provenance": "extracted",
                        },
                    },
                }
            )
        )
        dut = dut_mod.load(path, select="lay")
        self.assertEqual(dut.dut_id, "lay")
        self.assertEqual(dut.provenance, "extracted")
        self.assertEqual(dut.available_ids, ("schem", "lay"))

    def test_unknown_selection_names_what_exists(self):
        path = self.binding(
            {
                "netlist": str(self.schematic),
                "id": "the-dut",
                "provenance": "schematic",
            }
        )
        with self.assertRaises(dut_mod.DutError) as ctx:
            dut_mod.load(path, select="nope")
        self.assertIn("the-dut", str(ctx.exception))

    def test_legacy_single_entry_document_still_loads(self):
        path = self.root / "legacy.json"
        path.write_text(
            json.dumps(
                {
                    "netlist": str(self.schematic),
                    "id": "legacy",
                    "provenance": "schematic",
                }
            )
        )
        dut = dut_mod.load(path)
        self.assertEqual(dut.dut_id, "legacy")
        self.assertEqual(dut.available_ids, ())

    def test_select_on_legacy_document_is_an_error(self):
        path = self.root / "legacy.json"
        path.write_text(
            json.dumps(
                {
                    "netlist": str(self.schematic),
                    "id": "legacy",
                    "provenance": "schematic",
                }
            )
        )
        with self.assertRaises(dut_mod.DutError):
            dut_mod.load(path, select="legacy")


class ProvenanceConditionalSubcktsTest(_Fixture):
    def test_extracted_binding_needs_only_comparator_dut(self):
        path = self.binding(
            {
                "netlist": str(self.extracted),
                "id": "the-dut",
                "provenance": "extracted",
            }
        )
        dut = dut_mod.load(path)
        self.assertTrue(dut.provides("comparator_dut"))
        self.assertFalse(dut.provides("comparator_dut_analog"))
        self.assertFalse(dut.provides("comparator_dut_latch"))

    def test_schematic_binding_still_needs_all_three(self):
        partial = self.root / "partial.spice"
        partial.write_text(
            "\n".join(
                line
                for line in SCHEMATIC_NETLIST.splitlines()
                if "comparator_dut_analog" not in line
            )
        )
        path = self.binding(
            {
                "netlist": str(partial),
                "id": "the-dut",
                "provenance": "schematic",
            }
        )
        with self.assertRaises(dut_mod.DutError) as ctx:
            dut_mod.load(path)
        self.assertIn("comparator_dut_analog", str(ctx.exception))

    def test_missing_extracted_netlist_points_at_the_generator(self):
        path = self.binding(
            {
                "netlist": str(self.root / "not-there.spice"),
                "id": "the-dut",
                "provenance": "extracted",
            }
        )
        with self.assertRaises(dut_mod.DutError) as ctx:
            dut_mod.load(path)
        self.assertIn("run_extract_sim.py", str(ctx.exception))


class HeaderSyntaxContractTest(_Fixture):
    """Issue #510: ``dut.load`` reads the ``comparator_dut`` header as a SPICE
    logical card through the reader ``layout/layout_common.py`` gives the
    layout adapter, so both checkers agree on every header syntax. The
    physical-line parser this replaces took the tokens of one line only: it
    accepted a ninth pin on a ``+`` line and a ``.subcktX`` directive, and
    refused a conforming header written with continuations, ``PARAMS:`` or a
    ``;`` comment."""

    def _load(self, header: str) -> dut_mod.Dut:
        self.extracted.write_text(_extracted_netlist(header))
        return dut_mod.load(
            self.binding(
                {
                    "netlist": str(self.extracted),
                    "id": "the-dut",
                    "provenance": "extracted",
                }
            )
        )

    def test_equivalent_headers_load(self):
        for label, header in _CONFORMING_HEADERS:
            with self.subTest(label):
                self.assertEqual(self._load(header).provenance, "extracted")

    def test_drifted_headers_are_refused(self):
        for label, header, needle in _DRIFTED_HEADERS:
            with self.subTest(label):
                with self.assertRaises(dut_mod.DutError) as ctx:
                    self._load(header)
                self.assertIn(needle, str(ctx.exception))

    def test_mixed_case_headers_match_case_insensitively(self):
        self.schematic.write_text(
            "\n".join(
                line.upper() if line.lower().startswith(".subckt") else line
                for line in SCHEMATIC_NETLIST.splitlines()
            )
        )
        dut = dut_mod.load(
            self.binding(
                {
                    "netlist": str(self.schematic),
                    "id": "the-dut",
                    "provenance": "schematic",
                }
            )
        )
        for name in dut_mod.REQUIRED_SUBCKTS:
            with self.subTest(name):
                self.assertTrue(dut.provides(name))


class DirectLaunchImportPathTest(_Fixture):
    """``harness.dut`` reaches the shared reader from a fresh interpreter
    started the way ``sim/run_corners.py`` is launched directly: ``sim/`` is
    the only entry the caller puts on ``sys.path``, so ``harness.dut`` itself
    must find ``layout/``. (The other directly launched consumer,
    ``manifests/verify-integrator.py``, is driven by its own sandbox matrix.)"""

    def _probe(self, header: str) -> subprocess.CompletedProcess:
        self.extracted.write_text(_extracted_netlist(header))
        binding = self.binding(
            {
                "netlist": str(self.extracted),
                "id": "the-dut",
                "provenance": "extracted",
            }
        )
        return subprocess.run(
            [sys.executable, "-c", _FRESH_INTERPRETER_PROBE, str(binding)],
            capture_output=True,
            text=True,
            check=False,
            cwd=str(dut_mod.SIM_DIR),
        )

    def test_runner_script_launches(self):
        proc = subprocess.run(
            [sys.executable, str(dut_mod.SIM_DIR / "run_corners.py"), "--list"],
            capture_output=True,
            text=True,
            check=False,
            cwd=str(self.root),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_contract_holds_under_the_runner_import_path(self):
        for label, header in _CONFORMING_HEADERS:
            with self.subTest(label):
                proc = self._probe(header)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertIn("LOADED", proc.stdout)
        for label, header, needle in _DRIFTED_HEADERS:
            with self.subTest(label):
                proc = self._probe(header)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertIn("REFUSED:", proc.stdout)
                self.assertIn(needle, proc.stdout)


class CompatibilityCheckTest(_Fixture):
    def _dut(self):
        return dut_mod.load(
            self.binding(
                {
                    "netlist": str(self.extracted),
                    "id": "the-dut",
                    "provenance": "extracted",
                }
            )
        )

    def _tb(self, fragment: str, name: str = "fixture-tb"):
        netlist = self.root / "tb.spice"
        netlist.write_text(fragment)
        return types.SimpleNamespace(
            experiment="fixture-bench", name=name, netlist=netlist
        )

    def _fleet_check(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
        import mk_klt_request

        return mk_klt_request.check_dut_fragment_compatibility

    def test_analog_partition_bench_is_refused_on_extracted_dut(self):
        from harness.cli import _check_dut_compatibility

        tb = self._tb("* tb\nXA vinp vinn ibias aop aon vdd vss comparator_dut_analog\n")
        with self.assertRaises(dut_mod.DutError) as ctx:
            _check_dut_compatibility(self._dut(), tb)
        self.assertIn("comparator_dut_analog", str(ctx.exception))
        self.assertIn("fixture-bench", str(ctx.exception))
        self.assertIn("schematic binding", str(ctx.exception))

    def test_whole_comparator_bench_passes_on_extracted_dut(self):
        from harness.cli import _check_dut_compatibility

        tb = self._tb("* tb\nXa vinp vinn clk ibias dout doutb vdd vss comparator_dut\n")
        _check_dut_compatibility(self._dut(), tb)  # must not raise

    def test_prefix_name_is_not_a_false_match(self):
        # `comparator_dut` as a WORD must not be matched inside
        # `comparator_dut_analog` -- the compatibility check would then
        # wrongly pass every analog bench on a binding that only looks
        # compatible.
        from harness.cli import _check_dut_compatibility

        with self.assertRaises(dut_mod.DutError):
            _check_dut_compatibility(
                self._dut(),
                self._tb("* tb\nXA v v i a a vdd vss comparator_dut_analog\n"),
            )

    def test_shared_scan_reports_first_missing_subckt(self):
        dut = self._dut()
        self.assertEqual(
            dut.missing_fragment_subckt(
                "* tb\nXA v v i a a vdd vss comparator_dut_analog\n"
                "XL v v c d db vdd vss comparator_dut_latch\n"
            ),
            "comparator_dut_analog",
        )
        # A whole-word `comparator_dut` mention is NOT a match for the
        # longer names, and this flat binding does define it.
        self.assertIsNone(
            dut.missing_fragment_subckt(
                "* tb\nXa v v c i d db vdd vss comparator_dut\n"
            )
        )

    def test_fleet_guard_refuses_analog_bench_with_same_hint(self):
        check = self._fleet_check()

        tb = self._tb("* tb\nXA vinp vinn ibias aop aon vdd vss comparator_dut_analog\n")
        with self.assertRaises(SystemExit) as ctx:
            check(self._dut(), tb)
        self.assertIn("comparator_dut_analog", str(ctx.exception))
        self.assertIn("fixture-tb", str(ctx.exception))
        self.assertIn("schematic binding", str(ctx.exception))

    def test_fleet_guard_passes_whole_comparator_bench(self):
        check = self._fleet_check()

        tb = self._tb("* tb\nXa vinp vinn clk ibias dout doutb vdd vss comparator_dut\n")
        check(self._dut(), tb)  # must not raise


_CTX = {"dut_provenance": "extracted", "schematic_baseline_id": "fixture-dut",
        "pdk": {"variant": "gf180mcuD", "open_pdks_version": "a" * 40},
        "toolchain": {"pins": {}, "observed": {}, "drift": []}}


class PostlayoutDeltaTest(_Fixture):
    def setUp(self):
        super().setUp()
        p = mock.patch.object(report_mod, "_is_committed", return_value=True)
        p.start()
        self.addCleanup(p.stop)

    def _tb(self, directory: Path):
        directory.mkdir(parents=True, exist_ok=True)
        netlist = directory / "tb.spice"
        netlist.write_text("* tb\n")
        return types.SimpleNamespace(
            experiment=directory.name,
            experiment_dir=directory,
            netlist=netlist,
            nominal_supply_v=3.3,
            measure={"td_od50_ns": "td_a*1e9"},
            provenance=lambda: {"manifest_sha256": "m", "netlist_sha256": "n"},
        )

    def _record(self, directory: Path, rid: str, provenance: str, nominal: float,
                mean: float) -> None:
        records = directory / "records"
        records.mkdir(parents=True, exist_ok=True)
        (records / f"{rid}.json").write_text(
            json.dumps(
                {
                    "context": {
                        "record_id": rid,
                        "dut_provenance": provenance,
                        "dut_id": "fixture-dut",
                        "dirty": False,
                        "pdk": {"variant": "gf180mcuD",
                                "open_pdks_version": "a" * 40},
                        "toolchain": {"pins": {}, "observed": {}, "drift": []},
                    },
                    "testbench": {"manifest_sha256": "m", "netlist_sha256": "n"},
                    "points": [
                        {
                            "status": "ok",
                            "corner": "tt",
                            "temp_c": 27.0,
                            "vdd": 3.3,
                            "measurements": {"td_od50_ns": nominal},
                        }
                    ],
                    "summary": {"td_od50_ns": {"mean": mean}},
                }
            )
        )

    def _results(self, nominal: float):
        point = types.SimpleNamespace(
            corner=types.SimpleNamespace(name="tt"),
            temp_c=27.0,
            vdd=3.3,
        )
        result = types.SimpleNamespace(
            status="ok", point=point, measurements={"td_od50_ns": nominal}
        )
        summary = report_mod.MeasurementSummary(
            name="td_od50_ns",
            values={"tt_27c_3.30v": nominal},
            minimum=nominal,
            maximum=nominal,
            mean=nominal * 1.1,
        )
        return [result], {"td_od50_ns": summary}

    def test_delta_table_cites_counterpart_and_numbers(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp) / "fixture-bench"
            self._record(directory, "20260101-000000-aaaaaaa", "schematic", 0.708, 0.748)
            # A later extracted record must not be picked as the counterpart.
            self._record(directory, "20260102-000000-bbbbbbb", "extracted", 0.9, 0.95)
            results, summaries = self._results(0.780)
            lines = report_mod._postlayout_delta_lines(
                self._tb(directory), results, summaries, _CTX
            )
            text = "\n".join(lines)
            self.assertIn("20260101-000000-aaaaaaa", text)
            self.assertIn("0.708", text)
            self.assertIn("0.78", text)
            self.assertNotIn("20260102", text)
            self.assertIn("fixture-dut", text)

    def test_no_counterpart_record_says_so(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp) / "fixture-bench"
            results, summaries = self._results(0.780)
            lines = report_mod._postlayout_delta_lines(
                self._tb(directory), results, summaries, _CTX
            )
            self.assertTrue(any("UNAVAILABLE" in ln for ln in lines))


class ComposeDeckExtraParamsTest(_Fixture):
    """Issue #23: the per-point dut_vos param and the stamped measurement."""

    def _dut(self):
        return dut_mod.load(
            self.binding(
                {
                    "netlist": str(self.extracted),
                    "id": "the-dut",
                    "provenance": "extracted",
                }
            )
        )

    def test_extra_params_land_between_dut_and_tb_params(self):
        from harness.corners import CORNERS, PvtPoint
        from harness.runner import compose_deck
        from harness.testbench import Testbench

        netlist = self.root / "tb.spice"
        netlist.write_text("* tb\nXa v v c i d db vdd 0 comparator_dut\n")
        tb = Testbench(
            directory=self.root, name="fixture", netlist=netlist,
            measure={"td": "t*1e9"}, params={"dv": 1},
        )
        pdk = types.SimpleNamespace(
            variant="gf180mcuD", version="deadbeefdeadbeef",
            design_include=self.root / "design.ngspice",
            model_lib=self.root / "models.ngspice",
        )
        point = PvtPoint(corner=CORNERS["tt"], temp_c=27.0, vdd=3.3, index=0)
        deck = compose_deck(tb, pdk, self._dut(), point,
                            extra_params={"dut_vos": 8.1e-3})
        self.assertIn(".param dut_vos=0.0081", deck)
        self.assertLess(deck.index(".param dut_vos"), deck.index(".param dv=1"))

    def _compose(self, params, extra=None):
        from harness.corners import CORNERS, PvtPoint
        from harness.runner import compose_deck
        from harness.testbench import Testbench

        netlist = self.root / "tb.spice"
        netlist.write_text("* tb\nXa v v c i d db vdd 0 comparator_dut\n")
        tb = Testbench(
            directory=self.root, name="fixture", netlist=netlist,
            measure={"td": "t*1e9"}, params=params,
        )
        pdk = types.SimpleNamespace(
            variant="gf180mcuD", version="deadbeefdeadbeef",
            design_include=self.root / "design.ngspice",
            model_lib=self.root / "models.ngspice",
        )
        point = PvtPoint(corner=CORNERS["tt"], temp_c=27.0, vdd=3.3, index=0)
        return compose_deck(tb, pdk, self._dut(), point, extra_params=extra)

    def test_dut_vos_has_exactly_one_definition(self):
        deck = self._compose({"dv": 1}, {"dut_vos": 8.1e-3})
        defs = [ln for ln in deck.splitlines() if ln.lower().startswith(".param dut_vos=")]
        self.assertEqual(defs, [".param dut_vos=0.0081"])

    def test_tb_param_cannot_override_harness_owned_names(self):
        for name in ("dut_vos", "DUT_VOS", "vdd_val", "Temp_C", "vdd_nom"):
            with self.assertRaises(ValueError, msg=name) as cm:
                self._compose({name: 1}, {"dut_vos": 8.1e-3})
            self.assertIn(name, str(cm.exception))

    def test_extra_params_cannot_override_pvt_names(self):
        with self.assertRaises(ValueError):
            self._compose({}, {"VDD_VAL": 1.0})

    def test_offset_probe_testbench_requires_dut_vos_measure(self):
        from harness.testbench import Testbench

        netlist = self.root / "tb.spice"
        netlist.write_text("* tb\n")
        probe = self.root / "tb_vosprobe.spice"
        probe.write_text("* probe\n")
        with self.assertRaises(ValueError):
            Testbench(
                directory=self.root, name="fixture", netlist=netlist,
                measure={"td": "t"},
                offset_probe={"netlist": "tb_vosprobe.spice",
                              "measure": {"wrong_name": "x"}},
            ).offset_probe_testbench()

    def test_probe_declaration_builds_its_own_testbench(self):
        from harness.testbench import Testbench

        netlist = self.root / "tb.spice"
        netlist.write_text("* tb\n")
        probe = self.root / "tb_vosprobe.spice"
        probe.write_text("* probe\n")
        probe_tb = Testbench(
            directory=self.root, name="fixture", netlist=netlist,
            measure={"td": "t"},
            offset_probe={
                "netlist": "tb_vosprobe.spice",
                "analyses": ["tran 1n 2n"],
                "measure": {"dut_vos": "vos_v"},
            },
        ).offset_probe_testbench()
        self.assertEqual(probe_tb.name, "fixture-vosprobe")
        self.assertEqual(probe_tb.netlist, probe)
        self.assertIn("dut_vos", probe_tb.measure)


if __name__ == "__main__":
    unittest.main()
