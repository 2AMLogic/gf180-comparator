#!/usr/bin/env python3
"""Contract checks in layout/run_lvs.py (#177): interface pins and drawn
device geometry, exercised against temporary reference netlists and synthetic
extract reports. Also the two geometry censuses' shared literal policy and
traversal (#487): `reference_device_geometry()` (signoff, um) and
`extracted_tran_feasibility.device_multiset()` (feasibility, m) read the same
card. PDK-free and klayout-free; committed files are untouched.

    python3 layout/tests/test_run_lvs_contracts.py
"""

from __future__ import annotations

import collections
import os
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "layout"))
sys.path.insert(0, str(REPO / "sim" / "tools"))
import run_lvs  # noqa: E402
import extracted_tran_feasibility as ef  # noqa: E402

PINS = list(run_lvs.INTERFACE_PINS)


class _TempReference(unittest.TestCase):
    """Base: lets a test point run_lvs.REFERENCE at a temp netlist."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        orig = run_lvs.REFERENCE
        self.addCleanup(setattr, run_lvs, "REFERENCE", orig)

    def use_reference(self, text: str) -> None:
        path = os.path.join(self._tmp.name, "ref.spice")
        with open(path, "w") as f:
            f.write(text)
        run_lvs.REFERENCE = path


def _report_pins(names) -> dict:
    return {"nets": [{"name": n, "pin": True} for n in names]
            + [{"name": "internal", "pin": False}, {"name": "nopinkey"}]}


class ParseUmTests(unittest.TestCase):
    def parse(self, v):
        return run_lvs._parse_um(v, where="t", param="L")

    def test_values(self):
        for text, want in [("4u", 4.0), ("120u", 120.0), ("1e-6", 1.0),
                           ("1.6um", 1.6), ("0.18", 180000.0), ("1m", 1e3),
                           ("'4u'", 4.0), ("500n", 0.5)]:
            with self.subTest(text=text):
                self.assertAlmostEqual(self.parse(text), want)

    def test_rejected(self):
        for text in ["0.18meter", "1meg", "5x", "W/nf*0.18u", "abc", ""]:
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    self.parse(text)

    def test_signoff_rejects_the_feasibility_scale_suffixes(self):
        for text in ["4000000000f", "4e-9k", "4e-12meg"]:
            with self.subTest(text=text):
                with self.assertRaises(ValueError) as cm:
                    self.parse(text)
                self.assertIn("unsupported unit suffix", str(cm.exception))


class ParseMetresTests(unittest.TestCase):
    """`_parse_m`: the feasibility census's own suffix policy."""

    def parse(self, v):
        return run_lvs._parse_m(v, where="t", param="L")

    def test_values(self):
        for text, want in [("4u", 4e-6), ("'4u'", 4e-6), ("1.6um", 1.6e-6),
                           ("4000000000f", 4e-6), ("4e-9k", 4e-6), ("4e-12meg", 4e-6),
                           ("2U", 2e-6), ("120u", 1.2e-4), ("1e-6", 1e-6),
                           ("1Meg", 1e6), ("500n", 5e-7), ("1m", 1e-3), ("0.18", 0.18)]:
            with self.subTest(text=text):
                self.assertAlmostEqual(self.parse(text), want)

    def test_rejected(self):
        for text in ["1meter", "1mil", "5x", "W/nf*0.18u", "abc", "", "1e"]:
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    self.parse(text)


class InterfaceContractTests(_TempReference):
    def ref(self, pins):
        self.use_reference(
            f"* hdr\n.subckt {run_lvs.REFERENCE_TOP} {' '.join(pins)}\n.ends\n")

    def test_match(self):
        self.ref(PINS)
        self.assertEqual(run_lvs.check_interface_contract(_report_pins(PINS)), [])

    def test_extracted_order_ignored(self):
        self.ref(PINS)
        self.assertEqual(
            run_lvs.check_interface_contract(_report_pins(reversed(PINS))), [])

    def test_reference_order_drift(self):
        self.ref(PINS[1:] + PINS[:1])
        problems = run_lvs.check_interface_contract(_report_pins(PINS))
        self.assertEqual(len(problems), 1)
        self.assertIn("drifted", problems[0])
        self.assertIn(" ".join(PINS[1:] + PINS[:1]), problems[0])
        self.assertIn(" ".join(PINS), problems[0])

    def test_missing_pin(self):
        self.ref(PINS)
        problems = run_lvs.check_interface_contract(_report_pins(PINS[:-1]))
        self.assertEqual(
            problems, [f"layout exposes no top-level pin for: {PINS[-1]}"])

    def test_extra_pin(self):
        self.ref(PINS)
        problems = run_lvs.check_interface_contract(_report_pins(PINS + ["zzz"]))
        self.assertEqual(len(problems), 1)
        self.assertIn("zzz", problems[0])
        self.assertIn("does not name", problems[0])

    def test_missing_and_extra(self):
        self.ref(PINS)
        problems = run_lvs.check_interface_contract(
            _report_pins(PINS[1:] + ["zzz"]))
        self.assertEqual(len(problems), 2)

    def test_no_subckt_line_exits(self):
        self.use_reference("* nothing here\n")
        with self.assertRaises(SystemExit):
            run_lvs.reference_pin_order()


