"""The widened trip-point probe ramp (issue #556, `--probe-span`).

The committed ``tb_vosprobe.spice`` keeps its +-40 mV ramp; the STAGED copy
is widened at the deck's own slew so a point whose trip point sits outside
the committed ramp can still be referred. PDK-free: the extracted DUT is a
self-contained synthetic binding (the repo's real one is gitignored scratch).
"""

from __future__ import annotations

import json
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from harness import testbench as htb  # noqa: E402
from harness.tests.klt_record_fixtures import (  # noqa: E402
    ORIGIN, SIM, _bundle, _link_env, _prov, _sha, kr, mk)
import klt_qualify as kq  # noqa: E402

REGEN = "comparator-regeneration"
DECK = SIM / REGEN / "testbench" / "tb_vosprobe.spice"


def _refusal(fn, *args) -> str:
    try:
        fn(*args)
    except SystemExit as e:
        return str(e.code)
    return ""


def _binding(td: Path) -> str:
    """A synthetic extracted binding: the committed probe deck and manifest, a flat DUT."""
    dut = td / "dut.spice"
    dut.write_text(".subckt comparator_dut vinp vinn clk ibias dout doutb vdd vss\n"
                   "xflat vinp vinn clk ibias dout doutb vdd vss comparator_flat\n"
                   ".ends\n")
    binding = td / "binding.json"
    binding.write_text(json.dumps({
        "active": "test-extracted",
        "duts": {"test-extracted": {
            "netlist": str(dut), "id": "test-extracted", "provenance": "extracted",
            "params": {"dut_ib": 1e-05, "dut_vcm": 1.65}}}}))
    return str(binding)


def _mk(td: Path, work: Path, *extra):
    """mk_klt_request.py for the regeneration bench on the synthetic extracted DUT."""
    design = td / "design.ngspice"
    design.write_text("* fake PDK design include\n")
    argv = ["mk_klt_request.py", REGEN, str(work), "--dut", _binding(td), *extra]
    with mock.patch.object(sys, "argv", argv), \
            mock.patch.object(mk.hpdk, "find_pdk",
                              return_value=types.SimpleNamespace(design_include=design)), \
            mock.patch.object(mk, "git_state", return_value=(ORIGIN, [])), \
            redirect_stdout(StringIO()):
        assert mk.main() == 0
    return work


class WidenedDeck(unittest.TestCase):
    def test_the_ramp_widens_at_the_committed_slew(self):
        committed = DECK.read_text()
        text, factor = mk.widen_probe_deck(committed, 0.1)
        self.assertAlmostEqual(factor, 2.5)
        vspan, tramp = mk.probe_deck_spans(text)[:2]
        self.assertAlmostEqual(vspan, 0.1)
        self.assertAlmostEqual(tramp, 200e-6)
        # vspan and tramp scale together: the trip resolution is what it was.
        self.assertAlmostEqual(2 * 0.1 / 200e-6, 2 * 0.04 / 80e-6)
        for line in (".param vspan=100m", ".param tramp=200u"):
            self.assertIn(line, text.splitlines())
        # Only the two constants move: everything else is the committed text.
        self.assertEqual([a for a in committed.splitlines() if not a.startswith(".param")],
                         [b for b in text.splitlines() if not b.startswith(".param")])
        self.assertEqual(DECK.read_text(), committed)
        deck_vspan, deck_tramp = mk.probe_deck_spans(committed)[:2]
        self.assertAlmostEqual(deck_vspan, 0.04)
        self.assertAlmostEqual(deck_tramp, 80e-6)

    def test_a_ramp_no_wider_than_the_decks_is_refused(self):
        for span in (0.04, 0.02):
            with self.subTest(span=span):
                self.assertIn("must exceed", _refusal(mk.widen_probe_deck, DECK.read_text(), span))

    def test_the_cards_scale_the_stop_and_the_search_start_only(self):
        cards = ["tran 100n 80u 0 100n", "meas tran t_flip when v(dn)=0.5 rise=1 td=8u",
                 "meas tran vos_v find v(rmp) at=t_flip"]
        self.assertEqual(mk.widen_probe_cards(cards, 2.5), [
            "tran 100n 200u 0 100n", "meas tran t_flip when v(dn)=0.5 rise=1 td=20u",
            "meas tran vos_v find v(rmp) at=t_flip"])


