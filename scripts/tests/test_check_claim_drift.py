#!/usr/bin/env python3
"""PDK-free fixture tests for scripts/check_claim_drift.py (#245). Builds temp
trees; never touches the real docs or records.

    python3 scripts/tests/test_check_claim_drift.py
"""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))
import check_claim_drift as CCD  # noqa: E402

B = "comparator-demo"
OLD, NEW = "20260101-000000-aaaaaaa", "20260201-000000-bbbbbbb"
DUT = {"dut_id": "d1", "dut_netlist_sha256": "ab",
       "dut_params": {"dut_vcm": 1.65}}
SUPPLIES = ("2.97", "3.30", "3.63")
GRID = tuple(f"tt_27c_{rail}v" for rail in SUPPLIES)


def operating_point(vcm, by_supply, scale=5.0):
    op = {"vcm": vcm, "dut_vcm_v": by_supply, "binding_dut_vcm_v": 1.65}
    if scale != 1.0:
        op["stair_scale"] = scale
    return op


def rec(root, rid, peak, dut=DUT, md=True, op=None, grid=None):
    d = Path(root) / "sim" / B / "records"
    d.mkdir(parents=True, exist_ok=True)
    derived = {"tt": {"m": peak}, "ff": {"m": peak + 1.0}}
    if grid is not None:
        derived = {corner: {"m": peak} for corner in grid}
    twin = {"dut": dut, "derived": derived}
    if op is not None:
        twin["operating_point"] = op
    (d / f"{rid}.json").write_text(json.dumps(twin))
    if md:
        (d / f"{rid}.md").write_text("# record\n")


def build(root, readme=None, cited=OLD, newer=None, newer_dut=DUT,
          literal="3.146 mV worst ff", registry=None, md=True,
          cited_op=None, newer_op=None, cited_grid=None, newer_grid=None):
    root = Path(root)
    rec(root, OLD, 2.146, md=md, op=cited_op, grid=cited_grid)
    if newer:
        rec(root, newer, 9.0, dut=newer_dut, op=newer_op, grid=newer_grid)
    cite = f"sim/{B}/records/{cited}.md"
    (root / "README.md").write_text(
        readme if readme is not None else f"Result 3.146 mV worst ff ({cite}).\n")
    (root / "spec").mkdir()
    (root / "spec" / "evidence-ledger.md").write_text("ledger\n")
    (root / "spec" / "consumers.md").write_text("consumers\n")
    claim = {"id": "c1", "doc": "README.md", "literal": literal,
             "record": f"sim/{B}/records/{OLD}.json",
             "pointer": "/derived/*/m", "agg": "max", "decimals": 3,
             "corner": "ff"}
    (root / "spec" / "claim-registry.json").write_text(json.dumps(
        registry if registry is not None else {"claims": [claim]}))


def run(root):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = CCD.main(root)
    return rc, buf.getvalue()


