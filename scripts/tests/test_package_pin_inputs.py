"""Check the package-pin guide's published comparisons against its cited records."""
import json
import re
import unittest
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
GUIDE = (ROOT / "sim/package-pin-inputs.md").read_text()
NOT_MEASURED = " ".join(GUIDE.partition("\n## Not measured\n")[2].partition("\n## ")[0].split())
LEDGER = (ROOT / "spec/evidence-ledger.md").read_text()
REFERENCES = dict(re.findall(r"^\[([^\]]+)\]: (\S+)$", GUIDE, re.MULTILINE))
SUPPLIES = ("2.97", "3.30", "3.63")
COMMON_MODES = {
    "0.7 V": dict.fromkeys(SUPPLIES, 0.7),
    "0.8 V": dict.fromkeys(SUPPLIES, 0.8),
    "1.65 V": dict.fromkeys(SUPPLIES, 1.65),
    "VDD − 0.4 V": {"2.97": 2.57, "3.30": 2.90, "3.63": 3.23},
    "VDD − 0.3 V": {"2.97": 2.67, "3.30": 3.00, "3.63": 3.33},
}


def corner_grid(supplies):
    return {
        f"{process}_{temp}c_{supply}v"
        for process in ("tt", "ss", "ff", "fs", "sf")
        for temp in (-40, 27, 125)
        for supply in supplies
    }


def table_rows(markdown, first_column):
    """Every table whose header starts with `| first_column |`, as lists of cells."""
    tables, current = [], None
    for line in markdown.splitlines():
        if line.startswith(f"| {first_column} |"):
            current = []
            tables.append(current)
            continue  # the header itself is not a row; the separator follows
        if line.startswith("|---"):
            continue
        if current is not None and line.startswith("|"):
            current.append([cell.strip() for cell in line.strip("|").split("|")])
        else:
            current = None
    return [table for table in tables if table]


def table_rows_first(markdown, first_column):
    """The first table whose header starts with `| first_column |`, as lists of cells."""
    return table_rows(markdown, first_column)[0]


