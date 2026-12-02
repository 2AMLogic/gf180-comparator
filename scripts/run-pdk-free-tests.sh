#!/usr/bin/env bash
# The single enumeration of PDK-free tests and --check verifiers (issue #129).
# `npm test` and .github/workflows/signoff.yml both run this script, so local
# and CI answers cannot drift. Needs python3 only; steps that need the pinned
# grader `klt` are skipped by name when it is absent or is not the released
# wheel signoff/regenerate.sh pins (CI fails closed instead). Does NOT run
# sim/selftest.sh (needs ngspice >= 46; see `npm run check:ci`).
#
# Usage:
#   scripts/run-pdk-free-tests.sh              run every step, in order
#   scripts/run-pdk-free-tests.sh <target>     targeted run; <target> is a step
#                                              id (substring match) or a path
#                                              to one test_*.py / test-*.py
#   scripts/run-pdk-free-tests.sh --list       list step ids and names
#
# TO ADD A STEP: add one `step` line in the STEPS section below.
# TO ADD A TEST FILE: drop test_*.py (or test-*.py) in a directory listed in
# TEST_DIRS; it is discovered automatically. A test file anywhere else in the
# repo fails the `discovery` step until its directory is added.
set -u
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# Keep a relative override anchored to the caller for both the gate and regrade.
if [[ -n "${KLT:-}" && "$KLT" != /* ]]; then
  export KLT="$PWD/$KLT"
fi
cd "$ROOT" || exit 2
PY="${PYTHON:-python3}"
# An unclosed file handle fails the step instead of scrolling past (issue #212).
export PYTHONWARNINGS="error::ResourceWarning"

# Directories whose test files are run one by one as scripts (each is a
# stdlib unittest / self-checking script). sim/harness/tests is run through
# `unittest discover` instead (see the `harness` step).
TEST_DIRS=(design/tests signoff/tests manifests layout/tests scripts/tests)
UNITTEST_DIRS=(sim/harness/tests)

# Gate for a needs-klt step (issue #485): resolve the grader the way
# signoff/verify-report.py does and assert it is the released registry wheel
# signoff/regenerate.sh grades with -- the identity that script asserts, since
# a same-version dev snapshot grades differently and makes the committed
# report drift. Prints one line: the klt accepted, or the reason it is not
# usable (exit 1). Runs $PY once per needs-klt step only, so every other step
# pays no klt startup cost. Candidate order: $KLT (when set, the only
# candidate -- never a fall-through to PATH), beside $PY, then PATH.
klt_gate() {
  "$PY" - <<'EOF'
import json, os, re, shutil, subprocess, sys
from pathlib import Path

SOURCE = "signoff/regenerate.sh"
try:
    pin = re.search(r'^KLT_VERSION="([^"]+)"', Path(SOURCE).read_text(), re.M)
except OSError as exc:
    print(f"cannot read the grader pin in {SOURCE} ({exc})")
    sys.exit(1)
if not pin:
    print(f'no KLT_VERSION="..." assignment in {SOURCE}')
    sys.exit(1)
want = pin.group(1)


def reject(reason):
    print(
        f"{reason}; this step needs the released klayout-tools=={want} registry wheel "
        f"(package_version={want}, git_tag=v{want}, is_release=true) -- set $KLT to that klt"
    )
    sys.exit(1)


def resolve():
    env = os.environ.get("KLT")
    if env:
        candidate = Path(env)
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate), "from $KLT"
        reject(f"$KLT={env} is not an executable file")
    beside = Path(sys.executable).parent / "klt"
    if beside.is_file():
        return str(beside), "beside $PY"
    on_path = shutil.which("klt")
    if on_path:
        return on_path, "on PATH"
    reject(f"no klt found (looked at $KLT, beside $PY={sys.executable} and on PATH)")


def identity(klt, how):
    cmd = f"`{klt} version --format json`"
    try:
        proc = subprocess.run(
            [klt, "version", "--format", "json"],
            capture_output=True, encoding="utf-8", stdin=subprocess.DEVNULL, timeout=120,
        )
    except UnicodeDecodeError as exc:
        reject(f"{cmd} produced invalid UTF-8 from the klt at {klt} ({how}): {exc}")
    except (OSError, subprocess.TimeoutExpired) as exc:
        reject(f"klt at {klt} ({how}) could not be run: {exc}")
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip()[-300:]
        reject(f"{cmd} exited {proc.returncode} for the klt at {klt} ({how}): {detail}")
    try:
        info = json.loads(proc.stdout)
    except ValueError:
        info = None
    if not isinstance(info, dict):
        reject(f"{cmd} printed invalid JSON from the klt at {klt} ({how}): {proc.stdout.strip()[:200]!r}")
    if (
        info.get("package_version") != want
        or info.get("git_tag") != f"v{want}"
        or info.get("is_release") is not True
    ):
        reject(
            f"klt at {klt} ({how}) reports package_version={info.get('package_version')} "
            f"git_tag={info.get('git_tag')} is_release={info.get('is_release')}"
        )


klt, how = resolve()
identity(klt, how)
print(f"klt {klt} ({how}) is the released klayout-tools=={want} registry wheel")
EOF
}

run_test_dirs() {
  local rc=0 f d n=0
  for d in "${TEST_DIRS[@]}"; do
    for f in "$d"/test_*.py "$d"/test-*.py; do
      [ -e "$f" ] || continue
      n=$((n + 1))
      echo "--- $f"
      "$PY" "$f" || rc=1
    done
  done
  [ "$n" -gt 0 ] || { echo "no test files found in ${TEST_DIRS[*]}"; return 1; }
  return "$rc"
}

run_unittest_dirs() {
  local rc=0 d
  for d in "${UNITTEST_DIRS[@]}"; do
    "$PY" -m unittest discover -s "$d" -v || rc=1
  done
  return "$rc"
}

# Every test file in the repo must live in a covered directory.
check_discovery() {
  local rc=0 f d ok
  while IFS= read -r f; do
    ok=0
    for d in "${TEST_DIRS[@]}" "${UNITTEST_DIRS[@]}"; do
      [ "$(dirname "$f")" = "$d" ] && ok=1
    done
    if [ "$ok" = 0 ]; then
      echo "UNCOVERED test file: $f (add its directory to TEST_DIRS in $0)"
      rc=1
    fi
  done < <(find . \( -name .git -o -name .loom -o -name node_modules \) -prune -o \
             -type f \( -name 'test_*.py' -o -name 'test-*.py' \) -print | sed 's|^\./||' | sort)
  [ "$rc" = 0 ] && echo "all test files are under covered directories"
  return "$rc"
}

STEP_IDS=(); STEP_NAMES=(); STEP_KLT=(); STEP_CMDS=()
step() { STEP_IDS+=("$1"); STEP_NAMES+=("$2"); STEP_KLT+=("$3"); STEP_CMDS+=("$4"); }

# ---- STEPS (in order): id, CI-visible name, needs-klt (0/1), command -------
step discovery   "Test-file discovery coverage"                      0 'check_discovery'
step harness     "Run harness regression tests (PDK-free)"           0 'run_unittest_dirs'
step netlist-pin "Netlist source-pin check (PDK-free)"               0 "$PY design/verify-netlist-pins.py --check"
step klt-pin     "Grader pin consistency check"                      0 "$PY signoff/check_klt_pin.py"
step rulebook-pin "Vendored signoff rulebook byte-identity check"    0 "$PY signoff/check_rulebook_pin.py"
step evidence   "Append-only sim evidence check (base comparison)"  0 "$PY signoff/check_append_only_evidence.py"
step sim-size   "Protected sim/ evidence size budget"            0 "$PY signoff/check_sim_size_budget.py"
step manifests  "Stored-evidence manifests: schema, artifact: URIs, no committed bytes" 0 "$PY scripts/check_artifact_manifests.py check --tree HEAD"
step integrator  "Verify integrator manifest (maturity, paths, ports, area)" 0 "$PY manifests/verify-integrator.py"
step regrade     "Re-grade the manifest and verify the committed pins" 1 "$PY signoff/verify-report.py"
step item5       "Item-5 corner-matrix wrapper freshness check"      0 "$PY signoff/make_item5_envelope.py --check"
step item8       "Item-8 characterization evidence chain + envelope check" 0 "$PY signoff/make_item8_envelope.py --check"
step routing-tbl "Layout README routing table freshness check"      0 "$PY layout/routing_table.py --check"
step bench-inventory "sim bench inventory vs characterize.sh coverage" 0 "$PY scripts/check_bench_inventory.py"
step claim-drift "Published headline claims vs committed records (registry)" 0 "$PY scripts/check_claim_drift.py"
step unit-tests  "Unit tests: design/tests, signoff/tests, manifests, layout/tests" 0 'run_test_dirs'
# ---- END STEPS --------------------------------------------------------------

if [ "${1:-}" = "--list" ]; then
  for i in "${!STEP_IDS[@]}"; do
    printf '%-12s %s%s\n' "${STEP_IDS[$i]}" "${STEP_NAMES[$i]}" "$([ "${STEP_KLT[$i]}" = 1 ] && echo ' [needs klt]')"
  done
  exit 0
fi

TARGET="${1:-}"
CI="${GITHUB_ACTIONS:-}"
group()    { [ -n "$CI" ] && echo "::group::$1" || echo "=== $1"; }
endgroup() { [ -n "$CI" ] && echo "::endgroup::"; return 0; }

# Run a command, echo its output, and fail if it exited non-zero or printed a
# ResourceWarning. One finalizer-time warning is printed but never changes the
# exit code, so the output is scanned (single-file runs and named steps alike).
checked() {
  local out rc=0
  out="$("$@" 2>&1)" || rc=1
  printf '%s\n' "$out"
  if [[ "$out" == *ResourceWarning* ]]; then
    echo "ResourceWarning in output (unclosed file handle): $*"; rc=1
  fi
  return "$rc"
}

# A path to a single test file: run just that.
if [ -n "$TARGET" ] && [ -f "$TARGET" ]; then
  case "$TARGET" in
    sim/harness/tests/*) checked "$PY" -m unittest discover -s sim/harness/tests -p "$(basename "$TARGET")" -v ;;
    *) checked "$PY" "$TARGET" ;;
  esac
  exit $?
fi

FAILED=(); SKIPPED=(); RAN=0
for i in "${!STEP_IDS[@]}"; do
  id="${STEP_IDS[$i]}"
  [ -z "$TARGET" ] || [[ "$id" == *"$TARGET"* ]] || continue
  name="${STEP_NAMES[$i]}"
  if [ "${STEP_KLT[$i]}" = 1 ]; then
    GATE_RC=0
    GATE="$(klt_gate)" || GATE_RC=$?
    GATE="${GATE:-klt gate failed; see stderr}"
    if [ "$GATE_RC" = 0 ]; then
      echo "$GATE"
    elif [ -n "$CI" ]; then
      echo "::error title=$name::$GATE (refusing to skip in CI)"
      FAILED+=("$name (klt missing or not the pinned release)"); continue
    else
      echo "SKIP ($GATE): $name"
      SKIPPED+=("$name"); continue
    fi
  fi
  RAN=$((RAN + 1))
  group "$name"
  # A ResourceWarning raised in a finalizer is printed but never changes the
  # exit code, so scan the step's output for it and fail the step ourselves.
  OUT="$(eval "${STEP_CMDS[$i]}" 2>&1 && echo "@@rc=0" || echo "@@rc=1")"
  printf '%s\n' "${OUT%@@rc=*}"
  if [ "${OUT##*@@rc=}" = 0 ]; then rc=0; else rc=1; fi
  if [[ "$OUT" == *ResourceWarning* ]]; then
    echo "ResourceWarning in step output (unclosed file handle): $name"; rc=1
  fi
  endgroup
  if [ "$rc" != 0 ]; then
    [ -n "$CI" ] && echo "::error title=$name::step failed"
    echo "FAIL: $name"; FAILED+=("$name")
  fi
done

if [ -n "$TARGET" ] && [ "$RAN" = 0 ] && [ "${#SKIPPED[@]}" = 0 ] && [ "${#FAILED[@]}" = 0 ]; then
  echo "no step or test file matches '$TARGET' (try --list)"; exit 2
fi
echo "=== summary: ran $RAN, failed ${#FAILED[@]}, skipped ${#SKIPPED[@]}"
for n in "${SKIPPED[@]+"${SKIPPED[@]}"}"; do echo "  skipped: $n"; done
for n in "${FAILED[@]+"${FAILED[@]}"}"; do echo "  FAILED:  $n"; done
[ "${#FAILED[@]}" = 0 ]
