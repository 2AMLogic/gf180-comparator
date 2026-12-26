"""An unreached supplemental reverse rung does not void a unit (issue #556).

On the delivered extracted DUT the strobed trip point sits 0.1 to 0.3 mV
above the probed one (#164), so the reverse-polarity 0.1 mV rung's first
strobe decides LOW and `tdr_c` has no falling edge to time. klt graded such
a unit `error`, and no extracted ladder could be a record although every
scored forward rung resolved. The bench's decision: the request declares
the card `on_unreached: "null"` (klt #3108), the recorder applies klt's own
rule to reports graded before that declaration, the forward point is
derived, and the rung is recorded as unavailable -- never inferred. PDK-free.
"""

from __future__ import annotations

import copy
import json
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from harness import testbench as htb  # noqa: E402
from harness.tests.klt_record_fixtures import ORIGIN, SIM, mk  # noqa: E402
from harness.tests.test_regeneration_reverse import _raw  # noqa: E402
import klt_record as kr  # noqa: E402

REGEN = "comparator-regeneration"
BENCH_DIR = SIM / REGEN
CARD = "tdr_c"
#: The four derived quantities that read the reverse 0.1 mV card.
DEPENDENT = ("td_od01_rev_ns", "tau_rev_ps", "dtd_od01_rev_ps", "dtau_rev_ps")
STILL_DERIVED = ("td_od50_ns", "td_od1_ns", "td_od01_ns", "tau_ps", "td_od1_over_tau",
                 "dout_od01_end", "td_od50_rev_ns", "td_od1_rev_ns", "dtd_od50_rev_ps",
                 "dout_od50_rev_first", "dout_od01_rev_first")

KLT_DIAG = ("measurement 'tdr_c' produced no value -- ngspice reported: out of interval -- "
            "the analysis completed but the target was never reached inside the analysis "
            "window (not a simulator failure): lengthen the window, or set `on_unreached: "
            "\"null\"` / `optional: true` on this measurement to grade it instead of erroring")


def _request(tb, nullable=True, procs=("tt",)) -> dict:
    meas = mk.tran_meas_cards(tb)
    if nullable:
        for m in meas:
            if m["name"] in ("tdr_b", CARD):
                m["on_unreached"] = "null"
    return {"corners": {"process": [{"name": p} for p in procs], "temperature_c": [27.0]},
            "measurements": meas}


def _unreached_unit(cid: str, *, status: str = "error", exit_code: int = 0, extra_diag=(),
                    extra_none=()) -> dict:
    """A unit as klt wrote it for the extracted DUT: every card finite but `tdr_c`."""
    vals = _raw()
    meas = [{"name": k, "value": None, "status": "not_reached" if status == "pass" else "error"}
            if k in (CARD, *extra_none) else {"name": k, "value": v, "status": "pass"}
            for k, v in vals.items()]
    diags = [{"severity": "error", "code": "measurement", "message": KLT_DIAG},
             {"severity": "info", "code": "dc_homotopy_recovery", "message": "recovered"}]
    return {"corner_id": cid, "status": status, "measurements": meas,
            "diagnostics": [*diags, *extra_diag], "engine_exit_code": exit_code,
            "engine_killed_by_signal": None}


