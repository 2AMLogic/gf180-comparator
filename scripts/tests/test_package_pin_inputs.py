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


if __name__ == "__main__":
    unittest.main()
