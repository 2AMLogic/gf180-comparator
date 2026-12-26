#!/usr/bin/env python3
"""PDK-free regressions for layout/pex/parasitic_attribution.py (#229, #243, #264).

No ngspice, no klt, no fleet. Covers: the netlist edits on a synthetic
star-model extraction; the variant plan derived from the committed extracted
DUT; byte-identity of the control's decks with the cited `klt pex` decks; and
`verify` over the committed attribution evidence.

    python3 layout/tests/test_parasitic_attribution.py
"""

from __future__ import annotations

import argparse
import contextlib
import copy
import hashlib
import io
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "pex"))

import design_lever_study as dl  # noqa: E402
import parasitic_attribution as pa  # noqa: E402
import pex_stage as stage  # noqa: E402

SYN = """\
.GLOBAL vsubs
.SUBCKT COMPARATOR a b vdd vss
M$1 x__t0 a__t0 vss__t0 vss__t1 nfet_03v3 L=0.5U W=2U AS=1P AD=1P PS=5U PD=5U
M$2 y__t0 b__t0 vss__t2 vss__t3 nfet_03v3 L=0.5U W=8U AS=4P AD=4P PS=17U
+ PD=17U
X$3 x__t1 vdd__t0 vss__t4 ppolyf_u_1k r_length=120U r_width=1U m=1
Rx_t0 x__t0 x 10.0
Rx_t1 x__t1 x 20.0
Cx x vsubs 1e-14
Ry_t0 y__t0 y 5.0
Cy y vsubs 2e-15
Ra_t0 a__t0 a 1.0
Ca a vsubs 1e-16
Rb_t0 b__t0 b 1.0
Cb b vsubs 1e-16
Rvdd_t0 vdd__t0 vdd 1.0
Cvdd vdd vsubs 1e-15
Rvss_t0 vss__t0 vss 1.0
Rvss_t1 vss__t1 vss 1.0
Rvss_t2 vss__t2 vss 1.0
Rvss_t3 vss__t3 vss 1.0
Rvss_t4 vss__t4 vss 1.0
Cvss vss vsubs 1e-15
Ccc_x_y x y 3e-17
Ccc_vdd_vss vdd vss 1e-17
Rvsubs_dctie vsubs 0 1e+12
.ENDS COMPARATOR
"""


def ladder_deck(dut, side, process, centre, vos_here):
    """The #229 decks and requests, built by the stage builders at the single
    (TEMP_C, VDD_V) point under the tags `cmd_run` passes, so the committed
    request checks pin those tags."""
    return stage.budget_ladder_deck(dut, side, process, centre, {(pa.TEMP_C, pa.VDD_V): vos_here})


def probe_request(processes):
    return stage.budget_probe_request(pa._probe_tag_229(pa.TEMP_C, pa.VDD_V), processes,
                                      pa.TEMP_C, pa.VDD_V)


def ladder_request(process):
    pt = (process, pa.TEMP_C, pa.VDD_V)
    return stage.budget_ladder_request(pa._ladder_tag_229(pt), pt)


class Parse(unittest.TestCase):
    def test_cards_by_shape(self):
        p = pa.parse(SYN)
        self.assertEqual(p["nets"], ["a", "b", "vdd", "vss", "x", "y"])
        self.assertEqual(p["legs"]["x"], [(0, 10.0), (1, 20.0)])
        self.assertEqual(p["cg"]["x"], 1e-14)
        self.assertEqual(sorted((a, b) for a, b, _ in p["cc"]), [("vdd", "vss"), ("x", "y")])
        self.assertEqual(p["vsubs_tie_ohm"], 1e12)

    def test_coupling_card_is_not_a_ground_cap(self):
        self.assertNotIn("cc_x_y", pa.parse(SYN)["cg"])

    def test_no_parasitics_refused(self):
        with self.assertRaises(ValueError):
            pa.parse(".SUBCKT T a\nM1 a a a a nfet_03v3 L=1U W=1U\n.ENDS\n")

    def test_si(self):
        self.assertAlmostEqual(pa.si("0.5U"), 0.5e-6)
        self.assertAlmostEqual(pa.si("2.5P"), 2.5e-12)
        self.assertAlmostEqual(pa.si("1e+12"), 1e12)


class Edits(unittest.TestCase):
    def test_drop_r_merges_terminals_and_drops_legs(self):
        out = pa.drop_r(SYN, {"x"})
        self.assertNotIn("Rx_t", out)
        self.assertIn("M$1 x a__t0 vss__t0", out)
        self.assertIn("X$3 x vdd__t0", out)
        self.assertNotIn("x__t", out)
        # other nets untouched
        self.assertIn("Ry_t0 y__t0 y 5.0", out)
        self.assertIn("Cx x vsubs 1e-14", out)

    def test_drop_r_does_not_touch_prefix_nets(self):
        text = "M$1 xx__t0 x__t0 0 0 nfet_03v3 L=1U W=1U\nRx_t0 x__t0 x 1\nRxx_t0 xx__t0 xx 1\nCx x vsubs 1e-15\n"
        out = pa.drop_r(text, {"x"})
        self.assertIn("M$1 xx__t0 x 0 0", out)
        self.assertIn("Rxx_t0 xx__t0 xx 1", out)

    def test_drop_cg_only_named_net(self):
        out = pa.drop_cg(SYN, {"x"})
        self.assertNotIn("Cx x vsubs", out)
        self.assertIn("Cy y vsubs", out)
        self.assertIn("Ccc_x_y x y", out)

    def test_drop_cc(self):
        out = pa.drop_cc(SYN)
        self.assertNotIn("Ccc_", out)
        self.assertIn("Cx x vsubs", out)

    def test_tie_vsubs(self):
        out = pa.tie_vsubs(SYN)
        self.assertIn(f"Rvsubs_dctie vsubs 0 {pa.VSUBS_TIE_OHM}", out)
        with self.assertRaises(ValueError):
            pa.tie_vsubs(out.replace("Rvsubs_dctie", "Rother"))

    def test_device_geometry_schematic_convention(self):
        out = pa.schematic_device_geometry(SYN)
        m2 = [l for l in out.splitlines() if l.startswith("M$2")][0]
        # continuation joined, old geometry gone, schematic geometry in
        self.assertNotIn("AS=4P", m2)
        self.assertNotIn("PD=17U", m2)
        self.assertIn("AS=1.44P AD=1.44P PS=16.36U PD=16.36U", m2)
        self.assertIn("NRS=0.0225 NRD=0.0225 SA=0 SB=0 SD=0", m2)
        self.assertFalse(any(l.startswith("+") for l in out.splitlines()))
        # parasitic cards untouched
        self.assertIn("Rx_t0 x__t0 x 10.0", out)


