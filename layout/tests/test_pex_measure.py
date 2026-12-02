#!/usr/bin/env python3
"""PDK-free regressions for the pure helpers in layout/pex/pex_measure.py (#190).

Synthetic strings/dicts only, plus (#241) the committed bench inputs for the
pin/manifest preflight and temp-file mutations of them: no ngspice, no klt, no
PDK, no fleet. The module has no import-time side effects; `_check_pins` runs
only from `measure`.

    python3 layout/tests/test_pex_measure.py
"""

from __future__ import annotations

import contextlib
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "layout" / "pex"))
import pex_measure as pm  # noqa: E402


class CornerId(unittest.TestCase):
    def test_format(self):
        self.assertEqual(pm.corner_id("tt", 27.0, 3.3), "tt_27c_3.30v")
        self.assertEqual(pm.corner_id("ss", -40.0, 2.97), "ss_-40c_2.97v")
        self.assertEqual(pm.corner_id("ff", 125, 3.63), "ff_125c_3.63v")


class ReplaceOnce(unittest.TestCase):
    def test_single_match_replaced(self):
        self.assertEqual(pm._replace_once("a X b", "X", "Y", "w"), "a Y b")

    def test_absent_anchor_exits(self):
        with self.assertRaises(SystemExit) as cm:
            pm._replace_once("a b", "X", "Y", "where.spice")
        self.assertIn("where.spice", str(cm.exception))
        self.assertIn("found 0", str(cm.exception))

    def test_duplicate_anchor_exits(self):
        with self.assertRaises(SystemExit) as cm:
            pm._replace_once("X a X", "X", "Y", "w")
        self.assertIn("found 2", str(cm.exception))


class StripComments(unittest.TestCase):
    def test_full_line_comments_dropped_including_indented(self):
        text = "* header\nr1 a b 1k\n   * indented\n.meas tran x trig v(a)"
        self.assertEqual(pm._strip_comments(text),
                         "r1 a b 1k\n.meas tran x trig v(a)")

    def test_meas_text_and_inline_star_kept(self):
        # Only lines that START with '*' go; a '*' inside an expression or a
        # trailing position is left alone (current behaviour, pinned here).
        text = ".meas tran p param='a*b'\nr1 a b 1k * trailing"
        self.assertEqual(pm._strip_comments(text), text)


class AssertVddValOnlyOnSupplies(unittest.TestCase):
    def test_supply_lines_allowed_case_insensitive_name(self):
        pm._assert_vdd_val_only_on_supplies(
            "VSUP vdd 0 dc {vdd_val}\nvsupa vdda 0 {vdd_val}\nr1 a b 1k",
            ("vsup", "vsupa"), "w")

    def test_no_reference_passes(self):
        pm._assert_vdd_val_only_on_supplies("r1 a b 1k", ("vsup",), "w")

    def test_reference_outside_supplies_exits(self):
        with self.assertRaises(SystemExit) as cm:
            pm._assert_vdd_val_only_on_supplies(
                "vsup vdd 0 {vdd_val}\nvclk clk 0 pulse(0 {vdd_val} 1n)",
                ("vsup",), "tb.spice")
        self.assertIn("tb.spice", str(cm.exception))
        self.assertIn("vclk", str(cm.exception))


class VosSource(unittest.TestCase):
    def points(self):
        # Distinct value per (temp, supply) so the nesting order is visible.
        return {(t, v): 1e-3 * (10 * i + j + 1)
                for i, t in enumerate(pm.TEMPERATURES_C)
                for j, v in enumerate(pm.SUPPLIES_V)}

    def test_renders_one_branch_per_point(self):
        pts = self.points()
        src = pm._vos_source(pts)
        self.assertTrue(src.startswith("Bvos vos 0 v = '"))
        for val in pts.values():
            self.assertEqual(src.count(repr(val)), 1, val)

    def test_stable_order_and_thresholds(self):
        pts = self.points()
        src = pm._vos_source(pts)
        self.assertEqual(src, pm._vos_source(dict(reversed(list(pts.items())))))
        # Temperature outer, supply inner, ascending, cold/low-supply first.
        order = [src.index(repr(pts[(t, v)]))
                 for t in pm.TEMPERATURES_C for v in pm.SUPPLIES_V]
        self.assertEqual(order, sorted(order))
        self.assertIn("temper < -6.5", src)
        self.assertIn("temper < 76", src)
        self.assertIn("v(vdd) < 3.135", src)
        self.assertIn("v(vdd) < 3.465", src)

    def test_missing_point_raises(self):
        pts = self.points()
        del pts[(27.0, 3.3)]
        with self.assertRaises(KeyError):
            pm._vos_source(pts)


