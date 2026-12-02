"""PDK-free regressions for KLT request and probe inputs."""

import json
import math
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SIM = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(SIM / "tools"))

import cm_tolerance_probe as ctp
import mk_klt_request as mk
import regen_reverse_control as regen


class RequestValidation(unittest.TestCase):
    def test_shared_constants(self):
        self.assertEqual(mk.CM_WINDOW_MIN_RUNNER_KLT, mk.EXPR_MIN_RUNNER_KLT)
        self.assertEqual(ctp.TOL_KEYS, tuple(key for key, _ in mk.TOLERANCE_PROFILES[ctp.PROFILES[0]]))

    def test_finite_numbers(self):
        for value in (0, -5, 0.25):
            with self.subTest(value=value):
                self.assertTrue(mk.is_finite_number(value))
        for value in (True, False, math.nan, math.inf, -math.inf, "1", None, 10**400):
            with self.subTest(value=value):
                self.assertFalse(mk.is_finite_number(value))

    def test_invalid_avg_power_overrides(self):
        params = mk.htb.load(SIM / mk.AVG_POWER_BENCH).params
        for key, value in (
            ("c_load", math.nan),
            ("c_load", math.inf),
            ("v_od", math.inf),
            ("v_od", True),
            ("t_per", math.nan),
        ):
            with self.subTest(key=key, value=value), self.assertRaisesRegex(SystemExit, "finite"):
                mk.avg_power_effective_params(params, {key: value})

    def test_probe_results_require_numeric_span_and_trip_point(self):
        corner = "tt_27c_3.30v"
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / mk.PROBE_RESULTS_NAME
            for value in (True, False, math.nan, math.inf):
                for span, vos, message in ((value, 0.0, "vspan_v"), (1.0, value, "PROBE_VOS_OUT_OF_SPAN")):
                    results = {
                        "schema": mk.PROBE_RESULTS_SCHEMA,
                        "bench": mk.AVG_POWER_BENCH,
                        "vspan_v": span,
                        "vos_by_corner": {corner: vos},
                    }
                    path.write_text(json.dumps(results))
                    with self.subTest(span=span, vos=vos), self.assertRaisesRegex(SystemExit, message):
                        mk.load_probe_results(path, mk.AVG_POWER_BENCH, 1.0, {corner})

    def test_hot_point_requires_two_finite_endpoints(self):
        for field in ("sig_dvos_dn_uv", "sig_dvos_up_uv"):
            for value in (True, False, math.nan, math.inf, -math.inf):
                point = {"sig_dvos_dn_uv": 1.0, "sig_dvos_up_uv": 1.0, field: value}
                with self.subTest(field=field, value=value):
                    with self.assertRaises(ctp.ProbeRefused) as ctx:
                        ctp.select_hot_point({"derived": {"tt_27c_3.30v": point}})
                    self.assertEqual(ctx.exception.code, "PVT_SELECTION_INVALID")

    def test_reverse_control_rejects_bad_corner_before_tool_lookup(self):
        with (
            mock.patch.object(regen.hpdk, "find_pdk", side_effect=AssertionError("looked up PDK")),
            mock.patch.object(regen.hrunner, "ngspice_version") as version,
        ):
            for corner in ("tt_27c_3.3v", "tt_27.0c_3.30v", "tt_27c_...v"):
                with (
                    self.subTest(corner=corner),
                    mock.patch.object(sys, "argv", ["regen", "--corner", corner]),
                    self.assertRaisesRegex(SystemExit, "bad corner id"),
                ):
                    regen.main()
            version.assert_not_called()


if __name__ == "__main__":
    unittest.main()
