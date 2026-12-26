"""PDK-free tests for the evidence-minting path (issue #142).

``sim/tools/klt_record.py`` turns raw per-leg ``klt sim`` values into the
derived quantities scored against the ratified bounds, and ``mk_klt_request.py``
builds the requests it consumes. Every record they mint is append-only, so a
silent arithmetic slip (population vs sample sigma, a sign flip in
``voa = -dv0/gain``) cannot be corrected later, only superseded. These tests
use synthetic inputs and the committed ``tb.json`` files only: no ``klt``, no
ngspice, no PDK, no network, and ``subprocess.Popen`` is mocked.
"""

from __future__ import annotations

import dataclasses
import hashlib
import io
import json
import math
import os
import statistics
import subprocess
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stdout
from datetime import datetime
from pathlib import Path
from unittest import mock

SIM = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SIM / "tools"))

import cm_tolerance_probe as tp  # noqa: E402
import klt_record as kr  # noqa: E402
import klt_summary as ks  # noqa: E402
import mk_klt_request as mk  # noqa: E402
from harness import report as hr  # noqa: E402
from harness import testbench as htb  # noqa: E402
from harness import toolchain as htc  # noqa: E402
from harness.tests.klt_record_fixtures import (  # noqa: E402
    BENCH, INGEST, ORIGIN, PDK_REV, REPO, _bundle, _committed_blob, _generate, _ingest,
    _link_env, _prov, _sha)


def _report(*corners: tuple[str, str, dict]) -> dict:
    """(corner_id, status, {name: value}) -> a minimal klt sim report."""
    return {"corners": [
        {"corner_id": cid, "status": st,
         "measurements": [{"name": k, "value": v} for k, v in m.items()]}
        for cid, st, m in corners
    ]}


class CornerIdCollect(unittest.TestCase):
    def test_corner_id_plain_and_mc(self):
        self.assertEqual(kr.corner_id("tt/27C", 3.3), ("tt_27c_3.30v", ""))
        self.assertEqual(kr.corner_id("ss/-40C/mc7", 2.97), ("ss_-40c_2.97v", "mc7"))
        self.assertEqual(kr.corner_id("ff/125C", 3.63)[0], "ff_125c_3.63v")

    def test_failed_leg_surfaces_in_problems(self):
        leg = ({"tt_27c_3.30v": {"": {"onoise_total": 1e-3, "inoise_total": 1e-5, "av_dc": 10.0}}},
               [("ss/125C", "timeout")])
        _, problems = kr.derive("comparator-preamp-noise", None, {"noise": leg, "ac": leg})
        self.assertEqual(len(problems), 2)
        self.assertTrue(all("ss/125C -> timeout" in p for p in problems))


class DeriveOffsetMc(unittest.TestCase):
    CID = "tt_27c_3.30v"

    def _derive(self, draws):
        smp = {f"mc{i}": {"dv0": a, "dv1": b} for i, (a, b) in enumerate(draws)}
        return kr.derive("comparator-offset-mc", None, {"main": ({self.CID: smp}, [])})

    def test_population_sigma_3sigma_mean_and_gain(self):
        # gain = (dv1-dv0)/2mV per draw; voa = -dv0/gain.
        draws = [(-2e-3, 8e-3), (1e-3, 11e-3), (3e-3, 9e-3), (-1e-3, 5e-3)]
        res, problems = self._derive(draws)
        self.assertEqual(problems, [])
        gains = [(b - a) / 2e-3 for a, b in draws]
        voa = [-a / g for (a, _), g in zip(draws, gains)]
        d = res[self.CID]
        self.assertEqual(d["n_samples"], 4)
        self.assertAlmostEqual(d["sig_vos_mv"], statistics.pstdev(voa) * 1e3, places=12)
        self.assertAlmostEqual(d["vos_3sig_mv"], 3 * d["sig_vos_mv"], places=12)
        self.assertAlmostEqual(d["mean_vos_uv"], statistics.fmean(voa) * 1e6, places=9)
        self.assertAlmostEqual(d["av_mean"], statistics.fmean(gains), places=9)
        self.assertAlmostEqual(
            d["av_sigma_pct"], statistics.pstdev(gains) / statistics.fmean(gains) * 100, places=9)
        # Population, not sample: the two differ by sqrt(n/(n-1)) for n = 4.
        self.assertNotAlmostEqual(d["sig_vos_mv"], statistics.stdev(voa) * 1e3, places=6)
        self.assertAlmostEqual(
            d["sig_vos_mv"] * math.sqrt(4 / 3), statistics.stdev(voa) * 1e3, places=9)

    def test_known_two_point_sigma_and_sign(self):
        # Gain 10 for both draws; dv0 = -+1 mV -> voa = +-0.1 mV, pop sigma = 0.1 mV.
        res, _ = self._derive([(-1e-3, 19e-3), (1e-3, 21e-3)])
        d = res[self.CID]
        self.assertAlmostEqual(d["sig_vos_mv"], 0.1, places=9)
        self.assertAlmostEqual(d["vos_3sig_mv"], 0.3, places=9)
        self.assertAlmostEqual(d["mean_vos_uv"], 0.0, places=9)
        self.assertAlmostEqual(d["av_mean"], 10.0, places=9)
        self.assertAlmostEqual(d["av_sigma_pct"], 0.0, places=9)
        # Sign of voa = -dv0/gain: a single positive dv0 gives a negative offset.
        res, _ = self._derive([(1e-3, 21e-3)])
        self.assertAlmostEqual(res[self.CID]["mean_vos_uv"], -100.0, places=9)

    def test_only_corners_present_in_every_leg(self):
        smp = {"mc0": {"dv0": 0.0, "dv1": 2e-3}}
        res, _ = kr.derive("comparator-offset-mc", None,
                           {"main": ({"a": smp, "b": smp}, [])})
        self.assertEqual(sorted(res), ["a", "b"])


class DeriveOffsetTran(unittest.TestCase):
    """Whole-comparator transient-MC derivation (issue #157)."""

    CID = "tt_27c_3.30v"
    A = 20.0       # synthetic preamp gain
    VDROP = 1.2    # synthetic load drop, V

    def setUp(self):
        self.tb = htb.load(SIM / "comparator-offset-tran")
        P = self.tb.params
        self.t0, self.T = P["stair_t0_ns"] * 1e-9, P["stair_period_ns"] * 1e-9
        self.step = P["stair_step_mv"] * 1e-3
        self.v0 = P["stair_v0_mv"] * 1e-3

    def _draw(self, k, pre, phase_ns=1.0, cycle=None, dn_end=1.0):
        """One draw whose first 1-decision is staircase level k, preamp offset `pre`."""
        c = (k + int(self.tb.params["stair_lead_cycles"])) if cycle is None else cycle
        ve = -self.v0
        return {
            "t_trip": self.t0 + c * self.T + phase_ns * 1e-9,
            "dn_start": 0.0, "dn_end": dn_end,
            "dd_start": self.A * (self.v0 - pre), "dd_end": self.A * (ve - pre),
            "ap_start": 3.3 - self.VDROP,
        }

    guarded = False  # arithmetic tests use tiny synthetic populations: manifest floors off

    def _derive(self, draws):
        smp = {f"mc{i}": d for i, d in enumerate(draws)}
        tb = self.tb if self.guarded else dataclasses.replace(self.tb, checks={})
        return kr.derive("comparator-offset-tran", tb, {"main": ({self.CID: smp}, [])})

    def test_trip_midpoint_preamp_offset_and_latch_difference(self):
        # level k=32 -> V = -5.04 + 0.16*32 = 0.08 mV; trip estimate = V - step/2 = 0.00 mV.
        # preamp offset 0.3 mV -> latch contribution = 0.0 - 0.3 = -0.3 mV.
        res, problems = self._derive([self._draw(32, 0.3e-3), self._draw(32, 0.3e-3)])
        self.assertEqual(problems, [])
        d = res[self.CID]
        self.assertAlmostEqual(d["mean_vos_tran_uv"], 0.0, places=6)
        self.assertAlmostEqual(d["mean_vos_pre_uv"], 300.0, places=6)
        self.assertAlmostEqual(d["mean_latch_uv"], -300.0, places=6)
        self.assertAlmostEqual(d["av_mean"], self.A, places=9)
        self.assertEqual(d["n_samples"], 2)

    def test_quantisation_variance_removed_in_quadrature(self):
        # Two adjacent levels: raw population sigma = step/2; the correction
        # subtracts step^2/12 from sigma^2.
        res, _ = self._derive([self._draw(30, 0.0), self._draw(31, 0.0)])
        d = res[self.CID]
        raw = self.step / 2
        self.assertAlmostEqual(d["sig_vos_tran_raw_mv"], raw * 1e3, places=9)
        want = math.sqrt(raw ** 2 - self.step ** 2 / 12) * 1e3
        self.assertAlmostEqual(d["sig_vos_tran_mv"], want, places=9)
        self.assertAlmostEqual(d["vos_3sig_tran_mv"], 3 * want, places=9)

    def test_rload_budget_scales_with_measured_drop_over_gain_and_adds_in_quadrature(self):
        res, _ = self._derive([self._draw(30, 0.0), self._draw(31, 0.0)])
        d = res[self.CID]
        P = self.tb.params
        rel = P["rmis_a_r_um"] / math.sqrt(P["rmis_w_um"] * P["rmis_l_um"])  # pair sigma(dR/R)
        self.assertAlmostEqual(d["vdrop_over_av_mv"], self.VDROP / self.A * 1e3, places=9)
        self.assertAlmostEqual(d["sig_rload_mv"], self.VDROP / self.A * rel * 1e3, places=9)
        self.assertAlmostEqual(d["sig_rload_cons_mv"], d["sig_rload_mv"] * P["rmis_conservative_factor"], places=9)
        self.assertAlmostEqual(d["sig_vos_total_mv"], math.hypot(d["sig_vos_tran_mv"], d["sig_rload_mv"]), places=9)
        self.assertAlmostEqual(
            d["vos_3sig_total_cons_mv"], 3 * math.hypot(d["sig_vos_tran_mv"], d["sig_rload_cons_mv"]), places=9)
        self.assertGreater(d["vos_3sig_total_cons_mv"], d["vos_3sig_total_mv"])

    def test_malformed_draws_are_named_problems_not_data(self):
        for draw, code in (
            (self._draw(0, 0.0), "TRIP_OUT_OF_RANGE"),                  # flipped at the lowest level
            (self._draw(10, 0.0, phase_ns=20.0), "LATE_FLIP"),          # crossed after the high phase
            (self._draw(10, 0.0, dn_end=0.2), "BAD_ENDPOINT_DECISION"),  # never settled high
        ):
            res, problems = self._derive([self._draw(10, 0.0), draw])
            self.assertEqual(res, {}, code)  # the whole PVT point is dropped
            self.assertTrue(any(p.startswith(code) for p in problems), (code, problems))

    def test_nonfinite_ingredient_is_named_problem_not_a_crash(self):
        nan = self._draw(10, 0.0)
        nan["t_trip"] = float("nan")
        res, problems = self._derive([self._draw(10, 0.0), nan])
        self.assertEqual(res, {})
        self.assertTrue(any(p.startswith("NONFINITE_INGREDIENT") for p in problems), problems)

    def test_committed_measure_names_and_scored_key(self):
        res, _ = self._derive([self._draw(30, 0.0), self._draw(31, 0.0)])
        self.assertEqual(set(res[self.CID]), set(self.tb.measure))
        self.assertIn(kr.SPEC["comparator-offset-tran"][1], self.tb.measure)
        self.assertEqual(kr.SPEC["comparator-offset-tran"][2:4], (15.0, 8.0))  # ratified bounds untouched


class OffsetTranMismatchGuard(unittest.TestCase):
    """Manifest `checks` floors are enforced on the klt ingest path (issue #309)."""

    RECORD = SIM / "comparator-offset-tran/records/20261010-021500046481-d84e59d.json"

    def setUp(self):
        self.helper = DeriveOffsetTran("test_trip_midpoint_preamp_offset_and_latch_difference")
        self.helper.setUp()
        self.helper.guarded = True

    def test_manifests_carry_the_floors(self):
        tb = htb.load(SIM / "comparator-offset-tran")
        self.assertEqual({k: v["min"] for k, v in tb.checks.items()},
                         {"sig_vos_tran_raw_mv": 0.1, "sig_vos_tran_mv": 0.1, "sig_vos_pre_mv": 0.05})
        fb = htb.load(SIM / "comparator-offset-tran-extracted-feasibility")
        self.assertEqual({k: v["min"] for k, v in fb.checks.items()},
                         {"sig_trip_raw_mv": 0.1, "sig_trip_mv": 0.1})
        for t in (tb, fb):
            for spec in t.checks.values():
                self.assertIn("not a spec bound", spec["description"])
                self.assertNotIn("max", spec)

    def test_single_bin_collapse_fails_guard(self):
        h = self.helper
        res, problems = h._derive([h._draw(32, 0.0) for _ in range(20)])
        self.assertEqual(res, {})
        self.assertTrue(any(p.startswith("GUARD_FAILED") and "sig_vos_tran_raw_mv" in p for p in problems), problems)
        self.assertTrue(any("sig_vos_pre_mv" in p for p in problems), problems)

    def test_two_bin_collapse_fails_guard(self):
        h = self.helper
        res, problems = h._derive([h._draw(k, 0.0) for k in (31, 32) * 10])
        self.assertEqual(res, {})
        self.assertTrue(any(p.startswith("GUARD_FAILED") and "sig_vos_tran_mv" in p for p in problems), problems)

    def test_real_spread_passes_guard(self):
        h = self.helper
        draws = [h._draw(32 + d, d * 0.2e-3) for d in range(-6, 7) for _ in range(3)]
        res, problems = h._derive(draws)
        self.assertEqual(problems, [])
        self.assertIn(h.CID, res)

    def test_committed_45_point_record_passes_guard_unmodified(self):
        doc = json.loads(self.RECORD.read_text())
        tb = htb.load(SIM / "comparator-offset-tran")
        self.assertEqual(len(doc["derived"]), 45)
        for cid, d in doc["derived"].items():
            self.assertEqual(hr.scalar_bound_failures(tb.checks, d), [], cid)

    def test_helper_semantics(self):
        checks = {"a": {"min": 1.0}, "b": {"max": 2.0}, "c": {"max_spread_pct": 1}}
        self.assertEqual(hr.scalar_bound_failures(checks, {"a": 1.0, "b": 2.0}), [])
        self.assertEqual(len(hr.scalar_bound_failures(checks, {"a": 0.5, "b": 3.0})), 2)
        self.assertEqual(len(hr.scalar_bound_failures(checks, {"a": float("nan")})), 2)


class DeriveOtherBenches(unittest.TestCase):
    def test_noise_referral(self):
        legs = {"noise": ({"c": {"": {"onoise_total": 2e-3, "inoise_total": 5e-6}}}, []),
                "ac": ({"c": {"": {"av_dc": 4.0}}}, [])}
        res, problems = kr.derive("comparator-preamp-noise", None, legs)
        self.assertEqual(problems, [])
        d = res["c"]
        self.assertAlmostEqual(d["vn_in_uv"], 2e-3 / 4.0 * 1e6)  # onoise / av_dc
        self.assertAlmostEqual(d["onoise_uv"], 2e3)
        self.assertAlmostEqual(d["inoise_band_uv"], 5.0)
        self.assertEqual(d["av_dc"], 4.0)

    def test_measure_eval_with_math_env_and_caret(self):
        tb = types.SimpleNamespace(measure={
            "td_ns": "td_a*1e9", "tau": "(td_c-td_b)/ln(10)", "p": "x^2 + sqrt(4)",
            "i_ua": "abs(i_stat)*1e6"})
        raw = {"c": {"": {"td_a": 1.2e-9, "td_b": 1.0, "td_c": 11.0, "x": 3.0, "i_stat": -2e-6}}}
        res, _ = kr.derive("comparator-regeneration", tb, {"main": (raw, [])})
        d = res["c"]
        self.assertAlmostEqual(d["td_ns"], 1.2)
        self.assertAlmostEqual(d["tau"], 10 / math.log(10))
        self.assertAlmostEqual(d["p"], 11.0)  # ^ -> **
        self.assertAlmostEqual(d["i_ua"], 2.0)

    def test_eval_is_sandboxed(self):
        tb = types.SimpleNamespace(measure={"bad": "__import__('os')"})
        with self.assertRaises(NameError):
            kr.derive("comparator-kickback", tb, {"main": ({"c": {"": {}}}, [])})

    def test_committed_tb_measure_evaluates(self):
        # The committed regeneration/kickback tb.json expressions evaluate on
        # synthetic ingredients (catches an expression/ingredient rename).
        for bench in ("comparator-regeneration", "comparator-kickback"):
            tb = htb.load(SIM / bench)
            names = set()
            for expr in tb.measure.values():
                names |= {t for t in __import__("re").findall(r"[A-Za-z_]\w*", expr)
                          if t not in kr.MATH}
            raw = {"c": {"": {n: 2.0 + i for i, n in enumerate(sorted(names))}}}  # distinct: no x/0
            # each reverse rung needs its HIGH-then-LOW proof to be derived
            for rung in ("dra", "drb", "drc"):
                if f"{rung}_first" in names:
                    raw["c"][""].update({f"{rung}_first": 1.0, f"{rung}_end": 0.0})
            res, _ = kr.derive(bench, tb, {"main": (raw, [])})
            self.assertEqual(set(res["c"]), set(tb.measure), bench)

    def test_power_uw(self):
        self.assertAlmostEqual(
            kr.power_uw("comparator-regeneration", "tt_27c_3.30v", {"i_static_ua": 100.0}), 330.0)
        self.assertIsNone(kr.power_uw("comparator-kickback", "tt_27c_3.30v", {"i_static_ua": 1.0}))


class DispatchGuard(unittest.TestCase):
    def _run(self, backend):
        env = {k: v for k, v in os.environ.items() if k != "KLT_SIM_BACKEND"}
        if backend is not None:
            env["KLT_SIM_BACKEND"] = backend
        with tempfile.TemporaryDirectory() as td, \
                mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(kr.subprocess, "Popen") as popen:
            try:
                kr.dispatch(Path(td), ["main-v3.30"])
            except SystemExit as e:
                return popen, e
            return popen, None

    def test_refuses_unset_local_and_other(self):
        for backend in (None, "", "local", "BATCH"):
            popen, exc = self._run(backend)
            self.assertIsNotNone(exc, backend)
            self.assertIn("refusing", str(exc.code))
            popen.assert_not_called()

    def test_batch_and_remote_submit(self):
        for backend in ("batch", "remote"):
            with tempfile.TemporaryDirectory() as td:
                work = Path(td)

                def fake(cmd, stdout, stderr):
                    stdout.write("{}")  # Popen truncated the report; klt wrote JSON
                    stdout.flush()
                    pr = mock.Mock()
                    pr.wait.return_value = 0
                    return pr

                env = dict(os.environ, KLT_SIM_BACKEND=backend)
                with mock.patch.dict(os.environ, env, clear=True), \
                        mock.patch.object(kr.subprocess, "Popen", side_effect=fake) as popen, \
                        redirect_stdout(io.StringIO()):
                    kr.dispatch(work, ["main-v3.30"])
                popen.assert_called_once()
                self.assertEqual(popen.call_args.args[0][:2], ["klt", "sim"])
                # The backend is passed EXPLICITLY (issue #374): `klt sim`
                # keeps single-unit requests local on its own policy unless
                # the flag overrides it, and the extracted flow's main
                # requests are single-unit by design.
                argv = popen.call_args.args[0]
                self.assertEqual(argv[argv.index("--backend") + 1], backend)


class MkKltRequest(unittest.TestCase):
    def _mk(self, bench, *extra):
        with tempfile.TemporaryDirectory() as td:
            design = Path(td) / "design.ngspice"
            design.write_text("* fake PDK design include\n")
            fake_pdk = types.SimpleNamespace(design_include=design)
            argv = ["mk_klt_request.py", bench, str(Path(td) / "out"), *extra]
            with mock.patch.object(sys, "argv", argv), \
                    mock.patch.object(mk.hpdk, "find_pdk", return_value=fake_pdk), \
                    redirect_stdout(io.StringIO()):
                rc = mk.main()
            out = Path(td) / "out"
            reqs = {p.name: json.loads(p.read_text()) for p in out.glob("request-*.json")}
            bodies = {p.name: p.read_text() for p in out.glob("body-*.spice")}
            return rc, reqs, bodies

    def test_offset_mc_seed_and_n_plumbed(self):
        tb = htb.load(SIM / "comparator-offset-mc")
        rc, reqs, bodies = self._mk("comparator-offset-mc", "--mc-n", "7")
        self.assertEqual(rc, 0)
        # One request (and body) per supply point, leg `main`.
        self.assertEqual(len(reqs), 3)
        self.assertEqual(len(bodies), 3)
        self.assertEqual(sorted(reqs), [f"request-main-v{v}.json" for v in ("2.97", "3.30", "3.63")])
        for req in reqs.values():
            self.assertEqual(req["monte_carlo"], {"n": 7, "seed": mk.OFFSET_MC_SEED, "vary": "mismatch"})
            self.assertEqual(req["analysis"], {"kind": "dc", "args": "vd 0 2m 2m"})
            self.assertEqual([m["name"] for m in req["measurements"]], ["dv0", "dv1"])
            self.assertEqual(req["engine"], "ngspice")
            self.assertEqual(req["corners"]["temperature_c"], [float(t) for t in tb.temperatures_c])
            self.assertEqual([c["name"] for c in req["corners"]["process"]],
                             [c.name for c in mk.hc.resolve_corners(list(tb.corners))])
        self.assertIn(".param vdd_val=3.3", bodies["body-v3.30.spice"])
        self.assertIn(".param vdd_val=2.97", bodies["body-v2.97.spice"])

    def test_mc_n_default(self):
        _, reqs, _ = self._mk("comparator-offset-mc")
        self.assertEqual(next(iter(reqs.values()))["monte_carlo"]["n"], mk.OFFSET_MC_N)

    def test_tran_bench_reads_tb_json(self):
        tb = htb.load(SIM / "comparator-regeneration")
        _, reqs, _ = self._mk("comparator-regeneration")
        self.assertEqual(len(reqs), 3)
        kind, args = tb.analyses[0].split(None, 1)
        for req in reqs.values():
            self.assertNotIn("monte_carlo", req)
            self.assertEqual(req["analysis"], {"kind": kind, "args": args})
            # Forward cards + the supplemental reverse-ladder cards (issue
            # #158): the fleet request measures everything the deck measures.
            self.assertEqual(len(req["measurements"]),
                             len(tb.analyses) - 1 + len(tb.reverse_ladder["analyses"]))
            self.assertTrue(all(m["spice"].startswith(".meas tran ") for m in req["measurements"]))

    def test_offset_tran_is_tran_monte_carlo_on_the_full_grid(self):
        tb = htb.load(SIM / "comparator-offset-tran")
        rc, reqs, bodies = self._mk("comparator-offset-tran", "--mc-n", "5")
        self.assertEqual(rc, 0)
        # Full 45-point grid (issue #200): 3 supply requests x 5 corners x 3 temps.
        self.assertEqual(sorted(reqs), [f"request-main-v{v}.json" for v in ("2.97", "3.30", "3.63")])
        req = reqs["request-main-v3.30.json"]
        for r in reqs.values():
            self.assertEqual(r["corners"], req["corners"])
        self.assertEqual(req["monte_carlo"], {"n": 5, "seed": mk.OFFSET_MC_SEED, "vary": "mismatch"})
        self.assertEqual(req["analysis"]["kind"], "tran")
        self.assertEqual([c["name"] for c in req["corners"]["process"]], ["tt", "ss", "ff", "fs", "sf"])
        self.assertEqual(req["corners"]["temperature_c"], [-40.0, 27.0, 125.0])
        self.assertEqual(len(req["measurements"]), len(tb.analyses) - 1)
        self.assertTrue(all(m["spice"].startswith(".meas tran ") for m in req["measurements"]))
        self.assertEqual(req["batch"]["capacity_wait_s"], mk.BATCH_CAPACITY_WAIT_S)
        # One OpenMP thread per unit (issue #157): the `.control` block sits
        # AFTER both includes so it precedes klt's own `.control ... tran`.
        lines = bodies["body-v3.30.spice"].splitlines()
        i = lines.index(".control")
        self.assertEqual(lines[i:i + 3], mk.SINGLE_THREAD_CONTROL)
        self.assertTrue(lines[i - 1].startswith(".include") and "tb_offset_tran" in lines[i - 1])

    def test_single_thread_pin_scoped_to_offset_tran(self):
        # Other benches' bodies (and so their existing records' bundles) are unchanged.
        for bench in ("comparator-offset-mc", "comparator-regeneration"):
            _, _, bodies = self._mk(bench, "--mc-n", "2")
            for body in bodies.values():
                self.assertNotIn(".control", body)
                self.assertNotIn("num_threads", body)

    # -- preamp-noise fleet legs (issue #355) -------------------------------
    # The bench was refused outright until 2026-11-14 on a stale rationale
    # ("the fleet runner's klt (0.5.0) has no `noise` analysis / `.meas
    # noise`"); a 2026-11-05 batch report records runner klt 0.9.0 executing
    # exactly this analysis + measurement form. These cases pin the request
    # shape -- above all the measurement NAMES `klt_record.derive` indexes --
    # so a regression is caught here instead of by 45 empty fleet corners.

    def test_noise_bench_legs_requested(self):
        tb = htb.load(SIM / "comparator-preamp-noise")
        rc, reqs, bodies = self._mk("comparator-preamp-noise")
        self.assertEqual(rc, 0)
        # Two legs x three supply points; one body netlist per supply point.
        self.assertEqual(sorted(reqs), [f"request-{leg}-v{v}.json"
                                        for leg in ("ac", "noise")
                                        for v in ("2.97", "3.30", "3.63")])
        self.assertEqual(len(bodies), 3)
        self.assertEqual(sorted(reqs), sorted(f"request-{n}.json" for n in (
            f"{leg}-v{v:.2f}" for leg in kr.LEGS["comparator-preamp-noise"]
            for v in mk.hc.supply_points(tb.nominal_supply_v, tb.supply_tolerance))))
        for name, req in reqs.items():
            self.assertNotIn("monte_carlo", req)
            self.assertEqual(req["corners"]["temperature_c"],
                             [float(t) for t in tb.temperatures_c])
            self.assertEqual([c["name"] for c in req["corners"]["process"]],
                             [c.name for c in mk.hc.resolve_corners(list(tb.corners))])
            # 5 process corners x 3 temperatures = 15 units per request,
            # 45 per leg over the three supply points.
            self.assertEqual(len(req["corners"]["process"]) * len(req["corners"]["temperature_c"]), 15)
        # The analyses are the BENCH MANIFEST's own cards, not strings copied
        # from another campaign's PEX deck (which probes `v(xdut.aop,...)`).
        for v in ("2.97", "3.30", "3.63"):
            self.assertEqual(reqs[f"request-noise-v{v}.json"]["analysis"],
                             {"kind": "noise", "args": "v(aop,aon) vd dec 20 1 1e9"})
            self.assertEqual(reqs[f"request-ac-v{v}.json"]["analysis"],
                             {"kind": "ac", "args": "dec 20 1 1e9"})
        self.assertEqual(reqs["request-noise-v3.30.json"]["analysis"]["args"],
                         tb.analyses[mk.NOISE_LEG_ANALYSIS["noise"]].split(None, 1)[1])
        self.assertEqual(reqs["request-ac-v3.30.json"]["analysis"]["args"],
                         tb.analyses[mk.NOISE_LEG_ANALYSIS["ac"]].split(None, 1)[1])

    def test_noise_bench_measurement_names_match_ingest(self):
        """The leg/measurement names are the contract `kr.derive` indexes."""
        _, reqs, _ = self._mk("comparator-preamp-noise")
        for v in ("2.97", "3.30", "3.63"):
            self.assertEqual([m["name"] for m in reqs[f"request-noise-v{v}.json"]["measurements"]],
                             ["onoise_total", "inoise_total"])
            self.assertEqual([m["name"] for m in reqs[f"request-ac-v{v}.json"]["measurements"]],
                             ["av_dc"])
        # Feed `derive` exactly the names the requests ask for: it must
        # produce the four quantities this executor computes, no problems.
        legs = {"noise": {"tt_27c_3.30v": {"": {"onoise_total": 1.8394146366e-3,
                                               "inoise_total": 4.1468391002e-4}}},
                "ac": {"tt_27c_3.30v": {"": {"av_dc": 18.493554794}}}}
        res, problems = kr.derive("comparator-preamp-noise", None,
                                  {k: (v, []) for k, v in legs.items()})
        self.assertEqual(problems, [])
        self.assertEqual(sorted(res["tt_27c_3.30v"]),
                         ["av_dc", "inoise_band_uv", "onoise_uv", "vn_in_uv"])
        self.assertAlmostEqual(res["tt_27c_3.30v"]["vn_in_uv"], 99.462469874, places=6)

    def test_noise_bench_measurements_are_expr_form(self):
        """`onoise_total`/`inoise_total` have no `.meas noise` target in
        ngspice and `av_dc` is a vector reduction, so every entry is `expr`
        and none is a `.meas` card."""
        _, reqs, _ = self._mk("comparator-preamp-noise")
        tb = htb.load(SIM / "comparator-preamp-noise")
        for name, req in reqs.items():
            for m in req["measurements"]:
                self.assertIn("expr", m, name)
                self.assertNotIn("spice", m, name)
        self.assertEqual([m["expr"] for m in reqs["request-noise-v3.30.json"]["measurements"]],
                         ["onoise_total", "inoise_total"])
        # The gain expression is the manifest's own `measure.av_dc`.
        self.assertEqual(reqs["request-ac-v3.30.json"]["measurements"][0]["expr"],
                         tb.measure["av_dc"])

    def test_noise_bench_enforces_runner_version(self):
        """An `expr`-dependent request must be refused BEFORE simulating, so
        a runner skew cannot be discovered after 45 corners have run."""
        _, reqs, _ = self._mk("comparator-preamp-noise")
        for name, req in reqs.items():
            self.assertEqual(req["batch"]["runner_version_check"], "enforce", name)
            self.assertEqual(req["batch"]["capacity_wait_s"], mk.BATCH_CAPACITY_WAIT_S, name)
        self.assertIn("comparator-preamp-noise", mk.EXPR_MEASUREMENT_BENCHES)
        # Benches measured with plain `.meas` cards run on any runner.
        for bench in ("comparator-regeneration", "comparator-offset-mc"):
            _, other, _ = self._mk(bench, "--mc-n", "2")
            for req in other.values():
                self.assertEqual(req["batch"]["runner_version_check"], "warn")

    def test_noise_bench_asserts_manifest_analysis_order(self):
        """A manifest edit that reorders `analyses` fails at request time,
        instead of silently requesting the wrong analysis for 45 corners."""
        tb = htb.load(SIM / "comparator-preamp-noise")
        shuffled = types.SimpleNamespace(
            name=tb.name, measure=tb.measure,
            analyses=["op", "ac dec 20 1 1e9", tb.analyses[2], tb.analyses[1]])
        with self.assertRaises(SystemExit) as cm:
            mk.noise_legs(shuffled)
        self.assertIn("expected a `noise` card", str(cm.exception))

    def test_cm_window_bench_still_refused(self):
        """Un-refusing the nested-sweep bench is separate work (issue #182):
        issue #355 must not have lifted its pre-launch floor as a side effect."""
        self.assertEqual(mk.FLEET_RUNNER_KLT_OBSERVED, "0.5.0")
        self.assertIsNotNone(mk.cm_window_capability_gap(mk.FLEET_RUNNER_KLT_OBSERVED))
        with self.assertRaises(SystemExit):
            self._mk(mk.CM_WINDOW_BENCH, "--mc-n", "2")