class ReferenceHeaderTests(_TempReference):
    """`reference_pin_order()` reads the header through the shared
    `layout_common.declared_subckts`: indented, mixed-case, `+`-continued and
    carrying `name=value` defaults still yields just the ordered pins."""

    def test_indented_mixed_case_continued_header_with_defaults(self):
        self.use_reference(
            "* hdr\n"
            f"  .Subckt {run_lvs.REFERENCE_TOP.upper()} {' '.join(PINS[:3])} VDD_NOM=3.3\n"
            f"    + {' '.join(PINS[3:])} w='1u'\n"
            ".ends\n")
        self.assertEqual(run_lvs.reference_pin_order(), PINS)
        self.assertEqual(run_lvs.check_interface_contract(_report_pins(PINS)), [])

    def test_pin_case_is_preserved(self):
        self.use_reference(
            f".SUBCKT {run_lvs.REFERENCE_TOP} {' '.join(p.upper() for p in PINS)}\n"
            ".ends\n")
        self.assertEqual(run_lvs.reference_pin_order(), [p.upper() for p in PINS])

    def test_defaults_only_header_is_not_the_reference(self):
        # a `.subckt` with no pins at all is a drift, not a missing header
        self.use_reference(f".subckt {run_lvs.REFERENCE_TOP} vdd=3.3\n.ends\n")
        self.assertEqual(run_lvs.reference_pin_order(), [])
        problems = run_lvs.check_interface_contract(_report_pins(PINS))
        self.assertEqual(len(problems), 1)
        self.assertIn("drifted", problems[0])


class SharedParserTests(unittest.TestCase):
    def test_logical_lines(self):
        text = "* title\n* comment\n  XM1 a b c d nfet_03v3 L=2u\n+ W=3u\n\t+ nf=1\n\n  + m=1\n"
        self.assertEqual(run_lvs.logical_lines(text),
                         ["XM1 a b c d nfet_03v3 L=2u W=3u nf=1 m=1"])

    def test_logical_lines_leading_continuation(self):
        self.assertEqual(run_lvs.logical_lines("+ orphan\n XM2 x\n"), ["+ orphan", "XM2 x"])

    def test_declared_subckts(self):
        text = ("* hdr\n"
                "  .Subckt TOP A gain = {2 * {1 + 0.65}} b\n    + C d=1\n.ENDS\n"
                ".SUBCKT other p q\n.ends other\n")
        self.assertEqual(run_lvs.declared_subckts(text),
                         {"top": ("A", "b", "C"), "other": ("p", "q")})


def _dev(cls, l, w) -> dict:
    return {"class": cls, "params": {"l_um": l, "w_um": w}}


BASE = """\
.subckt leaf a b vdd vss
XM1 a b vss vss nfet_03v3 L=2u W=30u nf=1 ad='W/nf * 0.18u'
XM2 a b vdd vdd pfet_03v3 L=1u W=10u
+ nf=1 m=1
XR1 a b vss ppolyf_u_1k r_length=120u r_width=2u
.ends
.subckt top a b vdd vss
XA a b vdd vss leaf
.ends
"""
BASE_DEVS = [_dev("nfet", 2.0, 30.0), _dev("PFET", 1.0, 10.0),
             _dev("ppolyf_u_1k", 120.0, 2.0)]


