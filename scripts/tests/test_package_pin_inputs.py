"""Check the package-pin guide's published comparisons against its cited records."""
import json
import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
GUIDE = (ROOT / "sim/package-pin-inputs.md").read_text()
LEDGER = (ROOT / "spec/evidence-ledger.md").read_text()
REFERENCES = dict(re.findall(r"^\[([^\]]+)\]: (\S+)$", GUIDE, re.MULTILINE))


def record(reference):
    path = ROOT / "sim" / REFERENCES[reference]
    return json.loads(path.with_suffix(".json").read_text())


class PackagePinInputs(unittest.TestCase):
    def test_published_schematic_spreads_use_complete_populations(self):
        rows = re.findall(r"^\| ([^|]+) \| schematic \| ([^|]+) \|", GUIDE, re.MULTILINE)
        self.assertTrue(rows, "missing schematic common-mode rows")
        for voltage, spread in rows:
            if "mV" not in spread:
                continue
            with self.subTest(voltage=voltage):
                link = re.match(r"\[([^\]]+)\]\[([^\]]+)\]", spread)
                self.assertIsNotNone(link, "a numerical spread needs a record")
                twin = record(link[2])
                self.assertTrue(twin["complete"])
                corners = twin["derived"].values()
                self.assertEqual(len(corners), 45)
                self.assertTrue(all(row["n_samples"] == 200 for row in corners))
                values = [row["vos_3sig_total_cons_mv"] for row in corners]
                self.assertEqual(link[1], f"{min(values):.3f} to {max(values):.3f} mV")

    def test_opening_compares_trip_probes_at_matching_corners(self):
        old = record("rl165n")["dut_vos_referral"]["vos_by_corner"]
        new = record("xk10s")["dut_vos_referral"]["vos_by_corner"]
        self.assertEqual(old.keys(), new.keys())
        delta_mv = {corner: 1000 * abs(new[corner] - old[corner]) for corner in old}
        worst = max(delta_mv, key=delta_mv.get)
        opening = " ".join(GUIDE.split("## Usable input common mode")[0].split())
        self.assertIn(f"{len(old)} paired corners", opening)
        self.assertIn(f"{delta_mv[worst]:.6f} mV at `{worst}`", opening)

    def test_extracted_100ff_peak_range_covers_both_inputs(self):
        corners = record("xk10s")["derived"].values()
        peaks = [row[f"pk_{pin}_100f_mv"] for row in corners for pin in ("p", "n")]
        expected = f"{min(peaks):.1f} to {max(peaks):.1f} mV"
        row = next(line for line in GUIDE.splitlines() if line.startswith("| extracted | 100 fF |"))
        self.assertEqual(row.split("|")[5].strip(), expected)
        self.assertIn(f"{expected} per input", " ".join(LEDGER.split()))

    def test_lower_edge_point_fails_the_spread_test_where_the_guide_says(self):
        twin = record("o07")
        self.assertTrue(twin["complete"])
        self.assertEqual(len(twin["derived"]), 45)
        over = {corner: row["vos_3sig_tran_mv"] for corner, row in twin["derived"].items()
                if row["vos_3sig_total_cons_mv"] > 15}
        self.assertEqual(len(over), 6)
        self.assertTrue(all(value > 15 for value in over.values()))
        guide = " ".join(GUIDE.split())
        self.assertIn("at [0.7 V][o07], 6 of 45 corners are over 15 mV", guide)
        row = next(line for line in GUIDE.splitlines() if line.startswith("| 0.7 V | schematic |"))
        self.assertIn("**over 15 mV at 6/45 corners**", row)
        bullet = guide[guide.index("- **0.7 V fails the spread test**"):]
        for corner in over:
            self.assertIn(f"`{corner.rsplit('_', 1)[0]}`", bullet[:1200])

    def test_upper_edge_point_counts_match_its_stored_evidence(self):
        summary = (ROOT / "sim" / REFERENCES["ov03"]).read_text()
        rows = [line for line in summary.splitlines() if line.startswith("| `")]
        with_sigma = [line for line in rows if line.rstrip().endswith("| yes |") or line.rstrip().endswith("| no |")]
        self.assertEqual(len(with_sigma), 29)
        self.assertEqual(len([line for line in with_sigma if line.rstrip().endswith("| yes |")]), 2)
        self.assertIn("| `ss_-40c_2.97v` | 189 of 200 | no σ | no σ |", summary)
        guide = " ".join(GUIDE.split())
        self.assertIn("at [VDD − 0.3 V][ov03], 2 of the 29 corners that returned with a "
                      "complete population are over 15 mV, one corner has no σ and 15 did not run", guide)

    def test_every_usable_point_passes_both_tests_in_its_records(self):
        guide = " ".join(GUIDE.split())
        self.assertIn("**The verified schematic range is 0.8 V to VDD − 0.4 V, and each edge is "
                      "bracketed to 0.1 V.**", guide)
        for spread_ref, timing_ref in (("o08", "rs08"), ("o165", "rs165"), ("ov04", "rsv04")):
            with self.subTest(point=spread_ref):
                spread, timing = record(spread_ref), record(timing_ref)
                self.assertTrue(spread["complete"] and timing["complete"])
                self.assertLessEqual(max(row["vos_3sig_total_cons_mv"] for row in spread["derived"].values()), 15)
                self.assertLessEqual(max(row["td_od1_ns"] for row in timing["derived"].values()), 62.5)
                decisions = timing.get("decision_correctness")
                if decisions is not None:
                    self.assertEqual(decisions["status"], "pass")
                else:  # a record from before issue #273 carries the decision reads only
                    for row in timing["derived"].values():
                        self.assertLessEqual(max(row["dout_od50_first"], row["dout_od1_first"]), 0.1)
                        self.assertGreaterEqual(min(row["dout_od50_end"], row["dout_od1_end"]), 0.9)

    def test_extracted_08v_probe_range_matches_its_stored_evidence(self):
        summary = (ROOT / "sim" / REFERENCES["p08"]).read_text()
        trips = [float(x.replace("−", "-")) for x in
                 re.findall(r"\| `[^`]+` \| [0-9.]+ \| [0-9.]+ \| (−[0-9.]+) \| pass \|", summary)]
        no_flip = re.findall(r"\| `([^`]+)` \| [0-9.]+ \|  \|  \| error \|", summary)
        self.assertEqual((len(trips), len(no_flip)), (21, 9))
        expected = f"−{max(abs(x) for x in trips):.3f} to −{min(abs(x) for x in trips):.3f} mV"
        row = next(line for line in GUIDE.splitlines() if line.startswith("| 0.8 V | extracted |"))
        self.assertIn(f"[{expected}][p08] at the 21 of 30 probed corners", row)


if __name__ == "__main__":
    unittest.main()
