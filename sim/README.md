# `sim/`

xschem + ngspice testbenches and **append-only** results for
`gf180-comparator`, on the gf180mcu 3.3 V rail.

Four corner-grid experiments (run by `characterize.sh`), one per first-class row of
[`README.md`'s target specification](../README.md#target-specification-ratified-via-dr-0002):

| experiment | row it backs | method |
|---|---|---|
| [`comparator-offset-mc/`](comparator-offset-mc/) | Offset σ | Monte Carlo on gf180mcu's `sw_stat_mismatch` local-mismatch models |
| [`comparator-preamp-noise/`](comparator-preamp-noise/) | Input-referred noise | `.noise`, total integrated output noise ÷ measured DC gain |
| [`comparator-regeneration/`](comparator-regeneration/) | Decision time vs. overdrive, **metastability** | transient overdrive ladder, τ extracted from it |
| [`comparator-kickback/`](comparator-kickback/) | **Kickback** | 1 kΩ source impedance *and* a floating high-Z input |

A fifth, additive bench backs the same Offset σ row from the other side:
[`comparator-offset-tran/`](comparator-offset-tran/) is a whole-comparator
transient Monte Carlo (preamp + StrongARM latch + SR latch) with a derived hand
budget for the unmodelled `ppolyf_u_1k` load-pair mismatch. It covers the two
terms `comparator-offset-mc/` cannot see (issue #157). It is fleet-only (`sim/tools/klt_record.py`); first record
`comparator-offset-tran/records/20261010-013540611508-4a4df37` (total 3σ
3.146–3.725 mV over its reduced 9-point grid, kept as history) and the full
45-point record `comparator-offset-tran/records/20261010-021500046481-d84e59d` (total 3σ
2.994–3.795 mV, 45/45 within target and stretch, issue #200).

A supplemental, unscored bench, [`comparator-offset-cm-window/`](comparator-offset-cm-window/)
(issue #182), specifies paired same-draw preamp offset/gain at the consumer's
±100 mV common-mode window. It is a **feasibility stage with no record**. Its
fleet path is refused with `UNSUPPORTED_EXECUTOR_CAPABILITY`: the refusal is judged
against the pinned pre-launch floor `FLEET_RUNNER_KLT_OBSERVED` (klt 0.5.0),
which cannot address a nested sweep's points. Full 45-point
coverage is not available from this bench. Its monotonic-index variant,
[`comparator-offset-cm-index/`](comparator-offset-cm-index/) (issue #218), is
executable on the 0.5.0 runner and has a complete unscored 45-point x N=200
record ([`20261011-210628443577-7e20c78`](comparator-offset-cm-index/records/20261011-210628443577-7e20c78.md)); the
consumer's rejection verdict stays Unknown. **Re-qualified (#288):** the earlier record `20261010-130605300890-d8e9253` showed `open_pdks f6eeac7`, not the `sim/toolchain.json` pin, so it is superseded by this one (pin `c6d73a35...`, identical results); see [`qualification-notes/20261011-288-open-pdks-requalification.md`](qualification-notes/20261011-288-open-pdks-requalification.md).

A supplemental, unscored **pre-ratification validation** bench,
[`comparator-avg-power/`](comparator-avg-power/) (issue #356), implements the
average-power operating condition
[`DR-0006`](../spec/decision-records/DR-0006-average-power-operating-condition.md)
**proposes** — 16 MHz, 50 % duty, one decision per cycle with the differential
input alternating sign every cycle, 20 fF output loads, 8 warm-up cycles
discarded and the DUT's supply charge integrated over the next 16 whole cycles.
It is the only bench here that applies a periodic stimulus and integrates
supply charge over a steady state, which is why it exists: DR-0006's own
"Feasibility status" section lists reset completion, a dynamic-power figure and
the adequacy of the proposed warm-up/window as **not established**, and no
other committed bench can measure them. DR-0006 stays `proposed — not
ratified`; this bench scores nothing, the README target table's Supply / power
row keeps its `(TBD)` clock rate, and `signoff/make_item5_envelope.py` keeps
its `average_power_clock_rate_tbd` skip reason. Its records span the **1-of-45
bring-up validation probe** (`tt_27c_3.30v`, schematic DUT, run locally), the
1-of-1 fleet bring-up (issue #372), the committed **45-of-45 PVT campaign**
(issue #373) and the extracted-DUT pair from #374 — the 5-point
`tb_vosprobe.spice` probe leg, **not citable as a clean-tree result** (taken
against a dirty working tree), and the **45-of-45 extracted campaign**, re-minted
citable under DR-0008's staged-source provenance class (issue #398) from its
diagnostic first mint —
and the bench is not wired into `characterize.sh`. See its
[README](comparator-avg-power/README.md) for the
clause-by-clause implementation and for why the reset-completion margin is a
proxy.

A further supplemental feasibility stage,
[`comparator-offset-tran-extracted-feasibility/`](comparator-offset-tran-extracted-feasibility/)
(issue #219), establishes the measurement contract for the whole-comparator
transient offset against the **extracted** binding. Its feasibility probe
covered two PVT points at N = 20 draws and minted no record. It finds that
the committed extraction adapter's bare `M` MOS cards bypass the PDK mismatch
subckt, and runs only with a feasibility-only mismatch-capable variant. Two
later campaigns took that variant over the 45-point PVT grid, 45 valid points
each at N = 200 draws per point:
[`campaign/20261010/`](comparator-offset-tran-extracted-feasibility/campaign/20261010/)
(issue #231) and its clean-source rerun
[`campaign/20261011/`](comparator-offset-tran-extracted-feasibility/campaign/20261011/)
(issue #247), both described in the bench
[README](comparator-offset-tran-extracted-feasibility/README.md). Both are
experimental: each ran on the feasibility-only mismatch-capable netlist,
minted no record (`mints_record: false`) and has a null ratified total-offset
verdict (`ratified_total_offset_verdict: null`). The bench claims no signoff
item.

A supplemental, unscored bench,
[`comparator-kickback-10k/`](comparator-kickback-10k/) (issue #556), measures how
far each input still is from its source at the next decision, with 10 kΩ sources
and a repeating 8 MHz strobe, at 100 fF and 5 pF per input. It is for integrators
whose comparator inputs are package pins. The ratified kickback row (1 kΩ, one
decision edge) stays with `comparator-kickback/`.

Two benches can run away from the 1.65 V operating point (issue #556).
`--vcm` sets the input common mode of `comparator-offset-tran` and
`comparator-regeneration`, in volts or as `vdd-<volts>`. `--stair-scale` widens the
offset bench's ±5.04 mV staircase, which clips when the preamplifier loses gain near
a rail. Both are written into the record. `sim/dut.json` and the ratified 1.65 V rows
do not change.

[`package-pin-inputs.md`](package-pin-inputs.md) collects both sets of results for an
integrator to cite.

Metastability and kickback are first-class rows here, not appendices, per
[`CLAUDE.md`](../CLAUDE.md).

> **Current status: the device under test is a SCHEMATIC.** `sim/dut.json`
> binds [`design/comparator.spice`](../design/) (`comparator-dr0001`,
> `provenance: schematic`) — the xschem netlist of the topology
> [`spec/decision-records/DR-0001-comparator-topology.md`](../spec/decision-records/DR-0001-comparator-topology.md)
> decides: a static differential preamplifier into a StrongARM latch with
> isolation inverters and a NOR SR output latch. Records minted against it
> carry **no** placeholder banner and are real schematic-level measurements.
>
> Two limits on what they mean. **The target-specification table in
> [`README.md`](../README.md#target-specification-ratified-via-dr-0002)
> is ratified** (DR-0002, via the two-key ceremony on PR #74 per the
> operator ruling of 2026-10-02 on #3) — so a measurement is a
> *verdict* only where a scoring pass has scored it against the ratified bound,
> and the per-bench `checks` in each `tb.json` are measurement-sanity checks and
> corner-sensitivity anchors, not those bounds. Scoring has landed for the
> offset-σ row ([#24](https://github.com/2AMLogic/gf180-comparator/issues/24))
> and for the other rows ([#75](https://github.com/2AMLogic/gf180-comparator/issues/75));
> per-row verdicts are in the README Basis column and
> [`spec/evidence-ledger.md`](../spec/evidence-ledger.md). Records older than
> that scoring (and every `placeholder-v1` record) predate it and keep the
> "reference, not verdict" wording they were written with. Every
> *schematic* record is **without parasitics**: post-layout extraction
> can only add capacitance at the preamplifier output (which lowers the
> measured noise) and at the input (which raises the measured kickback), so
> the noise numbers are conservative and the kickback numbers are *not*.
>
> **Since #23 there is also a post-layout (extracted-netlist) binding.**
> `sim/dut.json`'s `comparator-dr0001-layout` entry binds the parasitic
> extraction of `layout/comparator.gds` (`provenance: extracted`,
> regenerated by `python3 layout/run_extract_sim.py`). Two benches are
> post-layout-runnable -- regeneration and kickback, the two the parasitic
> asymmetry most affects -- and their extracted records append alongside
> the schematic ones in the same `records/` directory, each carrying a
> **Post-layout delta** table against the newest schematic record and a
> per-corner `dut_vos_v` column (the probed systematic trip-point offset
> the overdrive ladder was referred to; see the benches' `tb_vosprobe.spice`).
> The two analog-partition benches (offset-MC, preamp-noise) are refused
> against the flat extraction: a flat netlist has no analog/latch
> partition, so those two support the schematic binding only (and
> `mk_klt_request.py` refuses them against an extracted DUT with the same
> message). The fleet path now reaches extracted bindings too (issue
> #374): `mk_klt_request.py --emit probe` / `--emit main --from-probe`
> implement the two-phase `dut_vos` referral -- the pattern issue #164
> shipped in `layout/pex/pex_measure.py`, which this production tool had
> not adopted until now -- so an extracted DUT's overdrive is referred to
> its own probed trip point on the fleet path as well.
> `./sim/characterize.sh postlayout` runs the whole campaign in one command
> (local ngspice, so on a workstation, not a shared dispatch worker).
>
> The earlier `placeholder-v1` records are still in `records/` and still carry
> their banner — `sim/` is append-only evidence, so nothing was rewritten. See
> [`sim/dut/README.md`](dut/README.md) for the binding contract.

## Cold start

Everything is stdlib Python plus ngspice; there is no virtualenv to create.

```bash
# 1. Install the pinned PDK (~5 GB). The hash is not decorative -- it IS the
#    device models, and it is checked before any point is simulated.
pip install ciel==2.6.1
ciel enable --pdk-family gf180mcu f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7

# 2. Install ngspice 46 or newer (Debian/Ubuntu: apt-get install ngspice).

# 3. Verify PDK, tools, pins and the DUT interface contract:
python3 sim/run_corners.py --check-env

# 4. Smoke the whole command surface -- one nominal point per bench, seconds:
./sim/characterize.sh smoke

# 5. Prove the HARNESS itself works, including the sabotage negative control:
./sim/selftest.sh

# 6. Reproduce every committed record (full 45-point PVT grid per bench):
./sim/characterize.sh characterize

# 7. Post-layout campaign (regenerates the extracted DUT first, then the
#    regeneration + kickback 45-point grids against it -- issue #23):
./sim/characterize.sh postlayout
```

`source sim/env.sh` exports the same PDK environment the harness resolved, so
an interactive `ngspice` or `xschem` session sees exactly what the runner
does.

If your PDK lives somewhere unusual, either set `GF180_PDK_PATH` (or the
conventional `PDK_ROOT` + `PDK` pair) or write a git-ignored
`sim/pdk.local.json`.

## Reproducing one record

Every record ends with the exact command that regenerates it. It is always:

```bash
python3 sim/run_corners.py <experiment-slug> -j 8
```

That local command covers the four original benches (`comparator-offset-mc`,
`comparator-preamp-noise`, `comparator-regeneration`, `comparator-kickback`) on
a workstation that has the pinned PDK and ngspice. It does **not** apply to
`comparator-offset-tran`, which is not wired into `run_corners.py` and is
fleet-only (see below). Shared dispatch workers must not run multi-corner or
Monte Carlo grids by hand: use the fleet path.

**Fleet path** (needs `klt` on `PATH` and `KLT_SIM_BACKEND=batch`;
`klt_record.py` refuses a local backend for a multi-unit grid):

```bash
KLT_SIM_BACKEND=batch python3 sim/tools/klt_record.py <bench> --label "<text>"
```

`mk_klt_request.py` (called by `klt_record.py`) builds the requests.
`comparator-preamp-noise` IS expressible for the fleet runner: issue #355
removed the earlier refusal, `mk_klt_request.py` routes the bench to
`noise_legs` (`expr` measurements — ngspice has no `.MEASURE NOISE` card to
write them as), and its newest record
([`20261114-035145782554-43526e3`](comparator-preamp-noise/records/20261114-035145782554-43526e3.md))
ran on the batch fleet. Current limits, stated as they are in the tools:
extracted DUT
bindings go through the two-phase fleet flow (issue #374): `klt_record.py`
drives `--emit probe`, dispatches the trip-point probe, then `--emit main
--from-probe` with each point's probed `dut_vos` baked in — so an extracted
(`comparator-dr0001-layout`) record can be minted on the fleet path as well
as the local `postlayout` path, and fleet records omit some secondary
quantities (each record lists which) — for `comparator-avg-power` that is
`reset_margin_ns`, whose `t_rst` `.meas` needs an interactive `let` the fleet
request schema has no position for (see that bench's README).
`comparator-offset-tran` pins ngspice to one
thread per unit (a `.control` block in its generated body) because the
runner's per-process threads oversubscribed the job instance (see its README).

A re-run mints a **new** record; it never overwrites one already committed.
`sim/` is an evidence trail, not a status page.

## Pinned toolchain

[`sim/toolchain.json`](toolchain.json) pins the toolchain and the harness
**checks it before simulating**, refusing to run on a mismatch (override with
`--allow-toolchain-drift`, which then stamps the drift into every record made
under it).

| pin | value | checked? |
|---|---|---|
| open_pdks | `f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7` | **exact** — the hash *is* the device models |
| ngspice | ≥ 46 (major) | floor |
| Python | ≥ 3.9 | floor |
| xschem | 3.4.7 | recorded only — `--check-env` reports the installed version but does not gate on it. `./design/netlist.sh` is what invokes xschem, and it runs outside the corner runner |

PDK variant: **gf180mcuD**, set in [`sim/pdk.json`](pdk.json).

## Corner grid

gf180mcu ships no single global process switch — each device family carries
its own `.lib` section — so a named corner here is a bundle of one section
per family. Full definitions and rationale:
[`sim/harness/README.md`](harness/README.md).

| axis | points |
|---|---|
| process | `tt`, `ff`, `ss`, `fs`, `sf` (the default `mos` set); `res_ff`, `res_ss` additionally in `full` |
| temperature | −40 °C, 27 °C, 125 °C |
| supply | 2.97 V, 3.30 V, 3.63 V (3.3 V ± 10 %) |

**45 points**, full factorial, per recorded run. Corner ids are
`<process>_<temp>c_<supply>v`, e.g. `ss_-40c_2.97v`.

Resistor corners are in the grid (and capacitor corners are not) because this
block's front-end gain rides on the poly load resistors and it has no
capacitor array — see the divergence table in the harness README.

## Directory convention

```
sim/<experiment-slug>/
  README.md                       method, provenance, and what was NOT ported
  testbench/tb.json               manifest: analyses, measurements, checks
  testbench/<name>.spice          netlist FRAGMENT (harness owns models/.temp/.control)
  records/<record-id>.md          the evidence record   <- append-only
  records/<record-id>.json        the same, machine-readable
  corners/<record-id>/<corner-id>.log   raw ngspice output, one per PVT point
  netlist-snapshots/<record-id>.spice   DUT + fragment exactly as simulated
```

`<record-id>` is `<UTC-YYYYmmdd-HHMMSSffffff>-<short-sha>` (microseconds;
a `.N` suffix is appended if the id was already taken). Older records use the
one-second `<UTC-YYYYmmdd-HHMMSS>-<short-sha>` form; both stay readable and
sort chronologically together.

**Run reservation (append-only guarantee).** Before any simulation starts,
the harness reserves `corners/<record-id>/` with an exclusive `mkdir`. If that
directory or any published record/snapshot with the id exists, a fresh id is
allocated; concurrent runs can never share one. The record, JSON twin and
snapshot are created with exclusive-create, and publication aborts (leaving
existing files untouched) rather than replace one. **Partial runs:** a run
killed or failing before publication leaves its reserved `corners/<id>/` logs
with no record; that directory is never reused, and is orphan evidence of an
aborted run, not a record.

## Record format

Every record states, in its header, everything needed to judge or reproduce
it:

- the **claim** it substantiates — and whether the row was scored against the
  ratified bound (see [#75](https://github.com/2AMLogic/gf180-comparator/issues/75)) or is reference only
  (older records keep the wording they were minted with);
- the **DUT** — id, provenance (`placeholder` / `schematic` / `extracted`),
  path and sha256;
- the **testbench** fragment and manifest sha256s;
- the **commit**, flagged loudly if the working tree was dirty — a
  dirty-tree record is not citable;
- the **PDK** variant and open_pdks hash, and the **toolchain** observed,
  plus any accepted drift;
- the **corner matrix** actually run and how many points completed;
- for a Monte-Carlo record, the **seed, draw count and σ derivation**
  (`CLAUDE.md` requires all three);
- the full per-corner result table, the grid spread, the per-axis corner
  sensitivity, the verdict, and the reproduction command.

### Fleet record correctness fields

A fleet record (`sim/tools/klt_record.py`) answers separate questions; a
consumer must read each from its own field and never infer one from another:

| question | field | meaning |
|---|---|---|
| did the whole requested grid execute? | `complete` | exact PVT/MC coverage of the bundled requests (#152) |
| is the provenance valid? | `citable` | clean, verified source identity (#151); a gitignored source staged into the record and committed in its own corner tree counts as pinned when sha256-matched (DR-0008) |
| is it citable reference evidence? | `reference` | `complete` and `citable` -- nothing more |
| did the latch decide correctly? | `decision_correctness.status` | functional decision checks (#273), regeneration and kickback only |
| does it meet the ratified row? | `within_target` / `within_stretch` | target compliance of the headline quantity |

`decision_correctness` (schema `decision-correctness/1`) evaluates every
latch-decision polarity check -- regeneration's `dout_*_first` (`max`, the
first strobe must decide low) and `dout_*_end` (`min`, the second strobe must
decide high, so the latch is proven to have flipped), kickback's `dout_*_end`
(the instance still decides correctly while kicked) -- at every expected
corner, against the `min`/`max` of the **generation-time** manifest the
record was minted from (`testbench.manifest_sha256`), not today's. It
carries the bounds used (`checks`), a `per_corner` breakdown (`pass` / `fail`
/ `missing` per check and per corner), `failures` (`corner`, `measurement`,
`phase`, `value`, bound) and `missing` (`corner`, `measurement`, `reason`).
The rollup `status` is:

- `pass` -- every expected corner was evaluated and every decision is correct;
- `fail` -- at least one finite decision is on the wrong side of its bound;
- `incomplete` -- no wrong decision observed, but a corner, measurement or
  manifest bound is missing, so correctness is **not** established.

**Downstream scoring consumers** (signoff envelopes, ledgers) must treat a
regeneration or kickback record as functionally verified **only** when
`decision_correctness.status == "pass"`; a `fail` or `incomplete` record may
still be cited as `reference` evidence of what the design did, but its delay
or kickback score must not be presented as a verified result. A record minted
before #273 has **no** `decision_correctness` field: treat that as *not
evaluated* (never as `pass`). Its archived reports and `derived` table can be
re-evaluated against its archived manifest by a consumer, but the historical
record itself is append-only evidence and is not rewritten. The Markdown
record's "Decision correctness" bullet and `decisions` table column are
rendered from the same structure.

Raw per-corner ngspice logs are committed alongside (`.gitignore` explicitly
un-ignores `sim/*/corners/**/*.log` for this reason), so a reader can check a
number against the tool's own output rather than against a table somebody
transcribed.

## Rules

- **No claim without a testbench.** A number that is not in a record under
  `sim/` is not a result.
- **PVT corners on every recorded result.** A single-corner run is a smoke
  test and writes no evidence.
- **`sim/` is append-only.** Add records; never edit or delete one. CI
  enforces this — see [Append-only enforcement](#append-only-enforcement).
- **A placeholder measurement is never a spec claim.** The provenance stamp
  is the mechanism, not the etiquette.
- **Do not relax a check to make a result pass.** A check that is wrong gets
  a documented recalibration citing the record it was calibrated from — the
  convention every `min_spread_pct_by_axis` floor here already follows.

## Append-only enforcement

`signoff/check_append_only_evidence.py` (issue
[#135](https://github.com/2AMLogic/gf180-comparator/issues/135)) is the
`evidence` step of `scripts/run-pdk-free-tests.sh`, so `npm test` and the
Signoff workflow run the same check. It compares two Git trees and fails,
naming the original path, if any committed **protected** file is deleted,
modified, changes Git mode or type, or is moved/renamed (a move is a deletion
plus an addition; Git rename detection is never used). Adding files is always
allowed, including a copy that keeps the original.

Protected path families, matched generically so a new experiment directory is
covered automatically:

| Path | Contents |
|------|----------|
| `sim/<experiment>/records/**` | evidence records and JSON twins |
| `sim/<experiment>/corners/**` | raw per-corner ngspice logs (incl. orphaned aborted-run logs) |
| `sim/<experiment>/netlist-snapshots/**` | netlists exactly as simulated |
| `sim/<experiment>/yield/**` | Monte-Carlo yield evidence |
| `sim/<experiment>/probes/**` | committed feasibility probe artifacts (reports, logs, refusals, and the `sources/` / `extract/` copies bundled into each probe) |
| `sim/corner-matrix/**/*.json` | item-5 corner-matrix revision envelopes |
| `manifests/artifacts/*.manifest.json` | stored-evidence manifests (issue [#331](https://github.com/2AMLogic/gf180-comparator/issues/331)); see [Stored evidence](#stored-evidence) |
| `layout/pex/artifacts/parasitic-attribution/<run-id>/**` | committed parasitic-attribution run archives (whole subtree, issue [#266](https://github.com/2AMLogic/gf180-comparator/issues/266)) |
| `layout/pex/artifacts/ground-c-budget/<run-id>/**` | committed ground-C budget run archives (whole subtree) |

Not protected: testbenches, `sim/harness/` and other tooling, experiment
`README.md` files, DUT and configuration sources, mutable `layout/` reports,
and the signoff manifest/report — those keep their existing re-pin/re-grade
contract in `signoff/README.md`.

**Probes are immutable but experimental.** Everything under an experiment's
`probes/` directory is an empirical result exactly as run, including the
`sources/` and `extract/` copies bundled into a probe (they are snapshots of the
inputs, not working files). Protection applies once a file is committed;
adding a new probe is always allowed. Protection does not promote a probe to
signoff evidence: probes mint no reference record, are not in the signoff
manifest, and signoff eligibility is unchanged. Editable testbench and DUT
sources stay outside `probes/`; correct a probe by adding a new probe
identifier and updating citations.

**Parasitic-study archives.** `<run-id>` is `YYYYMMDD-HHMMSS-<hex sha>`; only
those run directories under the two roots above are immutable, so the family
`README.md`, the study code, current `layout/` reports and other artifact
families stay editable. The size budget (`signoff/check_sim_size_budget.py`)
enumerates these roots too, with the same thresholds and allowlist. Correct an
archived run by adding a new run identifier, never by overwriting.

**Correcting evidence.** There is no allowlist or exception file. A wrong or
superseded result is corrected by adding a NEW run (a fresh `<record-id>`) or a
new revision (e.g. the `-r2` corner-matrix envelope next to the original), and
updating whatever cites it (manifest, README tables) to point at the new path.
The original stays byte-identical as the audit trail.

**Baselines.** In CI (`GITHUB_ACTIONS` or `CI` set) the event decides and the
check never skips:

- `pull_request`: merge-base(PR base SHA, PR head SHA) → PR head SHA. The
  checkout's synthetic merge commit is not used.
- `push` to `main`: the event's `before` → `after`, covering every commit in
  the push, forced pushes included.
- `merge_group`: the event's `base_sha` → `head_sha`, covering every queued
  commit in the group's merged result.
- Missing, malformed or unfetchable SHAs, an all-zero `before`, or any other
  event fail with a diagnostic. The workflow passes the SHAs as `env:` values
  and checks out with `fetch-depth: 0` plus an explicit fetch of each SHA.

Locally:

```
python3 signoff/check_append_only_evidence.py                 # merge-base(origin/main, HEAD) .. HEAD
python3 signoff/check_append_only_evidence.py --base origin/main --merge-base
python3 signoff/check_append_only_evidence.py --base <rev> [--head <rev>]
```

With no `--base`, if `origin/main` is missing, equals `HEAD`, or shares no
history with it, the check prints `SKIP (local-only)` and exits 0. A `--base`
or `--head` that does not resolve fails (exit 2). The check compares committed
trees, so commit your changes before running it.

## Stored evidence

New evidence bytes go to the fleet artifact store; git keeps a manifest and a
Markdown summary (issue [#331](https://github.com/2AMLogic/gf180-comparator/issues/331),
part of 2AMLogic/2am#5553). Evidence bytes are private and manifests are
public: a manifest is safe in this public repo, and only callers the broker
admits can fetch what it names. Runs committed before #331 stay in git
(manifest-forward only; history is not rewritten).

1. Write the run's raw outputs into git-ignored scratch (`sim/.work/...`, or
   anywhere outside the repo).
2. `python3 sim/run_store_evidence.py <bench> <run-id> <dir> --summary <summary.md>`
   puts every file with `klt artifact put` under the logical name
   `sim/<bench>/<kind>/<run-id>/<relative path>` (`--kind` is one of
   `records` (default), `corners`, `probes`, `yield`). It commits exactly
   `manifests/artifacts/<bench>-<run-id>.manifest.json` and
   `sim/<bench>/<kind>/<run-id>.md`, the summary with a "Stored evidence"
   table (name, size, sha256 per object). Zero-byte files cannot be stored
   and are listed there as empty.
3. **Configuration** is the environment only, read by `klt`:
   `KLT_ARTIFACT_BROKER` (set for agent sessions on fleet workers) and,
   optionally, `KLT_ARTIFACT_REPO`. There is no default, and no broker URL or
   bucket is written in this repo.
4. **Fail closed.** If the broker is unset or unreachable, `klt` lacks
   `artifact put`, or `klt` predates klayout-tools `7e3561f`, the writer
   exits 10 with nothing under `manifests/` or `sim/`; staged bytes stay in
   scratch. There is no option to commit the bytes instead.
5. **Verify.** `klt artifact verify <manifest>` (or
   `python3 scripts/check_artifact_manifests.py verify <manifest>`) re-hashes
   every entry against the store. `klt artifact get <manifest>#<name> -o <out>`
   fetches one object.

CI runs `python3 scripts/check_artifact_manifests.py check --tree HEAD` (the
`manifests` step of `scripts/run-pdk-free-tests.sh`): manifest schema, only
`artifact:<key>` URIs, no stored object's bytes (by `name`) also committed,
and nothing tracked under `sim/.work/`. CI cannot reach the broker, so it does
not hash-verify and says so.

Manifests `manifests/artifacts/*.manifest.json` are append-only evidence too:
they are in the protected set of `signoff/check_append_only_evidence.py`,
because a manifest is the only committed handle on bytes that live outside git.
The per-file `sim-size` budget is unchanged: manifests are outside `sim/`, and
summaries are small.

## Evidence size budget

Protected evidence is append-only, so every committed byte is permanent and is
paid for by every clone. `signoff/check_sim_size_budget.py` (issue
[#246](https://github.com/2AMLogic/gf180-comparator/issues/246)) is the
`sim-size` step of `scripts/run-pdk-free-tests.sh`. It lists the ten largest
tracked `sim/**` files and applies a per-file budget to protected paths (the
table above):

| Size of one protected file | Result |
|----------------------------|--------|
| up to 5 MiB | fine |
| over 5 MiB, up to 25 MiB | `WARN` (listed, exit 0) |
| over 25 MiB | `FAIL` unless allowlisted |

**Allowlist.** `signoff/sim_size_allowlist.json` maps a repo path to a
non-empty reason. An allowlisted file is exempt from the warning and the
failure and is printed as `GRANDFATHERED`. An entry with an empty reason, or
naming a path that is not a tracked protected file, fails the check. The six
reports above 5 MiB that predate the budget are listed there; none was
modified, moved or deleted. Add an entry only when the full file is the
evidence and no slimmer form exists, and say why in the reason.

**What is worth committing in full:** the evidence record and its JSON twin,
the netlist snapshots, the per-corner logs, and measurement values (the
per-corner results and Monte-Carlo samples the record cites). **Regenerable
bulk:** the tool-emitted `coverage` block (limit-key bookkeeping, not
measurement) and other dumps that a re-run of the committed request
reproduces. Prefer not to commit the latter in full.

**Proposing a slimmer report form.** Do not change the harness ad hoc. Open a
decision record from `spec/decision-records/TEMPLATE.md` stating the fields
kept and dropped, why the record's citations and the JSON-twin readers still
work, and how the dropped data is regenerated. A tool-side option (for example
omitting `coverage`) is a generic gap for the `2AMLogic/klayout-tools` tracker
under the friction protocol.
