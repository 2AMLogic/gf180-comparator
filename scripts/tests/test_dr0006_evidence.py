"""Check DR-0006's reset and clock claims against the cited evidence."""

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DECISION = ROOT / "spec/decision-records/DR-0006-average-power-operating-condition.md"
BENCH = ROOT / "sim/comparator-avg-power"


class DR0006Evidence(unittest.TestCase):
    def setUp(self):
        self.decision = DECISION.read_text(encoding="utf-8")
        self.ceremony = " ".join(
            self.decision.split("## Ratification ceremony status", 1)[1].split()
        )

    def read_linked_record(self, label):
        link = re.search(rf"^\[{re.escape(label)}\]: (\S+\.md)$", self.decision, re.M)
        self.assertIsNotNone(link, f"Missing DR-0006 record link for {label}")
        report = DECISION.parent / link[1]
        self.assertTrue(report.is_file(), f"Missing report {report}")
        return json.loads(report.with_suffix(".json").read_text(encoding="utf-8"))

    def test_schematic_readout_is_a_proxy_and_functional_reset_is_separate(self):
        record = self.read_linked_record("schematic bring-up")
        self.assertEqual(record["context"]["dut_provenance"], "schematic")
        corners = [point["corner_id"] for point in record["points"]]
        self.assertEqual(corners, ["tt_27c_3.30v"])
        margin = record["points"][0]["measurements"]["reset_margin_ns"]
        self.assertIn(f"{margin:.3f} ns supply-current settling proxy", self.ceremony)
        self.assertIn(
            "functional reset check of 16 correct decisions on alternating inputs",
            self.ceremony,
        )
        self.assertNotRegex(
            " ".join(self.decision.split()), r"direct (?:fleet-path )?reset[- ]margin"
        )

    def test_extracted_proxy_retains_its_dirty_tree_provenance(self):
        record = self.read_linked_record("local extracted run")
        self.assertEqual(record["context"]["dut_provenance"], "extracted")
        self.assertTrue(record["context"]["dirty"])
        self.assertEqual(len(record["points"]), 5)
        margins = [point["measurements"]["reset_margin_ns"] for point in record["points"]]
        decision = " ".join(self.decision.split())
        self.assertIn(f"{min(margins):.3f}–{max(margins):.3f} ns", decision)
        self.assertIn("dirty working tree limits the run to exploratory evidence", decision)

    def test_source_charge_reporting_matches_bench(self):
        bench = json.loads((BENCH / "testbench/tb.json").read_text(encoding="utf-8"))
        self.assertEqual(bench["measure"]["q_clk_pc"], "-q_clk*1e12")
        section = self.decision.split("### Accounting boundary", 1)[1].split("###", 1)[0]
        boundary = " ".join(section.split())
        self.assertIn("no input-source or common-mode charge", boundary)
        self.assertNotIn("Not counted, reported separately", boundary)
        readme = (BENCH / "README.md").read_text(encoding="utf-8")
        self.assertIn("Only signed clock-pin charge (`q_clk_pc`)", readme)
        self.assertIn("signed clock-pin charge (`q_clk_pc`)", boundary)

    def test_completed_campaigns_are_unscored(self):
        consequences = self.decision.split("## Consequences", 1)[1].split("## ", 1)[0]
        self.assertIn("completed both 45-corner campaigns at 16 MHz", " ".join(consequences.split()))
        self.assertIn("Scoring awaits ratification", self.decision)
        records = re.findall(r"`sim/comparator-avg-power/records/([\w-]+)`", self.decision)
        self.assertEqual(len(records), 2)
        for name in records:
            with self.subTest(record=name):
                record = json.loads((BENCH / "records" / f"{name}.json").read_text())
                self.assertFalse(record["scored"])
                self.assertEqual(len(record["derived"]), 45)
                for point in record["derived"].values():
                    self.assertIsInstance(point["q_clk_pc"], (int, float))

    def test_driver_cost_requires_driver_rail_power(self):
        boundary = BENCH / "clock-charge-boundary.md"
        for path in (DECISION, boundary):
            with self.subTest(file=path.name):
                text = " ".join(path.read_text(encoding="utf-8").split())
                self.assertIn("integrate its rail power over whole cycles", text)
                self.assertNotIn("specified driver or the", text)

    def test_alternative_includes_driver_rail_energy_not_pin_charge(self):
        alternatives = self.decision.split("## Alternatives considered", 1)[1]
        text = " ".join(alternatives.split("## Consequences", 1)[0].split())
        self.assertIn("whole-cycle rail energy of a specified driver", text)
        self.assertIn("Signed clock-pin charge does not measure this cost", text)
        self.assertNotIn("Include the clock-source charge", text)


if __name__ == "__main__":
    unittest.main()