class GeometryContractTests(_TempReference):
    def test_census_skips_hierarchy_and_joins_continuations(self):
        self.use_reference(BASE)
        self.assertEqual(run_lvs.reference_device_geometry(),
                         collections.Counter({("nfet", 2.0, 30.0): 1,
                                              ("pfet", 1.0, 10.0): 1,
                                              ("ppolyf_u_1k", 120.0, 2.0): 1}))

    def test_identical(self):
        self.use_reference(BASE)
        self.assertEqual(
            run_lvs.check_device_geometry_contract({"devices": BASE_DEVS}), [])

    def test_resistor_length_mismatch(self):
        self.use_reference(BASE)
        devs = BASE_DEVS[:2] + [_dev("ppolyf_u_1k", 100.0, 2.0)]
        problems = run_lvs.check_device_geometry_contract({"devices": devs})
        self.assertEqual(len(problems), 2)
        joined = "\n".join(problems)
        self.assertIn("ppolyf_u_1k L=100um W=2um: layout draws 1, "
                      "design/comparator.spice declares 0", joined)
        self.assertIn("ppolyf_u_1k L=120um W=2um: layout draws 0, "
                      "design/comparator.spice declares 1", joined)

    def test_count_mismatch(self):
        self.use_reference(BASE)
        devs = BASE_DEVS + [_dev("nfet", 2.0, 30.0)]
        problems = run_lvs.check_device_geometry_contract({"devices": devs})
        self.assertEqual(problems, ["nfet L=2um W=30um: layout draws 2, "
                                    "design/comparator.spice declares 1"])

    def test_unmapped_subckt(self):
        self.use_reference(BASE + "XQ a b vss mystery_dev L=1u W=1u\n")
        with self.assertRaises(ValueError) as cm:
            run_lvs.reference_device_geometry()
        self.assertIn("mystery_dev", str(cm.exception))

    def test_nf_and_m_not_one(self):
        for extra in ("nf=2", "m=3"):
            with self.subTest(extra=extra):
                self.use_reference(
                    f"XM1 a b vss vss nfet_03v3 L=2u W=30u {extra}\n")
                with self.assertRaises(ValueError):
                    run_lvs.reference_device_geometry()

    def test_missing_r_length(self):
        self.use_reference("XR1 a b vss ppolyf_u_1k r_width=2u\n")
        with self.assertRaises(ValueError) as cm:
            run_lvs.reference_device_geometry()
        self.assertIn("r_length", str(cm.exception))


# ---- the two geometry callers, one card (#487) ------------------------------

#: One `nfet_03v3` card whose length is spelled each way the two censuses
#: must agree on (or refuse, on the signoff side): (literal, feasibility L in
#: metres, LVS L in micrometres or `None` for a refused suffix).
LITERAL_TABLE = [
    ("4u", 4e-6, 4.0),
    ("'4u'", 4e-6, 4.0),
    ("1.6um", 1.6e-6, 1.6),
    ("4000000000f", 4e-6, None),
    ("4e-9k", 4e-6, None),
    ("4e-12meg", 4e-6, None),
]
LITERAL_CARD = "XM1 d g s b nfet_03v3 L={literal} W=15u\n"

COMMITTED_CENSUS = {
    ("nfet_03v3", 5e-07, 2e-06): 6, ("nfet_03v3", 5e-07, 6e-06): 2,
    ("nfet_03v3", 5e-07, 8e-06): 2, ("nfet_03v3", 5e-07, 1.6e-05): 1,
    ("nfet_03v3", 2e-06, 3e-05): 2, ("nfet_03v3", 4e-06, 5e-06): 1,
    ("nfet_03v3", 4e-06, 1e-05): 1,
    ("pfet_03v3", 5e-07, 2e-06): 2, ("pfet_03v3", 5e-07, 4e-06): 2,
    ("pfet_03v3", 5e-07, 5e-06): 2, ("pfet_03v3", 5e-07, 6e-06): 2,
    ("pfet_03v3", 5e-07, 1e-05): 4,
    ("ppolyf_u_1k", 0.00012, 1e-06): 2,
}
COMMITTED_NETLISTS = {
    "schematic": REPO / "design" / "comparator.spice",
    "flat extraction": REPO / "layout/pex/artifacts/preamp-noise/comparator.dut-layout.cir",
    "mismatch variant": REPO / ("sim/comparator-offset-tran-extracted-feasibility/"
                                "campaign/20261011/extract/comparator.dut-layout-mm.spice"),
}