# The shared evidence-path fixtures of issue #151 (_generate, _bundle, _prov,
# _link_env, _committed_blob, _ingest and the BENCH/REPO/ORIGIN/INGEST/PDK_REV
# constants) live in harness.tests.klt_record_fixtures since issue #461, so
# the sensitivity suite can use them without importing this suite; they are
# imported at the top. _write_reports and _fake_checkout below are this
# suite's own.


def _write_reports(work: Path, closure=True, netlist_sha=True) -> None:
    """Synthetic fleet reports linked to the bundle's bodies."""
    b = _bundle(work)
    tb = htb.load(work / b["testbench"]["staged_dir"])
    names = set()
    for expr in tb.measure.values():
        names |= {t for t in __import__("re").findall(r"[A-Za-z_]\w*", expr) if t not in kr.MATH}
    for n, r in b["requests"].items():
        req = json.loads((work / r["request"]).read_text())
        meas = [m["name"] for m in req["measurements"]]
        vals = {m: 2.0 + i for i, m in enumerate(sorted(set(meas) | names))}
        corners = [{"corner_id": f"{p['name']}/{t:g}C", "status": "pass",
                    "measurements": [{"name": m, "value": vals[m]} for m in vals]}
                   for p in req["corners"]["process"] for t in req["corners"]["temperature_c"]]
        env = _link_env(work, b, r, closure, netlist_sha)
        (work / f"report-{n}.json").write_text(json.dumps(
            {"corners": corners, "measurements": [{"name": m} for m in meas], "environment": env,
             "provenance": _prov()}))


def _fake_checkout(td: Path) -> Path:
    """A copy of the sources BENCH depends on, to be edited into source B."""
    root = td / "checkout"
    tbdir = f"sim/{BENCH}/testbench"
    for rel in ["design/comparator.spice", "sim/dut.json",
                "sim/dut/experiment_comparator_dr0004_cascode.spice"] + \
            [f"{tbdir}/{p.name}" for p in (REPO / tbdir).iterdir()]:
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes((REPO / rel).read_bytes())
    return root


class RequestSourceBundle(unittest.TestCase):
    def test_bundle_identifies_origin_and_hashes_staged_inputs(self):
        with tempfile.TemporaryDirectory() as td:
            work = _generate(Path(td))
            b = _bundle(work)
            tb = htb.load(SIM / BENCH)
            self.assertEqual((b["schema"], b["version"]), (mk.BUNDLE_SCHEMA, mk.BUNDLE_VERSION))
            self.assertEqual(b["origin"], {"commit": ORIGIN, "dirty": False, "dirty_paths": [],
                                           "checked_paths": b["origin"]["checked_paths"]})
            self.assertEqual(b["dut"]["dut_id"], "comparator-dr0001")
            self.assertEqual(b["dut"]["netlist"], "design/comparator.spice")
            self.assertEqual(b["dut"]["params"], {"dut_ib": 1e-05, "dut_vcm": 1.65})
            self.assertEqual(b["testbench"]["netlist_sha256"], tb.netlist_sha256)
            self.assertEqual(b["testbench"]["manifest_sha256"], tb.manifest_sha256)
            for rel, h in b["staged"].items():
                self.assertEqual(_sha(work / rel), h, rel)
            for rel in ("design.ngspice", "sources/dut/comparator.spice", "sources/dut-binding.json",
                        f"sources/testbench/{tb.netlist.name}", "sources/testbench/tb.json"):
                self.assertIn(rel, b["staged"])
            self.assertEqual(len(b["requests"]), 3)

    def test_body_includes_staged_copies_not_checkout_paths(self):
        with tempfile.TemporaryDirectory() as td:
            work = _generate(Path(td))
            body = (work / "body-v3.30.spice").read_text()
            self.assertIn('.include "sources/dut/comparator.spice"', body)
            self.assertIn('.include "sources/testbench/tb_kickback.spice"', body)
            staged = _bundle(work)["staged"]
            self.assertEqual(mk.declared_source_shas(body),
                             {k: h for k, h in staged.items() if k.startswith("sources/")})
            self.assertNotIn(str(REPO), body)

    def test_selected_dut_recorded(self):
        with tempfile.TemporaryDirectory() as td:
            b = _bundle(_generate(Path(td), "--dut", "comparator-dr0004-cascode-exp"))
            self.assertEqual(b["dut"]["selector"], "comparator-dr0004-cascode-exp")
            self.assertEqual(b["dut"]["key"], "comparator-dr0004-cascode-exp")
            self.assertEqual(b["dut"]["netlist"], "sim/dut/experiment_comparator_dr0004_cascode.spice")

    def test_dirty_coverage_names_experiment_and_binding_not_evidence(self):
        paths = mk.source_paths(BENCH, REPO / "sim/dut.json", REPO / "design/comparator.spice")
        for p in (f"sim/{BENCH}/testbench", "sim/dut.json", "design/comparator.spice", "sim/tools"):
            self.assertIn(p, paths)
        self.assertNotIn(f"sim/{BENCH}", paths)  # records/corners/snapshots are output
        self.assertTrue(all(not p.startswith(f"sim/{BENCH}/records") for p in paths))
        outside = mk.source_paths(BENCH, Path("/nonexistent/binding.json"), REPO / "design/comparator.spice")
        self.assertIn("/nonexistent/binding.json", outside)

    def test_git_state_dirty_detection(self):
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
                       GIT_COMMITTER_EMAIL="t@t", GIT_CONFIG_GLOBAL="/dev/null")

            def git(*a):
                kr.subprocess.check_call(["git", "-C", str(repo), *a], env=env,
                                         stdout=kr.subprocess.DEVNULL, stderr=kr.subprocess.DEVNULL)
            git("init", "-q")
            tbd = repo / "sim" / BENCH / "testbench"
            tbd.mkdir(parents=True)
            (tbd / "tb.json").write_text("{}")
            (repo / "sim" / "dut.json").write_text("{}")
            git("add", "-A")
            git("commit", "-qm", "x")
            paths = [f"sim/{BENCH}/testbench", "sim/dut.json"]
            with mock.patch.dict(os.environ, env):
                sha, dirty = mk.git_state(paths, repo=repo)
                self.assertEqual((len(sha), dirty), (40, []))
                (repo / "sim" / BENCH / "records").mkdir()
                (repo / "sim" / BENCH / "records" / "r.md").write_text("generated output")
                self.assertEqual(mk.git_state(paths, repo=repo)[1], [])  # evidence excluded
                (tbd / "tb.json").write_text('{"measure": {}}')           # manifest edit
                (tbd / "tb_new.spice").write_text("* untracked fragment")   # untracked
                (repo / "sim" / "dut.json").write_text('{"x": 1}')        # binding edit
                dirty = mk.git_state(paths, repo=repo)[1]
            self.assertEqual(sorted(dirty), sorted([f"sim/{BENCH}/testbench/tb.json",
                                                    f"sim/{BENCH}/testbench/tb_new.spice",
                                                    "sim/dut.json"]))