class CommittedNetlist(unittest.TestCase):
    """The committed extracted DUT (no PDK needed to read it)."""

    @classmethod
    def setUpClass(cls):
        cls.text = pa.load_extracted()
        cls.plan = pa.variants(cls.text)

    def test_every_net_gets_r_and_cg_variants(self):
        ids = {v["id"] for v in self.plan}
        for n in pa.parse(self.text)["nets"]:
            self.assertIn(f"r0-{n}", ids)
            self.assertIn(f"cg0-{n}", ids)
        for vid in ("ctrl", "ctrl-ctr0", "r0-all", "cg0-all", "cc0-all", "c0-all", "rc0-all",
                    "vsubs-tied", "devgeom", "devgeom-rc0-all", "sch", "sch-probed"):
            self.assertIn(vid, ids)

    def test_rc0_all_has_no_parasitic_cards(self):
        (v,) = [v for v in self.plan if v["id"] == "rc0-all"]
        cards = [l for l in v["dut"].splitlines() if not l.startswith("*")]
        self.assertFalse([l for l in cards if "__t" in l])
        self.assertFalse([l for l in cards if l.startswith("C")])
        # the substrate tie is the extraction's DC path, not a parasitic
        self.assertEqual([l for l in cards if " vsubs " in l], ["Rvsubs_dctie vsubs 0 1e+12"])

    def test_control_decks_are_the_cited_decks(self):
        (ctrl,) = [v for v in self.plan if v["id"] == "ctrl"]
        vos = pa.cited_vos("extracted")
        for p in pa.PROCESSES:
            cited = json.loads((pa.CITED_MEASURE / "extracted" / f"ladder-{p}.report.json")
                               .read_text())["environment"]["netlist_sha256"]
            deck = ladder_deck(ctrl["dut"], "extracted", p, "probed",
                               vos[(p, pa.TEMP_C, pa.VDD_V)])
            self.assertEqual(pa.sha(deck), cited, p)
        cited_probe = json.loads((pa.CITED_MEASURE / "extracted" / "probe.report.json")
                                 .read_text())["environment"]["netlist_sha256"]
        self.assertEqual(pa.sha(pa.probe_deck(ctrl["dut"])), cited_probe)

    def test_schematic_control_decks_are_the_cited_decks(self):
        (sch,) = [v for v in self.plan if v["id"] == "sch"]
        for p in pa.PROCESSES:
            cited = json.loads((pa.CITED_MEASURE / "schematic" / f"ladder-{p}.report.json")
                               .read_text())["environment"]["netlist_sha256"]
            self.assertEqual(pa.sha(ladder_deck(sch["dut"], "schematic", p, "zero", None)),
                             cited, p)

    def test_bench_consumed_fields_pinned(self):
        pa.check_bench()

    def test_one_trip_rule_shared_with_pex_measure(self):
        """#483: the attribution compatibility alias for the probe rule IS
        pex_measure's own rule, and `cited_vos` is that rule over the cited
        probe with the flip-less points dropped."""
        self.assertIs(pa._trip_from_probe, pa.pm._trip_from_probe)
        probe = json.loads((pa.CITED_MEASURE / "extracted" / "probe.report.json").read_text())
        trips = pa.pm._trip_from_probe(probe)
        self.assertEqual(len(trips), 45)
        self.assertEqual(pa.cited_vos("extracted"),
                         {k: x for k, x in trips.items() if x is not None})
        self.assertNotIn(None, pa.cited_vos("extracted").values())


