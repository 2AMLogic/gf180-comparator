"""Input common-mode override, staircase scale and the 10 kohm kickback bench
(issue #556). PDK-free: requests are generated from the committed sources and
the reports are synthetic."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from harness import testbench as htb  # noqa: E402
from harness.tests.klt_record_fixtures import (  # noqa: E402
    SIM, _bundle, _generate, _ingest, _link_env, _prov, _sha, kr, mk)

TRAN, REGEN, KICK = "comparator-offset-tran", "comparator-regeneration", "comparator-kickback-10k"
ONE_POINT = ("--corners", "tt", "--temps", "27", "--supply-v", "3.3")
A_V = 10.0


def _refusal(*args, **kw) -> str:
    with tempfile.TemporaryDirectory() as td:
        try:
            _generate(Path(td), *args, **kw)
        except SystemExit as e:
            return str(e.code)
    return ""


def _draw(work: Path, trip_v: float) -> dict:
    """Raw `.meas` values of a draw that trips at `trip_v` on the bundled staircase."""
    P = mk.stair_params(htb.load(SIM / TRAN).params, _bundle(work)["parameters"].get("operating_point") or {})
    v0, step, last = P["stair_v0_mv"] * 1e-3, P["stair_step_mv"] * 1e-3, P["stair_levels"] - 1
    levels = [v0 + k * step for k in range(int(last) + 1)]
    out = {"dn_start": float(trip_v < levels[0]), "dn_end": float(trip_v < levels[-1]), "ap_start": 2.0,
           "dd_start": A_V * (levels[0] - trip_v), "dd_end": A_V * (levels[-1] - trip_v)}
    k = next((k for k, v in enumerate(levels) if v > trip_v), None)
    out["t_trip"] = None if k in (0, None) else (4.0 + (k + 2) * 24.0 + 1.0) * 1e-9
    return out


def _write(work: Path, units: dict[str, dict], mc=True) -> None:
    b = _bundle(work)
    for n, r in b["requests"].items():
        req = json.loads((work / r["request"]).read_text())
        names = [m["name"] for m in req["measurements"]]
        corners = [{"corner_id": cid, "status": "error" if any(v.get(m) is None for m in names) else "pass",
                    "measurements": [{"name": m, "value": v.get(m)} for m in names]} for cid, v in units.items()]
        env = _link_env(work, b, r)
        if mc:
            env["monte_carlo"] = req["monte_carlo"]
        (work / f"report-{n}.json").write_text(json.dumps(
            {"corners": corners, "measurements": [{"name": m} for m in names], "environment": env,
             "provenance": _prov()}))


class OverrideRequests(unittest.TestCase):
    def test_absolute_and_rail_relative_values(self):
        self.assertEqual(mk.vcm_at("0.8", 2.97), 0.8)
        self.assertEqual([mk.vcm_at("vdd-0.4", v) for v in (2.97, 3.3, 3.63)], [2.57, 2.9, 3.23])
        for bad in ("vdd+0.1", "-0.3", "3.4", "vdd-4", "mid", "0.8V"):
            with self.assertRaises(SystemExit, msg=bad):
                mk.vcm_at(bad, 3.3)

    def test_only_dut_vcm_changes_in_the_body_and_the_bundle_states_it(self):
        with tempfile.TemporaryDirectory() as td:
            base = _generate(Path(td), bench=REGEN, work="base")
            moved = _generate(Path(td), "--vcm", "vdd-0.4", bench=REGEN, work="moved")
            for v, want in (("2.97", 2.57), ("3.30", 2.9), ("3.63", 3.23)):
                a, b = ((w / f"body-v{v}.spice").read_text().splitlines() for w in (base, moved))
                self.assertEqual([(x, y) for x, y in zip(a, b, strict=True) if x != y],
                                 [(".param dut_vcm=1.65", f".param dut_vcm={want}")])
            self.assertNotIn("operating_point", _bundle(base)["parameters"])
            self.assertEqual(_bundle(moved)["parameters"]["operating_point"],
                             {"vcm": "vdd-0.4", "binding_dut_vcm_v": 1.65,
                              "dut_vcm_v": {"2.97": 2.57, "3.30": 2.9, "3.63": 3.23}})
            # The DUT binding itself is never edited.
            self.assertEqual(_bundle(moved)["dut"], _bundle(base)["dut"])

    def test_nominal_values_are_no_override(self):
        with tempfile.TemporaryDirectory() as td:
            base = _generate(Path(td), bench=TRAN, work="base")
            same = _generate(Path(td), "--vcm", "1.65", "--stair-scale", "1", bench=TRAN, work="same")
            self.assertEqual(_sha(base / "body-v3.30.spice"), _sha(same / "body-v3.30.spice"))
            self.assertNotIn("operating_point", _bundle(same)["parameters"])

    def test_scale_widens_drive_and_levels_together(self):
        with tempfile.TemporaryDirectory() as td:
            body = (_generate(Path(td), "--stair-scale", "5", bench=TRAN) / "body-v3.30.spice").read_text()
        for line in (".param stair_scale=5.0", ".param stair_v0_mv=-25.2", ".param stair_step_mv=0.8"):
            self.assertIn(line, body.splitlines())
        fragment = (SIM / TRAN / "testbench/tb_offset_tran.spice").read_text()
        self.assertIn("Eap ap cm sd 0 {0.5*stair_scale}", fragment)
        self.assertIn("Ean an cm sd 0 {-0.5*stair_scale}", fragment)

    def test_other_benches_refuse_the_flags(self):
        self.assertIn("--vcm is defined for", _refusal("--vcm", "0.8"))
        self.assertIn("--stair-scale is defined for", _refusal("--stair-scale", "5", bench=REGEN))
        self.assertIn(">= 1", _refusal("--stair-scale", "0.5", bench=TRAN))


class OverrideIngest(unittest.TestCase):
    FLAGS = ("--vcm", "0.8", "--stair-scale", "5")

    def _run(self, td, trips_mv, *ingest, tamper=None):
        work = _generate(Path(td), *ONE_POINT, "--mc-n", str(len(trips_mv)), *self.FLAGS, bench=TRAN)
        if tamper:
            tamper(work)
        _write(work, {f"tt/27C/mc{i}": _draw(work, t * 1e-3) for i, t in enumerate(trips_mv)})
        with contextlib.redirect_stderr(io.StringIO()):
            return _ingest(Path(td), work, *ingest, bench=TRAN)

    def test_record_states_the_operating_point_and_uses_the_scaled_levels(self):
        with tempfile.TemporaryDirectory() as td:
            rc, rec, out = self._run(td, [-8.0, 8.0, -8.0, 8.0])
            self.assertEqual(rc, 0, out)
            self.assertEqual(rec["operating_point"]["dut_vcm_v"], {"3.30": 0.8})
            self.assertEqual(rec["operating_point"]["stair_scale"], 5.0)
            self.assertAlmostEqual(rec["derived"]["tt_27c_3.30v"]["sig_vos_tran_raw_mv"], 8.0, delta=0.41)
            md = next((Path(td) / "evidence" / TRAN / "records").glob("*.md")).read_text()
            self.assertIn("NOT the binding's 1.65 V", md)
            self.assertIn("--vcm 0.8 --stair-scale 5.0", md)
            self.assertIn("UNSCORED: this input common mode is not the ratified", md)
            self.assertNotIn("Score vs ratified bounds", md)

    def test_a_draw_beyond_the_staircase_leaves_no_sigma(self):
        """The surviving draws would give a passing 3-sigma; the point must not."""
        with tempfile.TemporaryDirectory() as td:
            work = _generate(Path(td), "--corners", "tt", "ff", "--temps", "27", "--supply-v", "3.3", "--mc-n", "4",
                             *self.FLAGS, bench=TRAN)
            trips = {"tt": [-1.0, 1.0, 40.0, -40.0], "ff": [-1.0, 1.0, -1.0, 1.0]}
            _write(work, {f"{p}/27C/mc{i}": _draw(work, t * 1e-3) for p, ts in trips.items()
                          for i, t in enumerate(ts)})
            with contextlib.redirect_stderr(io.StringIO()):
                rc, rec, out = _ingest(Path(td), work, bench=TRAN)
            self.assertEqual(rc, 1, out)
            self.assertEqual(sorted(rec["derived"]), ["ff_27c_3.30v"])
            self.assertEqual(rec["dropped_points"], {"tt_27c_3.30v": {
                "requested": 4, "usable": 2, "trip_below_range": 1, "trip_above_range": 1, "other": 0}})
            self.assertFalse(rec["reference"])
            self.assertTrue(any(p.startswith("INCOMPLETE_POPULATION: tt_27c_3.30v") for p in rec["problems"]))
            md = next((Path(td) / "evidence" / TRAN / "records").glob("*.md")).read_text()
            self.assertIn("1 of 2 requested points have no scorable result and count as not passing", md)

    def test_pack_vos_is_refused_for_a_request_set_without_it(self):
        with tempfile.TemporaryDirectory() as td:
            rc, rec, _ = self._run(td, [-1.0, 1.0], "--pack-vos")
            self.assertIn("BAD_ARGUMENT: --pack-vos", str(rc))
            self.assertIsNone(rec)

    def test_flags_that_contradict_the_bundle_are_refused(self):
        with tempfile.TemporaryDirectory() as td:
            rc, rec, _ = self._run(td, [-1.0, 1.0], "--vcm", "0.9")
        self.assertTrue(str(rc).startswith("OVERRIDE_MISMATCH"), rc)
        self.assertIsNone(rec)

    def test_a_bundle_that_misstates_the_simulated_common_mode_is_refused(self):
        def restate(work):
            b = _bundle(work)
            b["parameters"]["operating_point"]["dut_vcm_v"]["3.30"] = 1.2
            (work / mk.BUNDLE_NAME).write_text(json.dumps(b))
        with tempfile.TemporaryDirectory() as td:
            rc, rec, _ = self._run(td, [-1.0, 1.0], tamper=restate)
        self.assertTrue(str(rc).startswith("SOURCE_BUNDLE_INCONSISTENT"), rc)
        self.assertIsNone(rec)


class Kickback10k(unittest.TestCase):
    @staticmethod
    def _raw(**over) -> dict:
        raw = {}
        for inst, err, peak in (("a", -6e-9, 13e-3), ("b", -12e-6, 0.5e-3)):
            for node, k in (("p", 1.0), ("n", 1.1), ("d", 0.01)):
                raw.update({f"e{inst}{node}_10": err * k, f"e{inst}{node}_11": err * k,
                            f"e{inst}{node}_mx": peak * k / 2, f"e{inst}{node}_mn": -peak * k})
            raw[f"dn{inst}_end"] = 1.0
        return {**raw, **over}

    def _run(self, td, **over):
        work = _generate(Path(td), *ONE_POINT, bench=KICK)
        _write(work, {"tt/27C": self._raw(**over)}, mc=False)
        with contextlib.redirect_stderr(io.StringIO()):
            return _ingest(Path(td), work, bench=KICK)

    def test_reports_settled_error_and_cycle_peak_unscored(self):
        with tempfile.TemporaryDirectory() as td:
            rc, rec, out = self._run(td)
            self.assertEqual(rc, 0, out)
            d = rec["derived"]["tt_27c_3.30v"]
            self.assertAlmostEqual(d["err_p_5p_nv"], -12000.0)
            self.assertAlmostEqual(d["err_n_5p_nv"], -13200.0)
            self.assertAlmostEqual(d["err_d_5p_nv"], -120.0)
            self.assertAlmostEqual(d["pk_d_100f_mv"], 0.13)  # the larger of |max| and |min|
            self.assertIs(rec["scored"], False)
            self.assertNotIn("spec_row", rec)
            self.assertEqual(rec["decision_correctness"]["status"], "pass")

    def test_an_unsettled_corner_is_not_reported_as_settled(self):
        with tempfile.TemporaryDirectory() as td:
            rc, rec, _ = self._run(td, ebp_10=-12.1e-6)  # moved 100 nV in the last cycle
        self.assertTrue(str(rc).startswith("EMPTY_RESULT"), rc)
        self.assertIsNone(rec)

    def test_sample_instants_match_the_strobe(self):
        """8 MHz, 50 % duty; every read is 100 ps before rising edge 10 or 11."""
        deck = (SIM / KICK / "testbench/tb_kickback_10k.spice").read_text()
        self.assertIn("pulse(0 {vdd_val} 62.5n 100p 100p 62.4n 125n)", deck)
        cards = [c for c in htb.load(SIM / KICK).analyses if c.startswith("meas")]
        t10, t11 = (f"{62.5 + 125 * k - 0.1:g}n" for k in (10, 11))
        for c in cards:
            if " find v(e" in c:
                self.assertIn(f"at={t10 if '_10 ' in c else t11}", c)
            elif " v(e" in c:
                self.assertTrue(c.endswith(f"from={t10} to={t11}"), c)

    def test_ratified_kickback_bench_is_a_different_bench(self):
        self.assertNotIn(KICK, kr.SPEC)
        self.assertEqual(kr.SPEC["comparator-kickback"][1:4], ("kick_1k_peak_mv", 5.0, 2.0))


if __name__ == "__main__":
    unittest.main()