class WidenedRequests(unittest.TestCase):
    def test_only_the_staged_deck_and_the_probe_cards_change(self):
        with tempfile.TemporaryDirectory() as td:
            base = _mk(Path(td), Path(td) / "base", "--emit", "probe")
            wide = _mk(Path(td), Path(td) / "wide", "--vcm", "0.8", "--probe-span", "0.1", "--emit", "probe")
            deck = htb.load(SIM / REGEN).offset_probe["netlist"]
            self.assertEqual(_sha(base / "sources/testbench" / deck), _sha(DECK))
            self.assertNotEqual(_sha(wide / "sources/testbench" / deck), _sha(DECK))
            for n, r in _bundle(base)["requests"].items():
                a = json.loads((base / r["request"]).read_text())
                b = json.loads((wide / r["request"]).read_text())
                self.assertEqual(a["analysis"]["args"], "100n 80u 0 100n")
                self.assertEqual(b["analysis"]["args"], "100n 200u 0 100n")
                self.assertEqual([m["spice"] for m in a["measurements"]],
                                 [".meas tran t_flip when v(dn)=0.5 rise=1 td=8u"])
                self.assertEqual([m["spice"] for m in b["measurements"]],
                                 [".meas tran t_flip when v(dn)=0.5 rise=1 td=20u"])
                # the body still declares the staged sources it includes
                self.assertEqual(mk.declared_source_shas((wide / r["netlist"]).read_text()),
                                 {k: h for k, h in _bundle(wide)["staged"].items()
                                  if k.startswith(mk.SOURCES_DIR + "/")})
            self.assertNotIn("span_widening", _bundle(base)["probe"])
            self.assertEqual(_bundle(base)["probe"]["vspan_v"], 0.04)
            self.assertEqual(_bundle(wide)["probe"]["vspan_v"], 0.1)
            got = _bundle(wide)["probe"]["span_widening"]
            self.assertEqual({k: v for k, v in got.items() if k in ("deck_vspan_v", "factor", "vspan_v")},
                             {"vspan_v": 0.1, "deck_vspan_v": 0.04, "factor": 2.5})
            self.assertAlmostEqual(got["tramp_s"], 200e-6)
            self.assertAlmostEqual(got["deck_tramp_s"], 80e-6)
            # the bundle's staged hash is the widened deck's: that is what ingest verifies
            staged_deck = _bundle(wide)["staged"][f"{mk.SOURCES_DIR}/testbench/{deck}"]
            self.assertEqual(staged_deck, _sha(wide / "sources/testbench" / deck))
            # a schematic DUT takes no probe and refuses the flag
            with mock.patch.object(sys, "argv", ["mk_klt_request.py", REGEN, str(Path(td) / "s"), "--probe-span", "0.1"]), \
                    mock.patch.object(mk.hpdk, "find_pdk", return_value=types.SimpleNamespace(
                        design_include=Path(td) / "design.ngspice")), \
                    mock.patch.object(mk, "git_state", return_value=(ORIGIN, [])):
                self.assertIn("takes no probe", _refusal(mk.main))

    def test_ingest_cross_checks_the_flag_against_the_bundle(self):
        with tempfile.TemporaryDirectory() as td:
            wide = _mk(Path(td), Path(td) / "wide", "--vcm", "0.8", "--probe-span", "0.1", "--emit", "probe")
            base = _mk(Path(td), Path(td) / "base", "--emit", "probe")
            args = types.SimpleNamespace(probe_span=0.1)
            kr.verify_probe_span(wide, _bundle(wide), args)  # agrees: nothing raised
            self.assertTrue(_refusal(kr.verify_probe_span, base, _bundle(base), args)
                            .startswith("OVERRIDE_MISMATCH"))
            args = types.SimpleNamespace(probe_span=None)
            self.assertTrue(_refusal(kr.verify_probe_span, wide, _bundle(wide), args)
                            .startswith("OVERRIDE_MISMATCH"))
            args = types.SimpleNamespace(probe_span=0.2)
            self.assertTrue(_refusal(kr.verify_probe_span, wide, _bundle(wide), args)
                            .startswith("OVERRIDE_MISMATCH"))

    def test_the_committed_deck_rewidened_must_equal_the_staged_bytes(self):
        """verify_origin_commit's clean-commit check on a --probe-span bundle."""
        with tempfile.TemporaryDirectory() as td:
            wide = _mk(Path(td), Path(td) / "wide", "--vcm", "0.8", "--probe-span", "0.1", "--emit", "probe")
            b = _bundle(wide)
            deck = htb.load(SIM / REGEN).offset_probe["netlist"]
            committed = DECK.read_bytes()

            def blob(commit, path, staged_deck=committed):
                # every other staged source reads back as its own staged bytes
                for rel, h in b["staged"].items():
                    repo_path = (f"{b['testbench']['dir']}/{rel.rsplit('/', 1)[-1]}"
                                 if rel.startswith(f"{mk.SOURCES_DIR}/testbench/") else
                                 b["dut"]["netlist"] if rel == b["dut"]["staged_netlist"] else None)
                    if repo_path == path and (wide / rel).is_file():
                        return staged_deck if rel.endswith(deck) else (wide / rel).read_bytes()
                return None

            with mock.patch.object(kq, "git_blob", blob):
                self.assertTrue(all("not readable" in u for u in kq.verify_origin_commit(b)))  # no refusal
                # widened to a span the bundle does not record: refused
                other = mk.widen_probe_deck(committed.decode(), 0.2)[0]
                (wide / "sources/testbench" / deck).write_text(other)
                b["staged"][f"{mk.SOURCES_DIR}/testbench/{deck}"] = _sha(wide / "sources/testbench" / deck)
                rc = _refusal(kq.verify_origin_commit, b)
                self.assertTrue(rc.startswith("SOURCE_COMMIT_MISMATCH"), rc)
                self.assertIn("neither that commit's deck nor that deck widened", rc)
                # widened, then edited: refused
                edited = mk.widen_probe_deck(committed.decode(), 0.1)[0] + "* edit\n"
                (wide / "sources/testbench" / deck).write_text(edited)
                b["staged"][f"{mk.SOURCES_DIR}/testbench/{deck}"] = _sha(wide / "sources/testbench" / deck)
                self.assertTrue(_refusal(kq.verify_origin_commit, b).startswith("SOURCE_COMMIT_MISMATCH"))

    def test_a_packed_main_leg_keeps_the_probe_body(self):
        """Phase 2 with --pack-vos shares phase 1's supply tag; its body must
        not overwrite the probe body, which is what carried the common mode."""
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            work = td / "work"
            _mk(td, work, "--vcm", "0.8", "--probe-span", "0.1", "--emit", "probe")
            b1 = _bundle(work)
            probe = {n: r for n, r in b1["requests"].items()}
            probe_body_sha = {n: r["netlist_sha256"] for n, r in probe.items()}
            results = {"schema": mk.PROBE_RESULTS_SCHEMA, "bench": REGEN, "dut": b1["dut"]["dut_id"],
                       "vspan_v": b1["probe"]["vspan_v"], "tramp_s": b1["probe"]["tramp_s"],
                       "vos_formula": mk.PROBE_VOS_FORMULA, "vos_by_corner": {}, "probe_reports": {}}
            for n, r in probe.items():
                req = json.loads((work / r["request"]).read_text())
                corners = []
                for p in req["corners"]["process"]:
                    for t in req["corners"]["temperature_c"]:
                        cid = f"{p['name']}_{t:g}c_{r['vdd']:.2f}v"
                        results["vos_by_corner"][cid] = -0.02
                        corners.append({"corner_id": f"{p['name']}/{t:g}C", "status": "pass",
                                        "measurements": [{"name": "t_flip", "value": 6e-5}]})
                (work / f"report-{n}.json").write_text(json.dumps(
                    {"corners": corners, "measurements": [{"name": "t_flip"}],
                     "environment": _link_env(work, b1, r), "provenance": _prov()}))
                results["probe_reports"][n] = _sha(work / f"report-{n}.json")
            (work / mk.PROBE_RESULTS_NAME).write_text(json.dumps(results, indent=1) + "\n")
            _mk(td, work, "--vcm", "0.8", "--probe-span", "0.1", "--emit", "main",
                "--from-probe", str(work / mk.PROBE_RESULTS_NAME), "--pack-vos")
            b2 = _bundle(work)
            mains = {n: r for n, r in b2["requests"].items() if r["leg"] == "main"}
            self.assertEqual(len(mains), 3)
            for n, r in mains.items():
                self.assertEqual(r["netlist"], f"body-packed-v{r['vdd']:.2f}.spice")
                self.assertIn(r["netlist"], b2["staged"])
                self.assertIn(".include \"sources/testbench/tb_regeneration.spice\"",
                              (work / r["netlist"]).read_text())
            for n, sha in probe_body_sha.items():
                r = b2["requests"][n]
                self.assertEqual(r["netlist"], f"body-v{r['vdd']:.2f}.spice")
                self.assertEqual(r["netlist_sha256"], sha)  # carried from phase 1
                self.assertEqual(_sha(work / r["netlist"]), sha)  # and still on disk
                self.assertIn(".include \"sources/testbench/tb_vosprobe.spice\"",
                              (work / r["netlist"]).read_text())
                self.assertIn(".param dut_vcm=0.8", (work / r["netlist"]).read_text())
            kr.verify_staged(work, b2, kr.names_from_bundle(b2))

    def test_the_record_names_the_widening(self):
        tb = htb.load(SIM / REGEN)
        sec = {"vos_formula": mk.PROBE_VOS_FORMULA, "probe_deck": tb.offset_probe["netlist"],
               "vspan_v": 0.1, "tramp_s": 200e-6,
               "span_widening": {"vspan_v": 0.1, "deck_vspan_v": 0.04, "factor": 2.5,
                                 "tramp_s": 200e-6, "deck_tramp_s": 80e-6}}
        lines = kr.probe_referral_lines(sec, {"tt_27c_3.30v": {"dut_vos_v": -1e-3}}, tb,
                                        {"probe-v3.30": ("probe", 3.3)})
        widened = next(l for l in lines if "Widened probe ramp" in l)
        for text in ("+-0.1 V over 0.0002 s", "2.5x the committed deck's +-0.04 V over 8e-05 s",
                     "at the same slew"):
            self.assertIn(text, widened)
        plain = {"vspan_v": 0.04, "tramp_s": 80e-6, "vos_formula": mk.PROBE_VOS_FORMULA,
                 "probe_deck": tb.offset_probe["netlist"]}
        self.assertNotIn("Widened probe ramp", "\n".join(
            kr.probe_referral_lines(plain, {}, tb, {})))


if __name__ == "__main__":
    unittest.main()
