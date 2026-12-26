"""Check the package-pin guide's published comparisons against its cited records."""
import json
import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
GUIDE = (ROOT / "sim/package-pin-inputs.md").read_text()
LEDGER = (ROOT / "spec/evidence-ledger.md").read_text()
REFERENCES = dict(re.findall(r"^\[([^\]]+)\]: (\S+)$", GUIDE, re.MULTILINE))
SUPPLIES = ("2.97", "3.30", "3.63")


def corner_grid(supplies):
    return {
        f"{process}_{temp}c_{supply}v"
        for process in ("tt", "ss", "ff", "fs", "sf")
        for temp in (-40, 27, 125)
        for supply in supplies
    }


def table_rows(markdown, first_column):
    lines = iter(markdown.splitlines())
    next(line for line in lines if line.startswith(f"| {first_column} |"))
    next(lines)  # Markdown header separator
    for line in lines:
        if not line.startswith("|"):
            break
        yield [cell.strip() for cell in line.strip("|").split("|")]


def record(reference):
    path = ROOT / "sim" / REFERENCES[reference]
    return json.loads(path.with_suffix(".json").read_text())


class PackagePinInputs(unittest.TestCase):
    def assert_grid_and_common_mode(self, twin, expected_vcm):
        self.assertTrue(twin["complete"])
        self.assertEqual(twin["derived"].keys(), corner_grid(SUPPLIES))
        # Without a common-mode override the bench uses the binding at every supply.
        binding = twin["dut"]["dut_params"]["dut_vcm"]
        effective = twin.get("operating_point", {}).get("dut_vcm_v", dict.fromkeys(SUPPLIES, binding))
        self.assertEqual(effective, expected_vcm)

    def schematic_record(self, cell, expected_vcm, metric, unit):
        link = re.match(r"\[([^\]]+)\]\[([^\]]+)\]", cell)
        self.assertIsNotNone(link, f"missing measurement citation in {cell}")
        twin = record(link[2])
        self.assert_grid_and_common_mode(twin, expected_vcm)
        self.assertEqual(twin["dut"]["dut_provenance"], "schematic")
        values = [row[metric] for row in twin["derived"].values()]
        self.assertEqual(link[1], f"{min(values):.3f} to {max(values):.3f} {unit}")
        return twin

    def test_schematic_points_match_their_spread_and_timing_records(self):
        common_modes = {
            "0.7 V": dict.fromkeys(SUPPLIES, 0.7),
            "0.8 V": dict.fromkeys(SUPPLIES, 0.8),
            "1.65 V": dict.fromkeys(SUPPLIES, 1.65),
            "VDD − 0.4 V": {"2.97": 2.57, "3.30": 2.90, "3.63": 3.23},
        }
        rows = {row[0]: row for row in table_rows(GUIDE, "input common mode") if row[1] == "schematic"}
        self.assertEqual(rows.keys(), common_modes.keys() | {"VDD − 0.3 V"})
        for voltage, expected_vcm in common_modes.items():
            with self.subTest(voltage=voltage):
                spread = self.schematic_record(rows[voltage][2], expected_vcm, "vos_3sig_total_cons_mv", "mV")
                corners = spread["derived"].values()
                self.assertTrue(all(row["n_samples"] == 200 for row in corners))
                self.assertEqual(all(row["vos_3sig_total_cons_mv"] <= 15 for row in corners), voltage != "0.7 V")

                timing = self.schematic_record(rows[voltage][6], expected_vcm, "td_od1_ns", "ns")
                self.assertTrue(all(row["td_od1_ns"] <= 62.5 for row in timing["derived"].values()))
                decisions = timing.get("decision_correctness")
                if decisions is not None:
                    self.assertEqual(decisions["status"], "pass")
                else:  # A record from before issue #273 carries the decision reads only.
                    for row in timing["derived"].values():
                        self.assertLessEqual(max(row["dout_od50_first"], row["dout_od1_first"]), 0.1)
                        self.assertGreaterEqual(min(row["dout_od50_end"], row["dout_od1_end"]), 0.9)

    def test_nominal_staircase_control_and_extracted_timing_cover_the_nominal_grid(self):
        nominal = dict.fromkeys(SUPPLIES, 1.65)
        control = record("o165s5")
        self.assert_grid_and_common_mode(control, nominal)
        self.assertEqual(control["operating_point"]["stair_scale"], 5)
        timing = record("rl165")
        # This older harness record stores the fixed binding in context and one row per point.
        self.assertEqual(timing["context"]["dut_params"]["dut_vcm"], 1.65)
        self.assertEqual(timing["context"]["dut_provenance"], "extracted")
        self.assertCountEqual([point["corner_id"] for point in timing["points"]], corner_grid(SUPPLIES))
        self.assertTrue(all(point["status"] == "ok" for point in timing["points"]))

    def test_guide_and_ledger_name_the_three_verified_points(self):
        points = "at 0.8 V, 1.65 V and VDD − 0.4 V across all 45 corners"
        self.assertIn(f"**The schematic passes both tests {points}.**", " ".join(GUIDE.split()))
        self.assertIn(f"**The schematic passes the spread and timing tests {points} (issue #556).**",
                      " ".join(LEDGER.split()))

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
        self.assertEqual(twin["operating_point"]["stair_scale"], 20)
        over = {corner: row["vos_3sig_tran_mv"] for corner, row in twin["derived"].items()
                if row["vos_3sig_total_cons_mv"] > 15}
        self.assertEqual(set(over), {f"{process}_-40c_{supply}v" for process in ("ss", "sf") for supply in SUPPLIES})
        self.assertTrue(all(value > 15 for value in over.values()))
        guide = " ".join(GUIDE.split())
        self.assertIn("At [0.7 V][o07], 0.1 V below 0.8 V, 6 of 45 corners exceed 15 mV", guide)
        row = next(line for line in GUIDE.splitlines() if line.startswith("| 0.7 V | schematic |"))
        self.assertIn("**over 15 mV at 6/45 corners**", row)
        self.assertIn("The corners over 15 mV at 0.7 V are `ss_-40c` and `sf_-40c` at all three supplies", guide)

    def test_upper_edge_point_counts_match_its_stored_evidence(self):
        summary = (ROOT / "sim" / REFERENCES["ov03"]).read_text()
        rows = list(table_rows(summary, "corner-id"))
        self.assertCountEqual([row[0].strip("`") for row in rows], corner_grid(SUPPLIES[:2]))
        failed, incomplete = set(), set()
        for name, draws, total, simulated, _mean, _gain, _latch, flag in rows:
            corner = name.strip("`")
            with self.subTest(corner=corner):
                if draws == "200":
                    value = float(total)
                    self.assertGreaterEqual(value, 0)
                    over = value > 15
                    self.assertEqual(flag, "yes" if over else "no")
                    if over:
                        failed.add(corner)
                else:
                    incomplete.add(corner)
                    self.assertEqual((draws, total, simulated, flag),
                                     ("189 of 200", "no σ", "no σ", "not verified"))
        self.assertEqual(incomplete, {"ss_-40c_2.97v"})
        self.assertEqual(failed, {"ss_-40c_3.30v", "ss_27c_2.97v"})
        complete = len(rows) - len(incomplete)
        failure_ids = " and ".join(f"`{corner}`" for corner in sorted(failed))
        guide = " ".join(GUIDE.split())
        self.assertIn(f"At [VDD − 0.3 V][ov03], 0.1 V above VDD − 0.4 V, {len(failed)} of {complete} "
                      "corners with complete populations exceed 15 mV. One corner has no σ "
                      "and the other 15 did not run.", guide)
        row = next(line for line in GUIDE.splitlines() if line.startswith("| VDD − 0.3 V | schematic |"))
        self.assertIn(f"fails the spread test at {len(failed)} of the {complete} corners with a σ", row)
        self.assertIn(f"{complete} of the {len(rows)} returned corners have 200 draws each; "
                      f"{failure_ids} are over 15 mV.", guide)

    def test_extracted_probe_ranges_use_the_same_corners_at_both_common_modes(self):
        nominal = record("xk10s")["dut_vos_referral"]["vos_by_corner"]
        for ref, voltage, supplies, switched in (("p08", "0.8 V", SUPPLIES[:2], 21),
                                                 ("pxv04", "VDD − 0.4 V", ("3.63",), 15)):
            with self.subTest(voltage=voltage):
                summary = (ROOT / "sim" / REFERENCES[ref]).read_text()
                rows = list(table_rows(summary, "corner-id"))
                self.assertCountEqual([row[0].strip("`") for row in rows], corner_grid(supplies))
                trips = {}
                for name, supply, t_flip, trip, status in rows:
                    corner = name.strip("`")
                    self.assertTrue(corner.endswith(f"_{supply}v"))
                    if status == "pass":
                        trips[corner] = float(trip.replace("−", "-"))
                    else:
                        self.assertEqual((t_flip, trip, status), ("", "", "error"))
                self.assertEqual(len(trips), switched)
                measured = f"{min(trips.values()):.3f} to {max(trips.values()):.3f} mV".replace("-", "−")
                row = next(line for line in GUIDE.splitlines() if line.startswith(f"| {voltage} | extracted |"))
                coverage = (f"{switched} of {len(rows)} probed corners" if ref == "p08"
                            else f"{switched} corners of the 3.63 V supply")
                self.assertIn(f"[{measured}][{ref}] at the {coverage}", row)
                paired = [1000 * nominal[corner] for corner in trips]
                baseline = f"{min(paired):.3f} to {max(paired):.3f} mV".replace("-", "−")
                self.assertIn(baseline, " ".join(summary.split()))
                if ref == "p08":
                    self.assertTrue(all(trip < 1000 * nominal[corner] for corner, trip in trips.items()))


if __name__ == "__main__":
    unittest.main()