class Derive(unittest.TestCase):
    RAW = {"td_a": 1.0e-9, "td_b": 2.0e-9, "td_c": 2.0e-9 + 2.302585093e-10,
           "da_end": 3.3, "da_first": 0.1, "db_end": 3.2, "db_first": 0.2,
           "dc_end": 3.1, "dc_first": 0.3,
           "i_stat": -2.0e-4, "vsup_v": 3.3, "q_dec": 1.0e-12}

    def test_values(self):
        out = pm._derive(self.RAW)
        self.assertAlmostEqual(out["td_od50_ns"], 1.0)
        self.assertAlmostEqual(out["td_od1_ns"], 2.0)
        self.assertAlmostEqual(out["tau_ps"], 100.0, places=3)
        self.assertAlmostEqual(out["resolve_decades"], 2.0e-9 / 1.0e-10, places=3)
        self.assertAlmostEqual(out["i_static_ua"], 200.0)
        self.assertAlmostEqual(out["p_static_uw"], 660.0)
        self.assertAlmostEqual(
            out["e_dec_fj"], abs(1.0e-12 - (-2.0e-4) * 8.1e-9) * 3.3 * 1e15)
        self.assertEqual(out["dout_od50_end"], 3.3)
        self.assertEqual(out["dout_od01_first"], 0.3)

    def test_none_inputs_give_none_not_numbers(self):
        out = pm._derive({})
        for k in ("td_od50_ns", "td_od1_ns", "td_od01_ns", "tau_ps",
                  "resolve_decades", "i_static_ua", "e_dec_fj", "p_static_uw"):
            self.assertIsNone(out[k], k)
        raw = dict(self.RAW, td_a=None, i_stat=None)
        out = pm._derive(raw)
        self.assertIsNone(out["td_od50_ns"])
        self.assertIsNone(out["p_static_uw"])
        self.assertIsNone(out["e_dec_fj"])
        self.assertIsNotNone(out["td_od1_ns"])
        self.assertIsNotNone(out["tau_ps"])

    def test_equal_td_b_td_c_has_no_tau(self):
        out = pm._derive(dict(self.RAW, td_c=self.RAW["td_b"]))
        self.assertIsNone(out["tau_ps"])
        self.assertIsNone(out["resolve_decades"])


class TripFromProbe(unittest.TestCase):
    """The probe trip point at every PVT point: the ONE ramp-inversion rule
    (`measure` and every parasitic study derive with it)."""

    @staticmethod
    def probe(flips: dict) -> dict:
        return {"corners": [
            {"process": p, "temperature_c": t, "supply_v": {"vsup": vv},
             "measurements": [{"name": "i_stat", "value": -1e-4},
                              {"name": "t_flip", "value": f}]}
            for (p, t, vv), f in flips.items()]}

    def test_flip_time_maps_onto_the_linear_ramp(self):
        s, r = pm.PROBE_VSPAN, pm.PROBE_TRAMP
        vos = pm._trip_from_probe(self.probe({
            ("tt", 27.0, 3.3): 0.0, ("ss", 125, 2.97): r, ("ff", -40.0, 3.63): r / 2,
            ("sf", 27.0, 5.0): r / 4, ("fs", 27.0, 3.3): 3 * r / 4}))
        # keyed by (process, temperature, vsup) in report order, like `measure`'s lookup
        self.assertEqual(list(vos), [("tt", 27.0, 3.3), ("ss", 125.0, 2.97), ("ff", -40.0, 3.63),
                                     ("sf", 27.0, 5.0), ("fs", 27.0, 3.3)])
        # -vspan at t=0, +vspan at tramp, linear between (rmp is a linear PWL)
        self.assertEqual(vos[("tt", 27.0, 3.3)], -s)
        self.assertAlmostEqual(vos[("ss", 125.0, 2.97)], s)
        self.assertAlmostEqual(vos[("ff", -40.0, 3.63)], 0.0)
        self.assertAlmostEqual(vos[("sf", 27.0, 5.0)], -s / 2)
        self.assertAlmostEqual(vos[("fs", 27.0, 3.3)], s / 2)

    def test_no_flip_is_none_at_its_point_not_a_missing_key(self):
        vos = pm._trip_from_probe(self.probe({("tt", 27.0, 3.3): None, ("ss", 27.0, 3.3): 0.0}))
        self.assertIn(("tt", 27.0, 3.3), vos)
        self.assertIsNone(vos[("tt", 27.0, 3.3)])
        self.assertEqual(vos[("ss", 27.0, 3.3)], -pm.PROBE_VSPAN)

    def test_empty_probe(self):
        self.assertEqual(pm._trip_from_probe({"corners": []}), {})