class RequestDeclaresTheCard(unittest.TestCase):
    def _main_request(self, td: Path, provenance: str, bench: str = REGEN) -> dict:
        design = td / "design.ngspice"
        design.write_text("* fake PDK design include\n")
        work = td / "work"
        argv = ["mk_klt_request.py", bench, str(work)]
        if provenance == "extracted":
            dut = td / "dut.spice"
            dut.write_text(".subckt comparator_dut vinp vinn clk ibias dout doutb vdd vss\n"
                           "xflat vinp vinn clk ibias dout doutb vdd vss comparator_flat\n.ends\n")
            binding = td / "binding.json"
            binding.write_text(json.dumps({"active": "t", "duts": {"t": {
                "netlist": str(dut), "id": "t", "provenance": "extracted",
                "params": {"dut_ib": 1e-05, "dut_vcm": 1.65}}}}))
            argv += ["--dut", str(binding)]

        def run(extra):
            with mock.patch.object(sys, "argv", [*argv, *extra]), \
                    mock.patch.object(mk.hpdk, "find_pdk",
                                      return_value=types.SimpleNamespace(design_include=design)), \
                    mock.patch.object(mk, "git_state", return_value=(ORIGIN, [])), \
                    redirect_stdout(StringIO()):
                self.assertEqual(mk.main(), 0)

        if provenance == "extracted":
            run(["--emit", "probe"])
            b1 = json.loads((work / mk.BUNDLE_NAME).read_text())
            vos = {}
            for n, r in b1["requests"].items():
                req = json.loads((work / r["request"]).read_text())
                for p in req["corners"]["process"]:
                    for t in req["corners"]["temperature_c"]:
                        vos[f"{p['name']}_{t:g}c_{r['vdd']:.2f}v"] = -0.005
            results = {"schema": mk.PROBE_RESULTS_SCHEMA, "bench": bench, "dut": b1["dut"]["dut_id"],
                       "vspan_v": b1["probe"]["vspan_v"], "tramp_s": b1["probe"]["tramp_s"],
                       "vos_formula": mk.PROBE_VOS_FORMULA, "vos_by_corner": vos, "probe_reports": {}}
            (work / mk.PROBE_RESULTS_NAME).write_text(json.dumps(results, indent=1) + "\n")
            run(["--emit", "main", "--from-probe", str(work / mk.PROBE_RESULTS_NAME), "--pack-vos"])
        else:
            run([])
        b = json.loads((work / mk.BUNDLE_NAME).read_text())
        mains = [n for n, r in b["requests"].items() if r["leg"] == "main"]
        self.assertEqual(len(mains), 3)
        out = []
        for n in mains:
            out.append(json.loads((work / b["requests"][n]["request"]).read_text()))
        return out

    def test_extracted_regeneration_declares_tdr_c_null(self):
        with tempfile.TemporaryDirectory() as td:
            for req in self._main_request(Path(td), "extracted"):
                by = {m["name"]: m for m in req["measurements"]}
                self.assertEqual(by[CARD].get("on_unreached"), "null")
                self.assertEqual([n for n, m in by.items() if "on_unreached" in m], ["tdr_b", CARD])
                # the card itself is untouched: only its grading changed
                self.assertEqual(by[CARD]["spice"], ".meas tran tdr_c trig v(clkn) val=0.5 rise=2 "
                                                   "targ v(drcn) val=0.5 fall=1 td=35n")

    def test_schematic_binding_keeps_error(self):
        with tempfile.TemporaryDirectory() as td:
            for req in self._main_request(Path(td), "schematic"):
                self.assertFalse(any("on_unreached" in m for m in req["measurements"]))

    def test_other_extracted_benches_are_untouched(self):
        with tempfile.TemporaryDirectory() as td:
            for req in self._main_request(Path(td), "extracted", "comparator-kickback"):
                self.assertFalse(any("on_unreached" in m for m in req["measurements"]))