class ClaimDrift(unittest.TestCase):
    def tree(self, **kw):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        build(t.name, **kw)
        return t.name

    def test_passes(self):
        rc, out = run(self.tree(literal="3.146 mV worst ff"))
        self.assertEqual(rc, 0, out)

    def test_missing_record_fails(self):
        rc, out = run(self.tree(cited="20250101-000000-ccccccc"))
        self.assertEqual(rc, 1)
        self.assertIn("missing or untracked", out)

    def test_missing_twin_fails(self):
        rc, out = run(self.tree(md=False))
        self.assertEqual(rc, 1)
        self.assertIn("missing or untracked", out)

    def test_stale_unlabelled_fails_and_names_newer(self):
        rc, out = run(self.tree(newer=NEW))
        self.assertEqual(rc, 1)
        self.assertIn(NEW, out)
        self.assertIn("without a historical marker", out)

    def test_stale_labelled_passes(self):
        rc, out = run(self.tree(
            newer=NEW, readme=f"Earlier run: 3.146 mV worst ff "
            f"(sim/{B}/records/{OLD}.md).\n"))
        self.assertEqual(rc, 0, out)

    def test_other_dut_is_not_a_successor(self):
        rc, out = run(self.tree(newer=NEW, newer_dut={"dut_id": "d2",
                                                       "dut_netlist_sha256": "cd"}))
        self.assertEqual(rc, 0, out)

    def test_other_operating_point_is_not_a_successor(self):
        low = operating_point("0.8", dict.fromkeys(SUPPLIES, 0.8))
        lower = operating_point("0.7", dict.fromkeys(SUPPLIES, 0.7))
        for cited_op, newer_op in ((None, low),
                                   (None, {"stair_scale": 5.0}),
                                   (low, lower),
                                   ({"stair_scale": 5.0}, {"stair_scale": 20.0})):
            rc, out = run(self.tree(newer=NEW, cited_op=cited_op,
                                    newer_op=newer_op))
            self.assertEqual(rc, 0, (cited_op, newer_op, out))

    def test_same_declared_operating_point_is_a_successor(self):
        low = operating_point("0.8", dict.fromkeys(SUPPLIES, 0.8))
        for op in (None, low, {"stair_scale": 5.0}):
            rc, out = run(self.tree(newer=NEW, cited_op=op, newer_op=op))
            self.assertEqual(rc, 1, (op, out))
            self.assertIn(NEW, out)

    def test_equivalent_vcm_spelling_is_a_successor(self):
        voltages = dict.fromkeys(SUPPLIES, 0.7)
        rc, out = run(self.tree(newer=NEW, registry={"claims": []},
                                cited_op=operating_point("0.7", voltages, 20.0),
                                newer_op=operating_point("0.70", voltages, 20.0),
                                cited_grid=GRID, newer_grid=GRID))
        self.assertEqual(rc, 1, out)
        self.assertIn(NEW, out)

    def test_expanded_grid_can_supersede_cited_run(self):
        nominal_rail = ("tt_27c_3.30v",)
        one_rail = operating_point("0.8", {"3.30": 0.8})
        full = operating_point("0.8", dict.fromkeys(SUPPLIES, 0.8))
        different_vcm = operating_point("vdd-0.4", dict(zip(SUPPLIES, (2.57, 2.9, 3.23))))
        cases = ((nominal_rail, one_rail, GRID, full, 1),
                 (GRID, full, nominal_rail, one_rail, 0),
                 (nominal_rail, one_rail, GRID, different_vcm, 0),
                 (nominal_rail, one_rail, ("ff_27c_3.30v",), one_rail, 0))
        for cited_grid, cited_op, newer_grid, newer_op, expected in cases:
            with self.subTest(cited=cited_grid, newer=newer_grid, newer_op=newer_op):
                rc, out = run(self.tree(newer=NEW, registry={"claims": []},
                                        cited_op=cited_op, newer_op=newer_op,
                                        cited_grid=cited_grid, newer_grid=newer_grid))
                self.assertEqual(rc, expected, out)
                if expected:
                    self.assertIn(NEW, out)

    def test_default_vcm_matches_explicit_voltage_at_cited_supply(self):
        across_rails = operating_point("vdd-1.65", dict(zip(SUPPLIES, (1.32, 1.65, 1.98))), 1.0)
        rc, out = run(self.tree(newer=NEW, registry={"claims": []},
                                newer_op=across_rails, cited_grid=("tt_27c_3.30v",),
                                newer_grid=GRID))
        self.assertEqual(rc, 1, out)
        self.assertIn(NEW, out)

    def test_numeric_mismatch_fails(self):
        rc, out = run(self.tree(readme=f"Result 3.147 mV worst ff "
                                 f"(sim/{B}/records/{OLD}.md).\n",
                                literal="3.147 mV worst ff"))
        self.assertEqual(rc, 1)
        self.assertIn("3.146", out)

    def _lit(self, literal):
        return run(self.tree(readme=f"Result {literal} (sim/{B}/records/{OLD}.md).\n",
                             literal=literal))

    def test_superstring_value_fails(self):
        rc, out = self._lit("13.146 mV worst ff")
        self.assertEqual(rc, 1)
        self.assertIn("c1", out)

    def test_sign_exponent_decimal_suffix_fail(self):
        for lit in ("-3.146 mV worst ff", "3.1465 mV worst ff",
                    "3.146e3 mV worst ff", "3.146E-3 mV worst ff",
                    "\u22123.146 mV worst ff"):
            self.assertEqual(self._lit(lit)[0], 1, lit)

    def test_range_and_unit_literals_pass(self):
        for lit in ("2.0\u20133.146 mV worst ff", "2.0-3.146 mV worst ff",
                    "(3.146 mV), worst ff", "worst ff 3.146."):
            rc, out = self._lit(lit)
            self.assertEqual(rc, 0, f"{lit}: {out}")

    def _set_decimals(self, literal, decimals):
        t = self.tree(readme=f"Result {literal} (sim/{B}/records/{OLD}.md).\n",
                      literal=literal)
        p = Path(t) / "spec" / "claim-registry.json"
        p.write_text(p.read_text().replace('"decimals": 3', decimals))
        return run(t)

    def test_exponent_on_the_left_fails(self):
        for lit in ("1e3 mV worst ff", "1E+3 mV worst ff", "2.5e-3 mV worst ff",
                    "3.e3 mV worst ff", "1.e3 mV worst ff", "1.E-3 mV worst ff"):
            rc, out = self._set_decimals(lit, '"decimals": 0')
            self.assertEqual(rc, 1, lit)
            self.assertIn("claim c1", out)

    def test_invalid_or_non_finite_decimals_fail(self):
        for d in ("3.9", "Infinity", "-Infinity", "NaN", "true", "null", "[3]"):
            rc, out = self._set_decimals("3 mV worst ff", f'"decimals": {d}')
            self.assertEqual(rc, 1, d)
            self.assertIn("claim c1", out)

    def test_bad_formatting_metadata_fails(self):
        for k, v in (("decimals", "x"), ("decimals", -1), ("scale", "x"),
                     ("scale", "inf")):
            t = self.tree()
            p = Path(t) / "spec" / "claim-registry.json"
            reg = json.loads(p.read_text())
            reg["claims"][0][k] = v
            p.write_text(json.dumps(reg))
            rc, out = run(t)
            self.assertEqual(rc, 1, (k, v))
            self.assertIn("claim c1", out)

    def test_non_finite_value_fails(self):
        t = self.tree()
        d = Path(t) / "sim" / B / "records" / f"{OLD}.json"
        d.write_text(d.read_text().replace("3.146", "Infinity"))
        rc, out = run(t)
        self.assertEqual(rc, 1)
        self.assertIn("claim c1", out)

    def test_wrong_corner_fails(self):
        t = self.tree()
        p = Path(t) / "spec" / "claim-registry.json"
        reg = json.loads(p.read_text())
        reg["claims"][0]["corner"] = "tt"
        p.write_text(json.dumps(reg))
        rc, out = run(t)
        self.assertEqual(rc, 1)

    def test_literal_absent_fails(self):
        rc, out = run(self.tree(literal="not in the doc"))
        self.assertEqual(rc, 1)
        self.assertIn("not found", out)

    def test_bad_registry_fails_closed(self):
        rc, _ = run(self.tree(registry={"claims": [{"id": "x"}]}))
        self.assertEqual(rc, 1)
        rc, _ = run(self.tree(registry={}))
        self.assertEqual(rc, 1)

    def test_waiver_and_unused_waiver(self):
        w = {"doc": "README.md", "cited": OLD, "newer": [NEW], "issue": "#1"}
        reg = {"claims": [], "known_drift": [w]}
        rc, out = run(self.tree(newer=NEW, registry=reg))
        self.assertEqual(rc, 0, out)
        rc, out = run(self.tree(registry=reg))  # no newer record: unused
        self.assertEqual(rc, 1)
        self.assertIn("unused known_drift", out)

    def test_waiver_for_other_operating_point_is_unused(self):
        w = {"doc": "README.md", "cited": OLD, "newer": [NEW], "issue": "#1"}
        reg = {"claims": [], "known_drift": [w]}
        low = operating_point("0.8", dict.fromkeys(SUPPLIES, 0.8))
        rc, out = run(self.tree(newer=NEW, newer_op=low, registry=reg))
        self.assertEqual(rc, 1)
        self.assertIn("unused known_drift", out)

    def test_real_tree_passes(self):
        rc, out = run(REPO)
        self.assertEqual(rc, 0, out)