class CommittedEvidence(unittest.TestCase):
    ARCHIVE = pa.HERE / "artifacts" / "parasitic-attribution" / "20261010-120720-230574b"

    def test_verify_every_committed_run(self):
        runs = sorted(p for p in (pa.HERE / "artifacts" / "parasitic-attribution").glob("*")
                      if (p / "attribution.json").exists())
        self.assertTrue(runs, "no committed attribution run")
        for run in runs:
            with contextlib.redirect_stdout(io.StringIO()) as out:
                rc = pa.main(["verify", str(run)])
            self.assertEqual(rc, 0, f"{run.name}:\n{out.getvalue()}")

    def scratch(self) -> Path:
        """A scratch copy of the committed #229 run (removed with the test)."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        run = Path(tmp.name) / "run"
        shutil.copytree(self.ARCHIVE, run)
        return run

    @staticmethod
    def verify(run: Path) -> tuple[int, str]:
        # Called in-process: an uncaught exception fails the test, which is
        # the point -- verification reports, it never crashes (#483).
        with contextlib.redirect_stdout(io.StringIO()) as out:
            rc = pa.main(["verify", str(run)])
        return rc, out.getvalue()

    def test_intact_copy_verifies(self):
        self.assertEqual(self.verify(self.scratch()), (0, "verify: 0 error(s)\n"))

    def test_verify_rejects_edited_or_missing_table(self):
        run = self.scratch()
        table = run / "attribution-table.md"
        table.write_text(table.read_text() + "| `bogus` | n/a | 1.0 | +0.0 % | 1.0 | +0.0 % | +0.0 % |\n")
        for case in ("edited", "missing"):
            with self.subTest(case=case):
                if case == "missing":
                    table.unlink()
                rc, text = self.verify(run)
                self.assertEqual(rc, 1)
                self.assertIn("FAIL attribution-table.md is not what `analyze` generates", text)
                self.assertIn("verify: 1 error(s)", text)

    def test_verify_rejects_edited_or_missing_requests(self):
        """The probe request was never checked and a missing ladder request
        raised; both are FAIL lines now, naming the variant and the tag."""
        for rel, tag in (("ctrl/probe.request.json", "ctrl/probe"),
                         ("cg0-sn/ladder-ss.request.json", "cg0-sn/ladder-ss")):
            with self.subTest(rel=rel):
                run = self.scratch()
                request = run / rel
                request.write_text("{}")
                rc, text = self.verify(run)
                self.assertEqual(rc, 1)
                self.assertIn(f"FAIL {tag}: request differs from the generated one", text)
                self.assertIn("verify: 1 error(s)", text)
                request.unlink()
                rc, text = self.verify(run)
                self.assertEqual(rc, 1)
                self.assertIn(f"FAIL {tag}: no request", text)
                self.assertIn("verify: 1 error(s)", text)

    def test_missing_probe_report_is_a_fail_not_a_crash(self):
        run = self.scratch()
        (run / "ctrl" / "probe.report.json").unlink()
        rc, text = self.verify(run)
        self.assertEqual(rc, 1)
        self.assertIn("FAIL ctrl/probe: no report", text)
        for p in pa.PROCESSES:
            self.assertIn(f"FAIL ctrl/ladder-{p}: no probed trip point", text)
        self.assertIn("FAIL attribution.json is not what `analyze` derives", text)


class FixedCornerRun(unittest.TestCase):
    """The `run` command (#229) is the shared stage runner under #229's own
    file tags. It only ever talks to the batch fleet, so `submit` is faked:
    what it is handed must be exactly the decks and requests the stage
    builders build at the #229 point under those tags; what fails must reach
    the exit status and the persisted run log."""

    def setUp(self):
        self.plan = {v["id"]: v for v in pa.variants(pa.load_extracted())}
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.calls = []
        self.probe_ok = True
        self.flips = {p: pa.pm.PROBE_TRAMP / 2 for p in pa.PROCESSES}
        for patcher in (mock.patch.object(stage, "submit", self._submit),
                        mock.patch.object(pa.pm, "_klt_identity", return_value={})):
            patcher.start()
            self.addCleanup(patcher.stop)

    def _submit(self, vdir, tag, deck, request, backend, capacity_wait_s=None):
        self.calls.append((vdir.name, tag, deck, request))
        if tag == "probe" and not self.probe_ok:
            return {"tag": tag, "ok": False, "rc": 3, "stderr": "boom", "attempts": 1}
        report = {"corners": [
            {"process": proc["name"], "temperature_c": pa.TEMP_C, "supply_v": {"vsup": pa.VDD_V},
             "measurements": [{"name": "t_flip", "value": self.flips[proc["name"]]}]}
            for proc in request["corners"]["process"]]}
        if tag == "probe":
            self.probe_report = report
        return {"tag": tag, "ok": True, "report": report, "resumed": False, "attempts": 1}

    def handed(self, tag):
        (call,) = [c for c in self.calls if c[1] == tag]
        return call[2], call[3]

    def cli(self, *only, corner=None):
        """`run OUTDIR --only <id> [--corner <process>]`, one job at a time,
        so submissions reach `submit` in the plan's order."""
        argv = ["run", str(self.tmp), "--jobs", "1"]
        for vid in only:
            argv += ["--only", vid]
        for p in corner or ():
            argv += ["--corner", p]
        self.calls.clear()
        with contextlib.redirect_stdout(io.StringIO()):
            return pa.main(argv)

    def log(self, *only):
        """The run log `run --only <id>` persists."""
        return json.loads((self.tmp / f"run-log-{'-'.join(only)}.json").read_text())

    def test_probed_variant_submits_probe_then_ladders_under_229_tags(self):
        v = self.plan["ctrl"]
        self.assertEqual(self.cli("ctrl"), 0)
        self.assertEqual([c[:2] for c in self.calls],
                         [("ctrl", "probe"), ("ctrl", "ladder-tt"), ("ctrl", "ladder-ss")])
        self.assertEqual(self.handed("probe"), (pa.probe_deck(v["dut"]), probe_request(pa.PROCESSES)))
        trips = pa._trip_from_probe(self.probe_report)
        for p in pa.PROCESSES:
            self.assertEqual(self.handed(f"ladder-{p}"), (
                ladder_deck(v["dut"], v["side"], p, "probed", trips[(p, pa.TEMP_C, pa.VDD_V)]),
                ladder_request(p)), p)
        log = self.log("ctrl")
        self.assertEqual((log["variants"], log["failed_jobs"], log["job_errors"]), (["ctrl"], [], {}))

    def test_zero_centred_variants_submit_ladders_only(self):
        for vid in ("ctrl-ctr0", "sch"):
            with self.subTest(vid=vid):
                v = self.plan[vid]
                self.assertEqual(self.cli(vid), 0)
                self.assertEqual([c[1] for c in self.calls], ["ladder-tt", "ladder-ss"])
                for p in pa.PROCESSES:
                    self.assertEqual(self.handed(f"ladder-{p}"), (
                        ladder_deck(v["dut"], v["side"], p, "zero", None), ladder_request(p)), p)
                self.assertEqual(self.log(vid)["failed_jobs"], [])

    def test_corner_subset_narrows_probe_and_ladders(self):
        self.assertEqual(self.cli("ctrl", corner=("ss",)), 0)
        self.assertEqual([c[1] for c in self.calls], ["probe", "ladder-ss"])
        self.assertEqual(self.handed("probe")[1], probe_request(("ss",)))
        self.assertEqual(len(self.probe_report["corners"]), 1)
        self.assertEqual(self.log("ctrl")["failed_jobs"], [])

    def test_failed_probe_stops_before_any_ladder(self):
        self.probe_ok = False
        self.assertEqual(self.cli("ctrl"), 1)
        self.assertEqual([c[1] for c in self.calls], ["probe"])
        log = self.log("ctrl")
        self.assertEqual(log["failed_jobs"], [["ctrl", "probe"]])
        self.assertEqual(log["job_errors"], {"ctrl/probe": "boom"})

    def test_probe_without_a_flip_skips_that_ladder_only(self):
        self.flips["tt"] = None
        self.assertEqual(self.cli("ctrl"), 1)
        self.assertEqual([c[1] for c in self.calls], ["probe", "ladder-ss"])
        log = self.log("ctrl")
        self.assertEqual(log["failed_jobs"], [["ctrl", "ladder-tt"]])
        self.assertEqual(log["job_errors"], {"ctrl/ladder-tt": "probe found no trip point"})


class BudgetScaling(unittest.TestCase):
    """Finite ground-C scaling (#243), on the synthetic netlist."""

    def changed(self, a, b):
        return {x for x, y in zip(a.splitlines(), b.splitlines()) if x != y}

    def test_scaling_changes_only_the_intended_c_cards(self):
        out = pa.scale_cg(SYN, {"x", "y"}, 0.5)
        self.assertEqual(len(out.splitlines()), len(SYN.splitlines()))
        self.assertEqual(self.changed(SYN, out), {"Cx x vsubs 1e-14", "Cy y vsubs 2e-15"})
        p = pa.parse(out)
        self.assertAlmostEqual(p["cg"]["x"], 5e-15)
        self.assertAlmostEqual(p["cg"]["y"], 1e-15)
        # every other card, R legs, coupling C, tie and devices untouched
        q = pa.parse(SYN)
        self.assertEqual(p["legs"], q["legs"])
        self.assertEqual(p["cc"], q["cc"])
        self.assertEqual(p["vsubs_tie_ohm"], q["vsubs_tie_ohm"])
        for n in ("a", "b", "vdd", "vss"):
            self.assertEqual(p["cg"].get(n), q["cg"].get(n))

    def test_unit_factor_reproduces_exactly(self):
        self.assertIs(pa.scale_cg(SYN, {"x", "y"}, 1.0), SYN)
        self.assertEqual(pa.scale_cg(SYN, {"x"}, 1), SYN)

    def test_zero_factor_is_the_229_endpoint(self):
        self.assertEqual(pa.scale_cg(SYN, {"x", "y"}, 0.0), pa.drop_cg(SYN, {"x", "y"}))

    def test_invalid_factors_rejected(self):
        for bad in (-0.1, 1.0001, 2, float("nan"), float("inf"), float("-inf"), True, "0.5", None):
            with self.assertRaises(ValueError, msg=repr(bad)):
                pa.scale_cg(SYN, {"x"}, bad)
            with self.assertRaises(ValueError, msg=repr(bad)):
                pa.validate_fraction(bad)

    def test_invalid_nets_rejected(self):
        with self.assertRaises(ValueError):
            pa.scale_cg(SYN, set(), 0.5)
        with self.assertRaises(ValueError):
            pa.scale_cg(SYN, {"nosuch"}, 0.5)

    def test_variant_plan_refuses_duplicates_and_unit(self):
        with self.assertRaises(ValueError):
            pa.budget_variants(SYN, [0.5, 0.5], ("x",))
        with self.assertRaises(ValueError):
            pa.budget_variants(SYN, [1.0], ("x",))

    def test_retained_ff_reports_actual_card_values(self):
        out = pa.scale_cg(SYN, {"x"}, 0.25)
        self.assertAlmostEqual(pa.retained_ff(out, ["x", "y"])["x"], 2.5)
        self.assertAlmostEqual(pa.retained_ff(out, ["x", "y"])["y"], 2.0)


class BudgetCommitted(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = pa.load_extracted()

    def test_starting_nets_match_the_229_attribution(self):
        d = json.loads((pa.HERE / "artifacts" / "parasitic-attribution"
                        / "20261010-120720-230574b" / "attribution.json").read_text())
        top = [r["id"] for r in d["ranking_single_net"] if r["id"].startswith("cg0-")][:4]
        self.assertEqual(set(top), {f"cg0-{n}" for n in pa.BUDGET_NETS})
        share = sum(r["mean_share"] for r in d["ranking_single_net"]
                    if r["id"] in {f"cg0-{n}" for n in pa.BUDGET_NETS})
        self.assertAlmostEqual(share, 0.71, delta=0.01)

    def test_unit_scaling_of_committed_dut_is_the_control(self):
        self.assertEqual(pa.scale_cg(self.text, pa.BUDGET_NETS, 1.0), self.text)
        plan = pa.budget_variants(self.text, pa.BUDGET_FRACTIONS)
        self.assertEqual(plan[0]["id"], "ctrl")
        self.assertEqual(plan[0]["dut"], self.text)

    def test_committed_dut_scaling_touches_four_cards_only(self):
        out = pa.scale_cg(self.text, pa.BUDGET_NETS, 0.5)
        a, b = self.text.splitlines(), out.splitlines()
        self.assertEqual(len(a), len(b))
        diff = [x for x, y in zip(a, b) if x != y]
        self.assertEqual(sorted(l.split()[0] for l in diff), sorted(f"C{n}" for n in pa.BUDGET_NETS))

    def test_failing_points_are_the_seven_cited_corners(self):
        pts = pa.budget_points("seven")
        self.assertEqual(len(pts), 7)
        self.assertIn(("ss", 125.0, 2.97), pts)
        self.assertIn(("tt", 125.0, 2.97), pts)

    def test_two_point_control_ladder_deck_is_the_cited_deck(self):
        vos = pa.cited_vos("extracted")
        for p in pa.PROCESSES:
            cited = json.loads((pa.CITED_MEASURE / "extracted" / f"ladder-{p}.report.json")
                               .read_text())["environment"]["netlist_sha256"]
            deck = stage.budget_ladder_deck(self.text, "extracted", p, "probed",
                                            {(pa.TEMP_C, pa.VDD_V): vos[(p, pa.TEMP_C, pa.VDD_V)]})
            self.assertEqual(pa.sha(deck), cited, p)

    def test_requests_match_the_committed_229_controls(self):
        ctrl = (pa.HERE / "artifacts" / "parasitic-attribution"
                / "20261010-120720-230574b" / "ctrl")
        self.assertEqual(probe_request(pa.PROCESSES),
                         json.loads((ctrl / "probe.request.json").read_text()))
        for p in pa.PROCESSES:
            self.assertEqual(ladder_request(p),
                             json.loads((ctrl / f"ladder-{p}.request.json").read_text()), p)


class BudgetCommittedEvidence(unittest.TestCase):
    def test_verify_every_committed_budget_stage(self):
        stages = sorted((pa.HERE / "artifacts" / "ground-c-budget").glob("*/stage*/stage.json"))
        for st in stages:
            with contextlib.redirect_stdout(io.StringIO()) as out:
                rc = pa.main(["budget-verify", str(st.parent)])
            self.assertEqual(rc, 0, f"{st.parent}:\n{out.getvalue()}")

    def test_budget_verify_rejects_edited_or_missing_table(self):
        source = next((pa.HERE / "artifacts" / "ground-c-budget").glob("*/stage1-*/stage.json"))
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp) / "stage"
            shutil.copytree(source.parent, stage)
            table = stage / "budget-table.md"
            table.write_text(table.read_text() + "| extra row |\n")
            for case in ("edited", "missing"):
                with self.subTest(case=case):
                    if case == "missing":
                        table.unlink()
                    with contextlib.redirect_stdout(io.StringIO()) as out:
                        rc = pa.main(["budget-verify", str(stage)])
                    self.assertEqual(rc, 1)
                    self.assertIn("FAIL budget-table.md is not what `budget-analyze` generates",
                                  out.getvalue())
                    self.assertIn("budget-verify: 1 error(s)", out.getvalue())

    def test_missing_probe_report_is_a_fail_not_a_crash(self):
        """#483: a missing probe report used to escape `budget-verify` as an
        uncaught ValueError from the ladder-deck rebuild."""
        source = next((pa.HERE / "artifacts" / "ground-c-budget").glob("*/stage1-*/stage.json"))
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp) / "stage"
            shutil.copytree(source.parent, stage)
            (stage / "ctrl" / "probe-125c_2.97v.report.json").unlink()
            with contextlib.redirect_stdout(io.StringIO()) as out:
                rc = pa.main(["budget-verify", str(stage)])
            self.assertEqual(rc, 1)
            for line in ("FAIL ctrl/probe-125c_2.97v: no report",
                         "FAIL ctrl/ladder-tt_125c_2.97v: no probed trip point",
                         "FAIL ctrl/ladder-ss_125c_2.97v: no probed trip point"):
                self.assertIn(line, out.getvalue())
            # every other variant still verified: only ctrl is named
            self.assertNotIn("cgs-", out.getvalue())

    def test_source_edit_alone_cannot_break_committed_verification(self):
        """#249: an edit to pex_measure.py / this script / the tb.json pin
        (simulated by perturbing what `file_sha` and the pin constant return
        for them) must not fail `budget-verify` on committed stages; it is
        reported as provenance drift only."""
        stages = sorted((pa.HERE / "artifacts" / "ground-c-budget").glob("*/stage*/stage.json"))
        self.assertTrue(stages)
        real_file_sha = stage.file_sha
        code = {(pa.HERE / "pex_measure.py").resolve(),
                Path(pa.__file__).resolve()}

        def edited_file_sha(path):
            h = real_file_sha(path)
            return ("0" * 64 if h != "0" * 64 else "1" * 64) if Path(path).resolve() in code else h

        # A re-pin moves tb.json and its pin together. The bench pin check
        # has separate coverage.
        with mock.patch.object(stage, "file_sha", edited_file_sha), \
                mock.patch.object(stage, "TB_JSON_CONSUMED_SHA256", "f" * 64), \
                mock.patch.object(stage, "check_bench"):
            for st in stages:
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    rc = pa.cmd_budget_verify(type("A", (), {"outdir": str(st.parent)})())
                self.assertEqual(rc, 0, f"{st.parent}:\n{out.getvalue()}")
                self.assertIn("provenance drift", out.getvalue())
                recorded = json.loads(st.read_text())["source_sha256"]
                for key in ("pex_measure_py", "parasitic_attribution_py", "tb_json_consumed_fields"):
                    new = ("f" if key == "tb_json_consumed_fields" else "0") * 64
                    self.assertIn(f"source_sha256.{key}: recorded {recorded[key]}, working tree {new}",
                                  out.getvalue())

    def test_manifest_diff_still_gates_plan_and_data_inputs(self):
        st = sorted((pa.HERE / "artifacts" / "ground-c-budget").glob("*/stage*/stage.json"))[0]
        man = json.loads(st.read_text())
        self.assertEqual(pa.budget_manifest_diff(man, man), ([], []))
        for mutate in (lambda m: m["source_sha256"].__setitem__("extracted_dut", "0" * 64),
                       lambda m: m["source_sha256"].__setitem__("cited_report", "0" * 64),
                       lambda m: m["variants"][0].__setitem__("probe_deck_sha256", "0" * 64),
                       lambda m: m["points"].pop(),
                       lambda m: m["nets"].pop()):
            other = json.loads(json.dumps(man))
            mutate(other)
            errors, _ = pa.budget_manifest_diff(man, other)
            self.assertTrue(errors)
        other = json.loads(json.dumps(man))
        other["source_sha256"]["pex_measure_py"] = "0" * 64
        other["scope"] = "edited"
        errors, drift = pa.budget_manifest_diff(man, other)
        self.assertEqual(errors, [])
        self.assertEqual(len(drift), 2)

    def test_the_provenance_key_set_is_a_rule_not_an_allowlist(self):
        """#358: the discriminator classifies by key name, so the code hashes
        of a study module that does not exist yet are provenance without any
        module amending a list. Data-input hashes stay integrity gates."""
        for k in ("parasitic_attribution_py", "pex_measure_py", "design_lever_study_py",
                  "a_study_nobody_has_written_yet_py", "tb_json_consumed_fields"):
            self.assertTrue(pa.is_provenance_source_key(k), k)
        for k in ("extracted_dut", "schematic_dut", "cited_report",
                  "attribution_json_229", "ground_c_budget_243_readme"):
            self.assertFalse(pa.is_provenance_source_key(k), k)

    def test_a_code_key_no_allowlist_names_is_drift_not_an_error(self):
        """The #249 invariant, exercised on keys that are hardcoded nowhere:
        `design_lever_study_py` (layout/pex/design_lever_study.py:209, the key
        the fixed tuple missed) and a stand-in for the next study's."""
        st = sorted((pa.HERE / "artifacts" / "ground-c-budget").glob("*/stage*/stage.json"))[0]
        man = json.loads(st.read_text())
        for k in ("design_lever_study_py", "a_study_nobody_has_written_yet_py"):
            committed = json.loads(json.dumps(man))
            committed["source_sha256"][k] = "a" * 64
            regen = json.loads(json.dumps(committed))
            regen["source_sha256"][k] = "0" * 64
            errors, drift = pa.budget_manifest_diff(committed, regen)
            self.assertEqual(errors, [], k)
            self.assertEqual(
                drift, [f"source_sha256.{k}: recorded {'a' * 64}, working tree {'0' * 64}"])
            # a key only one side records (a study that just started hashing
            # its own source) is drift too, not a missing-key error
            regen = json.loads(json.dumps(man))
            errors, drift = pa.budget_manifest_diff(committed, regen)
            self.assertEqual(errors, [], k)
            self.assertEqual(drift, [f"source_sha256.{k}: recorded {'a' * 64}, working tree None"])

    def test_every_data_input_hash_of_every_committed_stage_stays_strict(self):
        """Step 2 of #358: loosening the code-hash comparison must not loosen
        any data-input hash. Driven off what the stages actually record, so a
        new non-code key is strict by default rather than by being listed."""
        stages = sorted((pa.HERE / "artifacts").glob("*/*/stage*/stage.json")) + \
            sorted((pa.HERE / "artifacts" / "design-levers").glob("*/stage.json"))
        self.assertTrue(stages)
        seen = set()
        for st in stages:
            man = json.loads(st.read_text())
            data_keys = [k for k in sorted(man["source_sha256"])
                         if not pa.is_provenance_source_key(k)]
            self.assertTrue(data_keys, st.parent)
            for k in data_keys:
                other = json.loads(json.dumps(man))
                other["source_sha256"][k] = "0" * 64
                errors, drift = pa.budget_manifest_diff(man, other)
                self.assertTrue(errors, f"{st.parent}: {k} is not gated")
                self.assertEqual(drift, [], f"{st.parent}: {k} was treated as provenance")
                seen.add(k)
        # subset, not equality: a new data-input key joins the loop above
        # (strict by default) without this test needing a list amended -- the
        # maintenance step #358 removed. These five prove it is not vacuous.
        self.assertLessEqual({"extracted_dut", "schematic_dut", "cited_report",
                              "attribution_json_229", "ground_c_budget_243_readme"}, seen)