class RegradeExecutionInputs(unittest.TestCase):
    def test_netlist_rename_and_grading_are_the_only_request_changes(self):
        with tempfile.TemporaryDirectory() as td:
            archive, work = Path(td) / "original", Path(td) / "regrade"
            archive.mkdir()
            work.mkdir()
            name = "main-v3.30"
            leaf = f"request-{name}.json"
            report = f"report-{name}.json"
            request = {"netlist": "body.spice", "analysis": {"kind": "tran", "args": "0.1n 60n"},
                       "measurements": [{"name": n} for n in ("td_a", "tdr_b", "tdr_c")]}
            (archive / leaf).write_text(json.dumps(request))
            (archive / report).write_text("{}")
            (work / report).write_text("{}")
            binding = {"leg": "main", "vdd": 3.3, "request": leaf, "netlist": request["netlist"],
                       "request_sha256": mk.sha256_file(archive / leaf), "netlist_sha256": "a" * 64}
            original = {"bench": REGEN, "dut": {"provenance": "extracted"}, "requests": {name: binding},
                        "origin": {"commit": ORIGIN}, "staged": {"design.ngspice": "b" * 64}}
            bundle = archive / mk.BUNDLE_NAME
            bundle.write_text(json.dumps(original))
            manifest = Path(td) / "manifest.json"
            manifest.write_text(json.dumps({"entries": [
                {"name": f"original/{p.name}", "sha256": mk.sha256_file(p)} for p in archive.iterdir()]}))
            current = copy.deepcopy(original)
            request["netlist"] = current["requests"][name]["netlist"] = "body-packed.spice"
            for m in request["measurements"][1:]:
                m["on_unreached"] = "null"

            def verify(req):
                (work / leaf).write_text(json.dumps(req))
                current["requests"][name]["request_sha256"] = mk.sha256_file(work / leaf)
                return kr.regrade_provenance(work, current, manifest, bundle)

            self.assertEqual(verify(request)["original_bundle_origin_commit"], ORIGIN)
            for changed in [dict(request, analysis={"kind": "tran", "args": "0.1n 80n"}),
                            dict(request, measurements=[{"name": "td_a", "on_unreached": "null"},
                                                        *request["measurements"][1:]])]:
                with self.assertRaisesRegex(SystemExit, "REGRADE_MISMATCH"):
                    verify(changed)
            current["requests"][name]["netlist_sha256"] = "c" * 64
            with self.assertRaisesRegex(SystemExit, "REGRADE_MISMATCH"):
                verify(request)