RPT = "measurements/characterization-report.md"


class ReportClaims(unittest.TestCase):
    """#293: the characterization report is a registry-only claim doc."""

    def tree(self, claim_over=None, text="| nominal 2.146 | range 2.146\u20133.146 | 1/2 within | 3.146 `ff` |\n"):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        build(t.name)
        root = Path(t.name)
        (root / "measurements").mkdir()
        (root / RPT).write_text(text)
        rp = f"sim/{B}/records/{OLD}.json"
        base = {"doc": RPT, "scope": "scored", "record": rp, "decimals": 3}
        claims = [
            dict(base, id="r-nom", literal="nominal 2.146", pointer="/derived/tt/m"),
            dict(base, id="r-max", literal="range 2.146\u20133.146 | 1/2", pointer="/derived/*/m",
                 agg="max"),
            dict(base, id="r-corner", literal="3.146 `ff`", pointer="/derived/*/m", agg="max", corner="ff"),
            dict(base, id="r-count", literal="1/2 within", pointer="/derived/*/m", agg="count_le",
                 threshold=2.5, decimals=0),
        ]
        if claim_over:
            claims = claim_over(claims) or claims
        (root / "spec" / "claim-registry.json").write_text(json.dumps({"claims": claims}))
        return root

    def test_valid_report_claims_pass(self):
        rc, out = run(self.tree())
        self.assertEqual(rc, 0, out)

    def test_each_mutation_names_the_claim(self):
        for old, new, cid in (("nominal 2.146", "nominal 2.147", "r-nom"),
                              ("3.146 | 1/2", "3.147 | 1/2", "r-max"),
                              ("`ff`", "`tt`", "r-corner"),
                              ("1/2 within", "2/2 within", "r-count")):
            text = "| nominal 2.146 | range 2.146\u20133.146 | 1/2 within | 3.146 `ff` |\n".replace(old, new)
            rc, out = run(self.tree(text=text))
            self.assertEqual(rc, 1, cid)
            self.assertIn(f"claim {cid}:", out)

    def test_count_must_match_record(self):
        def over(cs):
            cs[3]["threshold"] = 1.5  # record has 0 values <= 1.5? tt=2.146 -> 0/2
        rc, out = run(self.tree(claim_over=over))
        self.assertEqual(rc, 1)
        self.assertIn("claim r-count:", out)
        self.assertIn("0/2", out)

    def test_scope_required_and_validated(self):
        for scope in (None, "current"):
            def over(cs, scope=scope):
                if scope is None:
                    del cs[0]["scope"]
                else:
                    cs[0]["scope"] = scope
            rc, out = run(self.tree(claim_over=over))
            self.assertEqual(rc, 1)
            self.assertIn("claim r-nom:", out)
            self.assertIn("scope", out)

    def test_count_claims_need_threshold_and_zero_decimals(self):
        def over(cs):
            del cs[3]["threshold"]
        rc, out = run(self.tree(claim_over=over))
        self.assertEqual(rc, 1)
        self.assertIn("claim r-count:", out)

        def over2(cs):
            cs[3]["decimals"] = 1
        rc, out = run(self.tree(claim_over=over2))
        self.assertEqual(rc, 1)
        self.assertIn("decimals 0", out)

    def test_report_not_subject_to_citation_checks(self):
        text = (f"| nominal 2.146 | range 2.146\u20133.146 | 1/2 within | 3.146 `ff` | "
                f"sim/{B}/records/nonexistent.md |\n")
        rc, out = run(self.tree(text=text))
        self.assertEqual(rc, 0, out)

    def test_real_report_claims_registered_with_scopes(self):
        reg = json.loads((REPO / "spec" / "claim-registry.json").read_text())
        mine = [c for c in reg["claims"] if c["doc"] == RPT]
        self.assertGreater(len(mine), 30)
        self.assertEqual({c["scope"] for c in mine}, {"scored", "diagnostic", "historical"})