class ResumeAppendOnly(unittest.TestCase):
    """#366: the write/resume guard's exemption rule -- the orchestrating
    code (the manifest's generated_by module plus the attribution CLI),
    not a hardcoded key name. Deliberately stricter than
    is_provenance_source_key: a resume appends new measurements into a stage
    that already holds earlier ones, so the measure harness and the tb.json
    pin stay gated, unlike budget-verify's all-code-drift tolerance (#249)."""

    @classmethod
    def setUpClass(cls):
        cls.lever = json.loads(next(
            (pa.HERE / "artifacts" / "design-levers").glob("*/stage.json")).read_text())
        cls.budget = json.loads(next(
            (pa.HERE / "artifacts" / "ground-c-budget").glob("*/stage*/stage.json")).read_text())
        cls.combo = json.loads(next(
            (pa.HERE / "artifacts" / "combined-budget").glob("*/stage*/stage.json")).read_text())

    @staticmethod
    def drifted(man: dict, key: str) -> dict:
        other = json.loads(json.dumps(man))
        other["source_sha256"][key] = "0" * 64
        return other

    def test_exempt_keys_derive_from_generated_by(self):
        harness = {"parasitic_attribution_py"}
        self.assertEqual(pa.resume_exempt_source_keys(self.budget), harness)
        self.assertEqual(pa.resume_exempt_source_keys(self.combo), harness)
        self.assertEqual(pa.resume_exempt_source_keys(self.lever),
                         harness | {"design_lever_study_py"})

    def test_drifted_own_source_resumes(self):
        """The reported bug: resuming a lever stage after any edit to
        design_lever_study.py aborted on a plan-identical manifest. The
        harness's own hash stays exempt on the lever path too -- the superset
        property, so no resume that worked before #366 newly aborts. Budget
        keeps today's behaviour exactly."""
        for key in ("design_lever_study_py", "parasitic_attribution_py"):
            self.assertFalse(pa.append_only_conflict(self.lever, self.drifted(self.lever, key)),
                             key)
        self.assertFalse(pa.append_only_conflict(
            self.budget, self.drifted(self.budget, "parasitic_attribution_py")))

    def test_regenerated_budget_stage_can_resume_without_rewriting_legacy_manifest(self):
        archive_path = (pa.HERE / "artifacts/ground-c-budget/20261010-154019-b9fff0f"
                        / "stage1-two-corner/stage.json")
        archived = json.loads(archive_path.read_text())
        text = pa.load_extracted()
        plan = pa._plan_from_manifest(archived, text)
        points = pa.budget_points("two")
        fresh = pa.budget_manifest(text, plan, points, archived["nets"])

        errors, drift = pa.budget_manifest_diff(archived, fresh)
        self.assertEqual(errors, [])
        for key in ("pex_netlist_py", "pex_stage_py"):
            self.assertNotIn(key, archived["source_sha256"])
            self.assertIn(f"source_sha256.{key}: recorded None, working tree "
                          f"{fresh['source_sha256'][key]}", drift)

        # This archive predates changes to pex_measure. Isolate the module split.
        fresh["source_sha256"]["pex_measure_py"] = archived["source_sha256"]["pex_measure_py"]
        with tempfile.TemporaryDirectory() as tmp:
            manifest = Path(tmp) / "stage.json"
            shutil.copyfile(archive_path, manifest)
            with mock.patch.object(pa.pm, "_klt_identity", return_value={}), \
                    mock.patch.object(stage, "run_budget_variant",
                                      side_effect=lambda v, *args: {"id": v["id"], "jobs": {}}):
                self.assertEqual(pa.run_stage(Path(tmp), fresh, plan, points, "batch", 1, 243), 0)
            self.assertEqual(manifest.read_bytes(), archive_path.read_bytes())

    def test_recorded_sibling_hashes_and_partial_pairs_block_resume(self):
        fresh = copy.deepcopy(self.budget)
        siblings = ("pex_netlist_py", "pex_stage_py")
        fresh["source_sha256"].update(dict.fromkeys(siblings, "a" * 64))
        self.assertFalse(pa.append_only_conflict(fresh, fresh))
        self.assertTrue(pa.append_only_conflict(fresh, self.budget))
        for key in siblings:
            with self.subTest(key=key):
                self.assertTrue(pa.append_only_conflict(fresh, self.drifted(fresh, key)))
                partial = copy.deepcopy(fresh)
                del partial["source_sha256"][key]
                for old, new in ((partial, fresh), (fresh, partial), (partial, partial),
                                 (self.budget, partial)):
                    self.assertTrue(pa.append_only_conflict(old, new))

    def test_measurement_or_plan_change_blocks_resume_for_each_shape(self):
        fresh = copy.deepcopy(self.budget)
        fresh["source_sha256"].update(pex_netlist_py="a" * 64, pex_stage_py="b" * 64)
        for old in (self.budget, fresh):
            for key in ("pex_measure_py", "tb_json_consumed_fields"):
                with self.subTest(legacy=old is self.budget, key=key):
                    self.assertTrue(pa.append_only_conflict(old, self.drifted(fresh, key)))
            for key in ("dut_sha256", "probe_deck_sha256"):
                other = copy.deepcopy(fresh)
                other["variants"][0][key] = "0" * 64
                with self.subTest(legacy=old is self.budget, key=key):
                    self.assertTrue(pa.append_only_conflict(old, other))
            other = copy.deepcopy(fresh)
            other["points"].pop()
            self.assertTrue(pa.append_only_conflict(old, other))

    def test_identical_manifest_is_not_a_conflict(self):
        for man in (self.lever, self.budget, self.combo):
            self.assertFalse(pa.append_only_conflict(man, json.loads(json.dumps(man))))

    def test_malformed_generated_by_fails_closed(self):
        """No generated_by, or a first token that is not a module path (or
        not a string at all): exactly the pre-#366 single-key rule, never a
        blanket exemption -- the drifted study hash still aborts."""
        for broken in (None, "", "mystery-tool run", "not a module path", 323):
            man = json.loads(json.dumps(self.lever))
            if broken is None:
                del man["generated_by"]
            else:
                man["generated_by"] = broken
            self.assertEqual(pa.resume_exempt_source_keys(man),
                             {"parasitic_attribution_py"}, repr(broken))
            other = json.loads(json.dumps(man))
            other["source_sha256"]["design_lever_study_py"] = "0" * 64
            self.assertTrue(pa.append_only_conflict(man, other), repr(broken))