class TwoGeometryCallersTests(_TempReference):
    def test_literal_table_feeds_both_callers(self):
        for literal, length_m, length_um in LITERAL_TABLE:
            with self.subTest(literal=literal):
                text = LITERAL_CARD.format(literal=literal)
                self.assertEqual(ef.device_multiset(text),
                                 {("nfet_03v3", length_m, 15e-6): 1})
                self.use_reference(text)
                if length_um is None:
                    with self.assertRaises(ValueError) as cm:
                        run_lvs.reference_device_geometry()
                    self.assertIn("unsupported unit suffix", str(cm.exception))
                else:
                    self.assertEqual(run_lvs.reference_device_geometry(),
                                     collections.Counter({("nfet", length_um, 15.0): 1}))

    def test_feasibility_refuses_folded_or_multiplied_cards(self):
        for extra in ("m=2", "nf=2", "m=3", "nf=1.5", "m='2'"):
            with self.subTest(extra=extra):
                with self.assertRaises(ef.Refusal) as cm:
                    ef.device_multiset(f"XM1 d g s b nfet_03v3 L=2u W=15u {extra}\n")
                self.assertEqual(cm.exception.code, "DEVICE_GEOMETRY_UNPARSED")
                self.assertIn(extra.split("=")[0] + "=", cm.exception.msg)

    def test_feasibility_unit_multiplicity_counts_once(self):
        for extra in ("", " m=1", " nf=1", " nf=1 m=1.0", " m='1'"):
            with self.subTest(extra=extra):
                self.assertEqual(
                    ef.device_multiset(f"XM1 d g s b nfet_03v3 L=2u W=15u{extra}\n"),
                    {("nfet_03v3", 2e-6, 15e-6): 1})

    def test_feasibility_refuses_undeclared_unmapped_x_call(self):
        for card in ("XQ a b vss mystery_dev L=1u W=1u\n",
                     "XQ a b vss mystery_dev\n",
                     "M1 d g s b nfet L=0.18u W=1u\n"):
            with self.subTest(card=card):
                with self.assertRaises(ef.Refusal) as cm:
                    ef.device_multiset(card)
                self.assertEqual(cm.exception.code, "DEVICE_GEOMETRY_UNPARSED")
                self.assertIn("XQ" if card[0] == "X" else "M1", cm.exception.msg)

    def test_feasibility_refuses_unparsable_literal(self):
        with self.assertRaises(ef.Refusal) as cm:
            ef.device_multiset("XM1 d g s b nfet_03v3 L='W/nf * 0.18u' W=15u\n")
        self.assertEqual(cm.exception.code, "DEVICE_GEOMETRY_UNPARSED")
        self.assertIn("XM1", cm.exception.msg)

    def test_feasibility_skips_a_declared_hierarchy_call(self):
        text = (".subckt leaf a b vdd vss\n"
                "XM1 a b vss vss nfet_03v3 L=2u W=30u nf=1\n.ends\n"
                ".subckt top a b vdd vss\nXA a b vdd vss LEAF\n.ends\n")
        self.assertEqual(ef.device_multiset(text), {("nfet_03v3", 2e-6, 3e-5): 1})

    def test_feasibility_counts_extracted_m_and_schematic_x_cards(self):
        text = ("* flat extraction cards, continued\n"
                "M$1 d g s b nfet_03v3 L=0.5U W=2U AS=1P AD=1P PS=5U\n"
                "+ PD=5U\n"
                "M$2 d g s b pfet_03v3 L=1U W=10U AS=1P AD=1P PS=5U PD=5U\n"
                "X$3 a b vss ppolyf_u_1k r_length=120U r_width=1U m=1\n"
                "XM4 d g s b nfet_03v3 L=2u W=30u nf=1 ad='W/nf * 0.18u'\n"
                "+ as='W/nf * 0.18u' m=1\n")
        self.assertEqual(ef.device_multiset(text), {
            ("nfet_03v3", 5e-7, 2e-6): 1, ("pfet_03v3", 1e-6, 1e-5): 1,
            ("ppolyf_u_1k", 0.00012, 1e-6): 1, ("nfet_03v3", 2e-6, 3e-5): 1})

    def test_lvs_ignores_extracted_m_cards(self):
        self.use_reference("M1 d g s b nfet L=0.18u W=1u\nXM2 d g s b nfet_03v3 L=2u W=30u\n")
        self.assertEqual(run_lvs.reference_device_geometry(),
                         collections.Counter({("nfet", 2.0, 30.0): 1}))

    def test_committed_netlists_keep_their_census(self):
        for label, path in COMMITTED_NETLISTS.items():
            with self.subTest(netlist=label):
                got = ef.device_multiset(path.read_text())
                self.assertEqual(got, COMMITTED_CENSUS)
                self.assertEqual(sum(got.values()), 29)
                self.assertEqual(got[("ppolyf_u_1k", 0.00012, 1e-06)], 2)
        self.assertEqual(run_lvs.reference_device_geometry(), collections.Counter({
            ("nfet", 0.5, 2.0): 6, ("nfet", 0.5, 6.0): 2, ("nfet", 0.5, 8.0): 2,
            ("nfet", 0.5, 16.0): 1, ("nfet", 2.0, 30.0): 2, ("nfet", 4.0, 5.0): 1,
            ("nfet", 4.0, 10.0): 1, ("pfet", 0.5, 2.0): 2, ("pfet", 0.5, 4.0): 2,
            ("pfet", 0.5, 5.0): 2, ("pfet", 0.5, 6.0): 2, ("pfet", 0.5, 10.0): 4,
            ("ppolyf_u_1k", 120.0, 1.0): 2}))