class CountThreshold(unittest.TestCase):
    """#454: resolve()/walk() carry the count threshold per call."""

    def test_interleaved_resolutions_keep_their_own_threshold(self):
        class Interleave(dict):
            def items(self):
                inner.append(CCD.resolve({"ff": 2}, "/*", "count_le", 3))
                return super().items()

        inner = []
        self.assertEqual(CCD.resolve({"tt": 2}, "/*", "count_le", 1), (0, 1))
        self.assertEqual(
            CCD.resolve(Interleave(tt=2), "/*", "count_le", 1), (0, 1))
        self.assertEqual(inner, [(1, 1)])

    def test_count_boundaries_and_totals(self):
        twin = {"tt": 2, "ff": 3, "ss": 4}
        self.assertEqual(CCD.resolve(twin, "/*", "count_le", 3), (2, 3))
        self.assertEqual(CCD.resolve(twin, "/*", "count_gt", 3), (1, 3))
        nested = {"tt": {"m": 1}, "ff": {}, "ss": {"m": 3}}
        self.assertEqual(CCD.resolve(nested, "/*/m", "count_le", 3), (2, 2))
        rows = [{"corner_id": "tt", "m": 2}, {"corner_id": "ff", "m": 3}]
        self.assertEqual(CCD.resolve(rows, "/*/m", "count_gt", 2), (1, 2))

    def test_count_threshold_must_be_numeric(self):
        for thr in (None, True, "2"):
            with self.assertRaises(KeyError):
                CCD.resolve({"tt": 2}, "/*", "count_le", thr)

    def test_positional_calls_and_threshold_forwarding(self):
        twin = {"corners": [{"corner_id": "tt", "out": {"a": 2, "b": 4}},
                            {"corner_id": "ff", "out": {"a": 1, "b": 5}}]}
        self.assertEqual(CCD.resolve(twin, "/corners/*/out/*", "max"),
                         (5, "ff"))
        self.assertEqual(CCD.walk(twin, ["corners", "*", "out", "*"], "max"),
                         (5, "ff"))
        self.assertEqual(CCD.resolve(twin, "/corners/corner_id=ff/out/*",
                                     "count_gt", 2), (1, 2))
        self.assertEqual(CCD.walk({"tt": 2, "ff": 3}, ["*"], "count_gt",
                                  threshold=2), (1, 2))


if __name__ == "__main__":
    unittest.main()