class Grade(unittest.TestCase):
    def test_none_is_error_never_pass(self):
        self.assertEqual(pm._grade("td_od50_ns", None, {}), "error")
        self.assertEqual(pm._grade("anything", None, {"anything": {"min": 0}}),
                         "error")

    def test_no_check_with_value_passes(self):
        self.assertEqual(pm._grade("tau_ps", 12.0, {}), "pass")

    def test_min_max_boundaries_inclusive(self):
        checks = {"x": {"min": 1.0, "max": 2.0}}
        self.assertEqual(pm._grade("x", 1.0, checks), "pass")
        self.assertEqual(pm._grade("x", 2.0, checks), "pass")
        self.assertEqual(pm._grade("x", 0.999, checks), "fail")
        self.assertEqual(pm._grade("x", 2.001, checks), "fail")

    def test_spec_limits(self):
        lim = pm.SPEC_TD_OD50_NS_MAX
        self.assertEqual(pm._grade("td_od50_ns", lim, {}), "pass")
        self.assertEqual(pm._grade("td_od50_ns", lim + 1e-9, {}), "fail")
        lim = pm.SPEC_P_STATIC_UW_MAX
        self.assertEqual(pm._grade("p_static_uw", lim, {}), "pass")
        self.assertEqual(pm._grade("p_static_uw", lim + 1e-6, {}), "fail")

    def test_spec_limit_applies_even_if_check_is_looser(self):
        checks = {"td_od50_ns": {"max": 100.0}}
        self.assertEqual(pm._grade("td_od50_ns", 5.0, checks), "fail")

    def test_dut_vos_must_be_strictly_inside_probe_span(self):
        s = pm.PROBE_VSPAN
        self.assertEqual(pm._grade("dut_vos_v", s * 0.99, {}), "pass")
        self.assertEqual(pm._grade("dut_vos_v", -s * 0.99, {}), "pass")
        self.assertEqual(pm._grade("dut_vos_v", s, {}), "fail")
        self.assertEqual(pm._grade("dut_vos_v", -s, {}), "fail")