class ManifestKeySets(unittest.TestCase):
    """#371: the source_sha256 key set each study emits is the invariant the
    differ turns into integrity gates -- pinned here so a manifest builder
    cannot silently gain or lose one. The per-study extras are deliberate:
    the lever study does not consume the #229 attribution artifact, and the
    ground-c README and the lever module hash belong to their studies alone."""

    def test_core_helper_and_each_builder_emit_the_pinned_key_sets(self):
        core = {"extracted_dut", "schematic_dut", "cited_report",
                "tb_json_consumed_fields", "pex_measure_py",
                "parasitic_attribution_py", "pex_netlist_py", "pex_stage_py"}
        common = pa.common_source_sha256(SYN)
        self.assertEqual(set(common), core)
        for manifest, extra_keys in (
            (pa.budget_manifest(SYN, [], [], ("a",)), {"attribution_json_229"}),
            (pa.combo_manifest(SYN, [], [], "grid"), {"attribution_json_229", "ground_c_budget_243_readme"}),
            (dl.manifest(SYN, [], []), {"design_lever_study_py"}),
            (dl.manifest(SYN, [], [], combined=True), {"design_lever_study_py"}),
        ):
            with self.subTest(command=manifest["generated_by"]):
                sources = manifest["source_sha256"]
                self.assertEqual(set(sources), core | extra_keys)
                self.assertEqual({key: sources[key] for key in core}, common)

    def test_common_hashes_match_the_source_files_and_bench_pin(self):
        common = pa.common_source_sha256(pa.load_extracted())
        self.assertEqual(common["extracted_dut"], pa.sha(pa.load_extracted()))
        self.assertEqual(common["schematic_dut"], pa.file_sha(pa.SCHEMATIC_DUT))
        self.assertEqual(common["cited_report"], pa.file_sha(pa.CITED_REPORT))
        self.assertEqual(common["tb_json_consumed_fields"], pa.TB_JSON_CONSUMED_SHA256)
        self.assertEqual(common["pex_measure_py"], pa.file_sha(pa.HERE / "pex_measure.py"))
        self.assertEqual(common["parasitic_attribution_py"],
                         pa.file_sha(pa.HERE / "parasitic_attribution.py"))

        for module in ("pex_netlist", "pex_stage"):
            self.assertEqual(common[module + "_py"],
                             hashlib.sha256((pa.HERE / (module + ".py")).read_bytes()).hexdigest())

    def test_changing_one_sibling_changes_only_its_hash(self):
        def manifest():
            return pa.budget_manifest("", [], [], pa.BUDGET_NETS)

        original = manifest()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for module in ("pex_measure", "parasitic_attribution", "pex_netlist", "pex_stage"):
                shutil.copy(pa.HERE / (module + ".py"), root)
            with mock.patch.object(stage, "HERE", root):
                self.assertEqual(manifest(), original)
                for module in ("pex_netlist", "pex_stage"):
                    with self.subTest(module=module):
                        path = root / (module + ".py")
                        source = path.read_bytes()
                        edited = source + b"\n# source edit\n"
                        path.write_bytes(edited)
                        expected = copy.deepcopy(original)
                        expected["source_sha256"][module + "_py"] = hashlib.sha256(edited).hexdigest()
                        self.assertEqual(manifest(), expected)
                        path.write_bytes(source)