def _3(value):
    """Three decimals, half up: the summaries carry four."""
    return str(Decimal(repr(value)).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP))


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
        rows = {row[0]: row for row in table_rows_first(GUIDE, "input common mode") if row[1] == "schematic"}
        self.assertEqual(rows.keys(), COMMON_MODES.keys())
        for voltage in ("0.7 V", "0.8 V", "1.65 V", "VDD − 0.4 V"):
            expected_vcm = COMMON_MODES[voltage]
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
        twin = record("ov03r")
        self.assertEqual(twin["operating_point"]["stair_scale"], 10)
        self.assertEqual((twin["complete"], twin["citable"]), (False, True))
        self.assertFalse(twin["reference"])
        # 44 of 45 corners carry a sigma, each on a complete population of 200 draws.
        self.assertEqual(set(corner_grid(SUPPLIES)) - set(twin["derived"]), {"ss_-40c_2.97v"})
        self.assertEqual(twin["dropped_points"], {"ss_-40c_2.97v": {
            "requested": 200, "usable": 189, "trip_below_range": 5, "trip_above_range": 6, "other": 0}})
        self.assertTrue(all(row["n_samples"] == 200 for row in twin["derived"].values()))
        failed = {corner for corner, row in twin["derived"].items() if row["vos_3sig_total_cons_mv"] > 15}
        self.assertEqual(failed, {"ss_-40c_3.30v", "ss_27c_2.97v"})
        complete = len(twin["derived"])
        guide = " ".join(GUIDE.split())
        self.assertIn(f"At [VDD − 0.3 V][ov03r], 0.1 V above VDD − 0.4 V, {len(failed)} of the {complete} "
                      "corners with a complete population exceed 15 mV. One corner, `ss_-40c_2.97v`, "
                      "has no σ: 11 of its 200 draws tripped outside the 10x staircase.", guide)
        row = next(line for line in GUIDE.splitlines() if line.startswith("| VDD − 0.3 V | schematic |"))
        self.assertIn(f"**over 15 mV at {len(failed)}/{complete} corners with a σ**", row)
        total = [v["vos_3sig_total_cons_mv"] for v in twin["derived"].values()]
        self.assertIn(f"[{min(total):.3f} to {max(total):.3f} mV][ov03r], worst `ss_-40c_3.30v`", row)
        # The 20x staircase gives the dropped corner a complete population.
        wide = table_rows_first((ROOT / "sim" / REFERENCES["ov03s20"]).read_text(), "corner-id")
        self.assertEqual(len(wide), 15)
        dropped = next(row for row in wide if row[0] == "`ss_-40c_2.97v`")
        self.assertEqual(dropped[1], "200")
        self.assertIn(f"[{float(dropped[2]):.3f} mV on the 20x][ov03s20]", row)
        # A record on the 10x staircase, so its spread verdict is the 10x one.
        self.assertIn("The VDD − 0.3 V spread verdict rests on the 10x record",
                      (ROOT / "sim" / REFERENCES["ov03s20"]).read_text())

    def test_upper_edge_point_decides_correctly_within_the_strobe_phase(self):
        twin = record("rsv03")
        self.assert_grid_and_common_mode(twin, COMMON_MODES["VDD − 0.3 V"])
        self.assertEqual(twin["decision_correctness"]["status"], "pass")
        self.assertTrue(all(row["td_od1_ns"] <= 62.5 for row in twin["derived"].values()))
        row = next(line for line in GUIDE.splitlines() if line.startswith("| VDD − 0.3 V | schematic |"))
        one = [v["td_od1_ns"] for v in twin["derived"].values()]
        fifty = [v["td_od50_ns"] for v in twin["derived"].values()]
        self.assertIn(f"[{min(one):.3f} to {max(one):.3f} ns][rsv03], worst `ss_125c_2.97v`; decisions correct at 45/45", row)
        self.assertIn(f"{min(fifty):.3f} to {max(fifty):.3f} ns; within 1.5 ns at 45/45", row)

    def forward_ladder(self, ref):
        """Per-corner forward-rung cells of an extracted campaign's stored summary."""
        rows = [row for table in table_rows((ROOT / "sim" / REFERENCES[ref]).read_text(), "corner-id")
                for row in table if len(row) == 9]
        self.assertTrue(rows, ref)
        return {row[0].strip("`"): row for row in rows}

    def assert_forward_ladder_claims(self, ref, voltage, corners):
        rows = self.forward_ladder(ref)
        self.assertCountEqual(rows, corners)
        delay = lambda cell: None if cell == "—" else float(cell)  # noqa: E731
        timed = lambda k: [delay(row[k]) for row in rows.values() if delay(row[k]) is not None]  # noqa: E731
        fifty, one = timed(2), timed(3)
        # every timed delay is inside the 62.5 ns high phase and the 35 ns window
        self.assertLessEqual(max(fifty + one), 35.0)
        self.assertEqual(len(fifty), len(rows))  # 50 mV resolves everywhere
        row = next(line for line in GUIDE.splitlines() if line.startswith(f"| {voltage} | extracted |"))
        # the summary carries 4 decimals; the guide's 3 come from the raw reports
        rng = lambda vals: f"{_3(min(vals))} to {_3(max(vals))}"  # noqa: E731
        self.assertIn(f"[{rng(one)} ns][{ref}]", row)
        self.assertIn(f"{rng(fifty)} ns; within 1.5 ns at {sum(1 for v in fifty if v <= 1.5)}/{len(rows)}", row)
        # a 1 mV decision that never rose is the one the guide calls wrong; the rest are correct
        self.assertIn(f"decisions correct at {len(one)}/{len(rows)}", row)
        # the supplemental reverse 0.1 mV rung resolves at three units at most: its failure
        # elsewhere is what keeps these reports from a record
        self.assertLessEqual(sum(1 for row in rows.values() if delay(row[8]) is not None), 3)
        return rows

    def test_extracted_probe_ranges_use_the_same_corners_at_both_common_modes(self):
        nominal = record("xk10s")["dut_vos_referral"]["vos_by_corner"]
        # the committed +-40 mV probes, kept as the record of what they could and could not see
        for ref, supplies, switched in (("p08", SUPPLIES[:2], 21), ("pxv04", ("3.63",), 15)):
            with self.subTest(probe=ref):
                summary = (ROOT / "sim" / REFERENCES[ref]).read_text()
                rows = table_rows_first(summary, "corner-id")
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
                # the guide still cites what the committed ramp saw, beside the complete probe
                self.assertIn(measured, " ".join(GUIDE.split()))
                self.assertIn(f"][{ref}]", " ".join(GUIDE.split()))
                paired = [1000 * nominal[corner] for corner in trips]
                baseline = f"{min(paired):.3f} to {max(paired):.3f} mV".replace("-", "−")
                self.assertIn(baseline, " ".join(summary.split()))
                if ref == "p08":
                    self.assertTrue(all(trip < 1000 * nominal[corner] for corner, trip in trips.items()))
        # the complete probes on the current netlist, one ramp per common mode
        for ref, voltage, missing in (("p08w", "0.8 V", set()), ("x165p", "1.65 V", set()),
                                      ("pxv04r", "VDD − 0.4 V", set())):
            with self.subTest(voltage=voltage):
                summary = (ROOT / "sim" / REFERENCES[ref]).read_text()
                trips = {}
                for name, supply, _t_flip, trip in (row for table in table_rows(summary, "corner-id") for row in table if len(row) == 4):
                    corner = name.strip("`")
                    self.assertTrue(corner.endswith(f"_{supply}v"))
                    trips[corner] = float(trip.replace("−", "-"))
                self.assertCountEqual(trips, corner_grid(SUPPLIES) - missing)
                measured = f"{min(trips.values()):.3f} to {max(trips.values()):.3f} mV".replace("-", "−")
                row = next(line for line in GUIDE.splitlines() if line.startswith(f"| {voltage} | extracted |"))
                self.assertIn(f"[{measured}][{ref}]", row)
                self.assertIn(f"{len(trips)} corners", row)
                paired = [1000 * nominal[corner] for corner in trips]
                self.assertIn(f"{min(paired):.3f} to {max(paired):.3f} mV".replace("-", "−"),
                              " ".join(summary.split()))
                if voltage != "1.65 V":  # at 1.65 V the probe and the 10 kohm record are the same measurement
                    self.assertLess(max(trips.values()), 0)
        # at 0.8 V every trip is further below zero than at 1.65 V, and the nine the +-40 mV
        # ramp missed all switch below where its search began
        wide = {name.strip("`"): float(trip.replace("−", "-")) for name, _s, _t, trip in
                (row for table in table_rows((ROOT / "sim" / REFERENCES["p08w"]).read_text(), "corner-id")
                 for row in table if len(row) == 4)}
        self.assertTrue(all(wide[corner] < 1000 * nominal[corner] for corner in wide))
        old = table_rows_first((ROOT / "sim" / REFERENCES["p08"]).read_text(), "corner-id")
        missed = [name.strip("`") for name, _s, t, _trip, status in old if status == "error"]
        missed_mv = [wide[corner] for corner in missed]
        self.assertLess(max(missed_mv), -32)  # the trip-point column is in mV
        unrun = wide.keys() - {row[0].strip("`") for row in old}
        self.assertEqual(unrun, corner_grid(("3.63",)))
        opening = " ".join(GUIDE.split("## Usable input common mode")[0].split())
        self.assertIn("**At every corner the 0.8 V trip point is further below zero than at 1.65 V.**", opening)
        self.assertIn(f"[±40 mV probe][p08] timed {len(old) - len(missed)} of the {len(old)} corners it ran", opening)
        bounds = f"{min(missed_mv):.1f} and {max(missed_mv):.1f} mV".replace("-", "−")
        self.assertIn(f"found the {len(missed)} missed crossings between {bounds}, "
                      "below the original search start of −32 mV", opening)
        self.assertIn(f"timed the {len(unrun)} previously unrun corners on the 3.63 V supply", opening)

    def test_extracted_forward_ladders_match_their_stored_summaries(self):
        grid = corner_grid(SUPPLIES)
        for ref, voltage in (("x165p", "1.65 V"), ("p08w", "0.8 V"), ("pxv04r", "VDD − 0.4 V")):
            with self.subTest(voltage=voltage):
                rows = self.assert_forward_ladder_claims(ref, voltage, grid)
        # the slowest corner and the one wrong 1 mV decision the guide names
        self.assertIn("worst `ss_125c_2.97v`", next(line for line in GUIDE.splitlines() if line.startswith("| 1.65 V | extracted |")))
        upper = self.forward_ladder("pxv04r")
        for corner, fifty in (("ss_-40c_2.97v", "2.0597"), ("ss_-40c_3.30v", "1.3541")):
            self.assertEqual(upper[corner][3], "—")  # 1 mV: no rising edge, already HIGH
            self.assertEqual(upper[corner][2], fifty)  # 50 mV still resolves
        self.assertIn("(`ss_-40c_2.97v` and `ss_-40c_3.30v` decide wrong at 1 mV)",
                      next(line for line in GUIDE.splitlines() if line.startswith("| VDD − 0.4 V | extracted |")))
        # the older netlist's record and the current forward ladder agree to within 39 ps at 1 mV
        older = {point["corner_id"]: point["measurements"] for point in record("rl165")["points"]}
        now = self.forward_ladder("x165p")
        worst_ps = max(abs(float(now[corner][3]) - older[corner]["td_od1_ns"]) * 1000 for corner in now)
        self.assertLess(worst_ps, 39)
        self.assertIn("agreeing with the older netlist's record above to within 39 ps per corner", " ".join(LEDGER.split()))
        # no extracted ladder on the current netlist is a record
        for ref in ("x165p", "p08w", "pxv04r"):
            self.assertIn("/probes/", REFERENCES[ref])

    def test_extracted_ladder_records_match_their_cited_summaries(self):
        """The three records minted from the archived reports (issue #556)."""
        for ref, voltage, points in (("x165r", "1.65 V", 45), ("x08r", "0.8 V", 40),
                                     ("xv04r", "VDD − 0.4 V", 41)):
            with self.subTest(voltage=voltage):
                self.assertIn("/records/", REFERENCES[ref])
                twin = record(ref)
                self.assertEqual(twin["dut"]["dut_provenance"], "extracted")
                self.assertEqual(len(twin["derived"]), points)
                self.assertEqual(twin["points"] if "points" in twin else points, points)
                row = next(line for line in GUIDE.splitlines() if line.startswith(f"| {voltage} | extracted |"))
                self.assertIn(f"[record][{ref}] at {points}/45", row)
                # the record's forward 1 mV and 50 mV delays are the probe summary's
                summary = self.forward_ladder({"x165r": "x165p", "x08r": "p08w", "xv04r": "pxv04r"}[ref])
                for corner, d in twin["derived"].items():
                    self.assertAlmostEqual(d["td_od1_ns"], float(summary[corner][3]), places=3)
                    self.assertAlmostEqual(d["td_od50_ns"], float(summary[corner][2]), places=3)
                # nothing inferred for the unreached supplemental rung
                rev = twin["supplemental_reverse_polarity"]["rungs"]
                r01 = next(r for r in rev if r["rung"] == "0.1 mV")
                self.assertEqual(r01["established"] + len(r01["unavailable"]), points)
                for corner in r01["unavailable"]:
                    for name in ("td_od01_rev_ns", "tau_rev_ps", "dtd_od01_rev_ps", "dtau_rev_ps"):
                        self.assertNotIn(name, twin["derived"][corner])
                self.assertLessEqual(r01["established"], 2)
        nominal = record("x165r")
        self.assertTrue(nominal["complete"] and nominal["reference"])
        self.assertEqual(nominal["decision_correctness"]["status"], "pass")
        self.assertIn("The extracted ladders are records", " ".join(GUIDE.split()))
        self.assertIn("An unreached supplemental rung does not void a unit whose forward rungs resolved",
                      " ".join(GUIDE.split()))
        # the two non-complete records are held to their failed units, not rescued
        for ref in ("x165r", "x08r", "xv04r"):
            twin = record(ref)
            text = (ROOT / "sim" / REFERENCES[ref]).read_text()
            command, = (line for line in text.splitlines() if line.startswith("python3 sim/tools/klt_record.py "))
            self.assertIn("--supplemental", command.split())
            self.assertIn(f'--from-report "$archive/sim/{twin["bench"]}/records/{twin["record_id"]}/corners"', command)
            self.assertIn(f'--regrade-of {twin["regrade"]["original_manifest"]}', command)
            self.assertIn(twin["regrade"]["original_bundle_name"], command.split("--regrade-bundle ")[1])
            self.assertIs(twin["scored"], False)
            self.assertNotIn("spec_row", twin)
            self.assertNotIn("within_target", twin)
        for ref, failed in (("x08r", {"ss_-40c_2.97v", "ss_27c_3.30v", "ss_125c_3.30v",
                                      "ss_-40c_3.63v", "ss_125c_3.63v"}),
                            ("xv04r", {"ss_-40c_2.97v", "ss_27c_2.97v", "ss_125c_2.97v",
                                       "ss_-40c_3.30v"})):
            twin = record(ref)
            self.assertFalse(twin["complete"] or twin["reference"])
            self.assertEqual(corner_grid(SUPPLIES) - set(twin["derived"]), failed)
            self.assertTrue(all(p.startswith(("main-v",)) and "FAILED_UNIT" in p for p in twin["problems"]))

    def test_not_measured_section_matches_the_records(self):
        """The guide's list of what no record covers (issue #556)."""
        def dut(twin):
            return twin.get("dut") or twin["context"]

        def common_mode(twin):
            binding = dict.fromkeys(SUPPLIES, dut(twin)["dut_params"]["dut_vcm"])
            applied = (twin.get("operating_point") or {}).get("dut_vcm_v", binding)
            # A follow-up can request just one supply of a rail-relative common mode.
            matches = [mode for mode, volts in COMMON_MODES.items() if applied.items() <= volts.items()]
            self.assertEqual(len(matches), 1, f"Expected one published common mode matching {applied}")
            return matches[0]

        measured = {}
        for bench in ("comparator-offset-tran", "comparator-regeneration", "comparator-kickback-10k"):
            paths = (ROOT / "sim" / bench / "records").glob("*.json")
            records = (json.loads(path.read_text()) for path in paths)
            measured[bench] = [twin for twin in records if dut(twin)["dut_provenance"] != "placeholder"]
        self.assertEqual({common_mode(twin) for records in measured.values() for twin in records}, COMMON_MODES.keys())
        for ref in ("o07", "ov03r"):
            self.assertTrue(any(row["vos_3sig_total_cons_mv"] > 15 for row in record(ref)["derived"].values()))

        delivered_sha = record("xk10s")["dut"]["dut_netlist_sha256"]
        covered = {}
        for twin in measured["comparator-regeneration"]:
            source = dut(twin)
            if source["dut_provenance"] == "extracted" and source["dut_netlist_sha256"] == delivered_sha:
                corners = covered.setdefault(common_mode(twin), set())
                if "derived" in twin:
                    corners.update(twin["derived"])
                else:  # Older harness records keep a status per point.
                    corners.update(p["corner_id"] for p in twin["points"] if p["status"] == "ok")
        grid = corner_grid(SUPPLIES)
        self.assertEqual(covered.keys(), {"1.65 V", "0.8 V", "VDD − 0.4 V"})
        self.assertEqual(covered["1.65 V"], grid)
        self.assertTrue(all(corners <= grid for corners in covered.values()))
        self.assertIn(f"Of the {len(grid)} corners, {len(grid - covered['0.8 V'])} at 0.8 V and "
                      f"{len(grid - covered['VDD − 0.4 V'])} at VDD − 0.4 V lack a ladder record.", NOT_MEASURED)

        self.assertTrue(all(dut(twin)["dut_provenance"] == "schematic" for twin in measured["comparator-offset-tran"]))
        self.assertCountEqual([common_mode(twin) for twin in measured["comparator-kickback-10k"]], ["1.65 V"] * 2)
        for phrase in (
            "No whole-comparator record exists between 0.8 V and 1.65 V, between 1.65 V and VDD − 0.4 V, "
            "below 0.7 V or above VDD − 0.3 V.",
            "The lowest tested point, 0.7 V, and the highest, VDD − 0.3 V, both fail the spread test.",
            "The delivered layout has ladder records at 1.65 V, 0.8 V and VDD − 0.4 V only.",
            "Both 10 kΩ records are at 1.65 V.",
        ):
            self.assertIn(phrase, NOT_MEASURED)

    def test_extracted_mismatch_campaigns_are_experimental(self):
        study = ROOT / "sim/comparator-offset-tran-extracted-feasibility"
        control = study / "probes/20261010-standard-adapter-negative-control/standard-adapter-check.json"
        self.assertEqual(json.loads(control.read_text())["code"], "ADAPTED_MOS_BYPASS_MISMATCH")
        for run in ("20261010", "20261011"):
            with self.subTest(run=run):
                summary = json.loads((study / "campaign" / run / "campaign-summary.json").read_text())
                self.assertTrue(summary["experimental"] and summary["complete"])
                self.assertFalse(summary["mints_record"])
                self.assertIsNone(summary["ratified_total_offset_verdict"])
                self.assertEqual({corner: row["n"] for corner, row in summary["points"].items()},
                                 dict.fromkeys(corner_grid(SUPPLIES), 200))
        self.assertIn("Two experimental Monte Carlo campaigns used a separate mismatch-capable netlist. "
                      "Each returned 200 valid draws at all 45 corners.", NOT_MEASURED)


if __name__ == "__main__":
    unittest.main()
