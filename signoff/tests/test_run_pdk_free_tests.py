#!/usr/bin/env python3
"""PDK-free regressions for scripts/run-pdk-free-tests.sh (#212, #518).

A single-file targeted run must apply the same ResourceWarning policy as a
named step: a finalizer-time leak is printed by Python but exits 0, so the
runner has to reject it itself.

Also covers the needs-klt gate of the `regrade` step (#485, #535): the runner
must run it only with the released registry wheel signoff/regenerate.sh pins,
skip it by name locally otherwise, and fail closed in CI.

    python3 signoff/tests/test_run_pdk_free_tests.py
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
RUNNER = REPO_ROOT / "scripts" / "run-pdk-free-tests.sh"
BASH = shutil.which("bash")

LEAK = """import gc, tempfile
f = open(tempfile.gettempdir() + '/run-pdk-free-tests-leak-data', 'w')
f.write('deliberate probe')
del f
gc.collect()
"""
CLEAN = "with open(__file__) as f:\n    f.read()\n"


def run_target(path: Path) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != "GITHUB_ACTIONS"}
    env["PYTHON"] = sys.executable
    return subprocess.run(
        ["bash", str(RUNNER), str(path)],
        cwd=REPO_ROOT, env=env, capture_output=True, text=True, check=False,
    )


class TargetedRunWarningPolicy(unittest.TestCase):
    def _write(self, d: str, name: str, body: str) -> Path:
        p = Path(d) / name
        p.write_text(body)
        return p

    def test_clean_script_passes(self):
        with tempfile.TemporaryDirectory() as d:
            r = run_target(self._write(d, "test_clean.py", CLEAN))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_finalizer_leak_in_script_fails(self):
        with tempfile.TemporaryDirectory() as d:
            r = run_target(self._write(d, "test_leak.py", LEAK))
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("ResourceWarning", r.stdout)

    def test_finalizer_leak_names_the_failed_step(self):
        # Isolate discovery so the named unit-tests step runs only the probe.
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            runner = root / "scripts" / RUNNER.name
            runner.parent.mkdir()
            shutil.copy2(RUNNER, runner)
            tests = root / "layout" / "tests"
            tests.mkdir(parents=True)
            (tests / "test_leak.py").write_text(LEAK)
            r = subprocess.run(
                [BASH, str(runner), "unit-tests"],
                env=dict(os.environ, PYTHON=sys.executable, GITHUB_ACTIONS="true"),
                capture_output=True, text=True,
            )
        name = "Unit tests: design/tests, signoff/tests, manifests, layout/tests"
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn(f"(unclosed file handle): {name}", r.stdout)
        self.assertIn(f"::error title={name}::step failed", r.stdout)
        self.assertIn("=== summary: ran 1, failed 1, skipped 0", r.stdout)

    def test_finalizer_leak_in_unittest_discovery_fails(self):
        # The runner matches sim/harness/tests/* by path prefix, so a temporary
        # file is placed there for the duration of the run.
        tests_dir = REPO_ROOT / "sim" / "harness" / "tests"
        probe = tests_dir / "test_zz_runner_leak_probe.py"
        probe.write_text(
            "import unittest\n"
            "class T(unittest.TestCase):\n"
            "    def test_leak(self):\n"
            "        import gc, tempfile\n"
            "        f = open(tempfile.gettempdir() + '/run-pdk-free-tests-leak-data', 'w')\n"
            "        del f\n"
            "        gc.collect()\n"
        )
        try:
            r = run_target(probe.relative_to(REPO_ROOT))
        finally:
            probe.unlink()
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("ResourceWarning", r.stdout)


# ---- needs-klt gate (#485) -------------------------------------------------
# `regrade` is the only needs-klt step. Before running it the runner asks
# signoff/verify-report.py's preflight (#535) -- the same grader resolver the
# step's report verifier grades with ($KLT when set -- then the only
# candidate -- else beside $PY, else PATH) -- to check it is the released
# registry wheel signoff/regenerate.sh pins, because a dev build of the same
# version grades differently: locally the step is skipped by name with the
# reason, in CI it fails closed. Every scenario runs the real runner under a
# hermetic PATH with a stub klt; the stub answers `version --format json` as
# the scenario dictates and marks every other invocation, so a passed gate is
# observed as "the grader was invoked".

PIN = re.search(
    r'^KLT_VERSION="([^"]+)"',
    (REPO_ROOT / "signoff" / "regenerate.sh").read_text(),
    re.M,
).group(1)
PINNED = f"klayout-tools=={PIN}"
REGRADE = "Re-grade the manifest and verify the committed pins"
DEV = "0.9.3.dev7019+g087e79db5f7a"


def tail(marker: str = "STUB-KLT-RAN") -> str:
    """Every non-`version` invocation of a stub: log ``marker`` and fail."""
    return f'echo "{marker} $*" >&2\nexit 7\n'


def stub(version: str, git_tag, is_release: bool, marker: str = "STUB-KLT-RAN") -> str:
    """A stub klt reporting the given identity to `version --format json`."""
    info = json.dumps({"package_version": version, "git_tag": git_tag, "is_release": is_release})
    return (
        f"#!{BASH}\n"
        'if [ "$1" = version ] && [ "$2" = --format ] && [ "$3" = json ]; then\n'
        f"  echo '{info}'\n"
        "  exit 0\n"
        "fi\n" + tail(marker)
    )


BROKEN = {
    "invalid-utf8": f"#!{BASH}\nprintf '\\377'\n",
    "non-json": f"#!{BASH}\nif [ \"$1\" = version ]; then echo 'not json'; exit 0; fi\n" + tail(),
    "non-zero": f"#!{BASH}\nif [ \"$1\" = version ]; then echo 'boom' >&2; exit 3; fi\n" + tail(),
}


class Sandbox:
    """Hermetic environment for the runner: PATH holds only `dirname` (the one
    external command a `regrade` run needs) and PYTHON is a symlink to this
    interpreter in a directory of its own -- sys.executable keeps the symlink
    path, so nothing is beside $PY (CI's layout) until a test puts it there."""

    def __init__(self, tmp: str) -> None:
        self.root = Path(tmp)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        (self.bin / "dirname").symlink_to(shutil.which("dirname"))
        self.py = self.root / "py" / "python3"
        self.py.parent.mkdir()
        self.py.symlink_to(sys.executable)

    def stub(self, where: Path, body: str) -> Path:
        where.mkdir(parents=True, exist_ok=True)
        p = where / "klt"
        p.write_text(body)
        p.chmod(0o755)
        return p

    def run(
        self, target: str = "regrade", *, klt_env: str | None = None,
        ci: bool = False, runner: Path = RUNNER,
    ):
        env = {k: v for k, v in os.environ.items() if k not in ("GITHUB_ACTIONS", "KLT")}
        env.update(PATH=str(self.bin), PYTHON=str(self.py))
        if ci:
            env["GITHUB_ACTIONS"] = "true"
        if klt_env is not None:
            env["KLT"] = klt_env
        return subprocess.run(
            [BASH, str(runner), target], cwd=self.root, env=env,
            capture_output=True, text=True, check=False,
        )


class RegradeKltGate(unittest.TestCase):
    def setUp(self) -> None:
        # The worker's default temporary filesystem may be mounted noexec.
        tmp = tempfile.TemporaryDirectory(dir=REPO_ROOT)
        self.addCleanup(tmp.cleanup)
        self.box = Sandbox(tmp.name)
        self.dev = self.box.stub(self.box.bin, stub(DEV, None, False))

    def assert_skipped(self, r, *fragments: str) -> None:
        out = r.stdout + r.stderr
        self.assertEqual(r.returncode, 0, out)
        self.assertIn(f"SKIP (", r.stdout)
        self.assertIn(f"): {REGRADE}", r.stdout)
        self.assertIn(f"=== summary: ran 0, failed 0, skipped 1", r.stdout)
        self.assertIn(f"  skipped: {REGRADE}", r.stdout)
        self.assertIn(PINNED, r.stdout)
        self.assertIn("set $KLT", r.stdout)
        for f in fragments:
            self.assertIn(f, r.stdout)
        self.assertNotIn("STUB-KLT-RAN", out)

    def assert_failed_closed(self, r, *fragments: str) -> None:
        out = r.stdout + r.stderr
        self.assertNotEqual(r.returncode, 0, out)
        self.assertIn(f"::error title={REGRADE}::", r.stdout)
        self.assertNotIn("SKIP", r.stdout)
        self.assertIn(f"  FAILED:  {REGRADE}", r.stdout)
        self.assertIn(PINNED, r.stdout)
        self.assertIn("set $KLT", r.stdout)
        for f in fragments:
            self.assertIn(f, r.stdout)
        self.assertNotIn("STUB-KLT-RAN", out)

    def assert_ran(self, r, klt: Path, how: str, marker: str = "STUB-KLT-RAN") -> None:
        out = r.stdout + r.stderr
        self.assertIn(f"klt {klt} ({how}) is the released {PINNED} registry wheel", r.stdout, out)
        self.assertIn(f"{marker} signoff", out)
        self.assertNotIn("SKIP", r.stdout)
        self.assertIn("=== summary: ran 1, failed 1, skipped 0", r.stdout)

    def test_missing_klt_skips_locally_and_fails_closed_in_ci(self) -> None:
        self.dev.unlink()
        self.assert_skipped(self.box.run(), "no klt found")
        self.assert_failed_closed(self.box.run(ci=True), "no klt found")

    def test_dev_snapshot_on_path_is_not_the_pinned_release(self) -> None:
        facts = str(self.dev), f"package_version={DEV}", "git_tag=None", "is_release=False"
        self.assert_skipped(self.box.run(), *facts)
        self.assert_failed_closed(self.box.run(ci=True), *facts)

    def test_each_identity_field_is_load_bearing(self) -> None:
        for field, identity in (
            ("package_version", ("0.0.0", f"v{PIN}", True)),
            ("git_tag", (PIN, None, True)),
            ("is_release", (PIN, f"v{PIN}", False)),
        ):
            with self.subTest(field=field):
                self.dev.write_text(stub(*identity))
                self.assert_skipped(self.box.run(), field)
                self.assert_failed_closed(self.box.run(ci=True), field)

    def test_broken_version_json_skips_locally_and_fails_closed_in_ci(self) -> None:
        for label, body in BROKEN.items():
            with self.subTest(body=label):
                self.dev.write_text(body)
                self.assert_skipped(self.box.run(), str(self.dev))
                self.assert_failed_closed(self.box.run(ci=True), str(self.dev))

    def test_preflight_without_a_verdict_fails_with_a_valid_grader(self) -> None:
        self.dev.write_text(stub(PIN, f"v{PIN}", True))
        files = ("verify-report.py", "check_klt_pin.py", "check_rulebook_pin.py", "regenerate.sh")
        for missing in ("check_rulebook_pin.py", "regenerate.sh"):
            root = self.box.root / missing
            runner = root / "scripts" / RUNNER.name
            runner.parent.mkdir(parents=True)
            shutil.copy2(RUNNER, runner)
            (root / "signoff").mkdir()
            for name in files:
                if name != missing:
                    shutil.copy2(REPO_ROOT / "signoff" / name, root / "signoff" / name)
            for ci in (False, True):
                with self.subTest(missing=missing, ci=ci):
                    r = self.box.run(ci=ci, runner=runner)
                    self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                    self.assertIn(Path(missing).stem, r.stderr)
                    self.assertIn("grader preflight failed", r.stdout)
                    self.assertIn("=== summary: ran 1, failed 1, skipped 0", r.stdout)
                    self.assertNotIn("SKIP", r.stdout)
                    if ci:
                        self.assertIn(f"::error title={REGRADE}::grader preflight failed", r.stdout)

    def test_beside_python_is_checked_before_path(self) -> None:
        # The first klt found is the one checked (and the one verify-report.py
        # would grade with); a matching klt further down the order is no rescue.
        beside = self.box.stub(self.box.py.parent, stub(DEV, None, False))
        self.dev.write_text(stub(PIN, f"v{PIN}", True))
        self.assert_skipped(self.box.run(), str(beside), "beside $PY")
        self.assert_failed_closed(self.box.run(ci=True), str(beside))
        beside.unlink()
        self.assert_ran(self.box.run(), self.dev, "on PATH")

    def test_matching_klt_on_path_runs_the_step(self) -> None:
        self.dev.write_text(stub(PIN, f"v{PIN}", True))
        self.assert_ran(self.box.run(), self.dev, "on PATH")
        self.assert_ran(self.box.run(ci=True), self.dev, "on PATH")

    def test_matching_klt_via_KLT_runs_the_step_over_dev_klt_on_path(self) -> None:
        pinned = self.box.stub(self.box.root / "env", stub(PIN, f"v{PIN}", True))
        for ci in (False, True):
            with self.subTest(ci=ci):
                self.assert_ran(self.box.run(klt_env=str(pinned), ci=ci), pinned, "from $KLT")

    def test_step_runs_the_klt_the_gate_accepted(self) -> None:
        # Two klt that each pass the gate: the first in the resolver's order
        # is the one the gate names, and it is the one the step grades with.
        beside = self.box.stub(self.box.py.parent, stub(PIN, f"v{PIN}", True, marker="BESIDE-KLT-RAN"))
        self.dev.write_text(stub(PIN, f"v{PIN}", True, marker="PATH-KLT-RAN"))
        r = self.box.run()
        self.assert_ran(r, beside, "beside $PY", marker="BESIDE-KLT-RAN")
        self.assertNotIn("PATH-KLT-RAN", r.stdout + r.stderr)

    def test_relative_KLT_runs_the_callers_grader(self) -> None:
        pinned = self.box.stub(self.box.root, stub(PIN, f"v{PIN}", True))
        self.dev.write_text(f"#!{BASH}\necho 'wrong PATH grader' >&2\nexit 1\n")
        self.assert_ran(self.box.run(klt_env="./klt"), pinned, "from $KLT")

    def test_KLT_pointing_at_nothing_does_not_fall_through_to_path(self) -> None:
        self.dev.write_text(stub(PIN, f"v{PIN}", True))
        self.assert_skipped(self.box.run(klt_env="/nonexistent/klt"), "$KLT=/nonexistent/klt")
        self.assert_failed_closed(self.box.run(klt_env="/nonexistent/klt", ci=True), "$KLT=/nonexistent/klt")

    def test_non_klt_step_never_invokes_klt(self) -> None:
        log = self.box.root / "calls.log"
        self.dev.write_text(f"#!{BASH}\necho \"$*\" >> '{log}'\nexit 0\n")
        r = self.box.run("klt-pin")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse(log.exists())


if __name__ == "__main__":
    unittest.main()