class ReplayIngest(unittest.TestCase):
    def test_verified_bundle_imports_with_origin_identity(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            work = _generate(td)
            _write_reports(work)
            rc, rec, _ = _ingest(td, work)
            self.assertEqual(rc, 0)
            b = _bundle(work)
            self.assertEqual(rec["commit"], ORIGIN[:7])
            self.assertTrue(rec["record_id"].endswith(ORIGIN[:7]))
            self.assertTrue(rec["citable"], rec["not_citable_reasons"])
            self.assertEqual(rec["source_bundle"]["origin_commit"], ORIGIN)
            self.assertEqual(rec["source_bundle"]["sha256"], _sha(work / mk.BUNDLE_NAME))
            self.assertEqual(rec["ingest"]["commit"], "1ngest0")  # existing short field unchanged
            self.assertEqual(rec["ingest"]["commit_full"], INGEST)
            self.assertEqual(rec["ingest"]["source_drift"], [])
            self.assertEqual(rec["dut"]["dut_netlist_sha256"], b["dut"]["netlist_sha256"])
            self.assertEqual(rec["testbench"]["netlist_sha256"], b["testbench"]["netlist_sha256"])
            self.assertEqual(rec["points"], 45)
            cdir = td / "evidence" / BENCH / "corners" / rec["record_id"]
            self.assertTrue((cdir / mk.BUNDLE_NAME).is_file())
            self.assertEqual(_sha(cdir / "sources/dut/comparator.spice"), b["dut"]["netlist_sha256"])
            md = (td / "evidence" / BENCH / "records" / f"{rec['record_id']}.md").read_text()
            self.assertIn("originating commit", md)
            self.assertNotIn("NOT CITABLE", md)

    def test_source_a_report_cannot_claim_source_b_after_clean_checkout_change(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            work = _generate(td)  # source A
            _write_reports(work)
            a = _bundle(work)
            b_repo = _fake_checkout(td)  # a later clean checkout: source B
            frag = b_repo / f"sim/{BENCH}/testbench/tb_kickback.spice"
            frag.write_text(frag.read_text() + "* source B edit\n")
            cfg = json.loads((b_repo / "sim/dut.json").read_text())
            cfg["duts"]["comparator-dr0001"]["params"]["dut_ib"] = 2e-05
            (b_repo / "sim/dut.json").write_text(json.dumps(cfg))
            rc, rec, out = _ingest(td, work, repo=b_repo)
            self.assertEqual(rc, 0)
            # The record names A -- the sources that produced the reports.
            self.assertEqual(rec["testbench"]["netlist_sha256"], a["testbench"]["netlist_sha256"])
            self.assertEqual(rec["dut"]["dut_params"], {"dut_ib": 1e-05, "dut_vcm": 1.65})
            self.assertNotIn(_sha(frag), json.dumps(rec))
            self.assertEqual(len(rec["ingest"]["source_drift"]), 2, rec["ingest"]["source_drift"])
            self.assertIn("source drift", out)

    def test_report_produced_from_other_sources_refused(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            work = _generate(td)
            _write_reports(work)
            rep = json.loads((work / "report-main-v3.30.json").read_text())
            rep["environment"]["netlist_sha256"] = "b" * 64  # a body for source B
            (work / "report-main-v3.30.json").write_text(json.dumps(rep))
            rc, rec, _ = _ingest(td, work)
            self.assertTrue(str(rc).startswith("REPORT_SOURCE_MISMATCH"), rc)
            self.assertIsNone(rec)

    def test_report_closure_missing_bundled_fragment_refused(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            work = _generate(td)
            _write_reports(work)
            tb_sha = _bundle(work)["testbench"]["netlist_sha256"]
            rep = json.loads((work / "report-main-v2.97.json").read_text())
            rep["environment"]["netlist_closure"] = [
                e for e in rep["environment"]["netlist_closure"] if e["sha256"] != tb_sha]
            (work / "report-main-v2.97.json").write_text(json.dumps(rep))
            rc, rec, _ = _ingest(td, work)
            self.assertTrue(str(rc).startswith("REPORT_SOURCE_MISMATCH"), rc)
            self.assertIn("testbench fragment", str(rc))
            self.assertIsNone(rec)

    def test_no_closure_report_from_source_a_not_citable_against_bundle_b(self):
        # Regression (Judge, PR #155): on the no-netlist_closure fallback the
        # body hash is the only link. Bundle B stages a DUT / fragment with the
        # SAME file names as A but different bytes; A's reports must not link.
        def dut(repo):
            with (repo / "design/comparator.spice").open("a") as f:
                f.write("* source B: same file name, different DUT bytes\n")

        def frag(repo):
            with (repo / f"sim/{BENCH}/testbench/tb_kickback.spice").open("a") as f:
                f.write("* source B: same file name, different fragment bytes\n")
        for name, edit in (("dut", dut), ("fragment", frag)):
            with self.subTest(name), tempfile.TemporaryDirectory() as td:
                td = Path(td)
                work_a = _generate(td, work="work-a")
                _write_reports(work_a, closure=False)
                repo_b = _fake_checkout(td)
                edit(repo_b)
                work_b = _generate(td, repo=repo_b, work="work-b")
                ba, bb = _bundle(work_a), _bundle(work_b)
                self.assertEqual(sorted(k for k in bb["staged"] if k.startswith("sources/")),
                                 sorted(k for k in ba["staged"] if k.startswith("sources/")))
                self.assertNotEqual(bb["staged"], ba["staged"])
                for n in bb["requests"]:
                    (work_b / f"report-{n}.json").write_bytes((work_a / f"report-{n}.json").read_bytes())
                rc, rec, _ = _ingest(td, work_b)
                self.assertTrue(str(rc).startswith("REPORT_SOURCE_MISMATCH"), rc)
                self.assertIsNone(rec)
                # Control: the same no-closure reports DO link to their own bundle A.
                rc, rec, _ = _ingest(td, work_a)
                self.assertEqual(rc, 0, rc)
                self.assertTrue(rec["citable"])
                self.assertEqual(len(rec["ingest"]["linkage_notes"]), 3)

    def test_body_must_declare_staged_source_shas(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            work = _generate(td)
            _write_reports(work)
            b = _bundle(work)
            body = work / "body-v3.30.spice"
            text = "\n".join(l for l in body.read_text().splitlines()
                             if not l.startswith(mk.SOURCE_SHA_PREFIX))
            body.write_text(text)
            # A consistent re-hash of the stripped body (bundle + report) must
            # still be refused: the body no longer binds the source content.
            h = _sha(body)
            b["staged"]["body-v3.30.spice"] = h
            for r in b["requests"].values():
                if r["netlist"] == "body-v3.30.spice":
                    r["netlist_sha256"] = h
            (work / mk.BUNDLE_NAME).write_text(json.dumps(b))
            rc, rec, _ = _ingest(td, work)
            self.assertTrue(str(rc).startswith("SOURCE_BUNDLE_INCONSISTENT"), rc)
            self.assertIn("source-sha256", str(rc))
            self.assertIsNone(rec)

    def test_unlinked_report_refused(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            work = _generate(td)
            _write_reports(work, netlist_sha=False)
            rc, rec, _ = _ingest(td, work)
            self.assertTrue(str(rc).startswith("REPORT_UNLINKED"), rc)
            self.assertIsNone(rec)

    def test_report_measurements_must_match_request(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            work = _generate(td)
            _write_reports(work)
            rep = json.loads((work / "report-main-v3.63.json").read_text())
            rep["measurements"] = rep["measurements"][1:]
            (work / "report-main-v3.63.json").write_text(json.dumps(rep))
            rc, rec, _ = _ingest(td, work)
            self.assertTrue(str(rc).startswith("REPORT_REQUEST_MISMATCH"), rc)
            self.assertIsNone(rec)

    def test_tampered_staged_source_or_request_refused_before_publishing(self):
        for rel in ("sources/dut/comparator.spice", "sources/testbench/tb.json",
                    "sources/testbench/tb_kickback.spice", "request-main-v3.30.json",
                    "body-v2.97.spice", "design.ngspice"):
            with self.subTest(rel=rel), tempfile.TemporaryDirectory() as td:
                td = Path(td)
                work = _generate(td)
                _write_reports(work)
                with (work / rel).open("a") as f:
                    f.write("\n" if rel.endswith(".json") else "* tampered\n")
                rc, rec, _ = _ingest(td, work)
                self.assertTrue(str(rc).startswith("STAGED_SOURCE_TAMPERED"), rc)
                self.assertIn(rel, str(rc))
                self.assertIsNone(rec)
                self.assertFalse((td / "evidence" / BENCH / "corners").exists())

    def test_missing_staged_source_refused(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            work = _generate(td)
            _write_reports(work)
            (work / "sources/dut-binding.json").unlink()
            rc, rec, _ = _ingest(td, work)
            self.assertTrue(str(rc).startswith("STAGED_SOURCE_MISSING"), rc)
            self.assertIsNone(rec)

    def test_clean_claim_contradicted_for_staged_probe_fragment_refused(self):
        """Every staged testbench file (not just the .included fragment and
        tb.json) is checked against the claimed clean commit."""
        probe = "tb_vosprobe.spice"
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            work = _generate(td)
            _write_reports(work)
            b = _bundle(work)
            self.assertIn(f"{b['testbench']['staged_dir']}/{probe}", b["staged"])

            def other(commit, path):
                data = _committed_blob(commit, path)
                return data + b"* differs at origin\n" if path.endswith(probe) else data
            rc, rec, _ = _ingest(td, work, blob=other)
            self.assertTrue(str(rc).startswith("SOURCE_COMMIT_MISMATCH"), rc)
            self.assertIsNone(rec)

    def test_probe_fragment_unreadable_at_commit_noncitable_not_refused(self):
        probe = "tb_vosprobe.spice"
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            work = _generate(td)
            _write_reports(work)
            rc, rec, _ = _ingest(td, work, blob=lambda c, p: None if p.endswith(probe) else _committed_blob(c, p))
            self.assertEqual(rc, 0)
            self.assertFalse(rec["citable"])
            self.assertFalse(rec["reference"])

    def test_bundle_identity_edit_refused(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            work = _generate(td)
            _write_reports(work)
            b = _bundle(work)
            b["dut"]["netlist_sha256"] = "c" * 64  # claim another DUT
            (work / mk.BUNDLE_NAME).write_text(json.dumps(b))
            rc, rec, _ = _ingest(td, work)
            self.assertTrue(str(rc).startswith("SOURCE_BUNDLE_INCONSISTENT"), rc)
            self.assertIsNone(rec)

    def test_clean_claim_contradicted_by_origin_commit_refused(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            work = _generate(td)
            _write_reports(work)

            def other(commit, path):
                data = _committed_blob(commit, path)
                return data + b"* differs at origin\n" if path.endswith("tb_kickback.spice") else data
            rc, rec, _ = _ingest(td, work, blob=other)
            self.assertTrue(str(rc).startswith("SOURCE_COMMIT_MISMATCH"), rc)
            self.assertIsNone(rec)

    def test_unverifiable_origin_dirty_origin_or_dirty_tools_not_citable(self):
        cases = {"unverifiable": dict(blob=lambda c, p: None),
                 "tools": dict(ingest_dirty=True)}
        for name, kw in cases.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as td:
                td = Path(td)
                work = _generate(td)
                _write_reports(work)
                rc, rec, out = _ingest(td, work, **kw)
                self.assertEqual(rc, 0)
                self.assertTrue(rec["complete"])  # complete grid: only citability fails
                self.assertFalse(rec["citable"])
                self.assertFalse(rec["reference"])
                self.assertIn("NOT CITABLE", out)
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            work = _generate(td, dirty=[f"sim/{BENCH}/testbench/tb.json"])
            _write_reports(work)
            rc, rec, _ = _ingest(td, work)
            self.assertEqual(rc, 0)
            self.assertTrue(rec["dirty"])
            self.assertTrue(rec["complete"])
            self.assertFalse(rec["citable"])
            self.assertFalse(rec["reference"])
            md = (td / "evidence" / BENCH / "records" / f"{rec['record_id']}.md").read_text()
            self.assertIn("NOT CITABLE", md)
            self.assertIn(f"sim/{BENCH}/testbench/tb.json", md)

    def test_ingest_dut_selection_must_match_bundle(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            work = _generate(td)
            _write_reports(work)
            rc, rec, _ = _ingest(td, work, "--dut", "comparator-dr0004-cascode-exp")
            self.assertTrue(str(rc).startswith("DUT_SELECTION_MISMATCH"), rc)
            self.assertIsNone(rec)
            rc, rec, _ = _ingest(td, work, "--dut", "comparator-dr0001")
            self.assertEqual(rc, 0)

    def test_legacy_workdir_refused_or_noncitable_diagnostic(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            work = _generate(td)
            _write_reports(work)
            (work / mk.BUNDLE_NAME).unlink()
            rc, rec, _ = _ingest(td, work)
            self.assertTrue(str(rc).startswith("LEGACY_WORKDIR_UNBOUND"), rc)
            self.assertIsNone(rec)
            rc, rec, out = _ingest(td, work, "--legacy-diagnostic")
            self.assertEqual(rc, 3)
            self.assertIsNone(rec)
            self.assertIn("NON-CITABLE", out)
            self.assertFalse((td / "evidence" / BENCH / "corners").exists())


class PinnedStagedSource(unittest.TestCase):
    """DR-0008 (operator ruling on #398, option (a)): a gitignored FILE source
    staged into the request set -- the extracted-DUT-netlist shape -- is
    accepted only under the class's CONJUNCTIVE legs: staged into the record,
    committed (the record's own tree archives and pins the bytes),
    sha256-matched, and referenced by every deck. Each test below negates one
    leg; only the all-legs-true case is accepted, and the accepted record
    leaves the item-5/item-8 envelope gates true (citable, dirty is False,
    origin_dirty_paths == []) while naming its class members in
    source_bundle.origin_pinned_sources. Generation-time classification is
    exercised against a real temp git repo; the ingest matrix reuses the
    ReplayIngest fixtures with the bundle's pinned_sources set the way
    git_ignored_sources + write_bundle set it."""

    def _git_env(self, repo: Path) -> dict:
        return dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
                    GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t",
                    GIT_CONFIG_GLOBAL="/dev/null")

    def test_generation_classifies_gitignored_file_source_not_dirty(self):
        """git_state stops listing a gitignored file source as dirty;
        git_ignored_sources names it. A modified tracked source, an
        untracked-but-not-ignored source, and an index-staged (uncommitted)
        source all stay dirty."""
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            env = self._git_env(repo)

            def git(*a):
                kr.subprocess.check_call(["git", "-C", str(repo), *a], env=env,
                                         stdout=kr.subprocess.DEVNULL, stderr=kr.subprocess.DEVNULL)
            git("init", "-q")
            (repo / ".gitignore").write_text("layout/\n")
            tbd = repo / "sim" / BENCH / "testbench"
            tbd.mkdir(parents=True)
            (tbd / "tb.json").write_text("{}")
            (repo / "sim" / "dut.json").write_text("{}")
            git("add", "-A")
            git("commit", "-qm", "x")
            ignored = "layout/lvs/dut-layout.spice"
            (repo / ignored).parent.mkdir(parents=True)
            (repo / ignored).write_text("* extracted netlist scratch\n")
            paths = [f"sim/{BENCH}/testbench", "sim/dut.json", ignored]
            with mock.patch.dict(os.environ, env):
                self.assertEqual(mk.git_state(paths, repo=repo)[1], [])
                self.assertEqual(mk.git_ignored_sources(paths, repo=repo), [ignored])
                # Untracked but NOT gitignored: dirty, never classified.
                (tbd / "tb_new.spice").write_text("* untracked fragment")
                self.assertIn(f"sim/{BENCH}/testbench/tb_new.spice", mk.git_state(paths, repo=repo)[1])
                self.assertEqual(mk.git_ignored_sources(paths, repo=repo), [ignored])
                # Modified tracked: dirty.
                (tbd / "tb.json").write_text('{"measure": {}}')
                self.assertIn(f"sim/{BENCH}/testbench/tb.json", mk.git_state(paths, repo=repo)[1])
                # Gitignored but index-staged without a commit: dirty
                # (porcelain sees it) -- the class covers committed records,
                # not a pending index entry.
                git("add", "-f", ignored)
                self.assertIn(ignored, mk.git_state(paths, repo=repo)[1])

    def _pinned_bundle(self, td: Path, *pinned: str) -> tuple[Path, dict, str]:
        """A generated + report-linked kickback work dir whose bundle claims
        `pinned` the way write_bundle would for gitignored sources."""
        work = _generate(td)
        _write_reports(work)
        b = _bundle(work)
        b["origin"]["pinned_sources"] = list(pinned)
        (work / mk.BUNDLE_NAME).write_text(json.dumps(b))
        return work, b, b["dut"]["netlist"]

    def test_staged_committed_matched_referenced_is_citable_and_gates_true(self):
        """The one accepted shape. The blob mock returns None for the DUT
        generation path (not a blob at the origin commit: the gitignored
        reality) and real bytes elsewhere."""
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            work, b, dut_rel = self._pinned_bundle(td, "design/comparator.spice")

            def blob(c, p):
                return None if p == dut_rel else _committed_blob(c, p)
            rc, rec, out = _ingest(td, work, blob=blob)
            self.assertEqual(rc, 0, rc)
            self.assertTrue(rec["citable"], rec["not_citable_reasons"])
            self.assertTrue(rec["reference"])
            self.assertFalse(rec["dirty"])
            self.assertEqual(rec["not_citable_reasons"], [])
            # The item-5 (:411/:416/:465-467) and item-8 (:225/:545) gates
            # read exactly these frozen fields; asserted, not reasoned.
            self.assertEqual(rec["source_bundle"]["origin_dirty_paths"], [])
            self.assertEqual(rec["source_bundle"]["origin_pinned_sources"], [dut_rel])
            md = (td / "evidence" / BENCH / "records" / f"{rec['record_id']}.md").read_text()
            self.assertNotIn("NOT CITABLE", md)
            # The committed leg in miniature: the record's own tree carries
            # the pinned bytes, hash-identical to the bundle's DUT identity.
            cdir = td / "evidence" / BENCH / "corners" / rec["record_id"]
            self.assertEqual(_sha(cdir / "sources/dut/comparator.spice"),
                             b["dut"]["netlist_sha256"])

    def test_without_the_class_the_same_bytes_stay_noncitable(self):
        """Control for the positive test: identical work dir and blob mock,
        but no pinned_sources -- the unreadable-at-origin reason fires."""
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            work = _generate(td)
            _write_reports(work)
            dut_rel = _bundle(work)["dut"]["netlist"]

            def blob(c, p):
                return None if p == dut_rel else _committed_blob(c, p)
            rc, rec, _ = _ingest(td, work, blob=blob)
            self.assertEqual(rc, 0)
            self.assertFalse(rec["citable"])
            self.assertFalse(rec["reference"])
            self.assertTrue(any(dut_rel in r and "not readable" in r
                                for r in rec["not_citable_reasons"]), rec["not_citable_reasons"])

    def test_gitignored_binding_config_is_also_classifiable(self):
        """The class covers both staged file sources; a gitignored binding
        config skips only the origin blob leg (verify_staged still binds its
        staged copy to binding_entry_sha256)."""
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            dut_rel, b_rel = "design/comparator.spice", "sim/dut.json"
            work, _, _ = self._pinned_bundle(td, dut_rel, b_rel)

            def blob(c, p):
                return None if p in (dut_rel, b_rel) else _committed_blob(c, p)
            rc, rec, _ = _ingest(td, work, blob=blob)
            self.assertEqual(rc, 0, rc)
            self.assertTrue(rec["citable"], rec["not_citable_reasons"])
            self.assertEqual(rec["source_bundle"]["origin_pinned_sources"],
                             [dut_rel, b_rel])

    def test_modified_tracked_source_stays_dirty_noncitable(self):
        """Conjunctive leg 1 negated: the class never excuses a genuinely
        dirty tree."""
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            work = _generate(td, dirty=[f"sim/{BENCH}/testbench/tb.json"])
            _write_reports(work)
            rc, rec, _ = _ingest(td, work)
            self.assertEqual(rc, 0)
            self.assertTrue(rec["dirty"])
            self.assertFalse(rec["citable"])
            self.assertEqual(rec["source_bundle"]["origin_pinned_sources"], [])

    def test_staged_copy_sha_mismatch_refused_even_when_pinned(self):
        """Conjunctive leg sha256-matched negated: a staged copy that no
        longer matches the bundle is refused, pin or not."""
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            work, _, _ = self._pinned_bundle(td, "design/comparator.spice")
            with (work / "sources/dut/comparator.spice").open("a") as f:
                f.write("* tampered\n")
            rc, rec, _ = _ingest(td, work)
            self.assertTrue(str(rc).startswith("STAGED_SOURCE_TAMPERED"), rc)
            self.assertIsNone(rec)

    def test_deck_reference_leg_refuses_when_a_body_stops_declaring(self):
        """Conjunctive leg referenced-by-every-deck negated: strip the
        source-sha256 lines from one body (with a consistent re-hash, so the
        refusal is about the missing declaration, not a hash mismatch)."""
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            work, b, _ = self._pinned_bundle(td, "design/comparator.spice")
            body = work / "body-v3.30.spice"
            text = "\n".join(l for l in body.read_text().splitlines()
                             if not l.startswith(mk.SOURCE_SHA_PREFIX))
            body.write_text(text)
            h = _sha(body)
            b["staged"]["body-v3.30.spice"] = h
            for r in b["requests"].values():
                if r["netlist"] == "body-v3.30.spice":
                    r["netlist_sha256"] = h
            (work / mk.BUNDLE_NAME).write_text(json.dumps(b))
            _write_reports(work)
            rc, rec, _ = _ingest(td, work)
            self.assertTrue(str(rc).startswith("SOURCE_BUNDLE_INCONSISTENT"), rc)
            self.assertIn("source-sha256", str(rc))
            self.assertIsNone(rec)

    def test_pinned_path_committed_at_origin_with_other_bytes_refused(self):
        """The class never overrides a path git actually vouches for: if the
        pinned path IS a blob at the origin commit (a tracked file) and its
        bytes differ from the staged copy, refuse."""
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            work, _, dut_rel = self._pinned_bundle(td, "design/comparator.spice")

            def blob(c, p):
                return (_committed_blob(c, p) + b"* differs at origin\n"
                        if p == dut_rel else _committed_blob(c, p))
            rc, rec, _ = _ingest(td, work, blob=blob)
            self.assertTrue(str(rc).startswith("SOURCE_COMMIT_MISMATCH"), rc)
            self.assertIsNone(rec)

    def test_pinned_binding_config_committed_at_origin_matching_entry_accepted(self):
        """A pinned binding config that IS a blob at the origin commit is
        compared by its selected entry, not by bytes: when the committed
        entry matches the staged binding, the guard must not refuse (#429 --
        the staged copy is a derived document, so a byte comparison would
        mismatch unconditionally)."""
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            dut_rel, b_rel = "design/comparator.spice", "sim/dut.json"
            work, b, _ = self._pinned_bundle(td, dut_rel, b_rel)

            def blob(c, p):
                return None if p == dut_rel else _committed_blob(c, p)
            rc, rec, _ = _ingest(td, work, blob=blob)
            self.assertEqual(rc, 0, rc)
            self.assertTrue(rec["citable"], rec["not_citable_reasons"])
            self.assertEqual(rec["source_bundle"]["origin_pinned_sources"],
                             [dut_rel, b_rel])

    def test_pinned_binding_config_committed_at_origin_differing_entry_refused(self):
        """And when the committed entry differs from the staged binding, the
        guard refuses -- with a message about the entry, not a false claim
        that the staged copy differs."""
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            dut_rel, b_rel = "design/comparator.spice", "sim/dut.json"
            work, b, _ = self._pinned_bundle(td, dut_rel, b_rel)
            key = b["dut"]["key"]

            def blob(c, p):
                if p == b_rel:
                    doc = json.loads(_committed_blob(c, p))
                    doc["duts"][key]["mutated_at_origin"] = True
                    return json.dumps(doc, indent=2, sort_keys=True).encode()
                return None if p == dut_rel else _committed_blob(c, p)
            rc, rec, out = _ingest(td, work, blob=blob)
            self.assertTrue(str(rc).startswith("SOURCE_COMMIT_MISMATCH"), rc)
            self.assertIn("entry", str(rc))
            self.assertNotIn("staged copy differs", str(rc))
            self.assertIsNone(rec)

    def test_pinned_flat_binding_config_committed_at_origin_entry_is_whole_doc(self):
        """Edge: a flat binding config (no `duts` key) is its own entry --
        the committed whole doc is compared with binding_entry_sha256."""
        entry = None

        def flat_entry(c, p):
            return json.dumps(entry, indent=2, sort_keys=True).encode()

        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            dut_rel, b_rel = "design/comparator.spice", "sim/dut.json"
            work, b, _ = self._pinned_bundle(td, dut_rel, b_rel)
            entry = json.loads(_committed_blob(None, b_rel))["duts"][b["dut"]["key"]]

            def matching(c, p):
                if p == b_rel:
                    return flat_entry(c, p)
                return None if p == dut_rel else _committed_blob(c, p)
            rc, rec, _ = _ingest(td, work, blob=matching)
            self.assertEqual(rc, 0, rc)
            self.assertTrue(rec["citable"], rec["not_citable_reasons"])

        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            dut_rel, b_rel = "design/comparator.spice", "sim/dut.json"
            work, b, _ = self._pinned_bundle(td, dut_rel, b_rel)
            entry = dict(json.loads(_committed_blob(None, b_rel))["duts"][b["dut"]["key"]])
            entry["mutated_at_origin"] = True

            def differing(c, p):
                if p == b_rel:
                    return flat_entry(c, p)
                return None if p == dut_rel else _committed_blob(c, p)
            rc, rec, _ = _ingest(td, work, blob=differing)
            self.assertTrue(str(rc).startswith("SOURCE_COMMIT_MISMATCH"), rc)
            self.assertIsNone(rec)

    def test_pinned_source_without_a_staged_counterpart_refused(self):
        """Edge: a gitignored source that was never staged cannot be pinned
        -- the class covers the staged sources only."""
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            work, _, _ = self._pinned_bundle(td, "layout/lvs/ghost.spice")
            rc, rec, _ = _ingest(td, work)
            self.assertTrue(str(rc).startswith("SOURCE_BUNDLE_INCONSISTENT"), rc)
            self.assertIn("ghost.spice", str(rc))
            self.assertIsNone(rec)

    def test_absolute_pinned_path_refused(self):
        """The class is for gitignored sources INSIDE the repository; an
        out-of-repo path stays dirty at generation and cannot be smuggled in."""
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            work, _, _ = self._pinned_bundle(td, "/tmp/evil.spice")
            rc, rec, _ = _ingest(td, work)
            self.assertTrue(str(rc).startswith("SOURCE_BUNDLE_INCONSISTENT"), rc)
            self.assertIsNone(rec)

    def test_deck_reference_leg_covers_all_48_decks_including_probe(self):
        """Fifth verified correction: the deck-reference leg walks EVERY
        request -- the 45 scored corners AND the probe decks (the real
        8a67cff record carries 48 bodies, all declaring the staged DUT)."""
        probe = AvgPowerExtractedProbe("runTest")  # fixture instance, no tests run
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            rc, out, work = probe._two_phase(td)
            self.assertEqual(rc, 0, out)
            b = _bundle(work)
            legs = [r["leg"] for r in b["requests"].values()]
            self.assertEqual(len(b["requests"]), 48)
            self.assertEqual([legs.count(l) for l in ("main", "probe")], [45, 3])
            staged_srcs = {k: h for k, h in b["staged"].items()
                           if k.startswith(f"{mk.SOURCES_DIR}/")}
            for n, r in b["requests"].items():
                # The exact comparison verify_staged enforces per request.
                self.assertEqual(mk.declared_source_shas((work / r["netlist"]).read_text()),
                                 staged_srcs, n)

    def test_probe_deck_missing_declaration_refused(self):
        """The deck-reference leg bites on a PROBE deck, not just the scored
        corners: stripping its source-sha256 lines refuses the ingest."""
        probe = AvgPowerExtractedProbe("runTest")
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            rc, out, work = probe._two_phase(td)
            self.assertEqual(rc, 0, out)
            b = _bundle(work)
            name = next(n for n, r in b["requests"].items() if r["leg"] == "probe")
            r = b["requests"][name]
            body = work / r["netlist"]
            body.write_text("\n".join(l for l in body.read_text().splitlines()
                                      if not l.startswith(mk.SOURCE_SHA_PREFIX)))
            h = _sha(body)
            b["staged"][r["netlist"]] = h
            r["netlist_sha256"] = h
            (work / mk.BUNDLE_NAME).write_text(json.dumps(b))
            probe._write_probe_reports(work, b)
            probe._write_main_reports(work, b)
            rc, rec, _ = _ingest(td, work, bench=AVG_POWER)
            self.assertTrue(str(rc).startswith("SOURCE_BUNDLE_INCONSISTENT"), rc)
            self.assertIn("source-sha256", str(rc))
            self.assertIsNone(rec)


class CheckoutDrift(unittest.TestCase):
    """Each source the bundle binds is detected when only it changes."""

    def _drift(self, edit, *gen):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            b = _bundle(_generate(td, *gen))
            repo = _fake_checkout(td)
            self.assertEqual(kr.checkout_drift(b, repo), [])
            edit(repo)
            return kr.checkout_drift(b, repo)

    @staticmethod
    def _edit_cfg(repo, fn):
        cfg = json.loads((repo / "sim/dut.json").read_text())
        fn(cfg)
        (repo / "sim/dut.json").write_text(json.dumps(cfg))

    def test_fragment(self):
        def edit(repo):
            with (repo / f"sim/{BENCH}/testbench/tb_kickback.spice").open("a") as f:
                f.write("* edit\n")
        d = self._drift(edit)
        self.assertEqual(len(d), 1)
        self.assertTrue(d[0].startswith("testbench fragment"))

    def test_manifest(self):
        def edit(repo):
            p = repo / f"sim/{BENCH}/testbench/tb.json"
            m = json.loads(p.read_text())
            m["measure"]["kick_1k_peak_mv"] += "*1.0"
            p.write_text(json.dumps(m))
        d = self._drift(edit)
        self.assertEqual(len(d), 1)
        self.assertTrue(d[0].startswith("testbench manifest"))

    def test_binding_params(self):
        d = self._drift(lambda r: self._edit_cfg(
            r, lambda c: c["duts"]["comparator-dr0001"]["params"].update(dut_vcm=1.5)))
        self.assertEqual(len(d), 1)
        self.assertTrue(d[0].startswith("DUT binding entry"))

    def test_selected_dut(self):
        d = self._drift(lambda r: self._edit_cfg(
            r, lambda c: c.update(active="comparator-dr0004-cascode-exp")))
        self.assertTrue(d[0].startswith("selected DUT"), d)

    def test_dut_netlist(self):
        def edit(repo):
            with (repo / "design/comparator.spice").open("a") as f:
                f.write("* edit\n")
        d = self._drift(edit)
        self.assertEqual(d, ["DUT netlist `design/comparator.spice`"])

    def test_explicit_selection_ignores_active(self):
        d = self._drift(lambda r: self._edit_cfg(r, lambda c: c.update(active="comparator-dr0001-layout")),
                        "--dut", "comparator-dr0004-cascode-exp")
        self.assertEqual(d, [])


def _req(procs=("tt", "ss"), temps=(27.0, 125.0), mc=None, meas=("dv0", "dv1")):
    r = {"corners": {"process": [{"name": p} for p in procs], "temperature_c": list(temps)},
         "measurements": [{"name": m} for m in meas]}
    if mc:
        r["monte_carlo"] = mc
    return r


MC2 = {"n": 2, "seed": 5, "vary": "mismatch"}


def _full_mc_report(req, vdd=3.3, mc=MC2, vals=None):
    vals = vals or {"dv0": 1e-3, "dv1": 21e-3}
    units = [(f"{p['name']}/{t:g}C/mc{i}", "pass", dict(vals))
             for p in req["corners"]["process"] for t in req["corners"]["temperature_c"]
             for i in range(mc["n"])]
    rep = _report(*units)
    rep["environment"] = {"monte_carlo": dict(mc)}
    return rep


class CoverageValidation(unittest.TestCase):
    def _check(self, rep, req=None, vdd=3.3):
        return kr.collect_checked(rep, req or _req(mc=MC2), vdd)

    def _codes(self, issues):
        return sorted({i.split(": ")[0].split()[-1] if ": " in i else i for i in issues})

    def test_complete_campaign_clean(self):
        req = _req(mc=MC2)
        out, bad, issues = self._check(_full_mc_report(req), req)
        self.assertEqual((bad, issues), ([], []))
        self.assertEqual(len(out), 4)
        self.assertEqual(sorted(out["tt_27c_3.30v"]), ["mc0", "mc1"])

    def test_complete_campaign_numerics_preserved(self):
        req = _req(procs=("tt",), temps=(27.0,), mc=MC2)
        rep = _report(("tt/27C/mc0", "pass", {"dv0": -1e-3, "dv1": 19e-3}),
                      ("tt/27C/mc1", "pass", {"dv0": 1e-3, "dv1": 21e-3}))
        rep["environment"] = {"monte_carlo": MC2}
        out, _, issues = kr.collect_checked(rep, req, 3.3)
        self.assertEqual(issues, [])
        res, problems = kr.derive("comparator-offset-mc", None, {"main": (out, [])})
        self.assertEqual(problems, [])
        self.assertAlmostEqual(res["tt_27c_3.30v"]["sig_vos_mv"], 0.1, places=9)
        self.assertEqual(res["tt_27c_3.30v"]["n_samples"], 2)

    def test_duplicate_rejected_not_overwritten(self):
        req = _req(procs=("tt",), temps=(27.0,), mc=MC2)
        rep = _report(("tt/27C/mc0", "pass", {"dv0": 1.0, "dv1": 2.0}),
                      ("tt/27C/mc0", "pass", {"dv0": 9.0, "dv1": 9.0}),
                      ("tt/27C/mc1", "pass", {"dv0": 1.0, "dv1": 2.0}))
        rep["environment"] = {"monte_carlo": MC2}
        out, _, issues = self._check(rep, req)
        self.assertTrue(any(i.startswith("DUPLICATE_UNIT") and "tt/27C/mc0" in i for i in issues))
        self.assertNotIn("mc0", out.get("tt_27c_3.30v", {}))  # neither copy trusted
        self.assertFalse(any(i.startswith("MISSING_UNIT") for i in issues))

    def _one(self, *units):
        req = _req(procs=("tt",), temps=(27.0,), mc=None, meas=("x",))
        return kr.collect_checked(_report(*units), req, 3.3)

    def test_alias_duplicate_rejected_either_order(self):
        a, b = ("tt/27C", "pass", {"x": 1}), ("tt/27.0C", "pass", {"x": 99})
        for units in ((a, b), (b, a)):
            out, _, issues = self._one(*units)
            self.assertEqual(self._codes(issues), ["DUPLICATE_UNIT"], issues)
            self.assertEqual(out, {})

    def test_exact_duplicate_rejected(self):
        a = ("tt/27C", "pass", {"x": 1})
        out, _, issues = self._one(a, a)
        self.assertEqual(self._codes(issues), ["DUPLICATE_UNIT"], issues)
        self.assertEqual(out, {})
        out, _, issues = self._one(a, a, a)
        self.assertEqual(out, {})

    def test_repeated_ingredient_rejected(self):
        for ms in ([("x", 1), ("x", 99)], [("x", None), ("x", 5)], [("x", 5), ("x", None)]):
            rep = {"corners": [{"corner_id": "tt/27C", "status": "pass",
                                "measurements": [{"name": n, "value": v} for n, v in ms]}]}
            req = _req(procs=("tt",), temps=(27.0,), meas=("x",))
            out, _, issues = kr.collect_checked(rep, req, 3.3)
            self.assertEqual(self._codes(issues), ["DUPLICATE_INGREDIENT"], issues)
            self.assertEqual(out, {})

    def test_repeated_unrequired_name_tolerated(self):
        rep = {"corners": [{"corner_id": "tt/27C", "status": "pass", "measurements": [
            {"name": "x", "value": 1}, {"name": "y", "value": 1}, {"name": "y", "value": 2}]}]}
        out, _, issues = kr.collect_checked(rep, _req(procs=("tt",), temps=(27.0,), meas=("x",)), 3.3)
        self.assertEqual(issues, [])

    def test_distinct_mc_samples_not_duplicates(self):
        req = _req(procs=("tt",), temps=(27.0,), mc=MC2)
        out, _, issues = self._check(_full_mc_report(req), req)
        self.assertEqual(issues, [])
        self.assertEqual(sorted(out["tt_27c_3.30v"]), ["mc0", "mc1"])

    def test_malformed_corner_ids_named(self):
        for raw in ("tt", "tt/xC", "tt/nanC", "/27C", "", None, 5):
            out, _, issues = self._one((raw, "pass", {"x": 1}))
            self.assertIn("MALFORMED_CORNER_ID", self._codes(issues), (raw, issues))
            self.assertEqual(out, {})

    def test_missing_mc_draw_named(self):
        req = _req(procs=("tt",), temps=(27.0,), mc=MC2)
        rep = _report(("tt/27C/mc0", "pass", {"dv0": 1.0, "dv1": 2.0}))
        rep["environment"] = {"monte_carlo": MC2}
        _, _, issues = self._check(rep, req)
        self.assertEqual(issues, ["MISSING_UNIT: tt_27c_3.30v/mc1 has no result"])

    def test_missing_corner_named(self):
        req = _req(mc=None)
        rep = _report(*[(f"{p}/{t:g}C", "pass", {"dv0": 1.0, "dv1": 2.0})
                        for p, t in (("tt", 27), ("tt", 125), ("ss", 27))])
        _, _, issues = self._check(rep, req)
        self.assertEqual(issues, ["MISSING_UNIT: ss_125c_3.30v has no result"])

    def test_unexpected_corner_and_sample(self):
        req = _req(procs=("tt",), temps=(27.0,), mc=MC2)
        rep = _report(("tt/27C/mc0", "pass", {"dv0": 1.0, "dv1": 2.0}),
                      ("tt/27C/mc1", "pass", {"dv0": 1.0, "dv1": 2.0}),
                      ("tt/27C/mc2", "pass", {"dv0": 1.0, "dv1": 2.0}),
                      ("fs/85C/mc0", "pass", {"dv0": 1.0, "dv1": 2.0}))
        rep["environment"] = {"monte_carlo": MC2}
        _, _, issues = self._check(rep, req)
        self.assertEqual(sorted(i.split(" ")[1] for i in issues), ["fs/85C/mc0", "tt/27C/mc2"])
        self.assertTrue(all(i.startswith("UNEXPECTED_UNIT") for i in issues))

    def test_inconsistent_mc_declaration(self):
        req = _req(procs=("tt",), temps=(27.0,), mc=MC2)
        rep = _full_mc_report(req, mc=MC2)
        rep["environment"]["monte_carlo"] = {"n": 2, "seed": 6, "vary": "mismatch"}
        _, _, issues = self._check(rep, req)
        self.assertEqual(len(issues), 1)
        self.assertTrue(issues[0].startswith("MC_DECLARATION_MISMATCH: seed"))
        rep["environment"] = {}
        _, _, issues = self._check(rep, req)
        self.assertTrue(issues[0].startswith("MC_DECLARATION_MISMATCH"))

    def test_nonfinite_ingredient_named_and_excluded(self):
        req = _req(procs=("tt",), temps=(27.0,), mc=None)
        for bad in (float("nan"), float("inf"), None):
            rep = _report(("tt/27C", "pass", {"dv0": bad, "dv1": 2.0}))
            out, _, issues = self._check(rep, req)
            self.assertEqual(len(issues), 1, issues)
            self.assertTrue(issues[0].startswith("NONFINITE_INGREDIENT: tt/27C dv0"))
            self.assertEqual(out, {})

    def test_failed_unit_is_failed_not_missing(self):
        req = _req(procs=("tt",), temps=(27.0,), mc=None)
        _, bad, issues = self._check(_report(("tt/27C", "error", {})), req)
        self.assertEqual(bad, [("tt/27C", "error")])
        self.assertEqual(issues, ["FAILED_UNIT: tt/27C -> error"])

    def test_zero_gain_named_by_unit(self):
        smp = {"mc0": {"dv0": 1.0, "dv1": 1.0}, "mc1": {"dv0": 1.0, "dv1": 3.0}}
        res, problems = kr.derive("comparator-offset-mc", None, {"main": ({"c": smp}, [])})
        self.assertEqual(res, {})
        self.assertEqual(problems, ["ZERO_GAIN: c/mc0 gain = 0"])

    def test_zero_av_dc_noise(self):
        leg = ({"c": {"": {"onoise_total": 1.0, "inoise_total": 1.0, "av_dc": 0.0}}}, [])
        res, problems = kr.derive("comparator-preamp-noise", None, {"noise": leg, "ac": leg})
        self.assertEqual(res, {})
        self.assertTrue(problems[0].startswith("ZERO_GAIN: c"))

    def test_missing_ac_noise_leg_corner_reported(self):
        n = {"": {"onoise_total": 1e-3, "inoise_total": 1e-5, "av_dc": 10.0}}
        res, problems = kr.derive("comparator-preamp-noise", None,
                                  {"noise": ({"a": n, "b": n}, []), "ac": ({"a": n}, [])})
        self.assertEqual(sorted(res), ["a"])
        self.assertEqual(problems, ["MISSING_LEG_CORNER: leg ac has no result for b"])

    def test_expected_units_from_request(self):
        u = kr.expected_units(_req(mc=MC2), 2.97)
        self.assertEqual(len(u), 4)
        self.assertEqual(u["ss_125c_2.97v"], {"mc0", "mc1"})
        self.assertEqual(kr.expected_units(_req(), 3.3)["tt_27c_3.30v"], {""})


class MainCoverageGate(unittest.TestCase):
    """End-to-end ingestion of a --from-report dir (no klt, no ngspice)."""

    BENCH = "comparator-offset-mc"

    def _run(self, drop=0, empty=False, dup=False):
        """A real (mk_klt_request-generated) bundled request set with n = 3
        draws, plus synthetic MC reports linked to it; ingestion therefore
        passes the #151 source checks and exercises the #152 coverage gate."""
        mc = {"n": 3, "seed": mk.OFFSET_MC_SEED, "vary": "mismatch"}
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            work = _generate(td, "--mc-n", "3", bench=self.BENCH)
            b = _bundle(work)
            for n, r in b["requests"].items():
                req = json.loads((work / r["request"]).read_text())
                self.assertEqual(req["monte_carlo"], mc)
                rep = _full_mc_report(req, r["vdd"], mc, {"dv0": 1e-3, "dv1": 21e-3})
                if empty:
                    rep["corners"] = []
                if drop:
                    rep["corners"] = rep["corners"][:-drop]
                if dup:
                    rep["corners"].append(dict(rep["corners"][0]))
                rep["measurements"] = [{"name": x["name"]} for x in req["measurements"]]
                rep["environment"].update(_link_env(work, b, r))
                rep["provenance"] = _prov()
                (work / f"report-{n}.json").write_text(json.dumps(rep))
            err = io.StringIO()
            with mock.patch.object(sys, "stderr", err):
                rc, rec, _ = _ingest(td, work, bench=self.BENCH)
        return rc, rec, err.getvalue()

    def test_expected_points_from_bundled_requests(self):
        rc, rec, _ = self._run()
        tb = htb.load(SIM / self.BENCH)
        n_proc = len(kr.hc.resolve_corners(list(tb.corners)))
        n_vdd = len(kr.hc.supply_points(tb.nominal_supply_v, tb.supply_tolerance))
        self.assertEqual(rec["expected_points"], n_proc * len(tb.temperatures_c) * n_vdd)

    def test_complete_and_citable_is_reference(self):
        rc, rec, _ = self._run()
        self.assertEqual(rc, 0)
        self.assertTrue(rec["complete"] and rec["citable"])
        self.assertTrue(rec["reference"])

    def test_incomplete_is_never_reference(self):
        rc, rec, _ = self._run(drop=1)
        self.assertTrue(rec["citable"])
        self.assertFalse(rec["reference"])

    def test_complete(self):
        rc, rec, _ = self._run()
        self.assertEqual(rc, 0)
        self.assertTrue(rec["complete"])
        self.assertEqual(rec["points"], rec["expected_points"])

    def test_partial_inspectable_but_nonzero_and_flagged(self):
        rc, rec, _ = self._run(drop=1)
        self.assertEqual(rc, 1)
        self.assertFalse(rec["complete"])
        self.assertEqual(rec["outcome"], "incomplete")
        self.assertTrue(any(p.startswith("main-v3.63: MISSING_UNIT") for p in rec["problems"]))

    def test_duplicate_makes_incomplete(self):
        rc, rec, _ = self._run(dup=True)
        self.assertEqual(rc, 1)
        self.assertTrue(any("DUPLICATE_UNIT" in p for p in rec["problems"]))

    def test_empty_fails_cleanly(self):
        rc, rec, err = self._run(empty=True)
        self.assertIsInstance(rc, str)
        self.assertIn("EMPTY_RESULT", rc)
        self.assertIsNone(rec)


class _FrozenClock:
    """`datetime` stand-in for klt_record: every record id gets the same stamp."""

    @staticmethod
    def now(tz=None):
        return datetime(2026, 1, 2, 3, 4, 5, 6, tzinfo=tz)


def _cm_index_work(td: Path, n: int = 2, *extra) -> Path:
    """A generated common-mode index request set with clean synthetic reports:
    every requested draw carries all 18 values, coordinates read back exactly.
    `extra` rides to the generator, so a grid restriction (--corners / --temps
    / --supply-v / --supply-tolerance) is replayed over its own grid."""
    work = _generate(td, "--mc-n", str(n), *extra, bench=mk.CM_INDEX_BENCH)
    b = _bundle(work)
    vals = []
    for i, (label, (vcmd, vd, _)) in enumerate(mk.CM_WINDOW_POINTS.items()):
        dv = 1e-4 * (i // 2 + 1) + (50e-3 if vd else 0.0)
        vals += [{"name": f"dv_{label}", "value": dv}, {"name": f"xcm_{label}", "value": vcmd},
                 {"name": f"xvd_{label}", "value": vd}]
    for name, r in b["requests"].items():
        req = json.loads((work / r["request"]).read_text())
        corners = [{"corner_id": f"{p['name']}/{t:g}C/mc{i}", "status": "pass",
                    "monte_carlo": {"sample_index": i},
                    "measurements": [dict(v, value=v["value"] * (1 + 0.1 * i)) if v["name"].startswith("dv_")
                                     else dict(v) for v in vals]}
                   for p in req["corners"]["process"] for t in req["corners"]["temperature_c"] for i in range(n)]
        env = _link_env(work, b, r)
        env["monte_carlo"] = dict(req["monte_carlo"])
        env["remote"] = {"runner_klt_version": "0.5.0", "runner_compatibility": "match"}
        (work / f"report-{name}.json").write_text(json.dumps(
            {"corners": corners, "measurements": [{"name": m["name"]} for m in req["measurements"]],
             "environment": env, "provenance": _prov()}))
    return work


def _claim_line(md: str) -> str:
    """The record Markdown's `- **Claim**:` line."""
    return next(l for l in md.splitlines() if l.startswith("- **Claim**:"))


def _record_md(exp: Path, rec: dict) -> str:
    """The record Markdown klt_record wrote next to `rec`."""
    return (exp / "records" / f"{rec['record_id']}.md").read_text()


class CmIndexReplay(unittest.TestCase):
    """Issue #254: a successful common-mode replay through `mint_cm_index`,
    sharing the archive/provenance helpers with the scored path."""

    def test_clean_replay_is_complete_unscored_reference(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            work = _cm_index_work(td)
            rc, rec, _ = _ingest(td, work, bench=mk.CM_INDEX_BENCH)
            self.assertEqual(rc, 0)
            self.assertTrue(rec["complete"] and rec["citable"] and rec["reference"] and rec["full_coverage"])
            self.assertEqual((rec["scored"], rec["verdict"]), (False, "Unknown"))
            self.assertNotIn("spec_row", rec)
            self.assertEqual(rec["not_citable_reasons"], [])
            self.assertEqual(rec["points"], rec["expected_points"])
            exp = td / "evidence" / mk.CM_INDEX_BENCH
            cdir = exp / "corners" / rec["record_id"]
            b = _bundle(work)
            want = {mk.BUNDLE_NAME, "design.ngspice", mk.SOURCES_DIR} | \
                {f"body-v{r['vdd']:.2f}.spice" for r in b["requests"].values()} | \
                {f"{k}-{n}.json" for n in b["requests"] for k in ("request", "report")}
            self.assertEqual({p.name for p in cdir.iterdir()}, want)
            self.assertEqual(rec["source_bundle"]["sha256"], _sha(cdir / mk.BUNDLE_NAME))
            snap = (exp / "netlist-snapshots" / f"{rec['record_id']}.spice").read_text()
            self.assertIn("\n* ---- testbench fragment ----\n", snap)
            self.assertEqual(list(rec)[:9], ["record_id", "bench", "commit", "dirty", "citable",
                                             "not_citable_reasons", "dut", "testbench", "source_bundle"])
            self.assertEqual(list(rec)[9:12], ["executor", "monte_carlo", "ingest"])
            # Issue #480 positive control: the full 45-point replay keeps the
            # full-coverage Markdown claim and is the one record the tolerance
            # probe's `_record_path(None)` selects as its full-grid input.
            self.assertEqual(rec["points"], 45)
            self.assertEqual((rec["outcome"], rec["problems"]), ("complete", []))
            self.assertIn("FULL COVERAGE", _claim_line(_record_md(exp, rec)))
            with mock.patch.object(tp, "EXP", exp):
                self.assertEqual(tp._record_path(None), exp / "records" / f"{rec['record_id']}.json")

    def test_non_manifest_grid_replay_is_complete_but_not_full_coverage(self):
        """A completed subset, shifted grid or superset cannot supply a full-grid reference."""
        procs, temps, rails = ("tt", "ff", "ss", "fs", "sf"), (-40, 27, 125), (2.97, 3.3, 3.63)

        def grid(ps, ts, vs):
            return {f"{p}_{t:g}c_{v:.2f}v" for p in ps for t in ts for v in vs}

        # Each case pins the displayed record IDs and the physical manifest overlap independently.
        cases = (
            ("--corners tt --temps 27 --supply-v 3.30", grid(("tt",), (27,), (3.3,)), 1),
            ("--corners tt --temps 27", grid(("tt",), (27,), rails), 3),
            ("--corners ss", grid(("ss",), temps, rails), 9),
            ("--supply-v 3.63", grid(procs, temps, (3.63,)), 15),
            ("--supply-tolerance 0.05", grid(procs, temps, (3.135, 3.3, 3.465)), 15),
            # These grids have the same displayed IDs as the full manifest.
            ("--supply-tolerance 0.101", grid(procs, temps, rails), 15),
            ("--temps -40 27.00001 125", grid(procs, temps, rails), 30),
            ("--temps -40 27 125 85", grid(procs, (*temps, 85), rails), 45),
        )
        for flags, want, overlap in cases:
            with self.subTest(flags), tempfile.TemporaryDirectory() as td:
                td = Path(td)
                rc, rec, _ = _ingest(td, _cm_index_work(td, 2, *flags.split()), bench=mk.CM_INDEX_BENCH)
                self.assertEqual(rc, 0)
                self.assertEqual((rec["outcome"], rec["points"], rec["expected_points"], rec["problems"]),
                                 ("complete", len(want), len(want), []))
                self.assertTrue(rec["complete"] and rec["citable"])
                self.assertEqual(rec["not_citable_reasons"], [])
                self.assertFalse(rec["full_coverage"] or rec["reference"])
                self.assertEqual(set(rec["derived"]), want)
                exp = td / "evidence" / mk.CM_INDEX_BENCH
                md = _record_md(exp, rec)
                claim = _claim_line(md)
                self.assertIn(f"Requested PVT points complete ({len(want)} of {len(want)})", claim)
                self.assertIn(f"Staged manifest points covered ({overlap} of 45)", claim)
                self.assertIn(f"Additional off-grid points ({len(want) - overlap})", claim)
                self.assertIn("full coverage NOT claimed", claim)
                self.assertNotIn("FULL COVERAGE", md)
                with mock.patch.object(tp, "EXP", exp):
                    with self.assertRaises(tp.ProbeRefused) as cm:
                        tp._record_path(None)
                self.assertEqual(cm.exception.code, "PVT_SELECTION_INVALID")

    def test_restricted_grid_that_is_not_citable_keeps_the_not_citable_claim(self):
        """The pre-existing claim strings keep their own conditions: a
        restricted grid that is also non-citable stays a NOT-CITABLE
        diagnostic, never the restricted-grid completion claim."""
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            rc, rec, _ = _ingest(td, _cm_index_work(td, 2, "--corners", "tt", "--temps", "27"),
                                 bench=mk.CM_INDEX_BENCH, ingest_dirty=True)
            self.assertEqual(rc, 0)
            self.assertTrue(rec["complete"])
            self.assertFalse(rec["citable"] or rec["reference"] or rec["full_coverage"])
            md = _record_md(td / "evidence" / mk.CM_INDEX_BENCH, rec)
            self.assertIn("NOT-CITABLE DIAGNOSTIC (full coverage NOT claimed", _claim_line(md))
            self.assertNotIn("FULL COVERAGE", md)

    def test_dirty_tools_replay_is_not_citable(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            rc, rec, _ = _ingest(td, _cm_index_work(td), bench=mk.CM_INDEX_BENCH, ingest_dirty=True)
            self.assertEqual(rc, 0)
            self.assertFalse(rec["citable"] or rec["reference"])
            self.assertEqual(rec["not_citable_reasons"],
                             ["derivation tooling (sim/tools, sim/harness) dirty at ingest commit 1ngest0"])


def _set_engine(work: Path, version, engine="ngspice", only=None, drop=False) -> None:
    for f in sorted(work.glob("report-*.json")):
        if only and only not in f.name:
            continue
        rep = json.loads(f.read_text())
        env = rep["environment"]
        env["engine"] = engine
        if drop:
            env.pop("engine_version", None)
        else:
            env["engine_version"] = version
        f.write_text(json.dumps(rep))


class _IngestMatrix(unittest.TestCase):
    """Runs a case over both record writers (ordinary and common-mode index)."""


    def _cases(self):
        yield "ordinary", BENCH, _generate, lambda td, w: _write_reports(w)
        yield "cm-index", mk.CM_INDEX_BENCH, lambda td, **k: _cm_index_work(td), None

    def _each(self):
        for label, bench, gen, wr in self._cases():
            with tempfile.TemporaryDirectory() as td:
                td = Path(td)
                work = gen(td, bench=bench) if label == "ordinary" else gen(td)
                if wr:
                    wr(td, work)
                yield label, td, work, bench

    def _no_evidence(self, td, bench):
        ev = td / "evidence" / bench
        return not any((ev / s).exists() and any((ev / s).iterdir()) for s in ("records", "corners", "netlist-snapshots"))


class EngineFloorIngest(_IngestMatrix):
    """Issue #269: the ngspice floor is enforced on ingested fleet reports."""

    def test_bundle_snapshots_floor_bound_to_commit(self):
        with tempfile.TemporaryDirectory() as td:
            b = _bundle(_generate(Path(td)))
            self.assertEqual(b["toolchain"]["ngspice_min_major"], 46)
            self.assertEqual(b["toolchain"]["commit"], ORIGIN)
            self.assertEqual(b["toolchain"]["file"], "sim/toolchain.json")

    def test_at_or_above_floor_passes_and_is_recorded(self):
        for ver in ("46", "47", "46.1"):
            for label, td, work, bench in self._each():
                with self.subTest(ver=ver, writer=label):
                    _set_engine(work, ver)
                    rc, rec, _ = _ingest(td, work, bench=bench)
                    self.assertEqual(rc, 0)
                    self.assertTrue(rec["citable"], rec["not_citable_reasons"])
                    ef = rec["ingest"]["engine_floor"]
                    self.assertEqual((ef["ngspice_min_major"], ef["floor_source"], ef["observed"], ef["override"]),
                                     (46, "source-bundle", [ver], False))

    def test_violations_refused_before_any_write(self):
        cases = {"below": dict(version="42"), "below-prefixed": dict(version="ngspice-45"),
                 "malformed": dict(version="forty-six"), "empty": dict(version=""),
                 "missing": dict(version=None, drop=True), "wrong-engine": dict(version="46", engine="xyce")}
        for name, kw in cases.items():
            for label, td, work, bench in self._each():
                with self.subTest(case=name, writer=label):
                    _set_engine(work, **kw)
                    rc, rec, _ = _ingest(td, work, bench=bench)
                    self.assertIn("ENGINE_FLOOR_VIOLATION", str(rc))
                    self.assertIsNone(rec)
                    self.assertTrue(self._no_evidence(td, bench))

    def test_mixed_versions_refused(self):
        for label, td, work, bench in self._each():
            with self.subTest(writer=label):
                _set_engine(work, "46")
                _set_engine(work, "47", only="v3.30")
                rc, rec, _ = _ingest(td, work, bench=bench)
                self.assertIn("mixed engine versions", str(rc))
                self.assertIsNone(rec)
                self.assertTrue(self._no_evidence(td, bench))

    def test_explicit_override_retains_non_citable_diagnostic(self):
        for label, td, work, bench in self._each():
            with self.subTest(writer=label):
                _set_engine(work, "42")
                rc, rec, _ = _ingest(td, work, "--allow-engine-drift", bench=bench)
                self.assertEqual(rc, 0)
                self.assertFalse(rec["citable"] or rec["reference"])
                ef = rec["ingest"]["engine_floor"]
                self.assertTrue(ef["override"])
                self.assertEqual(ef["observed"], ["42"])
                self.assertTrue(ef["violations"])
                self.assertTrue(any("engine floor override" in r for r in rec["not_citable_reasons"]))

    def test_override_flag_does_not_degrade_a_passing_set(self):
        for label, td, work, bench in self._each():
            with self.subTest(writer=label):
                rc, rec, _ = _ingest(td, work, "--allow-engine-drift", bench=bench)
                self.assertEqual(rc, 0)
                self.assertTrue(rec["citable"])
                self.assertFalse(rec["ingest"]["engine_floor"]["override"])

    def test_later_pin_change_does_not_alter_bundle_floor(self):
        for label, td, work, bench in self._each():
            with self.subTest(writer=label):
                _set_engine(work, "46")
                with mock.patch.object(htc, "load_pins", return_value={"ngspice_min_major": 99}):
                    rc, rec, _ = _ingest(td, work, bench=bench)
                self.assertEqual(rc, 0)
                self.assertEqual(rec["ingest"]["engine_floor"]["ngspice_min_major"], 46)

    def test_legacy_bundle_uses_checkout_floor_and_says_so(self):
        for label, td, work, bench in self._each():
            with self.subTest(writer=label):
                b = _bundle(work)
                b.pop("toolchain")
                (work / mk.BUNDLE_NAME).write_text(json.dumps(b, indent=1) + "\n")
                rc, rec, _ = _ingest(td, work, bench=bench)
                self.assertEqual(rc, 0)
                ef = rec["ingest"]["engine_floor"]
                self.assertEqual((ef["ngspice_min_major"], ef["floor_source"]),
                                 (46, "ingest-checkout (legacy bundle)"))
                _set_engine(work, "42")
                rc, rec, _ = _ingest(td, work, bench=bench)
                self.assertIn("ENGINE_FLOOR_VIOLATION", str(rc))

    def test_engine_major_parsing(self):
        self.assertEqual([htc.engine_major(v) for v in ("46", "ngspice-46", "46.1", "ngspice 45")], [46, 46, 46, 45])
        self.assertEqual([htc.engine_major(v) for v in (None, "", "x46", "46x", 46)], [None] * 5)


def _set_pdk(work: Path, only=None, drop=False, **kw) -> None:
    for f in sorted(work.glob("report-*.json")):
        if only and only not in f.name:
            continue
        rep = json.loads(f.read_text())
        if drop:
            rep.pop("provenance", None)
        else:
            rep["provenance"] = _prov(**kw)
        f.write_text(json.dumps(rep))


class PdkQualificationIngest(_IngestMatrix):
    """Issue #283: executor-reported open_pdks revision / variant is enforced."""

    def test_bundle_snapshots_pdk_requirement(self):
        with tempfile.TemporaryDirectory() as td:
            t = _bundle(_generate(Path(td)))["toolchain"]
            self.assertEqual((t["open_pdks"], t["pdk_variant"]), (PDK_REV, "gf180mcuD"))

    def test_matching_report_is_citable_and_recorded(self):
        for label, td, work, bench in self._each():
            with self.subTest(writer=label):
                rc, rec, _ = _ingest(td, work, bench=bench)
                self.assertEqual(rc, 0)
                self.assertTrue(rec["citable"], rec["not_citable_reasons"])
                q = rec["ingest"]["pdk_qualification"]
                self.assertEqual(q["required"], {"open_pdks": PDK_REV, "pdk_variant": "gf180mcuD"})
                self.assertEqual(q["observed"], [{"pdk_variant": "gf180mcuD", "open_pdks": PDK_REV}])
                self.assertEqual((q["required_source"], q["override"], q["model_lib_sha256"]),
                                 ("source-bundle", False, ["6" * 64]))

    def test_violations_refused_before_any_write(self):
        cases = {"wrong-revision": dict(rev="f" * 40), "wrong-variant": dict(name="gf180mcuC"),
                 "malformed": dict(rev="c6d73a"), "absent": dict(drop=True)}
        for name, kw in cases.items():
            for label, td, work, bench in self._each():
                with self.subTest(case=name, writer=label):
                    _set_pdk(work, **kw)
                    rc, rec, _ = _ingest(td, work, bench=bench)
                    self.assertIn("PDK_QUALIFICATION_FAILED", str(rc))
                    self.assertIsNone(rec)
                    self.assertTrue(self._no_evidence(td, bench))

    def test_mixed_identities_refused(self):
        for label, td, work, bench in self._each():
            with self.subTest(writer=label):
                _set_pdk(work, only="v3.30", rev="f" * 40)
                rc, rec, _ = _ingest(td, work, bench=bench)
                self.assertIn("PDK_QUALIFICATION_FAILED", str(rc))
                self.assertIn("mixed PDK identities", str(rc))
                self.assertIsNone(rec)

    def test_contradictory_model_hashes_refused(self):
        for label, td, work, bench in self._each():
            with self.subTest(writer=label):
                for f in work.glob("report-*.json"):
                    rep = json.loads(f.read_text())
                    rep["environment"]["models_lib_sha256"] = "7" * 64
                    f.write_text(json.dumps(rep))
                rc, rec, _ = _ingest(td, work, bench=bench)
                self.assertIn("contradictory model hashes", str(rc))

    def test_override_retains_non_citable_and_documents_it(self):
        for label, td, work, bench in self._each():
            with self.subTest(writer=label):
                _set_pdk(work, rev="f" * 40)
                rc, rec, out = _ingest(td, work, "--allow-pdk-drift", bench=bench)
                self.assertEqual(rc, 0)
                self.assertFalse(rec["citable"] or rec["reference"])
                q = rec["ingest"]["pdk_qualification"]
                self.assertTrue(q["override"] and q["violations"])
                self.assertTrue(any("PDK qualification override" in r for r in rec["not_citable_reasons"]))

    def test_override_does_not_degrade_matching_set(self):
        for label, td, work, bench in self._each():
            with self.subTest(writer=label):
                rc, rec, _ = _ingest(td, work, "--allow-pdk-drift", bench=bench)
                self.assertTrue(rec["citable"])

    def test_later_pin_change_does_not_alter_bundle_requirement(self):
        for label, td, work, bench in self._each():
            with self.subTest(writer=label):
                with mock.patch.object(htc, "load_pins", return_value={"open_pdks": "e" * 40, "ngspice_min_major": 46}):
                    rc, rec, _ = _ingest(td, work, bench=bench)
                self.assertEqual(rc, 0)
                self.assertEqual(rec["ingest"]["pdk_qualification"]["required"]["open_pdks"], PDK_REV)

    def test_legacy_bundle_uses_checkout_pin_and_says_so(self):
        for legacy in ("no-toolchain", "pre-283-toolchain"):
            for label, td, work, bench in self._each():
                with self.subTest(legacy=legacy, writer=label):
                    b = _bundle(work)
                    if legacy == "no-toolchain":
                        b.pop("toolchain")
                    else:
                        b["toolchain"].pop("open_pdks")
                        b["toolchain"].pop("pdk_variant")
                    (work / mk.BUNDLE_NAME).write_text(json.dumps(b, indent=1) + "\n")
                    rc, rec, _ = _ingest(td, work, bench=bench)
                    self.assertEqual(rc, 0)
                    q = rec["ingest"]["pdk_qualification"]
                    self.assertEqual((q["required_source"], q["required"]["open_pdks"], q["required"]["pdk_variant"]),
                                     ("ingest-checkout (legacy bundle)", PDK_REV, "gf180mcuD"))
                    _set_pdk(work, rev="f" * 40)
                    rc, rec, _ = _ingest(td, work, bench=bench)
                    self.assertIn("PDK_QUALIFICATION_FAILED", str(rc))

    def test_reproduce_guidance_names_qualification(self):
        for label, td, work, bench in self._each():
            with self.subTest(writer=label):
                _, rec, _ = _ingest(td, work, bench=bench)
                md = (td / "evidence" / bench / "records" / f"{rec['record_id']}.md").read_text()
                line = next(l for l in md.splitlines() if l.startswith("- **Reproduce**"))
                self.assertIn(f"PDK qualification: required `gf180mcuD` / open_pdks `{PDK_REV}`", line)
                self.assertIn("every leg matched", line)

    def test_committed_fleet_report_shape_parses(self):
        # Each archived report carries the PDK revision used for that run.
        corners = SIM / "comparator-offset-tran" / "corners"
        for run_id, revision in (
            ("20261010-013540611508-4a4df37", "c6d73a35f524070e85faff4a6a9eef49553ebc2b"),
            ("20261226-150159190886-744c1c1", "f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7"),
        ):
            with self.subTest(run_id=run_id):
                report = json.loads((corners / run_id / "report-main-v3.30.json").read_text())
                self.assertEqual(kr.report_pdk_identity(report), ("gf180mcuD", revision, []))


def _edit_snapshot(work: Path, **kw) -> None:
    b = _bundle(work)
    b["toolchain"].update(kw)
    (work / mk.BUNDLE_NAME).write_text(json.dumps(b, indent=1) + "\n")


class ToolchainSnapshotIdentity(_IngestMatrix):
    """Issue #283 review: the bundle's toolchain snapshot is verified against
    sim/toolchain.json at the clean origin commit, never merely trusted."""

    def _refused(self, td, bench, rc, rec, code, needle=""):
        self.assertIn(code, str(rc))
        self.assertIn(needle, str(rc))
        self.assertIsNone(rec)
        self.assertTrue(self._no_evidence(td, bench))

    def test_untampered_snapshot_is_verified_and_citable(self):
        for label, td, work, bench in self._each():
            with self.subTest(writer=label):
                rc, rec, _ = _ingest(td, work, bench=bench)
                self.assertEqual(rc, 0)
                self.assertTrue(rec["citable"], rec["not_citable_reasons"])

    def test_tampered_open_pdks_refused(self):
        # Executor reports agree with the tampered pin, so only the origin
        # binding can catch it.
        for label, td, work, bench in self._each():
            with self.subTest(writer=label):
                _edit_snapshot(work, open_pdks="f" * 40)
                _set_pdk(work, rev="f" * 40)
                rc, rec, _ = _ingest(td, work, bench=bench)
                self._refused(td, bench, rc, rec, "SOURCE_COMMIT_MISMATCH", "open_pdks")

    def test_tampered_ngspice_floor_refused(self):
        for label, td, work, bench in self._each():
            with self.subTest(writer=label):
                _edit_snapshot(work, ngspice_min_major=40)
                rc, rec, _ = _ingest(td, work, bench=bench)
                self._refused(td, bench, rc, rec, "SOURCE_COMMIT_MISMATCH", "ngspice_min_major")

    def test_tampered_snapshot_commit_refused(self):
        for label, td, work, bench in self._each():
            with self.subTest(writer=label):
                _edit_snapshot(work, commit="0" * 40)
                rc, rec, _ = _ingest(td, work, bench=bench)
                self._refused(td, bench, rc, rec, "SOURCE_COMMIT_MISMATCH", "snapshot was taken")

    def test_pin_file_hash_mismatch_at_origin_refused(self):
        def blob(commit, path):
            data = _committed_blob(commit, path)
            return data + b"\n" if path == "sim/toolchain.json" else data
        for label, td, work, bench in self._each():
            with self.subTest(writer=label):
                rc, rec, _ = _ingest(td, work, blob=blob, bench=bench)
                self._refused(td, bench, rc, rec, "SOURCE_COMMIT_MISMATCH", "sim/toolchain.json")

    def test_pin_file_unreadable_at_origin_is_non_citable(self):
        def blob(commit, path):
            return None if path == "sim/toolchain.json" else _committed_blob(commit, path)
        for label, td, work, bench in self._each():
            with self.subTest(writer=label):
                rc, rec, _ = _ingest(td, work, blob=blob, bench=bench)
                self.assertFalse(rec["citable"] or rec["reference"])
                self.assertTrue(any("sim/toolchain.json" in r and "not readable" in r
                                    for r in rec["not_citable_reasons"]), rec["not_citable_reasons"])

    def test_snapshot_variant_contradicting_requests_refused(self):
        # Reports agree with the tampered snapshot; the requests (hash-verified)
        # still select gf180mcuD, so the bundle contradicts itself.
        for label, td, work, bench in self._each():
            with self.subTest(writer=label):
                _edit_snapshot(work, pdk_variant="gf180mcuC")
                _set_pdk(work, name="gf180mcuC")
                rc, rec, _ = _ingest(td, work, "--allow-pdk-drift", bench=bench)
                self._refused(td, bench, rc, rec, "SOURCE_BUNDLE_INCONSISTENT", "models.pdk")


class ReproduceGuidance(unittest.TestCase):
    """Issue #272: both record writers share one bundle-derived formatter, so a
    non-default MC count / DUT selector survives into the Reproduce bullet."""

    DUT = "comparator-dr0004-cascode-exp"

    def _md(self, td, rec, bench):
        return (td / "evidence" / bench / "records" / f"{rec['record_id']}.md").read_text()

    def _line(self, md):
        return next(l for l in md.splitlines() if l.startswith("- **Reproduce**"))

    def test_single_supply_rail_replays_archived_requests(self):
        bench = mk.CM_INDEX_BENCH
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            work = _cm_index_work(td, 2, "--supply-v", "3.63")
            rc, rec, err = _ingest(td, work, bench=bench)
            self.assertEqual(rc, 0, err)
            line = self._line(self._md(td, rec, bench))
            self.assertIn(f"corners/{rec['record_id']}/request-*.json", line)
            self.assertIn(f"klt_record.py {bench} --mc-n 2 --from-report <workdir>", line)
            self.assertNotIn("KLT_SIM_BACKEND=batch", line)

    def test_full_supply_grid_regenerates_at_origin(self):
        bench = mk.CM_INDEX_BENCH
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            work = _cm_index_work(td, 2)
            rc, rec, err = _ingest(td, work, bench=bench)
            self.assertEqual(rc, 0, err)
            line = self._line(self._md(td, rec, bench))
            self.assertIn("At the origin commit: `KLT_SIM_BACKEND=batch python3 sim/tools/klt_record.py "
                          f"{bench} --mc-n 2`", line)

    def test_common_mode_writer_preserves_n_and_custom_dut(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            work = _generate(td, "--mc-n", "3", "--dut", self.DUT, bench=mk.CM_INDEX_BENCH)
            self.assertEqual(_bundle(work)["parameters"]["mc_n"], 3)
            # reuse the synthetic reports of the default-DUT helper for N=3
            tmp = td / "other"
            tmp.mkdir()
            ref = _cm_index_work(tmp, n=3)
            for f in ref.glob("report-*.json"):
                req = json.loads((work / f.name.replace("report-", "request-")).read_text())
                rep = json.loads(f.read_text())
                rep["environment"] = _link_env(work, _bundle(work), _bundle(work)["requests"][f.stem[7:]])
                rep["environment"]["monte_carlo"] = dict(req["monte_carlo"])
                rep["environment"]["remote"] = {"runner_klt_version": "0.5.0", "runner_compatibility": "match"}
                (work / f.name).write_text(json.dumps(rep))
            rc, rec, _ = _ingest(td, work, bench=mk.CM_INDEX_BENCH)
            self.assertEqual(rc, 0)
            line = self._line(self._md(td, rec, mk.CM_INDEX_BENCH))
            self.assertIn("--mc-n 3", line)
            self.assertNotIn("200", line)
            self.assertIn(f"--dut {self.DUT}", line)
            self.assertIn(ORIGIN, line)
            self.assertIn(INGEST, line)
            self.assertIn("derivation tooling ran at the ingest commit", line)

    def test_scored_writer_preserves_custom_dut_and_both_commits(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            work = _generate(td, "--dut", self.DUT)
            _write_reports(work)
            rc, rec, _ = _ingest(td, work)
            self.assertEqual(rc, 0)
            line = self._line(self._md(td, rec, BENCH))
            self.assertIn(f"--dut {self.DUT}", line)
            self.assertIn(ORIGIN, line)
            self.assertIn(INGEST, line)
            self.assertIn("derivation tooling ran at the ingest commit", line)

    def test_same_commit_has_no_replay_split(self):
        """Origin and ingest at one commit (git_state mocked in production form,
        full SHA): both writers print it in full and omit the split note."""
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            work = _generate(td, "--dut", self.DUT)
            _write_reports(work)
            rc, rec, _ = _ingest(td, work, ingest_sha=ORIGIN)
            self.assertEqual(rc, 0)
            self.assertEqual(rec["ingest"]["commit"], ORIGIN[:7])
            self.assertEqual(rec["ingest"]["commit_full"], ORIGIN)
            line = self._line(self._md(td, rec, BENCH))
            self.assertIn(f"origin commit `{ORIGIN}`; ingested at commit `{ORIGIN}`", line)
            self.assertNotIn("derivation tooling ran", line)
            self.assertNotIn("check out the origin commit", line)
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            rc, rec, _ = _ingest(td, _cm_index_work(td), bench=mk.CM_INDEX_BENCH, ingest_sha=ORIGIN)
            self.assertEqual(rc, 0)
            line = self._line(self._md(td, rec, mk.CM_INDEX_BENCH))
            self.assertIn(f"ingested at commit `{ORIGIN}`", line)
            self.assertNotIn("derivation tooling ran", line)

    def test_formatter_legacy_short_ingest_sha(self):
        """A record dict without the full ingest SHA falls back to the short one,
        matched by prefix rather than always reported as a split."""
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            work = _generate(td, "--mc-n", "3", bench="comparator-offset-mc")
            b = _bundle(work)
            tb = htb.load(work / b["testbench"]["staged_dir"])
            line = kr.reproduce_line("comparator-offset-mc", b, {"rid": "RID", "ingest_sha": ORIGIN[:7]}, tb)
            self.assertNotIn("derivation tooling ran", line)
            line = kr.reproduce_line("comparator-offset-mc", b, {"rid": "RID", "ingest_sha": "1ngest0"}, tb)
            self.assertIn("derivation tooling ran", line)

    def test_formatter_preserves_n3_and_flags_nondefault_grid(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            work = _generate(td, "--mc-n", "3", bench="comparator-offset-mc")
            b = _bundle(work)
            del b["parameters"]["supply_v"]  # Older bundles inherit the staged manifest's rails.
            tb = htb.load(work / b["testbench"]["staged_dir"])
            r = {"rid": "RID", "ingest_sha": ORIGIN[:7], "ingest_commit_full": ORIGIN}
            line = kr.reproduce_line("comparator-offset-mc", b, r, tb)
            self.assertIn("--mc-n 3", line)
            self.assertNotIn("--mc-n 200", line)
            self.assertNotIn("differs", line)
            self.assertNotIn("derivation tooling ran", line)  # same commit: no replay split
            b["parameters"]["temperatures_c"] = [27.0]
            line = kr.reproduce_line("comparator-offset-mc", b, r, tb)
            self.assertIn("differs from the CLI defaults", line)
            self.assertIn("corners/RID/request-*.json", line)
            self.assertIn(mk.BUNDLE_NAME, line)
            self.assertIn("design.ngspice", line)
            self.assertIn("--mc-n 3", line)


class ExistingRecordRefused(unittest.TestCase):
    """Both writers create the corner dir exclusively: an existing record id
    is refused, never overwritten (issue #254 keeps this for both paths)."""

    def _twice(self, bench, work_fn):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            work = work_fn(td)
            with mock.patch.object(kr, "datetime", _FrozenClock):
                rc, _rec, _ = _ingest(td, work, bench=bench)
                self.assertIn(rc, (0, 1))
                before = sorted(p.relative_to(td) for p in (td / "evidence").rglob("*"))
                with self.assertRaises(FileExistsError):
                    _ingest(td, work, bench=bench)
            self.assertEqual(sorted(p.relative_to(td) for p in (td / "evidence").rglob("*")), before)

    def test_scored_path(self):
        def work_fn(td):
            work = _generate(td)
            _write_reports(work)
            return work
        self._twice(BENCH, work_fn)

    def test_common_mode_path(self):
        self._twice(mk.CM_INDEX_BENCH, _cm_index_work)


class KickbackBothNodes(unittest.TestCase):
    """#160: the row-facing kickback peak covers BOTH 1 kohm input nodes."""

    RAW = {"ad_pos": 4e-3, "ad_neg": -3e-3, "adn_pos": 2e-3, "adn_neg": -2e-3}

    def _derive(self, raw):
        tb = htb.load(SIM / "comparator-kickback")
        names = set()
        for expr in tb.measure.values():
            names |= {t for t in __import__("re").findall(r"[A-Za-z_]\w*", expr) if t not in kr.MATH}
        full = {n: 2.0 + i for i, n in enumerate(sorted(names))}
        full.update(raw)
        return kr.derive("comparator-kickback", tb, {"main": ({"c": {"": full}}, [])})

    def test_aggregate_is_max_of_both_nodes(self):
        res, problems = self._derive(self.RAW)
        self.assertEqual(problems, [])
        d = res["c"]
        self.assertAlmostEqual(d["kick_1k_pnode_peak_mv"], 4.0)
        self.assertAlmostEqual(d["kick_1k_nnode_peak_mv"], 2.0)
        self.assertAlmostEqual(d["kick_1k_peak_mv"], 4.0)

    def test_negative_node_larger_sets_the_aggregate(self):
        raw = dict(self.RAW, adn_pos=1e-3, adn_neg=-7e-3)  # negative node worse than positive
        res, problems = self._derive(raw)
        self.assertEqual(problems, [])
        d = res["c"]
        self.assertAlmostEqual(d["kick_1k_nnode_peak_mv"], 7.0)
        self.assertGreater(d["kick_1k_nnode_peak_mv"], d["kick_1k_pnode_peak_mv"])
        self.assertAlmostEqual(d["kick_1k_peak_mv"], 7.0)  # cannot ignore the negative node
        self.assertEqual(kr.node_coverage(res), "both")
        self.assertIn("1/1 corners", kr.node_coverage_line(res))

    def test_positive_node_value_unchanged_vs_historical_definition(self):
        res, _ = self._derive(self.RAW)
        d = res["c"]
        self.assertAlmostEqual(d["kick_1k_pnode_peak_mv"], max(abs(self.RAW["ad_pos"]), abs(self.RAW["ad_neg"])) * 1e3)

    def test_negative_node_ingredients_are_requested_and_validated(self):
        tb = htb.load(SIM / "comparator-kickback")
        cards = "\n".join(tb.analyses)
        self.assertIn("meas tran adn_pos max v(adn)", cards)
        self.assertIn("meas tran adn_neg min v(adn)", cards)
        self.assertIn("v(ana)-v(asn)", tb.netlist.read_text())
        # missing / non-finite node measurement fails validation (no record cell)
        req = _req(meas=("ad_pos", "ad_neg", "adn_pos", "adn_neg"))
        for bad in (None, float("nan"), float("inf")):
            vals = {"ad_pos": 1e-3, "ad_neg": -1e-3, "adn_pos": 1e-3, "adn_neg": bad}
            rep = {"corners": [{"corner_id": "tt/27C", "status": "pass",
                                "measurements": [{"name": k, "value": v} for k, v in vals.items()]}]}
            req1 = dict(req, corners={"process": [{"name": "tt"}], "temperature_c": [27.0]})
            out, _bad, issues = kr.collect_checked(rep, req1, 3.3)
            self.assertEqual(out, {}, bad)
            self.assertTrue(any("adn_neg" in i for i in issues), (bad, issues))

    def test_legacy_positive_only_record_is_partial(self):
        legacy = {"c": {"kick_1k_peak_mv": 7.6, "kick_1k_pos_mv": 7.6}}
        self.assertEqual(kr.node_coverage(legacy), "positive-only")
        self.assertIn("PARTIAL", kr.node_coverage_line(legacy))


class DerivedValidation(unittest.TestCase):
    """#154: derived outputs are validated like the raw ingredients."""

    def _kick(self, raw_by_cid, measure):
        tb = types.SimpleNamespace(measure=measure)
        legs = {"main": ({cid: {"": v} for cid, v in raw_by_cid.items()}, [])}
        return kr.derive("comparator-kickback", tb, legs)

    def test_finite_inputs_unchanged(self):
        res, problems = self._kick({"c": {"a": 2.0, "b": 4.0}}, {"r": "a / b", "s": "sqrt(b)"})
        self.assertEqual(problems, [])
        self.assertEqual(res, {"c": {"r": 0.5, "s": 2.0}})

    def test_overflow_in_scaling_is_nonfinite_derived(self):
        leg = ({"c": {"": {"onoise_total": 1e305, "inoise_total": 1.0, "av_dc": 10.0}}}, [])
        res, problems = kr.derive("comparator-preamp-noise", None, {"noise": leg, "ac": leg})
        self.assertEqual(res, {})
        self.assertTrue(any(p.startswith("NONFINITE_DERIVED: c onoise_uv") for p in problems), problems)
        self.assertTrue(any("vn_in_uv" in p for p in problems))

    def test_overflow_exception_named_with_corner_and_measurement(self):
        res, problems = self._kick({"c": {"a": 1e308}}, {"big": "a ** 2"})
        self.assertEqual(res, {})
        self.assertEqual(len(problems), 1)
        self.assertTrue(problems[0].startswith("DERIVE_ERROR: c big: OverflowError"), problems)

    def test_arithmetic_errors_do_not_hide_other_corners(self):
        res, problems = self._kick(
            {"bad1": {"a": 1.0, "b": 0.0}, "good": {"a": 1.0, "b": 2.0}, "bad2": {"a": -4.0, "b": 1.0}},
            {"ratio": "a / b", "root": "sqrt(a)"},
        )
        self.assertEqual(sorted(res), ["good"])
        text = "\n".join(problems)
        self.assertIn("DERIVE_ERROR: bad1 ratio: ZeroDivisionError", text)
        self.assertIn("DERIVE_ERROR: bad2 root: ValueError", text)

    def test_all_outputs_of_a_bad_corner_are_reported(self):
        _, problems = self._kick({"c": {"a": 1.0, "b": 0.0}}, {"x": "a / b", "y": "1 / b"})
        self.assertEqual(len(problems), 2)

    def test_offset_mc_overflow_and_zero_mean_gain(self):
        smp = {"mc0": {"dv0": 1e306, "dv1": -1e306}, "mc1": {"dv0": 0.0, "dv1": 1.0}}
        res, problems = kr.derive("comparator-offset-mc", None, {"main": ({"c": smp}, [])})
        self.assertEqual(res, {})
        self.assertTrue(problems and all(p.startswith(("NONFINITE_DERIVED: c", "DERIVE_ERROR: c")) for p in problems))
        # gains +g and -g: finite draws but mean gain is exactly 0
        smp = {"mc0": {"dv0": 0.0, "dv1": 1.0}, "mc1": {"dv0": 0.0, "dv1": -1.0}}
        res, problems = kr.derive("comparator-offset-mc", None, {"main": ({"c": smp}, [])})
        self.assertEqual(res, {})
        self.assertTrue(any(p.startswith("DERIVE_ERROR: c av_sigma_pct: ZeroDivisionError") for p in problems))

    def test_bad_corner_cannot_be_complete(self):
        # main() requires `not problems and len(derived) == expected`
        res, problems = self._kick({"c": {"a": 1.0, "b": 0.0}}, {"x": "a / b"})
        self.assertTrue(problems or len(res) < 1)
        self.assertEqual(len(res), 0)


# ---------------------------------------------------------------------------
# Consumer-window common-mode feasibility contract (issue #182). Synthetic
# CONTRACT VALIDATION only: every value below is a hand-chosen fixture, not
# simulation evidence, and nothing here can mint a record -- the bench is
# refused with UNSUPPORTED_EXECUTOR_CAPABILITY on the real paths.
# ---------------------------------------------------------------------------

CMW = mk.CM_WINDOW_BENCH

#: Two deliberately asymmetric draws, given as (gain, offset) per common mode
#: so every expected number below is hand-derivable:
#:   draw 0: dn (20, -50 uV)  mid (25, +40 uV)   up (16, +125 uV)
#:           -> dvos_dn = -90 uV, dvos_up = +85 uV
#:   draw 1: dn (10, +200 uV) mid (20, -100 uV)  up (40, -25 uV)
#:           -> dvos_dn = +300 uV, dvos_up = +75 uV
CMW_DRAWS = [
    {"dn": (20.0, -50e-6), "mid": (25.0, 40e-6), "up": (16.0, 125e-6)},
    {"dn": (10.0, 200e-6), "mid": (20.0, -100e-6), "up": (40.0, -25e-6)},
]


def _cmw_dv(draw: dict) -> dict:
    """(gain, offset) per common mode -> the six dv values (dv0 = -vos*gain)."""
    out = {}
    for p, (g, vos) in draw.items():
        out[f"{p}_0"] = -vos * g
        out[f"{p}_2m"] = -vos * g + g * mk.CM_WINDOW_VD_STEP_V
    return out


def _cmw_request(n: int = 2) -> dict:
    req = dict(mk.cm_window_leg(n))
    req["corners"] = {"process": [{"name": "tt", "sections": ["typical"]}], "temperature_c": [27.0]}
    req["batch"] = {"runner_version_check": "enforce"}
    return req


def _cmw_report(draws=CMW_DRAWS, runner="0.7.0", compat="match", seed=mk.OFFSET_MC_SEED) -> dict:
    """A synthetic report of the six-point request: one corners[] entry per
    draw, carrying all 18 named values and the draw's monte_carlo identity."""
    corners = []
    for i, draw in enumerate(draws):
        dv = _cmw_dv(draw)
        meas = []
        for label, (vcmd, vd, _) in mk.CM_WINDOW_POINTS.items():
            meas += [{"name": f"dv_{label}", "value": dv[label]},
                     {"name": f"xcm_{label}", "value": vcmd},
                     {"name": f"xvd_{label}", "value": vd}]
        corners.append({"corner_id": f"tt/27C/mc{i}", "status": "pass", "measurements": meas,
                        "monte_carlo": {"sample_index": i, "seed": 1000 + i}})
    return {"corners": corners, "environment": {
        "monte_carlo": {"n": len(draws), "seed": seed, "vary": "mismatch"},
        "remote": {"provider": "aws-batch-fleet", "runner_klt_version": runner,
                   "client_klt_version": runner, "runner_compatibility": compat}}}


def _cmw_codes(issues):
    return {i.split(":", 1)[0] for i in issues}


class CmWindowRequestContract(unittest.TestCase):
    def test_one_analysis_one_draw_set_all_points_index_the_same_solve(self):
        leg = mk.cm_window_leg(7)
        self.assertEqual(leg["analysis"], {"kind": "dc", "args": "vd 0 2m 2m vcmd -100m 100m 100m"})
        self.assertEqual(leg["monte_carlo"], {"n": 7, "seed": mk.OFFSET_MC_SEED, "vary": "mismatch"})
        ms = leg["measurements"]
        self.assertEqual(len(ms), 18)
        self.assertTrue(all(set(m) == {"name", "expr"} for m in ms))  # no `.meas` card at all
        # Each label reads dv and both coordinates at ONE index of the one solve.
        for label, (_, _, k) in mk.CM_WINDOW_POINTS.items():
            got = {m["name"]: m["expr"] for m in ms if m["name"].endswith("_" + label)}
            self.assertEqual(got, {f"dv_{label}": f"v(dd)[{k}]", f"xcm_{label}": f"v(cm)[{k}]-v(cmb)[{k}]",
                                   f"xvd_{label}": f"v(vd)[{k}]"})
        self.assertEqual(kr.check_cm_window_request(_cmw_request()), [])

    def test_point_map_matches_ngspice_nested_order(self):
        # `dc A a0 a1 da B b0 b1 db`: A is the inner (fast) source, so the
        # flattened index of (vcmd_j, vd_i) is 2*j + i.
        vds, vcmds = (0.0, 2e-3), (-0.1, 0.0, 0.1)
        flat = [(c, d) for c in vcmds for d in vds]
        for label, (vcmd, vd, k) in mk.CM_WINDOW_POINTS.items():
            self.assertEqual(flat[k], (vcmd, vd), label)
        self.assertEqual(sorted(k for _, _, k in mk.CM_WINDOW_POINTS.values()), list(range(6)))

    def test_bad_request_shapes_refused(self):
        def issues(edit):
            req = json.loads(json.dumps(_cmw_request()))
            edit(req)
            return kr.check_cm_window_request(req)
        self.assertTrue(issues(lambda r: r["analysis"].update(args="vd 0 2m 2m")))
        self.assertTrue(issues(lambda r: r.pop("monte_carlo")))
        self.assertTrue(issues(lambda r: r["batch"].update(runner_version_check="warn")))
        # A `.meas` card cannot name the outer coordinate.
        self.assertTrue(any("`.meas` card" in i for i in issues(lambda r: r["measurements"][0].update(
            spice=".meas dc dv_dn_0 find v(dd) at=0"))))
        # Swapped point mapping: dn's dv reads up's index.
        def swap(r):
            for m in r["measurements"]:
                if m["name"] == "dv_dn_0":
                    m["expr"] = "v(dd)[4]"
        self.assertTrue(any("dv_dn_0" in i for i in issues(swap)))
        self.assertTrue(issues(lambda r: r["measurements"].pop()))

    def test_capability_gap_by_runner_version(self):
        gap = mk.cm_window_capability_gap("0.5.0")
        self.assertIn("'spice'", gap)
        self.assertIn("expr", gap)
        self.assertIn("klt >= 0.7.0", gap)
        for ok in ("0.7.0", "0.7.0+g5e5b55992a7f", "klt 0.8.1"):
            self.assertIsNone(mk.cm_window_capability_gap(ok), ok)
        for bad in (None, "", "unknown", "0.6.9"):
            self.assertIsNotNone(mk.cm_window_capability_gap(bad), bad)
        # The observed fleet runner is the unsupported one: the real paths refuse.
        self.assertIsNotNone(mk.cm_window_capability_gap(mk.FLEET_RUNNER_KLT_OBSERVED))

    def test_mk_request_refused_before_anything_is_staged(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "out"
            with mock.patch.object(sys, "argv", ["mk_klt_request.py", CMW, str(out)]), \
                    mock.patch.object(mk.hpdk, "find_pdk") as pdk, \
                    self.assertRaises(SystemExit) as cm:
                mk.main()
            self.assertTrue(str(cm.exception.code).startswith("UNSUPPORTED_EXECUTOR_CAPABILITY: "))
            self.assertFalse(out.exists())
            pdk.assert_not_called()
        with self.assertRaises(SystemExit) as cm:
            mk.legs_for(CMW, None, 3)
        self.assertIn("UNSUPPORTED_EXECUTOR_CAPABILITY", str(cm.exception.code))

    def test_record_path_refused_and_nothing_minted(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            rc, rec, _ = _ingest(td, td / "work", bench=CMW)
            self.assertIn("UNSUPPORTED_EXECUTOR_CAPABILITY", str(rc))
            self.assertIsNone(rec)
            self.assertFalse(any((td / "evidence" / CMW).iterdir()))
            # Even with a capable runner there is no minting path yet.
            with mock.patch.object(mk, "FLEET_RUNNER_KLT_OBSERVED", "0.7.0"):
                rc, rec, _ = _ingest(td, td / "work", bench=CMW)
            self.assertIn("full 45-point coverage pending", str(rc))
            self.assertIsNone(rec)

    def test_bench_is_separate_and_historical_bench_untouched(self):
        tb = htb.load(SIM / CMW)
        self.assertIn("  dc vd 0 2m 2m vcmd -100m 100m 100m", tb.analyses)
        old = htb.load(SIM / "comparator-offset-mc")
        self.assertIn("  dc vd 0 2m 2m vcmd -50m 50m 50m", old.analyses)
        self.assertNotEqual(tb.netlist, old.netlist)
        # The adapter's outputs are the manifest's measure names.
        res, _ = kr.derive_cm_window({"c": {f"mc{i}": _cmw_dv(d) for i, d in enumerate(CMW_DRAWS)}})
        self.assertEqual(set(res["c"]), set(tb.measure))
        self.assertNotIn(CMW, kr.SPEC)  # no ratified row, no score


def _cmi_request(n: int = 4) -> dict:
    """A well-formed monotonic-index request (`check_cm_index_request` -> [])."""
    return {"analysis": {"kind": "dc", "args": mk.CM_INDEX_DC_ARGS},
            **{k: v for k, v in mk.cm_index_leg(n).items() if k != "analysis"}}


class CmAdapterSharedValidators(unittest.TestCase):
    """Issue #480: both common-mode adapters validate their request shape and
    their executor identity through one private helper each. Every diagnostic
    string is pinned here so the shared helpers cannot drift them."""

    BAD_SHAPE = {
        "analysis": {"kind": "tran", "args": "vd 0 2m 2m"},
        "monte_carlo": {"n": 0, "seed": 1, "vary": "all"},
        "measurements": [{"name": "dv_dn_0", "expr": "v(dd)[4]", "spice": ".meas dc dv_dn_0 find v(dd) at=4"},
                         {"name": "xcm_dn_0"}],
        "batch": {"runner_version_check": "warn"},
    }
    NO_RUNNER = "UNSUPPORTED_EXECUTOR_CAPABILITY: report names no fleet runner (environment.remote)"

    def test_request_shape_diagnostics_are_pinned(self):
        self.assertEqual(kr.check_cm_window_request(json.loads(json.dumps(self.BAD_SHAPE))), [
            "REQUEST_SHAPE_INVALID: analysis {'kind': 'tran', 'args': 'vd 0 2m 2m'} is not the one nested "
            "sweep `dc vd 0 2m 2m vcmd -100m 100m 100m`",
            "REQUEST_SHAPE_INVALID: monte_carlo {'n': 0, 'seed': 1, 'vary': 'all'} is not a mismatch draw set",
            "REQUEST_SHAPE_INVALID: measurements ['dv_dn_0', 'xcm_dn_0'] != the six-point set",
            "REQUEST_SHAPE_INVALID: 'dv_dn_0' is a `.meas` card; `at=` on the nested sweep cannot select the "
            "outer common-mode coordinate",
            "REQUEST_SHAPE_INVALID: 'xcm_dn_0' reads None, its point is 'v(cm)[0]-v(cmb)[0]'",
            "REQUEST_SHAPE_INVALID: batch.runner_version_check must be 'enforce' (an older runner must refuse "
            "before simulating, not be detected afterwards)",
        ])
        self.assertEqual(kr.check_cm_index_request(json.loads(json.dumps(self.BAD_SHAPE))), [
            "REQUEST_SHAPE_INVALID: analysis {'kind': 'tran', 'args': 'vd 0 2m 2m'} is not the one monotonic "
            "index sweep `dc vidx 0 5 1`",
            "REQUEST_SHAPE_INVALID: monte_carlo {'n': 0, 'seed': 1, 'vary': 'all'} is not a mismatch draw set",
            "REQUEST_SHAPE_INVALID: measurements ['dv_dn_0', 'xcm_dn_0'] != the six-point set",
            "REQUEST_SHAPE_INVALID: 'dv_dn_0' is an `expr` entry; the index bench uses raw `.meas` cards",
            "REQUEST_SHAPE_INVALID: 'xcm_dn_0' reads None, its point is '.meas dc xcm_dn_0 find v(xcm) at=0'",
        ])
        # The per-point read-back diagnostic names the adapter's own form ...
        req = _cmw_request()
        req["measurements"][0]["expr"] = "v(dd)[4]"
        self.assertEqual(kr.check_cm_window_request(req),
                         ["REQUEST_SHAPE_INVALID: 'dv_dn_0' reads 'v(dd)[4]', its point is 'v(dd)[0]'"])
        req = _cmi_request()
        req["measurements"][0]["spice"] = ".meas dc dv_dn_0 find v(dd) at=4"
        self.assertEqual(kr.check_cm_index_request(req), [
            "REQUEST_SHAPE_INVALID: 'dv_dn_0' reads '.meas dc dv_dn_0 find v(dd) at=4', "
            "its point is '.meas dc dv_dn_0 find v(dd) at=0'"])
        # ... and only the nested-sweep adapter gates on the runner version check.
        req = _cmi_request()
        req["batch"] = {"runner_version_check": "warn"}
        self.assertEqual(kr.check_cm_index_request(req), [])

    def test_executor_diagnostics_are_pinned(self):
        shard = {"runner_klt_version": "0.7.0", "runner_compatibility": "match"}
        cap = "UNSUPPORTED_EXECUTOR_CAPABILITY: "
        for remote in (dict(shard), {"fleet": [dict(shard)]}, [shard]):  # one capable runner, three spellings
            rep = {"environment": {"remote": remote}}
            self.assertEqual(kr.check_cm_index_executor(rep), [])
            self.assertEqual(kr.check_cm_window_executor(rep), [])
        # No runner LIST at all: the shared unpacking names the same defect for both adapters.
        for remote in (None, "aws-batch", {"fleet": "x"}, {"fleet": {"a": 1}}):
            with self.subTest(remote=remote):
                rep = {"environment": {"remote": remote}}
                self.assertEqual(kr.check_cm_index_executor(rep), [self.NO_RUNNER])
                self.assertEqual(kr.check_cm_window_executor(rep), [self.NO_RUNNER])
        # A list that IS there but holds a versionless shard: the index adapter
        # has no version gate of its own and names the missing runner; the
        # window adapter reports that shard's capability gap.
        for remote in ({}, {"runner_compatibility": "match"}, {"fleet": []}, [shard, "junk"]):
            with self.subTest(remote=remote):
                rep = {"environment": {"remote": remote}}
                self.assertEqual(kr.check_cm_index_executor(rep), [self.NO_RUNNER])
                self.assertEqual(kr.check_cm_window_executor(rep), [cap + mk.cm_window_capability_gap(None)])
        rep = {"environment": {"remote": {"runner_klt_version": "0.7.0", "runner_compatibility": "mismatch"}}}
        self.assertEqual(kr.check_cm_index_executor(rep), [])
        self.assertEqual(kr.check_cm_window_executor(rep), [cap + "runner_compatibility 'mismatch', not 'match'"])
        rep = {"environment": {"remote": {"fleet": [dict(shard), {"runner_klt_version": "0.5.0",
                                                                 "runner_compatibility": "mismatch"}]}}}
        self.assertEqual(kr.check_cm_index_executor(rep), [])
        self.assertEqual(kr.check_cm_window_executor(rep), [cap + mk.cm_window_capability_gap("0.5.0")])

    def test_public_validators_delegate_to_the_shared_helpers(self):
        req, rep = _cmw_request(), {"environment": {"remote": {"runner_klt_version": "0.7.0"}}}
        for public in (kr.check_cm_window_request, kr.check_cm_index_request):
            with mock.patch.object(kr, "_check_cm_request", return_value=["x"]) as shared:
                self.assertEqual(public(req), ["x"])
                self.assertIs(shared.call_args.args[0], req)
        for public in (kr.check_cm_window_executor, kr.check_cm_index_executor):
            with mock.patch.object(kr, "_fleet_runners", return_value=[]) as shared:
                self.assertEqual(public(rep), [self.NO_RUNNER])
                self.assertIs(shared.call_args.args[0], rep)


class CmWindowDerivation(unittest.TestCase):
    CID = "tt_27c_3.30v"

    def _collect(self, rep, req=None):
        return kr.collect_cm_window(rep, req or _cmw_request(), 3.3)

    def test_hand_calculated_two_draw_fixture(self):
        samples, issues = self._collect(_cmw_report())
        self.assertEqual(issues, [])
        d0 = kr.derive_cm_window_draw(samples[self.CID]["mc0"])
        self.assertAlmostEqual(d0["av_dn"], 20.0, places=9)
        self.assertAlmostEqual(d0["av_mid"], 25.0, places=9)
        self.assertAlmostEqual(d0["av_up"], 16.0, places=9)
        self.assertAlmostEqual(d0["vos_mid"] * 1e6, 40.0, places=6)
        self.assertAlmostEqual(d0["dvos_dn"] * 1e6, -90.0, places=6)
        self.assertAlmostEqual(d0["dvos_up"] * 1e6, 85.0, places=6)
        d1 = kr.derive_cm_window_draw(samples[self.CID]["mc1"])
        self.assertAlmostEqual(d1["av_mid"], 20.0, places=9)
        self.assertAlmostEqual(d1["dvos_dn"] * 1e6, 300.0, places=6)
        self.assertAlmostEqual(d1["dvos_up"] * 1e6, 75.0, places=6)
        res, problems = kr.derive_cm_window(samples)
        self.assertEqual(problems, [])
        r = res[self.CID]
        self.assertEqual(r["n_samples"], 2)
        self.assertAlmostEqual(r["mean_vos_mid_uv"], -30.0, places=6)
        self.assertAlmostEqual(r["sig_vos_mid_mv"], 0.070, places=9)   # population: |40-(-100)|/2 uV
        self.assertAlmostEqual(r["mean_dvos_dn_uv"], 105.0, places=6)
        self.assertAlmostEqual(r["sig_dvos_dn_uv"], 195.0, places=6)
        self.assertAlmostEqual(r["mean_dvos_up_uv"], 80.0, places=6)
        self.assertAlmostEqual(r["sig_dvos_up_uv"], 5.0, places=6)
        self.assertAlmostEqual(r["av_dn_mean"], 15.0, places=9)
        self.assertAlmostEqual(r["av_mid_mean"], 22.5, places=9)
        self.assertAlmostEqual(r["av_up_mean"], 28.0, places=9)
        self.assertAlmostEqual(r["av_sigma_pct"], 2.5 / 22.5 * 100, places=9)
        # Population, not sample, sigma (n = 2: they differ by sqrt(2)).
        self.assertNotAlmostEqual(r["sig_dvos_dn_uv"], 195.0 * math.sqrt(2), places=3)

    def test_paired_delta_is_within_draw_not_across_populations(self):
        # The same marginal populations, re-paired across draws, give a
        # different delta sigma: the pairing is what is being measured.
        samples, _ = self._collect(_cmw_report())
        res, _ = kr.derive_cm_window(samples)
        crossed = [dict(CMW_DRAWS[0], mid=CMW_DRAWS[1]["mid"]), dict(CMW_DRAWS[1], mid=CMW_DRAWS[0]["mid"])]
        res_x, _ = kr.derive_cm_window(self._collect(_cmw_report(crossed))[0])
        self.assertAlmostEqual(res_x[self.CID]["sig_vos_mid_mv"], res[self.CID]["sig_vos_mid_mv"], places=12)
        self.assertNotAlmostEqual(res_x[self.CID]["sig_dvos_dn_uv"], res[self.CID]["sig_dvos_dn_uv"], places=3)

    def test_shuffled_order_is_correct_by_identity(self):
        import random
        rep = _cmw_report()
        rng = random.Random(182)
        rng.shuffle(rep["corners"])
        for c in rep["corners"]:
            rng.shuffle(c["measurements"])
        a, ia = self._collect(_cmw_report())
        b, ib = self._collect(rep)
        self.assertEqual((ia, ib), ([], []))
        self.assertEqual(a, b)
        self.assertEqual(kr.derive_cm_window(a), kr.derive_cm_window(b))

    def test_duplicate_missing_and_misidentified_samples(self):
        rep = _cmw_report()
        rep["corners"].append(json.loads(json.dumps(rep["corners"][0])))
        out, issues = self._collect(rep)
        self.assertIn("DUPLICATE_SAMPLE", _cmw_codes(issues))
        self.assertNotIn("mc0", out[self.CID])  # neither copy is trusted
        rep = _cmw_report()
        rep["corners"].pop()
        _, issues = self._collect(rep)
        self.assertIn("MISSING_SAMPLE: tt_27c_3.30v/mc1 has no result", issues)
        rep = _cmw_report()
        rep["corners"][1]["monte_carlo"]["sample_index"] = 0
        _, issues = self._collect(rep)
        self.assertIn("SAMPLE_IDENTITY_MISMATCH", _cmw_codes(issues))
        rep = _cmw_report()
        rep["corners"][1]["corner_id"] = "tt/27C/mc9"
        _, issues = self._collect(rep)
        self.assertTrue({"UNEXPECTED_SAMPLE", "MISSING_SAMPLE"} <= _cmw_codes(issues))
        rep = _cmw_report()
        rep["corners"][0]["status"] = "error"
        _, issues = self._collect(rep)
        self.assertIn("FAILED_SAMPLE", _cmw_codes(issues))

    def test_wrong_endpoint_labels_fail_on_coordinate_readback(self):
        # A writer that swaps the dn/up labels (values intact, labels wrong):
        # the read-back coordinates name the other endpoint.
        rep = _cmw_report()
        for m in rep["corners"][0]["measurements"]:
            n = m["name"]
            m["name"] = n.replace("_dn_", "_UP_").replace("_up_", "_dn_").replace("_UP_", "_up_")
        out, issues = self._collect(rep)
        self.assertIn("COORDINATE_MISMATCH", _cmw_codes(issues))
        self.assertNotIn("mc0", out.get(self.CID, {}))
        # vd swapped within one common mode is caught the same way.
        rep = _cmw_report()
        for m in rep["corners"][1]["measurements"]:
            if m["name"] in ("xvd_mid_0", "xvd_mid_2m"):
                m["value"] = 2e-3 if m["name"].endswith("_0") else 0.0
        _, issues = self._collect(rep)
        self.assertTrue(any(i.startswith("COORDINATE_MISMATCH: tt/27C/mc1 mid_0") for i in issues))

    def test_unknown_label_and_incomplete_sample(self):
        rep = _cmw_report()
        for m in rep["corners"][0]["measurements"]:
            if m["name"] == "dv_up_2m":
                m["name"] = "dv_hi_2m"
        _, issues = self._collect(rep)
        self.assertTrue({"UNEXPECTED_VALUE", "INCOMPLETE_SAMPLE"} <= _cmw_codes(issues))
        rep = _cmw_report()
        rep["corners"][1]["measurements"] = rep["corners"][1]["measurements"][:-1]
        out, issues = self._collect(rep)
        self.assertEqual(_cmw_codes(issues), {"INCOMPLETE_SAMPLE"})
        self.assertEqual(sorted(out[self.CID]), ["mc0"])
        rep = _cmw_report()
        rep["corners"][0]["measurements"].append({"name": "dv_mid_0", "value": 0.0})
        _, issues = self._collect(rep)
        self.assertIn("DUPLICATE_VALUE", _cmw_codes(issues))

    def test_six_values_split_across_two_samples_are_not_a_draw(self):
        # Half the points under mc0, half under mc1: neither is a complete
        # draw of one analysis, so neither contributes.
        rep = _cmw_report()
        a, b = rep["corners"]
        a["measurements"] = [m for m in a["measurements"] if "_up_" not in m["name"]]
        b["measurements"] = [m for m in b["measurements"] if "_up_" in m["name"]]
        out, issues = self._collect(rep)
        self.assertEqual(out, {})
        self.assertEqual(_cmw_codes(issues), {"INCOMPLETE_SAMPLE"})

    def test_nonfinite_values_refused(self):
        for bad in (float("nan"), float("inf"), None, "1e-3", True):
            rep = _cmw_report()
            rep["corners"][0]["measurements"][0]["value"] = bad
            out, issues = self._collect(rep)
            self.assertIn("NONFINITE_VALUE", _cmw_codes(issues), bad)
            self.assertNotIn("mc0", out[self.CID])

    def test_zero_negative_and_overflowing_gain_drop_the_point(self):
        for edit in ({"mid_2m": None}, {"up_2m": "neg"}):
            dv = [_cmw_dv(d) for d in CMW_DRAWS]
            if "mid_2m" in edit:
                dv[1]["mid_2m"] = dv[1]["mid_0"]                 # zero gain
            else:
                dv[0]["up_2m"] = dv[0]["up_0"] - 1e-3            # negative gain
            res, problems = kr.derive_cm_window({self.CID: {f"mc{i}": v for i, v in enumerate(dv)}})
            self.assertEqual(res, {})
            self.assertTrue(problems and all(p.startswith("INVALID_GAIN: tt_27c_3.30v/mc") for p in problems))
        dv = _cmw_dv(CMW_DRAWS[0])
        dv["dn_0"], dv["dn_2m"] = -1e308, 1e308                  # (dv1 - dv0) overflows
        with self.assertRaises(ValueError) as cm:
            kr.derive_cm_window_draw(dv)
        self.assertEqual(cm.exception.args[0], "INVALID_GAIN")

    def test_executor_without_expr_or_version_match_is_unsupported(self):
        for runner, compat in (("0.5.0", "mismatch"), ("0.7.0", "mismatch"), (None, "unknown")):
            _, issues = self._collect(_cmw_report(runner=runner, compat=compat))
            self.assertIn("UNSUPPORTED_EXECUTOR_CAPABILITY", _cmw_codes(issues), runner)
        rep = _cmw_report()
        del rep["environment"]["remote"]
        _, issues = self._collect(rep)
        self.assertIn("UNSUPPORTED_EXECUTOR_CAPABILITY", _cmw_codes(issues))
        rep = _cmw_report()
        rep["environment"]["remote"]["fleet"] = [{"runner_klt_version": "0.7.0", "runner_compatibility": "match"},
                                                 {"runner_klt_version": "0.5.0", "runner_compatibility": "mismatch"}]
        _, issues = self._collect(rep)
        self.assertIn("UNSUPPORTED_EXECUTOR_CAPABILITY", _cmw_codes(issues))  # every shard must qualify

    def test_mc_declaration_and_request_shape_checked_at_collection(self):
        _, issues = self._collect(_cmw_report(seed=1))
        self.assertIn("MC_DECLARATION_MISMATCH", _cmw_codes(issues))
        req = _cmw_request()
        req["batch"]["runner_version_check"] = "warn"
        _, issues = self._collect(_cmw_report(), req)
        self.assertIn("REQUEST_SHAPE_INVALID", _cmw_codes(issues))

    def test_separate_request_seed_equality_is_not_pairing(self):
        # Three requests, one per common mode, all seeded identically: the
        # seed reproduces a sequence of separately randomized decks, not one
        # instance. Refused regardless of how well the seeds line up.
        reps = [_cmw_report(), _cmw_report(), _cmw_report()]
        for r in reps:
            self.assertEqual(r["environment"]["monte_carlo"]["seed"], mk.OFFSET_MC_SEED)
        with self.assertRaises(SystemExit) as cm:
            kr.pair_cm_window_reports(reps)
        self.assertTrue(str(cm.exception.code).startswith("SEPARATE_REQUEST_PAIRING: 3 reports"))
        self.assertIn("same monte_carlo seed", str(cm.exception.code))
        with self.assertRaises(SystemExit):
            kr.pair_cm_window_reports([])
        self.assertIs(kr.pair_cm_window_reports(reps[:1]), reps[0])


#: Raw `.meas` ingredients of each bench's decision measurements (tb.json `measure`).
_DECISION_RAW = {
    # The reverse-polarity raws (issue #158) carry the MIRRORED polarity: the
    # mirrored instances decide HIGH at the first strobe (>= 0.9) and LOW at
    # the second (<= 0.1), so the manifest's supplemental `dout_*_rev_*`
    # bounds -- evaluated by decision_correctness like any other `dout_*`
    # bound -- hold for a correctly-deciding record.
    "comparator-regeneration": {"da_first": 0.0, "db_first": 0.0, "dc_first": 0.0,
                                "da_end": 1.0, "db_end": 1.0, "dc_end": 1.0,
                                "dra_first": 1.0, "drb_first": 1.0, "drc_first": 1.0,
                                "dra_end": 0.0, "drb_end": 0.0, "drc_end": 0.0},
    "comparator-kickback": {"da_end": 1.0, "db_end": 1.0, "dc_end": 1.0},
}


class DecisionCorrectness(unittest.TestCase):
    """#273: latch-decision polarity checks are a structured, per-corner result."""

    def _derived(self, bench, **raw):
        tb = htb.load(SIM / bench)
        names = set()
        for expr in tb.measure.values():
            names |= {t for t in __import__("re").findall(r"[A-Za-z_]\w*", expr) if t not in kr.MATH}
        full = {n: 2.0 + i for i, n in enumerate(sorted(names))}
        full.update(_DECISION_RAW[bench], **raw)
        res, problems = kr.derive(bench, tb, {"main": ({"tt_27c_3.30v": {"": full}}, [])})
        self.assertEqual(problems, [])
        return tb, res

    def test_thresholds_come_from_the_manifest(self):
        tb = htb.load(SIM / "comparator-regeneration")
        dc = kr.decision_correctness("comparator-regeneration", tb, {}, set())
        for n in kr.DECISION_CHECKS["comparator-regeneration"]:
            self.assertEqual({k: v for k, v in dc["checks"][n].items() if k in ("min", "max")},
                             {k: tb.checks[n][k] for k in ("min", "max") if k in tb.checks[n]})
            self.assertTrue(dc["checks"][n]["required"])
        self.assertEqual(dc["checks"]["dout_od1_first"]["phase"], "first")
        self.assertEqual(dc["checks"]["dout_od1_end"]["phase"], "end")
        # a different (generation-time) manifest bound is the one applied
        tb2 = types.SimpleNamespace(checks=dict(tb.checks, dout_od50_end={"min": 1.5}))
        _, res = self._derived("comparator-regeneration")
        self.assertEqual(kr.decision_correctness("comparator-regeneration", tb, res, set(res))["status"], "pass")
        dc2 = kr.decision_correctness("comparator-regeneration", tb2, res, set(res))
        self.assertEqual(dc2["status"], "fail")
        self.assertEqual([(f["corner"], f["measurement"]) for f in dc2["failures"]], [("tt_27c_3.30v", "dout_od50_end")])

    def test_other_benches_have_none(self):
        self.assertIsNone(kr.decision_correctness("comparator-offset-mc", htb.load(SIM / "comparator-offset-mc"), {}, set()))

    def test_correct_decisions_pass(self):
        for bench in _DECISION_RAW:
            tb, res = self._derived(bench)
            dc = kr.decision_correctness(bench, tb, res, set(res))
            self.assertEqual(dc["status"], "pass", (bench, dc))
            self.assertEqual((dc["corners_pass"], dc["corners_expected"], dc["failures"], dc["missing"]), (1, 1, [], []))

    def test_wrong_first_decision_fails_with_corner_and_measurement(self):
        tb, res = self._derived("comparator-regeneration", db_first=1.0)  # first strobe decided high
        dc = kr.decision_correctness("comparator-regeneration", tb, res, set(res))
        self.assertEqual(dc["status"], "fail")
        self.assertEqual(dc["failures"], [{"corner": "tt_27c_3.30v", "measurement": "dout_od1_first",
                                           "phase": "first", "value": 1.0, "max": 0.1}])
        self.assertEqual(dc["per_corner"]["tt_27c_3.30v"]["status"], "fail")
        self.assertEqual(dc["per_corner"]["tt_27c_3.30v"]["checks"]["dout_od1_end"]["status"], "pass")

    def test_wrong_final_decision_fails_even_with_in_bound_headline(self):
        for bench, raw, name in (("comparator-regeneration", {"dc_end": 0.0}, "dout_od01_end"),
                                 ("comparator-kickback", {"db_end": 0.2}, "dout_float_small_end")):
            tb, res = self._derived(bench, **raw)
            key, tgt = kr.SPEC[bench][1], kr.SPEC[bench][2]
            res["tt_27c_3.30v"][key] = tgt / 2  # finite and within the ratified target
            dc = kr.decision_correctness(bench, tb, res, set(res))
            self.assertEqual(dc["status"], "fail", bench)
            self.assertEqual([(f["corner"], f["measurement"], f["phase"]) for f in dc["failures"]],
                             [("tt_27c_3.30v", name, "end")])

    def test_absent_measurement_or_corner_cannot_pass(self):
        tb, res = self._derived("comparator-kickback")
        del res["tt_27c_3.30v"]["dout_1k_end"]
        dc = kr.decision_correctness("comparator-kickback", tb, res, set(res))
        self.assertEqual(dc["status"], "incomplete")
        self.assertEqual(dc["missing"][0]["measurement"], "dout_1k_end")
        self.assertEqual(dc["corners_pass"], 0)
        _, res = self._derived("comparator-kickback")
        dc = kr.decision_correctness("comparator-kickback", tb, res, set(res) | {"ss_125c_2.97v"})
        self.assertEqual(dc["status"], "incomplete")
        self.assertEqual(dc["per_corner"]["ss_125c_2.97v"]["status"], "missing")
        self.assertEqual((dc["corners_pass"], dc["corners_expected"], dc["corners_evaluated"]), (1, 2, 1))
        dc = kr.decision_correctness("comparator-kickback", tb, {}, set())
        self.assertEqual(dc["status"], "incomplete")  # nothing evaluated is not a pass

    def test_required_check_without_manifest_bound_cannot_pass(self):
        tb, res = self._derived("comparator-regeneration")
        checks = {k: v for k, v in tb.checks.items() if k != "dout_od50_first"}
        dc = kr.decision_correctness("comparator-regeneration", types.SimpleNamespace(checks=checks), res, set(res))
        self.assertEqual(dc["status"], "incomplete")
        self.assertEqual([m["measurement"] for m in dc["missing"]], ["dout_od50_first"])

    def test_nonfinite_value_is_missing_not_pass(self):
        tb, res = self._derived("comparator-kickback")
        res["tt_27c_3.30v"]["dout_1k_end"] = float("nan")
        dc = kr.decision_correctness("comparator-kickback", tb, res, set(res))
        self.assertEqual(dc["status"], "incomplete")
        self.assertIsNone(dc["per_corner"]["tt_27c_3.30v"]["checks"]["dout_1k_end"]["value"])
        json.dumps(dc, allow_nan=False)  # strict JSON

    def test_huge_int_raises_overflow_error_through_both_entry_points(self):
        tb = types.SimpleNamespace(checks={n: {"min": 0} for n in kr.DECISION_CHECKS["comparator-kickback"]})
        derived = {"tt_27c_3.30v": {"dout_1k_end": 10 ** 400, "dout_float_small_end": 1, "dout_float_big_end": 1}}
        for entry in (kr.decision_correctness, ks.decision_correctness):
            with self.assertRaises(OverflowError):
                entry("comparator-kickback", tb, derived, {"tt_27c_3.30v"})


class SiblingModules(unittest.TestCase):
    """Import compatibility after splitting the recorder CLI (issue #507)."""

    def test_legacy_repo_import_resolves_to_checkout_root(self):
        from klt_record import REPO as record_repo

        self.assertEqual(record_repo, SIM.parent)

    def test_each_sibling_imports_without_the_cli(self):
        for mod in ("klt_qualify", "klt_summary"):
            code = (f"import sys; sys.path.insert(0, {str(SIM / 'tools')!r}); import {mod}; "
                    "assert 'klt_record' not in sys.modules, sorted(m for m in sys.modules if m.startswith('klt_'))")
            r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
            self.assertEqual(r.returncode, 0, (mod, r.stderr))


class DecisionCorrectnessIngest(unittest.TestCase):
    """#273 end to end: synthetic fleet reports -> record JSON and Markdown agree."""

    def _run(self, bench, bad=None):
        """bad = (corner_id, {raw: value}) applied to one unit of every supply's report."""
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            work = _generate(td, bench=bench)
            _write_reports(work)
            for p in work.glob("report-*.json"):
                rep = json.loads(p.read_text())
                for c in rep["corners"]:
                    over = dict(_DECISION_RAW[bench])
                    if bad and c["corner_id"] == bad[0] and p.name == "report-main-v3.30.json":
                        over.update(bad[1])
                    for m in c["measurements"]:
                        if m["name"] in over:
                            m["value"] = over[m["name"]]
                p.write_text(json.dumps(rep))
            with mock.patch.object(sys, "stderr", io.StringIO()):
                rc, rec, out = _ingest(td, work, bench=bench)
            md = (td / "evidence" / bench / "records" / f"{rec['record_id']}.md").read_text()
        return rc, rec, md, out

    def test_correct_decisions_pass_and_gates_unchanged(self):
        for bench in _DECISION_RAW:
            rc, rec, md, out = self._run(bench)
            self.assertEqual(rc, 0, bench)
            self.assertTrue(rec["complete"] and rec["citable"] and rec["reference"])
            dc = rec["decision_correctness"]
            self.assertEqual(dc["schema"], "decision-correctness/1")
            self.assertEqual(dc["status"], "pass")
            self.assertEqual(dc["corners_pass"], rec["expected_points"])
            self.assertIn("`decision_correctness.status` = `pass`", md)
            self.assertNotIn("FUNCTIONAL", md)
            self.assertIn("decision correctness: pass", out)

    def test_wrong_decision_is_machine_readable_and_rendered(self):
        rc, rec, md, _ = self._run("comparator-regeneration", ("ss/125C", {"da_first": 1.0}))
        # coverage / provenance gates are untouched: still complete reference evidence
        self.assertEqual(rc, 0)
        self.assertTrue(rec["complete"] and rec["reference"])
        dc = rec["decision_correctness"]
        self.assertEqual(dc["status"], "fail")
        self.assertEqual([(f["corner"], f["measurement"]) for f in dc["failures"]],
                         [("ss_125c_3.30v", "dout_od50_first")])
        self.assertEqual(dc["corners_fail"], 1)
        self.assertEqual(dc["corners_pass"], rec["expected_points"] - 1)
        # Markdown is rendered from the same structure
        self.assertIn("`decision_correctness.status` = `fail`", md)
        self.assertIn("wrong decision: `ss_125c_3.30v` `dout_od50_first` = 1 (required <= 0.1)", md)
        self.assertIn("FUNCTIONAL DECISION CHECKS FAILED", md)
        rows = {l.split("|")[1].strip(" `"): l.rstrip().rsplit("|", 2)[-2].strip()
                for l in md.splitlines() if l.startswith("  | `")}
        self.assertEqual({c for c, s in rows.items() if s == "FAIL"}, {"ss_125c_3.30v"})
        self.assertEqual({c: s.lower() for c, s in rows.items()},
                         {c: v["status"] for c, v in dc["per_corner"].items()})

    def test_kickback_wrong_decision_while_kicked(self):
        rc, rec, md, _ = self._run("comparator-kickback", ("tt/27C", {"dc_end": 0.5}))
        dc = rec["decision_correctness"]
        self.assertEqual(dc["status"], "fail")
        self.assertEqual(dc["failures"], [{"corner": "tt_27c_3.30v", "measurement": "dout_float_big_end",
                                           "phase": "end", "value": 0.5, "min": 0.9}])
        self.assertIn("wrong decision: `tt_27c_3.30v` `dout_float_big_end` = 0.5 (required >= 0.9)", md)

    def test_dropped_corner_is_incomplete_not_pass(self):
        rc, rec, md, _ = self._run("comparator-kickback", ("tt/27C", {"dc_end": float("nan")}))
        self.assertEqual(rc, 1)  # #152 coverage gate still fires
        self.assertFalse(rec["complete"])
        dc = rec["decision_correctness"]
        self.assertEqual(dc["status"], "incomplete")
        self.assertEqual(dc["per_corner"]["tt_27c_3.30v"]["status"], "missing")
        self.assertIn("FUNCTIONAL DECISION CHECKS INCOMPLETE", md)


# ---------------------------------------------------------------------------
# comparator-avg-power on the fleet path (issue #372). The bench's `analyses`
# end with the adjacent pair `let i_rst_thr = ...` / `meas tran t_rst ...`:
# the fleet request schema has no `let` position, so the pair is dropped
# TOGETHER (a t_rst card without its let is the klayout-tools#5651 shape:
# passes --dry-run, then errors every corner) and fleet records omit
# `reset_margin_ns` -- t_rst's only consumer, unchecked in the manifest.
# The bench is UNSCORED: no SPEC row, no target verdict.
# ---------------------------------------------------------------------------

AVG_POWER = "comparator-avg-power"


class AvgPowerFleetPath(unittest.TestCase):
    def _mk(self, *extra):
        with tempfile.TemporaryDirectory() as td:
            design = Path(td) / "design.ngspice"
            design.write_text("* fake PDK design include\n")
            fake_pdk = types.SimpleNamespace(design_include=design)
            argv = ["mk_klt_request.py", AVG_POWER, str(Path(td) / "out"), *extra]
            with mock.patch.object(sys, "argv", argv), \
                    mock.patch.object(mk.hpdk, "find_pdk", return_value=fake_pdk), \
                    redirect_stdout(io.StringIO()):
                rc = mk.main()
            out = Path(td) / "out"
            reqs = {p.name: json.loads(p.read_text()) for p in out.glob("request-*.json")}
            return rc, reqs, {p.name: p.read_text() for p in out.glob("body-*.spice")}

    def test_dispatch_pinned_unscored(self):
        self.assertEqual(kr.LEGS[AVG_POWER], ["main"])
        self.assertNotIn(AVG_POWER, kr.SPEC)  # deliberate: DR-0006 is not ratified

    def test_help_accepts_the_bench(self):
        argv = ["klt_record.py", "--help"]
        with mock.patch.object(sys, "argv", argv), redirect_stdout(io.StringIO()) as out:
            try:
                kr.main()
            except SystemExit as e:
                self.assertEqual(e.code, 0)
        self.assertIn(AVG_POWER, out.getvalue())

    def test_compare_local_refused_for_other_benches(self):
        argv = ["klt_record.py", "comparator-kickback", "--compare-local", "x.json"]
        with mock.patch.object(sys, "argv", argv), redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit):
                kr.main()

    def test_request_drops_the_let_pair_together(self):
        tb = htb.load(SIM / AVG_POWER)
        rc, reqs, _ = self._mk()
        self.assertEqual(rc, 0)
        self.assertEqual(sorted(reqs), [f"request-main-v{v}.json" for v in ("2.97", "3.30", "3.63")])
        for req in reqs.values():
            self.assertNotIn("monte_carlo", req)
            self.assertEqual(req["analysis"], {"kind": "tran", "args": "10p 1510n"})
            names = [m["name"] for m in req["measurements"]]
            # Every meas card except the omitted pair, in manifest order.
            self.assertEqual(names, [c.split()[2] for c in tb.analyses[1:-2]])
            self.assertTrue(all(m["spice"].startswith(".meas tran ") for m in req["measurements"]))
            # The regression: NEITHER name of the adjacent pair may appear --
            # a t_rst card without its let passes --dry-run and then errors
            # every corner (klayout-tools#5651).
            self.assertNotIn("i_rst_thr", json.dumps(req))
            self.assertNotIn("t_rst", json.dumps(req))
        self.assertEqual(req["batch"]["capacity_wait_s"], mk.BATCH_CAPACITY_WAIT_S)

    def test_let_card_raises_without_the_flag(self):
        # The measured origin/main failure mode, kept explicit: the plain
        # tran card conversion refuses the non-meas card.
        tb = htb.load(SIM / AVG_POWER)
        with self.assertRaises(SystemExit) as ctx:
            mk.tran_meas_cards(tb)
        self.assertIn("unexpected analysis card 'let i_rst_thr", str(ctx.exception))

    def test_let_without_consuming_meas_is_refused(self):
        tb = types.SimpleNamespace(
            name="comparator-avg-power", reverse_ladder={},
            analyses=["tran 10p 1510n", "meas tran a_v find v(a) at=1n",
                      "let thr = -1.1*i_q*1e6",
                      "meas tran other when v(x)=0.5 rise=1"])
        with self.assertRaises(SystemExit) as ctx:
            mk.tran_meas_cards(tb, drop_let_pairs=True)
        self.assertIn("refusing to drop it alone", str(ctx.exception))
        tb2 = types.SimpleNamespace(
            name="comparator-avg-power", reverse_ladder={},
            analyses=["tran 10p 1510n", "let thr = -1.1*i_q*1e6"])
        with self.assertRaises(SystemExit):
            mk.tran_meas_cards(tb2, drop_let_pairs=True)

    def test_let_pair_dropped_wherever_it_appears(self):
        tb = types.SimpleNamespace(
            name="comparator-avg-power", reverse_ladder={},
            analyses=["tran 10p 1510n", "meas tran a_v find v(a) at=1n",
                      "let thr = -1.1*i_q*1e6",
                      "meas tran t_rst when v(irst)=thr fall=LAST"])
        cards = mk.tran_meas_cards(tb, drop_let_pairs=True)
        self.assertEqual([c["name"] for c in cards], ["a_v"])

    def test_committed_manifest_derives_complete_and_passes_checks(self):
        # Synthetic ingredients reproducing the committed local record's
        # tt_27c_3.30v values (same deck math), so every manifest check
        # passes and the derive is clean -- and reset_margin_ns is absent.
        tb = htb.load(SIM / AVG_POWER)
        raw = {"vsup_v": 3.3, "t_elo": 510.05e-9, "t_ehi": 1447.55e-9,
               "q_win": -43.9052e-12, "q_h1": -21.9524e-12, "q_h2": -21.9529e-12,
               "e_win": 43.9052e-12 * 3.3 * (1 + 2e-7),  # v(pwr) integ: opposite sign of i(vsupa)
               "q_clk": -7.07357e-15, "i_q": -30.27536e-6,
               "db08": 7.42e-10, "db23": 1.0}
        for i in range(8, 24):
            raw[f"d{i:02d}"] = 1.0 if i % 2 == 0 else 7.42e-10
        res, problems = kr.derive(AVG_POWER, tb, {"main": ({"tt_27c_3.30v": {"": raw}}, [])})
        self.assertEqual(problems, [])
        d = res["tt_27c_3.30v"]
        self.assertNotIn("reset_margin_ns", d)  # the fleet omission (issue #372)
        self.assertEqual(set(d), set(tb.measure) - {"reset_margin_ns"})
        self.assertAlmostEqual(d["dec_cycles_correct"], 16.0, places=12)
        self.assertAlmostEqual(d["p_avg_uw"], 144.887, places=2)
        self.assertAlmostEqual(d["e_dec_fj"], 9055.44, places=1)
        self.assertAlmostEqual(d["i_static_ua"], 30.27536, places=5)
        self.assertAlmostEqual(d["q_half_mismatch_pct"], 0.0022776, places=6)
        self.assertLessEqual(d["q_split_delta_pct"], 0.01)
        self.assertLessEqual(d["p_avg_form_delta_pct"], 1.0)
        self.assertGreaterEqual(d["q_win_pc"], 0.0)

    def test_manifest_check_violation_drops_the_corner(self):
        tb = htb.load(SIM / AVG_POWER)
        raw = {"vsup_v": 3.3, "t_elo": 510.05e-9, "t_ehi": 1447.55e-9,
               "q_win": -43.9052e-12, "q_h1": -21.9524e-12, "q_h2": -22.139e-12,
               "e_win": 43.9052e-12 * 3.3, "q_clk": -7.07357e-15,
               "i_q": -30.27536e-6, "db08": 7.42e-10, "db23": 1.0}
        for i in range(8, 24):
            raw[f"d{i:02d}"] = 1.0 if i % 2 == 0 else 7.42e-10
        res, problems = kr.derive(AVG_POWER, tb, {"main": ({"tt_27c_3.30v": {"": raw}}, [])})
        self.assertEqual(res, {})  # a guard-failed corner cannot count
        self.assertTrue(any("GUARD_FAILED: tt_27c_3.30v q_split_delta_pct" in p for p in problems),
                        problems)

    def test_reset_margin_ns_omission_is_explicit(self):
        # Pins WHY FLEET_OMITTED_MEASURES exists: reset_margin_ns references
        # t_rst, which the fleet request never measures; without the omission
        # the generic evaluator would NameError past ARITH_ERRORS and crash
        # the derive (not merely drop the corner).
        self.assertEqual(kr.FLEET_OMITTED_MEASURES[AVG_POWER], ("reset_margin_ns",))
        tb = types.SimpleNamespace(measure={"reset_margin_ns": "(1.51e-06-t_rst)*1e9"})
        with self.assertRaises(NameError):
            kr.derive("comparator-kickback", tb, {"main": ({"c": {"": {}}}, [])})


class AvgPowerCrossRun(unittest.TestCase):
    """--compare-local: signed deltas against the committed local record."""

    @staticmethod
    def _local(**over):
        base = {"p_avg_uw": 144.887, "e_dec_fj": 9055.44, "i_static_ua": 30.2754,
                "q_half_mismatch_pct": 0.0022776}
        base.update(over)
        return {"points": [{"corner_id": "tt_27c_3.30v", "measurements": base}]}

    def test_within_band(self):
        derived = {"tt_27c_3.30v": {"p_avg_uw": 145.5, "e_dec_fj": 9100.0,
                                    "i_static_ua": 30.4, "q_half_mismatch_pct": 0.0021}}
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "local.json"
            p.write_text(json.dumps(self._local()))
            cmp = kr.compare_local_record(str(p), derived)
        self.assertEqual(cmp["status"], "within_band")
        self.assertEqual(cmp["gaps"], [])
        e = cmp["per_quantity"]["tt_27c_3.30v/p_avg_uw"]
        self.assertAlmostEqual(e["delta"], 0.613, places=9)
        self.assertLess(abs(e["move"]), 1.0)
        self.assertEqual(e["status"], "within_band")

    def test_out_of_band_is_a_finding_not_a_rounding_note(self):
        derived = {"tt_27c_3.30v": {"p_avg_uw": 150.0, "e_dec_fj": 9055.44,
                                    "i_static_ua": 30.2754, "q_half_mismatch_pct": 0.0023}}
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "local.json"
            p.write_text(json.dumps(self._local()))
            cmp = kr.compare_local_record(str(p), derived)
        self.assertEqual(cmp["status"], "OUT_OF_BAND")
        self.assertEqual(cmp["per_quantity"]["tt_27c_3.30v/p_avg_uw"]["status"], "OUT_OF_BAND")
        md = "\n".join(kr.cross_run_lines(cmp))
        self.assertIn("OUT OF BAND", md)
        self.assertIn("finding, not a rounding note", md)

    def test_mismatch_ratio_band_is_absolute(self):
        # A relative band is meaningless on a ~0.002 % near-cancelling ratio:
        # the policy is absolute percentage points.
        derived = {"tt_27c_3.30v": {"p_avg_uw": 144.887, "e_dec_fj": 9055.44,
                                    "i_static_ua": 30.2754, "q_half_mismatch_pct": 0.06}}
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "local.json"
            p.write_text(json.dumps(self._local()))
            cmp = kr.compare_local_record(str(p), derived)
        self.assertEqual(cmp["status"], "OUT_OF_BAND")  # +0.058 pp > 0.05 pp band
        derived["tt_27c_3.30v"]["q_half_mismatch_pct"] = 0.03
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "local.json"
            p.write_text(json.dumps(self._local()))
            cmp = kr.compare_local_record(str(p), derived)
        self.assertEqual(cmp["status"], "within_band")

    def test_absent_counterparts_are_named_gaps(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "local.json"
            p.write_text(json.dumps({"points": [{"corner_id": "ss_125c_2.97v",
                                                 "measurements": {"p_avg_uw": 1.0}}]}))
            cmp = kr.compare_local_record(str(p), {"tt_27c_3.30v": {"p_avg_uw": 144.9}})
        self.assertEqual(cmp["status"], "INCOMPLETE_COMPARISON")
        self.assertIn("no matching corner", cmp["gaps"][0])
        self.assertIn("not compared", "\n".join(kr.cross_run_lines(cmp)))

    # Issue #384: the counterparty is pinned by content, not by name.

    COMMITTED_LOCAL = (SIM / "comparator-avg-power" / "records"
                       / "20261114-032046866512-d02a882.json")

    def _within_band_derived(self):
        return {"tt_27c_3.30v": {"p_avg_uw": 145.5, "e_dec_fj": 9100.0,
                                 "i_static_ua": 30.4, "q_half_mismatch_pct": 0.0021}}

    def test_committed_counterparty_is_pinned_by_hash_and_repo_relative_path(self):
        # The committed local record is a real counterparty under
        # sim/comparator-avg-power/records/: the recorded hash must equal a
        # sha256 the test computes itself from the file bytes, and the
        # recorded path must be repo-relative. Existing fields keep their
        # shape (self-comparison: every delta is zero).
        rec = json.loads(self.COMMITTED_LOCAL.read_text())
        derived = {p["corner_id"]: {k: v for k, v in p["measurements"].items()
                                    if k in kr.AVG_POWER_CROSS_RUN}
                   for p in rec["points"]}
        cmp = kr.compare_local_record(str(self.COMMITTED_LOCAL), derived)
        self.assertEqual(cmp["schema"], "cross-run-agreement/2")
        self.assertEqual(cmp["sha256"],
                         hashlib.sha256(self.COMMITTED_LOCAL.read_bytes()).hexdigest())
        self.assertEqual(len(cmp["sha256"]), 64)
        self.assertEqual(cmp["path"],
                         "sim/comparator-avg-power/records/"
                         "20261114-032046866512-d02a882.json")
        self.assertEqual(cmp["local_record"], "20261114-032046866512-d02a882.json")
        self.assertEqual(cmp["policy_source"],
                         "sim/tools/klt_record.py AVG_POWER_CROSS_RUN (issue #372)")
        self.assertEqual(cmp["gaps"], [])
        self.assertEqual(cmp["status"], "within_band")
        self.assertIn("per_quantity", cmp)

    def test_counterparty_outside_the_repo_records_the_absolute_path(self):
        derived = self._within_band_derived()
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "local.json"
            p.write_text(json.dumps(self._local()))
            cmp = kr.compare_local_record(str(p), derived)
            expected_sha = hashlib.sha256(p.read_bytes()).hexdigest()
            expected_path = str(p.resolve())
        self.assertEqual(cmp["sha256"], expected_sha)
        self.assertEqual(cmp["path"], expected_path)
        self.assertTrue(Path(cmp["path"]).is_absolute())

    def test_counterparty_path_forms_agree(self):
        # Relative, absolute and via-symlink references to the same bytes
        # record the same resolved path and the same hash.
        derived = self._within_band_derived()
        with tempfile.TemporaryDirectory() as td:
            real = Path(td) / "real.json"
            real.write_text(json.dumps(self._local()))
            link = Path(td) / "link.json"
            link.symlink_to(real)
            relative = os.path.relpath(real, Path.cwd())
            forms = [str(real), str(link), relative]
            results = [kr.compare_local_record(f, derived) for f in forms]
            expected_sha = hashlib.sha256(real.read_bytes()).hexdigest()
            expected_path = str(real.resolve())
        for cmp in results:
            self.assertEqual(cmp["sha256"], expected_sha)
            self.assertEqual(cmp["path"], expected_path)

    def test_cross_run_lines_render_the_counterparty_short_hash(self):
        derived = self._within_band_derived()
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "local.json"
            p.write_text(json.dumps(self._local()))
            cmp = kr.compare_local_record(str(p), derived)
        md = "\n".join(kr.cross_run_lines(cmp))
        self.assertIn("sha256", md)
        self.assertIn(cmp["sha256"][:16], md)
        self.assertIn(cmp["local_record"], md)  # basename stays the facing label
        self.assertIn(cmp["path"], md)

    def test_compare_local_outside_records_dir_is_refused_before_minting(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "local.json"
            p.write_text(json.dumps(self._local()))
            argv = ["klt_record.py", "comparator-avg-power", "--compare-local", str(p)]
            with mock.patch.object(sys, "argv", argv), redirect_stdout(io.StringIO()):
                with self.assertRaises(SystemExit) as ctx:
                    kr.main()
        self.assertIn("BAD_ARGUMENT", str(ctx.exception))
        self.assertIn(str(p.resolve()), str(ctx.exception))

    def test_compare_local_under_another_bench_records_is_refused(self):
        # The prefix guard fires before existence is probed, so the ghost
        # path needs no file behind it.
        ghost = SIM / "comparator-kickback" / "records" / "ghost-counterparty.json"
        argv = ["klt_record.py", "comparator-avg-power", "--compare-local", str(ghost)]
        with mock.patch.object(sys, "argv", argv), redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit) as ctx:
                kr.main()
        self.assertIn("BAD_ARGUMENT", str(ctx.exception))
        self.assertIn(str(ghost.resolve()), str(ctx.exception))

    def test_compare_local_missing_counterparty_is_a_named_refusal(self):
        ghost = SIM / "comparator-avg-power" / "records" / "ghost-counterparty.json"
        argv = ["klt_record.py", "comparator-avg-power", "--compare-local", str(ghost)]
        with mock.patch.object(sys, "argv", argv), redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit) as ctx:
                kr.main()
        self.assertIn("BAD_ARGUMENT", str(ctx.exception))
        self.assertIn(str(ghost.resolve()), str(ctx.exception))


class AvgPowerRestrictedGridIngest(unittest.TestCase):
    """A request set generated with --corners tt --temps 27 --supply-tolerance 0
    bundles a narrower grid than the manifest's default rail set, and the
    supply split lives only in the request-set naming. The ingest takes it
    from the bundle's recorded `parameters.supply_v` (#152: the expected grid
    comes from the bundled requests), so the one-point probe ingest COMPLETE
    over its own grid -- previously SOURCE_BUNDLE_INCONSISTENT."""

    @staticmethod
    def _avg_power_raw():
        # Raw .meas values that pass every manifest check (same derivation as
        # the committed tt_27c_3.30v values; see the derive test above).
        raw = {"vsup_v": 3.3, "t_elo": 510.05e-9, "t_ehi": 1447.55e-9,
               "q_win": -43.9052e-12, "q_h1": -21.9524e-12, "q_h2": -21.9529e-12,
               "e_win": 43.9052e-12 * 3.3 * (1 + 2e-7),
               "q_clk": -7.07357e-15, "i_q": -30.27536e-6,
               "db08": 7.42e-10, "db23": 1.0}
        for i in range(8, 24):
            raw[f"d{i:02d}"] = 1.0 if i % 2 == 0 else 7.42e-10
        return raw

    def test_single_point_probe_ingests_complete_and_unscored(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            work = _generate(td, "--corners", "tt", "--temps", "27",
                             "--supply-tolerance", "0", bench=AVG_POWER)
            b = _bundle(work)
            self.assertEqual(sorted(b["requests"]), ["main-v3.30"])
            self.assertEqual(b["parameters"]["supply_v"], [3.3])
            raw = self._avg_power_raw()
            req = json.loads((work / b["requests"]["main-v3.30"]["request"]).read_text())
            meas = [m["name"] for m in req["measurements"]]
            for n, r in b["requests"].items():
                corners = [{"corner_id": "tt/novdd/27C", "status": "pass",
                            "measurements": [{"name": m, "value": raw[m]} for m in meas]}]
                (work / f"report-{n}.json").write_text(json.dumps(
                    {"corners": corners, "measurements": [{"name": m} for m in meas],
                     "environment": _link_env(work, b, r), "provenance": _prov()}))
            rc, rec, out = _ingest(td, work, bench=AVG_POWER)
            self.assertEqual(rc, 0, out)
            self.assertTrue(rec["complete"])
            self.assertEqual(rec["points"], 1)
            self.assertNotIn("spec_row", rec)  # unscored: no SPEC row (issue #372)
            self.assertTrue(rec["scored"] is False)
            d = rec["derived"]["tt_27c_3.30v"]
            self.assertNotIn("reset_margin_ns", d)
            self.assertAlmostEqual(d["p_avg_uw"], 144.887, places=2)
            self.assertAlmostEqual(d["dec_cycles_correct"], 16.0, places=12)
            md = next((td / "evidence" / AVG_POWER / "records").glob("*.md")).read_text()
            self.assertIn("SUPPLEMENTAL AND UNSCORED", md)
            self.assertNotIn("vs target", md.split("**Result**")[1].splitlines()[2])
            self.assertIn("Not computed by this executor** (single-analysis `klt sim` requests): "
                          "`reset_margin_ns`", md)


class AvgPowerExtractedProbe(unittest.TestCase):
    """The extracted binding's two-phase dut_vos referral (issue #374).

    The repo's real extracted binding (``comparator-dr0001-layout``) is
    gitignored scratch, regenerated per host by ``layout/run_extract_sim.py``,
    so every case here binds a self-contained synthetic flat netlist instead:
    the manifest, probe deck and ramp constants are the committed ones, only
    the DUT is synthetic. The regression this class exists to pin: a probed
    value reaches the main leg's deck -- never the hard-coded 0.0."""

    VOS = None  # set from the phase-1 t_flip below: -0.004 V

    # -- fixtures -----------------------------------------------------------

    @staticmethod
    def _binding(td: Path) -> str:
        dut = td / "dut.spice"
        dut.write_text(
            ".subckt comparator_dut vinp vinn clk ibias dout doutb vdd vss\n"
            "xflat vinp vinn clk ibias dout doutb vdd vss comparator_flat\n"
            ".ends\n")
        binding = td / "binding.json"
        binding.write_text(json.dumps({
            "active": "test-extracted",
            "duts": {"test-extracted": {
                "netlist": str(dut), "id": "test-extracted",
                "provenance": "extracted",
                "params": {"dut_ib": 1e-05, "dut_vcm": 1.65}}}}))
        return str(binding)

    def _mk(self, td, work, *extra, schematic=False):
        """Run mk_klt_request for the bench; -> (rc or SystemExit code, stdout)."""
        td, work = Path(td), Path(work)
        design = td / "design.ngspice"
        design.write_text("* fake PDK design include\n")
        argv = ["mk_klt_request.py", AVG_POWER, str(work)]
        if not schematic:
            argv += ["--dut", self._binding(td)]
        argv += list(extra)
        out = io.StringIO()
        with mock.patch.object(sys, "argv", argv), \
                mock.patch.object(mk.hpdk, "find_pdk",
                                  return_value=types.SimpleNamespace(design_include=design)), \
                mock.patch.object(mk, "git_state", return_value=(ORIGIN, [])), \
                redirect_stdout(out):
            try:
                rc = mk.main()
            except SystemExit as e:
                rc = e.code
        return rc, out.getvalue()

    def _two_phase(self, td, *, t_flip=3.6e-5, vos_override=None, results_span=None,
                   drop_corner=None, main_flags=()):
        """Phase 1 -> probe reports -> results file -> phase 2. -> (rc, out, work)."""
        td = Path(td)
        work = td / "work"
        rc, out = self._mk(td, work, "--emit", "probe")
        assert rc == 0, out
        b = _bundle(work)
        self._write_probe_reports(work, b, t_flip=t_flip, drop_corner=drop_corner)
        spans = b["probe"]
        vos = {}
        for n, r in b["requests"].items():
            if r["leg"] != "probe":
                continue
            req = json.loads((work / r["request"]).read_text())
            for p in req["corners"]["process"]:
                for t in req["corners"]["temperature_c"]:
                    vos[f"{p['name']}_{float(t):g}c_{r['vdd']:.2f}v"] = kr.vos_from_tflip(
                        t_flip, spans["vspan_v"], spans["tramp_s"])
        if drop_corner:
            proc, temp = drop_corner.split("/")
            vos = {k: v for k, v in vos.items()
                   if not k.startswith(f"{proc}_{float(temp[:-1]):g}c_")}
        if vos_override:
            vos.update(vos_override)
        results = {"schema": mk.PROBE_RESULTS_SCHEMA, "bench": AVG_POWER,
                   "dut": b["dut"]["dut_id"],
                   "vspan_v": spans["vspan_v"] if results_span is None else results_span,
                   "tramp_s": spans["tramp_s"],
                   "vos_formula": mk.PROBE_VOS_FORMULA, "vos_by_corner": vos,
                   "probe_reports": {n: _sha(work / f"report-{n}.json")
                                     for n, r in b["requests"].items() if r["leg"] == "probe"}}
        (work / mk.PROBE_RESULTS_NAME).write_text(json.dumps(results, indent=1) + "\n")
        rc, out = self._mk(td, work, "--emit", "main",
                           "--from-probe", str(work / mk.PROBE_RESULTS_NAME), *main_flags)
        return rc, out, work

    def _write_probe_reports(self, work: Path, b: dict, *, t_flip=3.6e-5, drop_corner=None):
        for n, r in b["requests"].items():
            if r["leg"] != "probe":
                continue
            req = json.loads((work / r["request"]).read_text())
            corners = []
            for p in req["corners"]["process"]:
                for t in req["corners"]["temperature_c"]:
                    cid = f"{p['name']}/{t:g}C"
                    if drop_corner and cid == drop_corner:
                        continue
                    corners.append({"corner_id": cid, "status": "pass",
                                    "measurements": [{"name": "t_flip", "value": t_flip}]})
            (work / f"report-{n}.json").write_text(json.dumps(
                {"corners": corners, "measurements": [{"name": "t_flip"}],
                 "environment": _link_env(work, b, r), "provenance": _prov()}))

    @staticmethod
    def _avg_power_raw():
        return AvgPowerRestrictedGridIngest._avg_power_raw()

    def _write_main_reports(self, work: Path, b: dict):
        raw = self._avg_power_raw()
        for n, r in b["requests"].items():
            if r["leg"] != "main":
                continue
            req = json.loads((work / r["request"]).read_text())
            meas = [m["name"] for m in req["measurements"]]
            axis = req["corners"].get("params", {}).get("dut_vos")
            gone = {(x["process"], x["temperature_c"], x["params"]["dut_vos"]) for x in req.get("exclude", [])}
            corners = [{"corner_id": f"{p['name']}/{t:g}C" + (f"/params:dut_vos={v!r}" if axis else ""),
                        **({"params": {"dut_vos": v}} if axis else {}), "status": "pass",
                        "measurements": [{"name": m, "value": raw[m]} for m in meas]}
                       for p in req["corners"]["process"] for t in req["corners"]["temperature_c"]
                       for v in axis or [None] if (p["name"], t, v) not in gone]
            (work / f"report-{n}.json").write_text(json.dumps(
                {"corners": corners, "measurements": [{"name": m} for m in meas],
                 "environment": _link_env(work, b, r), "provenance": _prov()}))

    # -- the schematic path is untouched ------------------------------------

    def test_schematic_binding_pins_dut_vos_zero(self):
        with tempfile.TemporaryDirectory() as td:
            rc, out = self._mk(td, Path(td) / "out", schematic=True)
            self.assertEqual(rc, 0, out)
            b = _bundle(Path(td) / "out")
            self.assertNotIn("probe", b)
            self.assertEqual(b["phase"], "main")
            self.assertIn(".param dut_vos=0.0", (Path(td) / "out/body-v3.30.spice").read_text())

    def test_schematic_takes_no_probe_flags(self):
        with tempfile.TemporaryDirectory() as td:
            for extra in (["--emit", "probe"],
                          ["--emit", "main", "--from-probe", "x.json"]):
                rc, out = self._mk(td, Path(td) / "out", schematic=True, *extra)
                self.assertIn("takes no probe", str(rc))

    # -- flag contract -------------------------------------------------------

    def test_extracted_needs_the_two_phase_flags(self):
        with tempfile.TemporaryDirectory() as td:
            work = Path(td) / "work"
            rc, out = self._mk(td, work)
            self.assertIn("two-phase flow", str(rc))
            rc, out = self._mk(td, work, "--emit", "main")
            self.assertIn("needs --from-probe", str(rc))
            rc, out = self._mk(td, work, "--emit", "probe", "--from-probe", "x.json")
            self.assertIn("phase-2", str(rc))

    # -- phase 1: the probe requests -----------------------------------------

    def test_probe_phase_requests_cover_the_grid_without_dut_vos(self):
        tb = htb.load(SIM / AVG_POWER)
        with tempfile.TemporaryDirectory() as td:
            rc, out = self._mk(td, Path(td) / "work", "--emit", "probe")
            self.assertEqual(rc, 0, out)
            work, b = Path(td) / "work", _bundle(Path(td) / "work")
            self.assertEqual(b["phase"], "probe")
            self.assertEqual(b["probe"]["vspan_v"], 0.04)
            self.assertAlmostEqual(b["probe"]["tramp_s"], 8e-5)
            self.assertEqual(sorted(b["requests"]),
                             [f"probe-v{v:.2f}" for v in (2.97, 3.30, 3.63)])
            for name, r in b["requests"].items():
                req = json.loads((work / r["request"]).read_text())
                self.assertEqual(req["analysis"], {"kind": "tran", "args": "100n 80u 0 100n"})
                # Only the trip-time card ships; the vos_v card (whose `at=`
                # names another card's result) is derived from t_flip exactly.
                self.assertEqual([m["name"] for m in req["measurements"]], ["t_flip"])
                self.assertEqual(len(req["corners"]["process"]), 5)
                self.assertEqual(req["corners"]["temperature_c"], [-40.0, 27.0, 125.0])
                body = (work / r["netlist"]).read_text()
                self.assertNotIn(".param dut_vos", body)
                self.assertIn(f'.include "{mk.SOURCES_DIR}/testbench/{tb.offset_probe["netlist"]}"',
                              body)

    def test_probe_meas_cards_drop_cards_that_read_other_results(self):
        tb = types.SimpleNamespace(
            name="b", offset_probe={"analyses": [
                "tran 100n 80u 0 100n",
                "meas tran t_flip when v(dn)=0.5 rise=1 td=8u",
                "meas tran vos_v find v(rmp) at=t_flip"]},
            netlist=Path("/dev/null"), directory=Path("."))
        cards = mk.probe_meas_cards(tb)
        self.assertEqual([c["name"] for c in cards], ["t_flip"])
        tb2 = types.SimpleNamespace(
            name="b", offset_probe={"analyses": [
                "tran 100n 80u 0 100n",
                "let thr = 1", "meas tran x when v(y)=thr"]}, netlist=Path("/dev/null"),
            directory=Path("."))
        with self.assertRaises(SystemExit):
            mk.probe_meas_cards(tb2)

    # -- phase 2: the probed value reaches the main bodies -------------------

    def test_main_phase_bakes_probed_vos_not_zero(self):
        with tempfile.TemporaryDirectory() as td:
            rc, out, work = self._two_phase(td)
            self.assertEqual(rc, 0, out)
            b = _bundle(work)
            self.assertEqual(b["phase"], "main")
            self.assertEqual(len(b["requests"]), 48)  # 3 probe + 45 main
            self.assertEqual(sorted({r["leg"] for r in b["requests"].values()}),
                             ["main", "probe"])
            body = (work / "body-tt_27c_3.30v.spice").read_text()
            spans = _bundle(work)["probe"]
            expected_vos = kr.vos_from_tflip(3.6e-5, spans["vspan_v"], spans["tramp_s"])
            self.assertIn(f".param dut_vos={expected_vos!r}", body)  # the probed value...
            self.assertNotIn("dut_vos=0.0", body)  # ...never the hard-coded 0.0
            # ...and in EVERY main body, each with its own probed value.
            vos = b["probe"]["vos_by_corner"]
            self.assertEqual(len(vos), 45)
            for cid, v in vos.items():
                self.assertIn(f".param dut_vos={v!r}", (work / f"body-{cid}.spice").read_text())
            req = json.loads((work / b["requests"]["main-tt_27c_3.30v"]["request"]).read_text())
            self.assertEqual([p["name"] for p in req["corners"]["process"]], ["tt"])
            self.assertEqual(req["corners"]["temperature_c"], [27.0])
            self.assertEqual(req["batch"]["capacity_wait_s"], mk.BATCH_CAPACITY_WAIT_S)

    # -- --pack-vos: the same values on one corners.params row per point -----

    PACKED = {"tt_27c_3.30v": -0.0095, "ff_125c_3.30v": -0.0215, "ss_-40c_3.30v": -0.0215}

    def test_packed_main_phase_gives_each_point_only_its_own_vos(self):
        with tempfile.TemporaryDirectory() as td:
            rc, out, work = self._two_phase(td, vos_override=self.PACKED, main_flags=("--pack-vos",))
            self.assertEqual(rc, 0, out)
            b = _bundle(work)
            self.assertEqual(len(b["requests"]), 6)  # 3 probe + 3 main
            req = json.loads((work / b["requests"]["main-v3.30"]["request"]).read_text())
            values = req["corners"]["params"]["dut_vos"]
            self.assertEqual(len(values), 3)  # duplicate rows are refused by klt
            gone = [(x["process"], x["temperature_c"], x["params"]["dut_vos"]) for x in req["exclude"]]
            left = {hc_id: [v for v in values if (p["name"], t, v) not in gone]
                    for p in req["corners"]["process"] for t in req["corners"]["temperature_c"]
                    for hc_id in [f"{p['name']}_{t:g}c_3.30v"]}
            self.assertEqual(left, {c: [v] for c, v in b["probe"]["vos_by_corner"].items() if c.endswith("3.30v")})
            self.assertEqual(req["batch"]["runner_version_check"], "enforce")

    def test_packed_ingest_checks_the_vos_each_corner_ran_with(self):
        for tamper in (False, True):
            with self.subTest(tamper=tamper), tempfile.TemporaryDirectory() as td:
                td = Path(td)
                rc, out, work = self._two_phase(td, main_flags=("--pack-vos",))
                b = _bundle(work)
                self._write_probe_reports(work, b)
                self._write_main_reports(work, b)
                if tamper:
                    f = work / "report-main-v3.30.json"
                    rep = json.loads(f.read_text())
                    rep["corners"][0]["params"]["dut_vos"] = 0.0
                    f.write_text(json.dumps(rep))
                rc, rec, out = _ingest(td, work, bench=AVG_POWER)
                self.assertEqual((rc, rec["complete"], rec["points"]), (int(tamper), not tamper, 45), out)
                self.assertEqual(any("ran with dut_vos 0.0" in p for p in rec["problems"]), tamper)
                md = next((td / "evidence" / AVG_POWER / "records").glob("*.md")).read_text()
                self.assertIn("--pack-vos", md.split("**Reproduce**")[1].split("\n")[0])

    def test_pack_vos_is_a_phase2_flag(self):
        with tempfile.TemporaryDirectory() as td:
            rc, _ = self._mk(td, Path(td) / "work", "--emit", "probe", "--pack-vos")
            self.assertIn("phase-2", str(rc))

    def test_main_phase_requires_the_phase1_bundle(self):
        with tempfile.TemporaryDirectory() as td:
            rc, out = self._mk(td, Path(td) / "fresh", "--emit", "main", "--from-probe", "x.json")
            self.assertIn("phase-1 bundle", str(rc))

    def test_main_phase_refuses_missing_trip_point(self):
        with tempfile.TemporaryDirectory() as td:
            rc, out, _ = self._two_phase(td, drop_corner="ff/125C")
            self.assertIn("PROBE_NO_TRIP_POINT", str(rc))
            self.assertIn("ff_125c", str(rc))

    def test_main_phase_refuses_vos_out_of_span(self):
        with tempfile.TemporaryDirectory() as td:
            rc, out, _ = self._two_phase(td, vos_override={"tt_27c_3.30v": 0.05})
            self.assertIn("PROBE_VOS_OUT_OF_SPAN", str(rc))
            self.assertIn("tt_27c_3.30v", str(rc))

    def test_main_phase_refuses_results_from_a_different_deck_span(self):
        with tempfile.TemporaryDirectory() as td:
            rc, out, _ = self._two_phase(td, results_span=0.08)
            self.assertIn("does not match the staged probe deck", str(rc))

    # -- the klt_record side -------------------------------------------------

    def test_vos_from_tflip_inverts_the_ramp(self):
        self.assertEqual(kr.vos_from_tflip(0.0, 0.04, 8e-5), -0.04)
        self.assertAlmostEqual(kr.vos_from_tflip(8e-5, 0.04, 8e-5), 0.04)
        self.assertAlmostEqual(kr.vos_from_tflip(4e-5, 0.04, 8e-5), 0.0)

    def test_derive_probe_results_aborts_on_a_failed_probe_unit(self):
        with tempfile.TemporaryDirectory() as td:
            work = Path(td) / "work"
            rc, out = self._mk(td, work, "--emit", "probe")
            self.assertEqual(rc, 0, out)
            b = _bundle(work)
            names = kr.names_from_bundle(b, leg="probe")
            self._write_probe_reports(work, b)
            # A failed unit is a coverage issue, not silently-usable data.
            rep = json.loads((work / "report-probe-v3.30.json").read_text())
            rep["corners"][0]["status"] = "fail"
            (work / "report-probe-v3.30.json").write_text(json.dumps(rep))
            with self.assertRaises(SystemExit) as ctx:
                kr.derive_probe_results(work, b, names)
            self.assertIn("PROBE_LEG_INCOMPLETE", str(ctx.exception))
            # A t_flip beyond the ramp inverts outside +-vspan: refused.
            rep["corners"][0]["status"] = "pass"
            rep["corners"][0]["measurements"][0]["value"] = 9e-5  # > tramp
            (work / "report-probe-v3.30.json").write_text(json.dumps(rep))
            with self.assertRaises(SystemExit) as ctx:
                kr.derive_probe_results(work, b, names)
            self.assertIn("PROBE_VOS_OUT_OF_SPAN", str(ctx.exception))

    def test_ingest_verifies_and_stamps_probe_provenance(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            rc, out, work = self._two_phase(td)
            self.assertEqual(rc, 0, out)
            b = _bundle(work)
            self._write_probe_reports(work, b)
            self._write_main_reports(work, b)
            rc, rec, out = _ingest(td, work, bench=AVG_POWER)
            self.assertEqual(rc, 0, out)
            self.assertTrue(rec["complete"])
            self.assertEqual(rec["points"], 45)
            d = rec["derived"]["tt_27c_3.30v"]
            self.assertAlmostEqual(d["dut_vos_v"], -0.004, places=12)
            self.assertAlmostEqual(d["p_avg_uw"], 144.887, places=2)
            ref = rec["dut_vos_referral"]
            self.assertEqual(ref["vos_formula"], mk.PROBE_VOS_FORMULA)
            self.assertEqual(len(ref["probe_requests"]), 3)
            md = next((td / "evidence" / AVG_POWER / "records").glob("*.md")).read_text()
            self.assertIn("dut_vos referral** (issue #374)", md)
            self.assertIn("about 62.5 uV", md)  # the manifest's stated resolution, recomputed
            self.assertIn("Worst corners (this record alone)", md)
            self.assertIn("NOT comparable with the schematic records", md)
            # The probe evidence is archived beside the main reports.
            cdir = next((td / "evidence" / AVG_POWER / "corners").iterdir())
            self.assertTrue((cdir / mk.PROBE_RESULTS_NAME).is_file())
            self.assertTrue((cdir / "report-probe-v3.30.json").is_file())
            self.assertTrue((cdir / "body-tt_27c_3.30v.spice").is_file())

    def test_ingest_flags_a_tampered_vos_map(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            rc, out, work = self._two_phase(td)
            b = _bundle(work)
            self._write_probe_reports(work, b)
            self._write_main_reports(work, b)
            b["probe"]["vos_by_corner"]["tt_27c_3.30v"] = 0.0  # the 0.0 fallback, by hand
            (work / mk.BUNDLE_NAME).write_text(json.dumps(b, indent=1) + "\n")
            rc, rec, out = _ingest(td, work, bench=AVG_POWER)
            self.assertEqual(rc, 1)
            self.assertFalse(rec["complete"])
            self.assertTrue(any("PROBE_VOS_MISMATCH" in p for p in rec["problems"]), rec["problems"])

    def test_ingest_refuses_a_phase1_bundle(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            work = Path(td) / "work"
            rc, out = self._mk(td, work, "--emit", "probe")
            self.assertEqual(rc, 0, out)
            self._write_probe_reports(work, _bundle(work))
            rc, rec, out = _ingest(td, work, bench=AVG_POWER)
            self.assertIn("PHASE1_BUNDLE_ONLY", str(rc))

    def test_fresh_flow_dispatches_main_legs_only(self):
        # Regression: the two-phase driver dispatches the probe requests
        # itself (phase 1); the main flow below must still dispatch the MAIN
        # legs. A flow that skipped dispatch entirely read report files that
        # were never submitted -- the first campaign run's failure mode.
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            rc, out, work = self._two_phase(td)
            self.assertEqual(rc, 0, out)
            self._write_probe_reports(work, _bundle(work))
            self._write_main_reports(work, _bundle(work))
            dispatched: list = []
            root = td / "evidence"
            (root / AVG_POWER).mkdir(parents=True)
            argv = ["klt_record.py", AVG_POWER, "--work", str(work),
                    "--dut", self._binding(td)]
            with mock.patch.object(sys, "argv", argv), \
                    mock.patch.object(kr, "SIM", root), \
                    mock.patch.object(kr, "git_state", return_value=("a" * 40, [])), \
                    mock.patch.object(kr, "klt_version", return_value="klt 0.0"), \
                    mock.patch.object(kr, "run_two_phase", return_value=None), \
                    mock.patch.object(kr, "dispatch",
                                      side_effect=lambda w, ns: dispatched.extend(ns)), \
                    redirect_stdout(io.StringIO()):
                # The fixture's reports let the ingest run to completion or
                # fail somewhere past dispatch; the assertion is what reached
                # dispatch, which is the regression surface.
                try:
                    kr.main()
                except Exception:
                    pass
            self.assertEqual(len(dispatched), 45)  # every main leg, once
            self.assertTrue(all(n.startswith("main-") for n in dispatched))
            self.assertNotIn("probe-v3.30", dispatched)  # phase 1 already went out

    def test_probe_report_closure_names_the_probe_fragment(self):
        # The probe body includes tb_vosprobe.spice, not the main fragment:
        # its report closure must carry the probe deck's own staged sha, and
        # a closure naming only the main fragment is refused (issue #374).
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            rc, out, work = self._two_phase(td)
            self.assertEqual(rc, 0, out)
            b = _bundle(work)
            self._write_probe_reports(work, b)
            self._write_main_reports(work, b)
            rc, rec, out = _ingest(td, work, bench=AVG_POWER)
            self.assertEqual(rc, 0, out)
            # Now the wrong-fragment shape: a probe report whose closure
            # names the MAIN fragment (the pre-fix refusal).
            probe_sha = b["staged"][f"{b['testbench']['staged_dir']}/{b['probe']['probe_deck']}"]
            for n, r in b["requests"].items():
                if r["leg"] != "probe":
                    continue
                rep = json.loads((work / f"report-{n}.json").read_text())
                rep["environment"]["netlist_closure"] = [
                    {"sha256": h} for h in (r["netlist_sha256"], _sha(work / "design.ngspice"),
                                            b["dut"]["netlist_sha256"],
                                            b["testbench"]["netlist_sha256"])]
                (work / f"report-{n}.json").write_text(json.dumps(rep))
            rc, rec, out = _ingest(td, work, bench=AVG_POWER)
            self.assertIn("REPORT_SOURCE_MISMATCH", str(rc))
            self.assertIn("probe fragment", str(rc))
            self.assertNotEqual(probe_sha, b["testbench"]["netlist_sha256"])

    def test_compare_local_refuses_across_bindings(self):
        derived = {"tt_27c_3.30v": {"p_avg_uw": 144.9}}
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "local.json"
            p.write_text(json.dumps({"context": {"dut_provenance": "schematic"}, "points": []}))
            with self.assertRaises(SystemExit) as ctx:
                kr.compare_local_record(str(p), derived, local_provenance="extracted")
            self.assertIn("CROSS_BINDING_COMPARISON", str(ctx.exception))
            # Same binding: no refusal (the comparison runs, naming its gaps).
            cmp = kr.compare_local_record(str(p), derived, local_provenance="schematic")
            self.assertEqual(cmp["status"], "INCOMPLETE_COMPARISON")


if __name__ == "__main__":
    unittest.main()
