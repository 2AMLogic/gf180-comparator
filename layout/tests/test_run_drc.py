#!/usr/bin/env python3
"""PDK-free tests for layout/run_drc.py's `klt drc` exit-code contract (#184).

`subprocess.run` is mocked: exit 0 (clean) and 3 (violations) both carry a
JSON payload on stdout; any other exit code is a hard failure that forwards
stderr and raises SystemExit. `main()` returns 0 only for `status: clean`;
any other status fails closed (klt's own code, or 1 if klt exited 0).

    python3 layout/tests/test_run_drc.py
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

LAYOUT = Path(__file__).resolve().parents[1]
if str(LAYOUT) not in sys.path:
    sys.path.insert(0, str(LAYOUT))

import run_drc  # noqa: E402


def _proc(code: int, stdout: str = "", stderr: str = ""):
    return subprocess.CompletedProcess([], code, stdout=stdout, stderr=stderr)


def _report(status: str) -> dict:
    return {
        "status": status,
        "violation_count": 0 if status == "clean" else 2,
        "rule_counts": {} if status == "clean" else {"m1.s": 2},
        "provenance": {"deck": {"name": "gf180mcu", "content_hash": "abc"},
                       "klt_version": "0.0.0"},
    }


class RunDrcContract(unittest.TestCase):
    def test_exit_0_and_3_return_payload_and_code(self):
        for code, status in ((0, "clean"), (3, "violations")):
            rep = _report(status)
            with mock.patch.object(run_drc.subprocess, "run",
                                   return_value=_proc(code, json.dumps(rep))):
                got, rc = run_drc.run_drc()
            self.assertEqual(got, rep)
            self.assertEqual(rc, code)

    def test_invocation(self):
        with mock.patch.object(run_drc.subprocess, "run",
                               return_value=_proc(0, "{}")) as m:
            run_drc.run_drc()
        cmd = m.call_args.args[0]
        self.assertEqual(cmd[:2], ["klt", "drc"])
        self.assertIn(run_drc.DECK, cmd)
        self.assertIn(run_drc.TOP, cmd)
        self.assertEqual(cmd[cmd.index("--format") + 1], "json")
        self.assertEqual(m.call_args.kwargs["cwd"], run_drc.REPO_ROOT)

    def test_other_exit_codes_raise_and_forward_stderr(self):
        for code in (1, 2, 4, 127):
            err = io.StringIO()
            with mock.patch.object(run_drc.subprocess, "run",
                                   return_value=_proc(code, "", "boom\n")), \
                    contextlib.redirect_stderr(err):
                with self.assertRaises(SystemExit) as cm:
                    run_drc.run_drc()
            self.assertIn(f"exit {code}", str(cm.exception))
            self.assertEqual(err.getvalue(), "boom\n")


class CandidateVerdict(unittest.TestCase):
    def test_clean_candidate_only_prints_by_default(self):
        with mock.patch.object(run_drc, "run_drc", return_value=(_report("clean"), 0)) as drc, \
                mock.patch.object(run_drc, "write_report") as write, \
                contextlib.redirect_stdout(io.StringIO()) as out:
            run_drc.check_candidate_drc()
        drc.assert_called_once_with(run_drc.CANDIDATE_GDS)
        write.assert_not_called()
        self.assertEqual(out.getvalue(), "klt drc: status=clean violations=0\n")

    def test_non_clean_candidate_saves_report_and_exits_three(self):
        for status, code in (("violations", 3), ("error", 0)):
            report = _report(status)
            with self.subTest(status=status), \
                    mock.patch.object(run_drc, "run_drc", return_value=(report, code)), \
                    mock.patch.object(run_drc, "write_report") as write, \
                    contextlib.redirect_stdout(io.StringIO()) as out:
                with self.assertRaises(SystemExit) as cm:
                    run_drc.check_candidate_drc("candidate.json")
                write.assert_called_once_with(report, "candidate.json")
                self.assertEqual(out.getvalue(), f"klt drc: status={status} violations=2\n")
                self.assertEqual(cm.exception.code, 3)


class CandidateEvidence(unittest.TestCase):
    def test_same_deck_separate_inputs(self):
        candidate = LAYOUT / "candidate"
        delivered = json.loads(Path(run_drc.REPORT).read_text())
        drc = json.loads((candidate / "comparator.drc.json").read_text())
        self.assertEqual(drc["provenance"]["deck"], delivered["provenance"]["deck"])
        self.assertEqual(drc["status"], "clean")
        self.assertEqual(delivered["status"], "violations")
        for folder, report in ((LAYOUT, delivered), (candidate, drc)):
            digest = hashlib.sha256((folder / "comparator.gds").read_bytes()).hexdigest()
            self.assertEqual(report["provenance"]["input"]["content_hash"], "sha256:" + digest)
            self.assertEqual(report["provenance"]["klt_version"], "0.10.10")

        lvs_dir = candidate / "lvs"
        extract = json.loads((lvs_dir / "comparator.extract.json").read_text())
        self.assertEqual(extract["provenance"]["input"], drc["provenance"]["input"])
        reference = (LAYOUT.parent / "design/comparator.spice").read_bytes()
        for engine in ("lvs", "netgen"):
            report = json.loads((lvs_dir / f"comparator.{engine}.json").read_text())
            env = report["environment"]
            self.assertEqual(env["layout_sha256"], extract["netlist_sha256"])
            self.assertEqual(env["reference_sha256"], hashlib.sha256(reference).hexdigest())
            if engine == "lvs":
                self.assertEqual(report["status"], "match")


class MainAndReport(unittest.TestCase):
    def _main(self, code, status):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(run_drc, "OUTDIR", d), \
                mock.patch.object(run_drc, "run_drc",
                                  return_value=(_report(status), code)), \
                mock.patch.object(run_drc, "write_report") as w, \
                contextlib.redirect_stdout(io.StringIO()):
            rc = run_drc.main()
        w.assert_called_once()
        return rc

    def test_main_zero_only_when_clean(self):
        self.assertEqual(self._main(0, "clean"), 0)
        self.assertEqual(self._main(3, "violations"), 3)
        # a non-clean status never maps to 0, even with klt exit code 0
        self.assertEqual(self._main(0, "violations"), 1)
        self.assertEqual(self._main(0, "error"), 1)

    def test_write_report_deterministic(self):
        rep = {"b": 1, "a": {"z": 2, "y": [3]}}
        with tempfile.TemporaryDirectory() as d:
            p1, p2 = str(Path(d) / "1.json"), str(Path(d) / "2.json")
            run_drc.write_report(rep, p1)
            run_drc.write_report(dict(reversed(list(rep.items()))), p2)
            t1, t2 = Path(p1).read_text(), Path(p2).read_text()
        self.assertEqual(t1, t2)
        self.assertTrue(t1.endswith("}\n"))
        self.assertFalse(t1.endswith("\n\n"))
        self.assertLess(t1.index('"a"'), t1.index('"b"'))
        self.assertEqual(json.loads(t1), rep)


if __name__ == "__main__":
    unittest.main()