class ReviewRegressionTests(unittest.TestCase):
    """#495 review: comments, bare MOS cards, suffix prefixes, quoted headers."""

    def census(self, text, prefixes="X"):
        return run_lvs.netlist_device_geometry(
            text, parse=run_lvs._parse_m, prefixes=prefixes, source="")

    def test_trailing_comment_cannot_hide_multiplicity(self):
        for tail in ("m=2 ; previous m=1", "nf=2 $ nf=1", "m=2 ;nf=1"):
            with self.subTest(tail=tail):
                with self.assertRaises(ValueError):
                    self.census(f"XM1 d g s b nfet_03v3 L=4u W=15u {tail}")

    def test_mismatch_check_refuses_multiplicity_across_comments(self):
        schematic = "X$1 d g s b nfet_03v3 L=4u W=15u"
        pdk = ".subckt nfet_03v3 d g s b\n* agauss sw_stat_mismatch\n.ends\n"
        for param in ("m", "nf"):
            for tail in (f" {param}=2 // old {param}=1",
                         f"\n$ device settings\n+ {param}=2",
                         f"\n  $ device settings\n  + {param}=2"):
                with self.subTest(tail=tail):
                    with self.assertRaises(ef.Refusal) as cm:
                        ef.check_device_mismatch_support(schematic + tail, schematic, pdk)
                    self.assertEqual(cm.exception.code, "DEVICE_GEOMETRY_UNPARSED")
                    self.assertIn(f"X$1: {param}=2", cm.exception.msg)

    def test_quoted_comment_markers_do_not_hide_multiplicity(self):
        with self.assertRaises(ef.Refusal) as cm:
            ef.device_multiset("X$1 d g s b nfet_03v3 L=4u W=15u note='// ; $' m=2")
        self.assertEqual(cm.exception.code, "DEVICE_GEOMETRY_UNPARSED")
        self.assertIn("X$1: m=2", cm.exception.msg)

    def test_parameter_marker_on_x_calls(self):
        mapped = "XM1 d 0 0 0 nfet_03v3 params: L=4u W=15u"
        self.assertEqual(ef.device_multiset(mapped), {("nfet_03v3", 4e-6, 15e-6): 1})
        hierarchy = ".subckt leaf d s\n.ends\nXA d 0 LEAF PaRaMs: gain=2"
        self.assertEqual(ef.device_multiset(hierarchy), {})
        with self.assertRaises(ef.Refusal) as cm:
            ef.device_multiset("XA d 0 unknown params: gain=2")
        self.assertEqual(cm.exception.code, "DEVICE_GEOMETRY_UNPARSED")
        self.assertIn("unknown", cm.exception.msg)

    def test_comment_stripped_and_dollar_name_kept(self):
        got = self.census("XM$1 d g s b nfet_03v3 L=4u W=15u ; m=2")
        self.assertEqual(len(got), 1)

    def test_bare_mos_survives_local_subckt_and_off_flag(self):
        decl = ".subckt nfet_03v3 a b c d\n.ends\n"
        self.assertEqual(len(self.census(
            decl + "M1 d g s b nfet_03v3 L=4u W=15u", "MX")), 1)
        self.assertEqual(len(self.census(
            "M1 d g s b nfet_03v3 OFF L=4u W=15u", "MX")), 1)
        self.assertEqual(self.census(
            decl + "XA d g s b nfet_03v3 L=4u W=15u", "X"), [])

    def test_feasibility_only_prefixes_rejected_with_units(self):
        for text in ["4000000000fm", "4e-9km", "4fmeter", "4kmeters"]:
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    run_lvs._parse_m(text, where="t", param="L")
        self.assertEqual(run_lvs._parse_m("4k", where="t", param="L"), 4000.0)
        self.assertEqual(run_lvs._parse_m("4meg", where="t", param="L"), 4e6)

    def test_quoted_header_default_adds_no_pins(self):
        hdr = ".SUBCKT COMPARATOR " + " ".join(PINS) + " gain='2 * 1.65'\n"
        self.assertEqual(
            run_lvs.declared_subckts(hdr)["comparator"], tuple(PINS))


if __name__ == "__main__":
    unittest.main()