class ComboScaling(unittest.TestCase):
    """Combined ground-C x series-R scaling (#264), on the synthetic netlist."""

    def changed(self, a, b):
        return {x for x, y in zip(a.splitlines(), b.splitlines()) if x != y}

    def test_r_scaling_changes_only_the_intended_leg_cards(self):
        out = pa.scale_r(SYN, {"x", "vss"}, 0.5)
        self.assertEqual(len(out.splitlines()), len(SYN.splitlines()))
        self.assertEqual(self.changed(SYN, out),
                         {"Rx_t0 x__t0 x 10.0", "Rx_t1 x__t1 x 20.0"}
                         | {f"Rvss_t{k} vss__t{k} vss 1.0" for k in range(5)})
        p, q = pa.parse(out), pa.parse(SYN)
        self.assertEqual(p["legs"]["x"], [(0, 5.0), (1, 10.0)])
        self.assertEqual(p["legs"]["y"], q["legs"]["y"])
        self.assertEqual((p["cg"], p["cc"], p["vsubs_tie_ohm"]), (q["cg"], q["cc"], q["vsubs_tie_ohm"]))
        self.assertIn("Rvsubs_dctie vsubs 0 1e+12", out)

    def test_r_unit_factor_reproduces_exactly(self):
        self.assertIs(pa.scale_r(SYN, {"x"}, 1.0), SYN)
        self.assertIs(pa.scale_r(SYN, {"x"}, 1), SYN)
        self.assertIs(pa.scale_cg_r(SYN, 1.0, 1.0), SYN)

    def test_combined_changes_exactly_every_cg_and_leg_card(self):
        out = pa.scale_cg_r(SYN, 0.5, 0.25)
        want = {l for l in SYN.splitlines() if pa._CG_RE.match(l) or pa._LEG_RE.match(l)}
        self.assertEqual(self.changed(SYN, out), want)
        self.assertNotIn("Rvsubs_dctie", " ".join(want))
        self.assertFalse([l for l in want if l.startswith(("Ccc_", "M", "X"))])

    def test_combined_commutes(self):
        p = pa.parse(SYN)
        a = pa.scale_r(pa.scale_cg(SYN, set(p["cg"]), 0.5), set(p["legs"]), 0.25)
        b = pa.scale_cg(pa.scale_r(SYN, set(p["legs"]), 0.25), set(p["cg"]), 0.5)
        self.assertEqual(a, b)
        self.assertEqual(a, pa.scale_cg_r(SYN, 0.5, 0.25))

    def test_invalid_factors_rejected_by_both_scalers(self):
        for bad in (0, 0.0, -0.1, 1.0001, 2, float("nan"), float("inf"), float("-inf"),
                    True, False, "0.5", None):
            for f in (lambda b: pa.scale_r(SYN, {"x"}, b),
                      lambda b: pa.scale_cg_r(SYN, b, 0.5),
                      lambda b: pa.scale_cg_r(SYN, 0.5, b),
                      lambda b: pa.validate_positive_fraction(b),
                      lambda b: pa.combo_id(b, 0.5)):
                with self.assertRaises(ValueError, msg=repr(bad)):
                    f(bad)

    def test_invalid_nets_rejected(self):
        with self.assertRaises(ValueError):
            pa.scale_r(SYN, set(), 0.5)
        with self.assertRaises(ValueError):
            pa.scale_r(SYN, {"nosuch"}, 0.5)

    def test_retained_r_reports_actual_card_values(self):
        out = pa.scale_cg_r(SYN, 0.5, 0.5)
        self.assertAlmostEqual(pa.retained_r_ohm(out)["x"], 15.0)
        self.assertAlmostEqual(pa.retained_r_ohm(out)["vss"], 2.5)
        self.assertAlmostEqual(pa.retained_ff(out, ["x"])["x"], 5.0)

    def test_plan_refuses_duplicates_unit_and_empty(self):
        for cells in ([(0.5, 0.5), (0.5, 0.5)], [(1.0, 1.0)], [], [(0.5, 0.0)],
                      [(0.0625, 1.0), (0.0624, 1.0)]):
            with self.assertRaises(ValueError, msg=repr(cells)):
                pa.combo_variants(SYN, cells)

    def test_grid_ids_and_request_count(self):
        plan = pa.combo_variants(SYN, pa.combo_cells())
        self.assertEqual([v["id"] for v in plan],
                         ["ctrl", "cgr-0750-1000", "cgr-0500-1000", "cgr-0250-1000",
                          "cgr-0750-0500", "cgr-0500-0500", "cgr-0250-0500", "sch"])
        self.assertIs(plan[0]["dut"], SYN)
        self.assertEqual(pa.count_requests(plan, pa.budget_points("two")), 23)

    def test_stage_rules(self):
        cells = [(0.2, 0.5), (0.15, 0.5)]
        with self.assertRaises(ValueError):          # refine needs controls_from
            pa.combo_stage_plan(SYN, cells, "refine", None)
        with self.assertRaises(ValueError):          # two axes
            pa.combo_stage_plan(SYN, [(0.2, 0.5), (0.15, 0.25)], "refine", "../s1")
        with self.assertRaises(ValueError):          # too many cells
            pa.combo_stage_plan(SYN, [(x / 10, 0.5) for x in range(1, 6)], "refine", "../s1")
        with self.assertRaises(ValueError):          # controls_from outside refine
            pa.combo_stage_plan(SYN, cells, "grid", "../s1")
        with self.assertRaises(ValueError):          # seven: exactly one candidate
            pa.combo_stage_plan(SYN, cells, "seven", None)
        plan = pa.combo_stage_plan(SYN, cells, "refine", "../s1")
        self.assertEqual([v["group"] for v in plan], ["scaled", "scaled"])
        self.assertEqual(pa.count_requests(plan, pa.budget_points("two")), 6)

    def test_request_budget_caps(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            with self.assertRaises(ValueError):
                pa.check_request_budget(root / "s1", "grid", 24)
            pa.check_request_budget(root / "s1", "grid", 23)
            for name, n in (("s1", 23), ("s2", 12)):
                (root / name).mkdir()
                (root / name / "stage.json").write_text(json.dumps({"requests_planned": n}))
            pa.check_request_budget(root / "s3", "seven", 29)
            with self.assertRaises(ValueError):
                pa.check_request_budget(root / "s3", "seven", 30)
            (root / "s0").mkdir()
            (root / "s0" / "stage.json").write_text(json.dumps({"requests_planned": 1}))
            with self.assertRaises(ValueError):
                pa.check_request_budget(root / "s3", "seven", 29)


class ComboCommitted(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = pa.load_extracted()

    def test_committed_dut_card_counts(self):
        p = pa.parse(self.text)
        self.assertEqual(len(p["cg"]), 20)
        self.assertEqual(sum(len(v) for v in p["legs"].values()), 114)
        self.assertEqual(len(p["cc"]), 60)

    def test_committed_dut_combined_scaling_touches_cg_and_legs_only(self):
        out = pa.scale_cg_r(self.text, 0.5, 0.5)
        a, b = self.text.splitlines(), out.splitlines()
        self.assertEqual(len(a), len(b))
        diff = [x for x, y in zip(a, b) if x != y]
        self.assertEqual(len(diff), 20 + 114)
        self.assertTrue(all(pa._CG_RE.match(l) or pa._LEG_RE.match(l) for l in diff))
        self.assertIn("Rvsubs_dctie vsubs 0 1e+12", out)
        q = pa.parse(out)
        self.assertEqual(q["cc"], pa.parse(self.text)["cc"])
        tot = sum(pa.retained_r_ohm(self.text).values())
        self.assertAlmostEqual(sum(pa.retained_r_ohm(out).values()), tot / 2, places=6)

    def test_unit_cell_is_the_control(self):
        self.assertIs(pa.scale_cg_r(self.text, 1.0, 1.0), self.text)
        plan = pa.combo_variants(self.text, pa.combo_cells())
        self.assertEqual(plan[0]["id"], "ctrl")
        self.assertEqual(plan[0]["dut"], self.text)


class ComboCommittedEvidence(unittest.TestCase):
    def test_verify_every_committed_combo_stage(self):
        stages = sorted((pa.HERE / "artifacts" / "combined-budget").glob("*/stage*/stage.json"))
        for st in stages:
            with contextlib.redirect_stdout(io.StringIO()) as out:
                rc = pa.main(["combo-verify", str(st.parent)])
            self.assertEqual(rc, 0, f"{st.parent}:\n{out.getvalue()}")
            man = json.loads(st.read_text())
            self.assertLessEqual(man["requests_planned"], pa.COMBO_STAGE_CAPS[man["kind"]])
        roots = {st.parent.parent for st in stages}
        for root in roots:
            total = sum(json.loads(s.read_text())["requests_planned"]
                        for s in root.glob("*/stage.json"))
            self.assertLessEqual(total, pa.COMBO_TOTAL_CAP, root)


class SharedPexMeasureHelpers(unittest.TestCase):
    """#491: the bench pin, deck hash and file hash are pex_measure's own."""

    def test_aliases(self):
        self.assertIs(pa.tb_consumed_sha256, pa.pm._tb_deck_sha256)
        self.assertIs(pa.file_sha, pa.pm._sha256)
        self.assertEqual(pa.TB_JSON_CONSUMED_SHA256, pa.pm.TB_JSON_DECK_SHA256)

    def test_malformed_tb_is_refused_not_hashed(self):
        for tb in ({}, {"options": "x", "analyses": [], "offset_probe": {"analyses": []}}):
            with self.subTest(tb=tb), self.assertRaises(SystemExit):
                pa.tb_consumed_sha256(tb)

    def test_check_bench_honours_a_patched_pin(self):
        pa.check_bench()
        with mock.patch.object(stage, "TB_JSON_CONSUMED_SHA256", "0" * 64):
            with self.assertRaises(SystemExit):
                pa.check_bench()

    def test_factor_validators_share_the_finite_real_check(self):
        for bad in (True, "1", float("nan"), float("inf"), -0.1, 1.5):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    pa.validate_fraction(bad)
                with self.assertRaises(ValueError):
                    pa.validate_positive_fraction(bad)
        self.assertEqual(pa.validate_fraction(0), 0.0)
        with self.assertRaises(ValueError):
            pa.validate_positive_fraction(0)


class FixedCornerRunLog(unittest.TestCase):
    """#491: `cmd_run` is the shared stage runner, so a failed #229 job's
    stderr reaches run-log.json as `job_errors`."""

    def test_job_errors_are_logged(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        fail = {"tag": "probe", "ok": False, "rc": 3, "stderr": "boom", "attempts": 1}
        args = argparse.Namespace(only=["ctrl"], corner=None, backend="batch", jobs=1,
                                  outdir=str(tmp))
        with mock.patch.object(stage, "submit", return_value=fail), \
                mock.patch.object(pa.pm, "_klt_identity", return_value={}), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(pa.cmd_run(args), 1)
        log = json.loads((tmp / "run-log-ctrl.json").read_text())
        self.assertEqual(log["failed_jobs"], [["ctrl", "probe"]])
        self.assertEqual(log["job_errors"], {"ctrl/probe": "boom"})
        self.assertFalse((tmp / "stage.json").exists())


if __name__ == "__main__":
    unittest.main()