class CollectAppliesKltRule(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tb = htb.load(BENCH_DIR)

    def _collect(self, units, nullable=True, regrade=True):
        req = _request(self.tb, nullable)
        rep = {"corners": units,
               "measurements": [{"name": m["name"]} for m in req["measurements"]]}
        return kr.collect_checked(rep, req, 3.3, regrade=regrade)

    def test_unreached_card_alone_keeps_the_unit(self):
        ok, bad, issues = self._collect([_unreached_unit("tt/27C")])
        self.assertEqual((bad, issues), ([], []))
        self.assertIn("td_a", ok["tt_27c_3.30v"][""])
        self.assertIsNone(ok["tt_27c_3.30v"][""][CARD])

    def test_legacy_error_requires_verified_regrade(self):
        ok, bad, issues = self._collect([_unreached_unit("tt/27C")], regrade=False)
        self.assertFalse(ok)
        self.assertEqual(bad, [("tt/27C", "error")])
        self.assertTrue(any(i.startswith("FAILED_UNIT") for i in issues))

    def test_without_the_declaration_the_unit_still_fails(self):
        ok, bad, issues = self._collect([_unreached_unit("tt/27C")], nullable=False)
        self.assertEqual(ok, {})
        self.assertEqual(bad, [("tt/27C", "error")])
        self.assertTrue(any(i.startswith("FAILED_UNIT: tt/27C -> error") for i in issues), issues)

    def test_a_unit_klt_graded_itself_is_accepted(self):
        # what klt returns once the request declares the card: unit `pass`, card null
        ok, bad, issues = self._collect([_unreached_unit("tt/27C", status="pass")])
        self.assertEqual((bad, issues), ([], []))
        self.assertIn("tt_27c_3.30v", ok)
        self.assertIsNone(ok["tt_27c_3.30v"][""][CARD])

    def test_another_error_diagnostic_fails_the_unit(self):
        extra = {"severity": "error", "code": "timestep", "message": "Timestep too small"}
        ok, bad, issues = self._collect([_unreached_unit("tt/27C", extra_diag=[extra])])
        self.assertEqual(ok, {})
        self.assertTrue(any(i.startswith("FAILED_UNIT") for i in issues), issues)

    def test_legacy_diagnostics_must_explain_exactly_the_absent_cards(self):
        diag_b = {"severity": "error", "code": "measurement", "message": KLT_DIAG.replace(CARD, "tdr_b")}
        # An extra error for a finite card and an unexplained null both fail.
        for absent, diagnostics, accept in [
            ((), [diag_b], False), (("tdr_b",), [], False), (("tdr_b",), [diag_b], True),
        ]:
            with self.subTest(absent=absent, diagnostics=diagnostics):
                ok, bad, issues = self._collect([_unreached_unit("tt/27C", extra_none=absent,
                                                                   extra_diag=diagnostics)])
                self.assertEqual(bool(ok), accept)
                self.assertEqual(bool(bad), not accept)
                self.assertEqual(bool(issues), not accept)

    def test_a_crashed_engine_fails_the_unit(self):
        for unit in (_unreached_unit("tt/27C", exit_code=1),
                     {**_unreached_unit("tt/27C"), "engine_killed_by_signal": "SIGKILL"}):
            ok, _bad, issues = self._collect([unit])
            self.assertEqual(ok, {})
            self.assertTrue(any(i.startswith("FAILED_UNIT") for i in issues), issues)

    def test_an_absent_scored_card_still_fails(self):
        ok, _bad, issues = self._collect([_unreached_unit("tt/27C", extra_none=("td_a",))])
        self.assertEqual(ok, {})
        self.assertTrue(any(i.startswith("FAILED_UNIT") for i in issues), issues)

    def test_a_sibling_failed_grade_is_preserved(self):
        for grade in ("fail", "inconclusive", "error"):
            unit = _unreached_unit("tt/27C")
            next(m for m in unit["measurements"] if m["name"] == "td_a")["status"] = grade
            ok, _bad, issues = self._collect([unit])
            self.assertEqual(ok, {}, grade)
            self.assertTrue(any(i.startswith("FAILED_UNIT") for i in issues), issues)

    def test_a_native_pass_needs_not_reached_and_a_clean_engine(self):
        errored = _unreached_unit("tt/27C", status="pass")
        next(m for m in errored["measurements"] if m["name"] == CARD)["status"] = "error"
        for unit in (errored, _unreached_unit("tt/27C", status="pass", exit_code=1)):
            ok, _bad, issues = self._collect([unit])
            self.assertEqual(ok, {})
            self.assertTrue(any(i.startswith("FAILED_UNIT") for i in issues), issues)

    def test_an_absent_undeclared_reverse_card_still_fails(self):
        unit = _unreached_unit("tt/27C")
        for m in unit["measurements"]:
            if m["name"] == "tdr_a":
                m["value"] = None
        ok, _bad, issues = self._collect([unit])
        self.assertEqual(ok, {})
        self.assertTrue(any(i.startswith("FAILED_UNIT") for i in issues), issues)

    def test_a_failed_status_is_not_rescued(self):
        ok, bad, _issues = self._collect([_unreached_unit("tt/27C", status="fail")])
        self.assertEqual(ok, {})
        self.assertEqual(bad, [("tt/27C", "fail")])


class DeriveSkipsOnlyTheDependentOutputs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tb = htb.load(BENCH_DIR)

    def _derived(self):
        units = [_unreached_unit("tt/27C"), _unreached_unit("ss/27C", status="pass")]
        req = _request(self.tb, procs=("tt", "ss"))
        rep = {"corners": units, "measurements": [{"name": m["name"]} for m in req["measurements"]]}
        name = "main-v3.30"
        legs, issues, expected = kr._collect_checked_legs(
            REGEN, {name: ("main", 3.3)}, {name: rep}, {name: req}, regrade=True
        )
        self.assertEqual((issues, expected), ([], 2))
        derived, problems = kr.derive(REGEN, self.tb, legs)
        self.assertEqual(problems, [])
        return derived

    def test_forward_and_other_rungs_are_derived(self):
        derived = self._derived()
        for cid, d in derived.items():
            for name in STILL_DERIVED:
                self.assertIn(name, d, (cid, name))

    def test_nothing_is_inferred_for_the_unreached_rung(self):
        derived = self._derived()
        for d in derived.values():
            for name in DEPENDENT:
                self.assertNotIn(name, d)

    def test_an_absent_scored_input_still_raises(self):
        tb = types.SimpleNamespace(measure={"x": "td_a*1e9"}, reverse_ladder=self.tb.reverse_ladder)
        with self.assertRaises(NameError):
            kr.derive(REGEN, tb, {"main": ({"c": {"": {}}}, [])})

    def test_a_reverse_card_without_a_waiver_still_raises(self):
        raw = _raw()
        del raw[CARD]
        with self.assertRaisesRegex(NameError, CARD):
            kr.derive(REGEN, self.tb, {"main": ({"tt_27c_3.30v": {"": raw}}, [])})

    def test_an_unreached_card_does_not_waive_another_missing_input(self):
        cid = "tt_27c_3.30v"
        tb = types.SimpleNamespace(
            measure={"x": "tdr_a - tdr_c"}, reverse_ladder=self.tb.reverse_ladder
        )
        with self.assertRaisesRegex(NameError, "tdr_a"):
            kr.derive(REGEN, tb, {"main": ({cid: {"": {CARD: None}}}, [])})


class SummaryNamesTheUnavailableRung(unittest.TestCase):
    def _summary(self, clean=False):
        tb = htb.load(BENCH_DIR)
        raw = {}
        for p in ("tt", "ss"):
            for t in (-40, 27, 125):
                cid = f"{p}_{t}c_3.30v"
                r = _raw()
                if not clean and cid != "fs_125c_3.30v":
                    r["drc_first"] = 0.0  # the mirrored 0.1 mV instance decided LOW first
                raw[cid] = {"": r}
        raw["fs_125c_3.30v"] = {"": _raw()}
        derived, problems = kr.derive(REGEN, tb, {"main": (raw, [])})
        self.assertEqual(problems, [])
        return tb, derived

    def test_full_ladder_is_unchanged(self):
        tb, derived = self._summary(clean=True)
        s = kr.reverse_polarity_summary(derived)
        self.assertEqual(s["polarity_proof_failing_corners"], [])
        for r in s["rungs"]:
            self.assertEqual((r["established"], r["unavailable"]), (7, []))
        lines = "\n".join(kr.reverse_polarity_lines(s))
        self.assertNotIn("Unavailable", lines)

    def test_partial_rung_reports_every_unavailable_corner(self):
        tb, derived = self._summary()
        for cid, d in derived.items():
            if cid != "fs_125c_3.30v":
                for name in DEPENDENT:
                    d.pop(name, None)
        s = kr.reverse_polarity_summary(derived)
        r01 = next(r for r in s["rungs"] if r["rung"] == "0.1 mV")
        self.assertEqual((r01["established"], r01["expected"]), (1, 7))
        self.assertEqual(sorted(r01["unavailable"]), sorted(set(derived) - {"fs_125c_3.30v"}))
        self.assertEqual(r01["reverse_binding"]["corner"], "fs_125c_3.30v")
        self.assertEqual(s["polarity_proof_failing_corners"], sorted(r01["unavailable"]))
        self.assertEqual(s["tau_rev_binding"]["established"], 1)
        lines = "\n".join(kr.reverse_polarity_lines(s))
        self.assertIn("Established at 1 of 7 corners", lines)
        self.assertIn("Unavailable at 6", lines)
        self.assertIn("ss_-40c_3.30v", lines)
        self.assertIn("NOT SCORED", lines)

    def test_rung_unreached_everywhere_is_said_so(self):
        tb, derived = self._summary()
        for d in derived.values():
            for name in DEPENDENT:
                d.pop(name, None)
        s = kr.reverse_polarity_summary(derived)
        r01 = next(r for r in s["rungs"] if r["rung"] == "0.1 mV")
        self.assertEqual((r01["established"], len(r01["unavailable"])), (0, 7))
        self.assertNotIn("reverse_binding", r01)
        self.assertIn("not established at any of the 7 corners", "\n".join(kr.reverse_polarity_lines(s)))


class EachRungNeedsItsOwnProof(unittest.TestCase):
    def test_a_timed_rung_with_a_low_first_strobe_is_not_established(self):
        tb = htb.load(BENCH_DIR)
        raw = _raw()
        raw["drc_first"] = 0.0
        derived, problems = kr.derive(REGEN, tb, {"main": ({"tt_27c_3.30v": {"": raw}}, [])})
        self.assertEqual(problems, [])
        d = derived["tt_27c_3.30v"]
        for name in DEPENDENT:
            self.assertNotIn(name, d)
        self.assertIn("td_od1_rev_ns", d)
        self.assertIn("td_od01_ns", d)
        s = kr.reverse_polarity_summary(derived)
        r01 = next(r for r in s["rungs"] if r["rung"] == "0.1 mV")
        self.assertEqual((r01["established"], r01["unavailable"]), (0, ["tt_27c_3.30v"]))
        self.assertNotIn("tau_rev_binding", s)


class SparseColumnsIgnoreCornerOrder(unittest.TestCase):
    def test_union_of_columns_in_either_order(self):
        tb = types.SimpleNamespace(measure={"a": "", "b": ""})
        full, sparse = {"a": 1, "b": 2, "dut_vos_v": 0}, {"a": 1, "dut_vos_v": 0}
        for first, second in ((full, sparse), (sparse, full)):
            self.assertEqual(kr.column_union(tb, {"x": first, "y": second}), ["a", "b", "dut_vos_v"])


class ReverseProofIsNotAForwardDecision(unittest.TestCase):
    def _decision(self, **raw_over):
        tb = htb.load(BENCH_DIR)
        names = set()
        for expr in tb.measure.values():
            names |= kr._expr_names(expr)
        full = {n: 2.0 + i for i, n in enumerate(sorted(names - set(kr.MATH)))}
        full.update(vsup_v=3.3, td_a=0.7e-9, td_b=0.9e-9, td_c=1.0e-9, tdr_a=0.6e-9, tdr_b=0.8e-9,
                    da_first=0.0, db_first=0.0, dc_first=0.0, da_end=1.0, db_end=1.0, dc_end=1.0,
                    dra_first=1.0, drb_first=1.0, drc_first=1.0, dra_end=0.0, drb_end=0.0, drc_end=0.0)
        full.update(raw_over)
        derived, problems = kr.derive(REGEN, tb, {"main": ({"tt_27c_3.30v": {"": full}}, [])})
        self.assertEqual(problems, [])
        return kr.decision_correctness(REGEN, tb, derived, set(derived))

    def test_supplemental_proof_is_not_in_the_forward_sweep(self):
        dc = self._decision()
        self.assertEqual(dc["status"], "pass")
        for n in (*kr.REVERSE_PROOF_FIRST, *kr.REVERSE_PROOF_END):
            self.assertNotIn(n, dc["checks"])

    def test_an_unestablished_reverse_rung_does_not_fail_the_dut(self):
        self.assertEqual(self._decision(drc_first=0.0)["status"], "pass")

    def test_a_wrong_forward_decision_still_fails(self):
        dc = self._decision(dc_first=1.0)
        self.assertEqual(dc["status"], "fail")
        self.assertEqual([f["measurement"] for f in dc["failures"]], ["dout_od01_first"])


if __name__ == "__main__":
    unittest.main()