class PinPreflight(unittest.TestCase):
    """#241: tb.json pinned by deck fields + graded bounds; fragments whole."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.tb = json.loads(Path(pm.TB_JSON).read_text())
        self.saved = (pm.TB_JSON, pm.TB_MAIN, pm.TB_PROBE, dict(pm.PINNED_SHA256))
        self.addCleanup(self._restore)

    def _restore(self):
        pm.TB_JSON, pm.TB_MAIN, pm.TB_PROBE = self.saved[:3]
        pm.PINNED_SHA256.clear()
        pm.PINNED_SHA256.update(self.saved[3])

    def _use_tb(self, tb, raw=None):
        p = self.tmp / "tb.json"
        p.write_text(raw if raw is not None else json.dumps(tb, indent=3))
        pm.TB_JSON = str(p)

    def _refusal(self, fn=None):
        with self.assertRaises(SystemExit) as cm:
            (fn or pm._check_pins)()
        return str(cm.exception)

    def test_committed_inputs_pass(self):
        pm._check_pins()
        pm._check_meas_against_manifest()

    def test_metadata_formatting_and_supplemental_checks_float(self):
        tb = json.loads(json.dumps(self.tb))
        tb["description"] = "changed"
        tb["checks"]["td_od50_ns"]["description"] = "changed"
        tb["checks"]["td_od1_over_tau"]["min"] = 7.0
        tb["checks"]["brand_new_supplemental"] = {"min": 1.0}
        tb = dict(reversed(list(tb.items())))
        self._use_tb(tb)
        pm._check_pins()
        pm._check_meas_against_manifest()

    def test_canonical_hash_is_key_order_independent_and_matches_attribution(self):
        a = pm._tb_deck_sha256(self.tb)
        self.assertEqual(a, pm._tb_deck_sha256(dict(reversed(list(self.tb.items())))))
        self.assertEqual(a, pm.TB_JSON_DECK_SHA256)

    def test_deck_field_mutations_refuse(self):
        for mut in (lambda t: t["options"].append("itl1=1"),
                    lambda t: t["analyses"].__setitem__(0, "tran 5p 61n"),
                    lambda t: t["offset_probe"]["analyses"].__setitem__(0, "tran 1n 80u")):
            tb = json.loads(json.dumps(self.tb))
            mut(tb)
            self._use_tb(tb)
            self.assertIn("deck-field contract", self._refusal())

    def test_missing_or_malformed_fields_refuse(self):
        for key in ("options", "analyses", "offset_probe", "checks"):
            tb = json.loads(json.dumps(self.tb))
            del tb[key]
            self._use_tb(tb)
            msg = self._refusal()
            self.assertTrue("missing" in msg or "required" in msg, msg)
        tb = json.loads(json.dumps(self.tb))
        tb["options"] = "reltol=1e-4"
        self._use_tb(tb)
        self.assertIn("malformed", self._refusal())
        self._use_tb(None, raw="{not json")
        self.assertIn("cannot be read as JSON", self._refusal())
        self._use_tb(None, raw="[]")
        self.assertIn("not a JSON object", self._refusal())

    def test_missing_emitted_check_refuses(self):
        tb = json.loads(json.dumps(self.tb))
        del tb["checks"]["tau_ps"]
        self._use_tb(tb)
        self.assertIn("graded check 'tau_ps'", self._refusal())

    def test_emitted_row_bound_change_refuses(self):
        for name in pm.GRADED_CHECK_ROWS:
            tb = json.loads(json.dumps(self.tb))
            chk = tb["checks"][name]
            key = "min" if "min" in chk else "max"
            chk[key] = chk[key] + 0.5
            self._use_tb(tb)
            self.assertIn("grading-subset contract", self._refusal(), name)
        tb = json.loads(json.dumps(self.tb))
        del tb["checks"]["td_od50_ns"]["max"]
        self._use_tb(tb)
        self.assertIn("grading-subset contract", self._refusal())

    def test_fragment_one_byte_change_refuses(self):
        for attr in ("TB_MAIN", "TB_PROBE"):
            src = Path(getattr(pm, attr))
            copy = self.tmp / (attr + ".spice")
            copy.write_bytes(src.read_bytes() + b" ")
            pm.PINNED_SHA256[str(copy)] = self.saved[3][str(src)]
            setattr(pm, attr, str(copy))
            msg = self._refusal()
            self.assertIn("SPICE fragment sha256", msg)
            self.assertIn(attr + ".spice", msg)
            setattr(pm, attr, str(src))
            pm.PINNED_SHA256.pop(str(copy))

    def test_measure_refuses_before_any_work(self):
        tb = json.loads(json.dumps(self.tb))
        tb["options"].append("x=1")
        self._use_tb(tb)
        work = self.tmp / "work"
        with self.assertRaises(SystemExit):
            pm.measure("schematic", pm.SCHEMATIC_NETLIST, str(work), "local")
        self.assertFalse(work.exists())

    def test_meas_manifest_check_refuses_malformed(self):
        tb = json.loads(json.dumps(self.tb))
        tb["analyses"] = "tran"
        self._use_tb(tb)
        self.assertIn("malformed", self._refusal(pm._check_meas_against_manifest))


class ReverseCampaign(unittest.TestCase):
    """Opt-in reverse path (#164): rewrite, pins, derivation, forward isolation."""

    DUT = ".subckt comparator_dut a b c d e f g h\n.ends\n"

    def centre(self):
        return {(t, v): 0.001 for t in pm.TEMPERATURES_C for v in pm.SUPPLIES_V}

    def setUp(self):
        self.saved = (pm.TB_JSON, pm.TB_REVERSE, dict(pm.REVERSE_PINNED_SHA256))
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.addCleanup(self._restore)

    def _restore(self):
        pm.TB_JSON, pm.TB_REVERSE = self.saved[:2]
        pm.REVERSE_PINNED_SHA256.clear()
        pm.REVERSE_PINNED_SHA256.update(self.saved[2])

    def test_forward_contracts_unchanged(self):
        self.assertEqual(pm.PINNED_SHA256[pm.TB_MAIN][:8], "ef3dc3be")
        self.assertEqual(pm.PINNED_SHA256[pm.TB_PROBE][:8], "56475d33")
        self.assertEqual(pm.TB_JSON_DECK_SHA256[:8], "462b79b3")
        self.assertEqual(pm.TB_JSON_GRADING_SHA256[:8], "aabcb437")
        self.assertEqual(len(pm.PINNED_SHA256), 2)
        self.assertNotIn(pm.TB_REVERSE, pm.PINNED_SHA256)

    def test_committed_reverse_inputs_pass(self):
        pm._check_reverse_pins()
        pm._check_reverse_meas_against_manifest()

    def test_forward_deck_byte_identical_with_and_without_reverse_path(self):
        c = self.centre()
        legacy = pm._flatten(self.DUT, pm._main_body(), [pm._vos_source(c)])
        self.assertEqual(pm._ladder_deck(self.DUT, c), legacy)
        self.assertEqual(pm._ladder_deck(self.DUT, c, reverse=False), legacy)
        self.assertNotIn("vsr", legacy)
        rev = pm._ladder_deck(self.DUT, c, reverse=True)
        self.assertIn(pm._main_body().rstrip(), rev)
        self.assertNotEqual(rev, legacy)
        # Loading the reverse path must not perturb a later forward build.
        self.assertEqual(pm._ladder_deck(self.DUT, c), legacy)

    def test_reverse_rewrite_keeps_mirrored_sign_order_and_vos(self):
        body = pm._reverse_body()
        self.assertNotIn("dut_vos", body)
        for inst, rung in (("a", "dv_big"), ("b", "dv_mid"), ("c", "dv_tiny")):
            self.assertIn(
                f"vsr{inst}u sr{inst}u 0 pwl(0 {{{rung}}} {{t_flip}} {{{rung}}} "
                f"{{t_flip+1n}} {{-{rung}}})", body)
            self.assertIn(f"Bsr{inst} sr{inst} 0 v = 'v(sr{inst}u)+v(vos)'", body)
        # Same single Bvos in the whole reverse deck.
        deck = pm._ladder_deck(self.DUT, self.centre(), reverse=True)
        self.assertEqual(deck.count("Bvos vos 0"), 1)

    def test_reverse_body_anchor_drift_refuses(self):
        src = Path(self.saved[1]).read_text().replace("vsrb srb 0", "vsrb srb 0 ", 1)
        copy = self.tmp / "rev.spice"
        copy.write_text(src)
        pm.TB_REVERSE = str(copy)
        with self.assertRaises(SystemExit) as cm:
            pm._reverse_body()
        self.assertIn("expected exactly one", str(cm.exception))

    def test_reverse_fragment_one_byte_change_refuses(self):
        copy = self.tmp / "rev.spice"
        copy.write_bytes(Path(self.saved[1]).read_bytes() + b" ")
        pm.REVERSE_PINNED_SHA256[str(copy)] = pm.REVERSE_PINNED_SHA256[self.saved[1]]
        pm.TB_REVERSE = str(copy)
        with self.assertRaises(SystemExit) as cm:
            pm._check_reverse_pins()
        self.assertIn("reverse SPICE fragment sha256", str(cm.exception))

    def _mutated_tb(self, fn):
        tb = json.loads(Path(self.saved[0]).read_text())
        fn(tb)
        p = self.tmp / "tb.json"
        p.write_text(json.dumps(tb))
        pm.TB_JSON = str(p)

    def test_reverse_card_drift_refuses_without_touching_forward_contract(self):
        self._mutated_tb(lambda tb: tb["reverse_ladder"]["analyses"].append("meas x"))
        with self.assertRaises(SystemExit) as cm:
            pm._check_reverse_pins()
        self.assertIn("reverse_ladder contract", str(cm.exception))
        pm._check_pins()  # forward contracts still hold

    def test_reverse_bound_drift_refuses(self):
        self._mutated_tb(lambda tb: tb["checks"]["dout_od01_rev_end"].update(max=0.5))
        with self.assertRaises(SystemExit) as cm:
            pm._check_reverse_pins()
        self.assertIn("reverse grading-subset", str(cm.exception))
        # The refusal is driven by the pin under its proper name.
        self.assertIn(f"not the pinned {pm.TB_JSON_REVERSE_GRADING_SHA256}",
                      str(cm.exception))

    def test_reverse_grading_pin_by_name(self):
        # The pin is the committed tb.json reverse grading-subset hash.
        tb = json.loads(Path(self.saved[0]).read_text())
        self.assertEqual(pm._tb_reverse_grading_sha256(tb),
                         pm.TB_JSON_REVERSE_GRADING_SHA256)
        self.assertEqual(pm.TB_JSON_REVERSE_GRADING_SHA256[:8], "e6f77566")
        # _check_reverse_pins compares against TB_JSON_REVERSE_GRADING_SHA256
        # itself: patching that name (and only that name) makes the committed
        # tb.json refuse. A renamed/mangled constant fails this test.
        with mock.patch.object(pm, "TB_JSON_REVERSE_GRADING_SHA256", "0" * 64):
            with self.assertRaises(SystemExit) as cm:
                pm._check_reverse_pins()
        self.assertIn("reverse grading-subset", str(cm.exception))
        self.assertIn(f"not the pinned {'0' * 64}", str(cm.exception))
        pm._check_reverse_pins()  # restored pin passes again

    def test_reverse_meas_manifest_mismatch_refuses(self):
        self._mutated_tb(lambda tb: tb["reverse_ladder"]["analyses"].reverse())
        with self.assertRaises(SystemExit):
            pm._check_reverse_meas_against_manifest()

    def test_forward_edit_does_not_need_reverse_pin(self):
        # Forward-only checks never read the reverse fragment.
        pm.TB_REVERSE = str(self.tmp / "absent.spice")
        pm._check_pins()

    RAW = {"td_a": 1.0e-9, "td_b": 2.0e-9, "td_c": 2.0e-9 + 2.302585093e-10,
           "tdr_a": 0.8e-9, "tdr_b": 1.8e-9, "tdr_c": 1.8e-9 + 2.302585093e-10,
           "dra_first": 1.0, "drb_first": 1.0, "drc_first": 1.0,
           "dra_end": 0.0, "drb_end": 0.0, "drc_end": 0.0}

    def test_complete_rows(self):
        rows, rungs = pm._derive_reverse(self.RAW)
        self.assertTrue(all(r["established"] for r in rungs.values()))
        self.assertAlmostEqual(rows["td_od50_rev_ns"], 0.8)
        self.assertAlmostEqual(rows["tau_rev_ps"], 100.0, places=3)
        self.assertAlmostEqual(rows["dtd_od50_rev_ps"], -200.0)
        self.assertAlmostEqual(rows["dtau_rev_ps"], 0.0, places=3)
        for k in ("od50", "od1", "od01"):
            self.assertEqual(rows[f"dout_{k}_rev_first"], 1.0)
            self.assertEqual(rows[f"dout_{k}_rev_end"], 0.0)

    def test_missing_crossing_names_the_rung_and_is_not_filled(self):
        raw = dict(self.RAW, tdr_c=None, dra_end=0.0)
        rows, rungs = pm._derive_reverse(raw)
        self.assertFalse(rungs["od01"]["established"])
        self.assertIn("tdr_* missing", " ".join(rungs["od01"]["reasons"]))
        self.assertTrue(rungs["od50"]["established"])
        self.assertIsNone(rows["td_od01_rev_ns"])
        self.assertIsNone(rows["tau_rev_ps"])
        self.assertIsNone(rows["dtau_rev_ps"])
        self.assertIsNone(rows["dtd_od01_rev_ps"])

    def test_second_decision_suppressed_fails_polarity_and_timing(self):
        # Negative control: output never falls -> no crossing, end still HIGH.
        raw = dict(self.RAW, tdr_c=None, drc_end=1.0)
        _, rungs = pm._derive_reverse(raw)
        reasons = " ".join(rungs["od01"]["reasons"])
        self.assertFalse(rungs["od01"]["established"])
        self.assertIn("end state not LOW", reasons)
        self.assertIn("no timed HIGH->LOW crossing", reasons)

    def test_first_strobe_low_fails_polarity(self):
        # The 0.1 mV extracted failure mode: first strobe decided LOW.
        raw = dict(self.RAW, tdr_c=None, drc_first=0.0)
        _, rungs = pm._derive_reverse(raw)
        self.assertIn("first strobe did not decide HIGH", " ".join(rungs["od01"]["reasons"]))

    def test_missing_state_measure_is_unestablished(self):
        raw = dict(self.RAW, drb_end=None)
        _, rungs = pm._derive_reverse(raw)
        self.assertFalse(rungs["od1"]["established"])

    def test_forward_derivation_and_grading_unchanged_by_reverse_raw(self):
        fwd = {k: v for k, v in Derive.RAW.items()}
        base = pm._derive(fwd)
        mixed = pm._derive(dict(fwd, **{k: v for k, v in self.RAW.items()
                                        if k.startswith("tdr") or k.startswith("dr")}))
        self.assertEqual(base, mixed)
        self.assertFalse(any("rev" in k for k in base))

class CommittedReverseCampaign(unittest.TestCase):
    """The committed extracted reverse campaign artifact (#164) stays coherent."""

    D = Path(pm.REPO_ROOT) / "layout/pex/artifacts/measure-reverse/extracted"

    def setUp(self):
        self.rev = json.loads((self.D / "reverse-supplemental.json").read_text())
        self.summary = json.loads((self.D / "summary.json").read_text())

    def test_pins_in_summary_match_current_reverse_contracts(self):
        r = self.summary["reverse"]
        self.assertEqual(r["fragment_sha256"], pm.REVERSE_PINNED_SHA256[pm.TB_REVERSE])
        self.assertEqual(r["analyses_sha256"], pm.TB_JSON_REVERSE_SHA256)

    def test_all_45_points_named_and_unavailable_rungs_carry_reasons(self):
        self.assertEqual(len(self.rev["corners"]), 45)
        ids = {c["corner_id"] for c in self.rev["corners"]}
        self.assertEqual(len(ids), 45)
        for c in self.rev["corners"]:
            for rung, v in c["rungs"].items():
                self.assertEqual(v["established"], not v["reasons"], (c["corner_id"], rung))

    def test_only_the_tiny_rung_is_unavailable_and_nothing_is_filled(self):
        for c in self.rev["corners"]:
            self.assertTrue(c["rungs"]["od50"]["established"], c["corner_id"])
            self.assertTrue(c["rungs"]["od1"]["established"], c["corner_id"])
            if not c["rungs"]["od01"]["established"]:
                row = {m["name"]: m for m in c["measurements"]}["td_od01_rev_ns"]
                self.assertIsNone(row["value"])
                self.assertEqual(row["status"], "unavailable")

    def test_forward_document_has_no_reverse_rows(self):
        doc = json.loads((self.D / "klt-pex-document.json").read_text())
        self.assertEqual(len(doc["corners"]), 45)
        for c in doc["corners"]:
            self.assertFalse(any("rev" in m["name"] for m in c["measurements"]))


class SharedDefaultsAndPins(unittest.TestCase):
    """#491: the PVT defaults are the harness's own, and the fragment + deck
    preflight is shared with sibling campaigns."""

    def test_pvt_defaults_are_the_harness_defaults(self):
        hc = pm.hc
        self.assertEqual(pm.TEMPERATURES_C, hc.DEFAULT_TEMPERATURES_C)
        self.assertEqual(pm.VDD_NOM, hc.DEFAULT_NOMINAL_SUPPLY_V)
        self.assertEqual(pm.SUPPLIES_V, tuple(hc.supply_points(hc.DEFAULT_NOMINAL_SUPPLY_V)))

    def test_check_pins_without_grading_ignores_a_graded_bound_only(self):
        tb = pm._load_tb()
        tb["checks"][pm.GRADED_CHECK_ROWS[0]]["max"] = 1e9
        with mock.patch.object(pm, "_load_tb", return_value=tb):
            with self.assertRaises(SystemExit):
                pm._check_pins()
            pm._check_pins(check_grading=False)
        tb["options"] = list(tb["options"]) + ["extra"]
        with mock.patch.object(pm, "_load_tb", return_value=tb):
            with self.assertRaises(SystemExit):
                pm._check_pins(check_grading=False)

    def test_check_pins_deck_pin_override(self):
        with self.assertRaises(SystemExit):
            pm._check_pins(check_grading=False, deck_pin="0" * 64)


if __name__ == "__main__":
    unittest.main()
