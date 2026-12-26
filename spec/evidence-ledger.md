# Evidence ledger for the target-specification table

Per-row result narrative relocated **verbatim** from the `Basis` column of the
[target-specification table](../README.md#target-specification-ratified-via-dr-0002)
(issue #130; pure relocation, no bound, stretch or verdict meaning changed).
Only relative link prefixes were adjusted for this file's location. The table
keeps the bound, stretch, method and a short current verdict per row. `sim/`
records stay append-only; this ledger summarizes them, it does not replace them.

## Offset sigma

Target: ≤ 15 mV, 3σ (input-referred, post-calibration-free) — Stretch: ≤ 8 mV, 3σ

Monte Carlo via gf180mcu's `sw_stat_mismatch`-based local-mismatch models (per-instance statistical mismatch, confirmed real and present on this PDK — not just global-process corners — by `gf180-sar-adc`'s [`sim/comparator-offset-mc/`](https://github.com/2AMLogic/gf180-sar-adc/tree/main/sim/comparator-offset-mc): `setseed <n>` then N = 150 draws per PVT point via a `dowhile` reset loop); the bound matches the sg13g2-comparator/sky130-comparator twin set so the three PDKs' eventual measured results are directly comparable, not because it was independently re-derived per PDK. `gf180-sar-adc`'s own *embedded* comparator (40/1 µm input-pair sizing, not a target this repo inherits) measured ≈ 3.84 mV 3σ offset at `tt`/27 °C, N = 150 — same-PDK context that this target is achievable at *some* sizing, nothing more. **Verdict — meets target and stretch at every corner** (scored against the ratified bound per [DR-0002](decision-records/DR-0002-target-spec-ratification.md), scoring pass tracked as [#24](https://github.com/2AMLogic/gf180-comparator/issues/24); static preamp + StrongARM latch per [DR-0001](decision-records/DR-0001-comparator-topology.md)): [`sim/comparator-offset-mc/records/20260910-124917-4805118.md`](../sim/comparator-offset-mc/records/20260910-124917-4805118.md) reports nominal 3σ = 2.80063 mV at `tt_27c_3.30v`, and 2.796–2.807 mV 3σ at every one of the 45 corners of the PVT grid — best case `fs_-40c_2.97v` at 2.79617 mV, worst case `sf_125c_3.30v` at 2.80688 mV, corner-invariant to within 0.4% — so every corner clears the ≤ 15 mV target and the ≤ 8 mV stretch. Method per this repo's evidence rules: N = 200 mismatch-only draws per corner (`sw_stat_mismatch` models, global process swept by the corner axis), `setseed 20260909` held common across all corners (common random numbers), 1-sigma of input-referred offset reported alongside the 3-sigma value, statistical precision 1/√(2N) = 5.0 % at N = 200, run counts/seed/derivation committed in the record; the campaign's negative control is `sim/selftest.sh`'s `--sabotage-corners` loop.

**Scope of the number above (issue #157).** The DC-sweep bench measures the analog
partition only, so 2.80 mV 3σ is the preamplifier's offset and a **lower bound** on
total input-referred offset. It excludes the StrongARM decision stage, which has no DC
operating point, and the `ppolyf_u_1k` load-pair mismatch (the PDK hard-sets `mis_r = 0`).
The additive bench that closes both,
[`sim/comparator-offset-tran/`](../sim/comparator-offset-tran/README.md), is a
whole-comparator transient Monte Carlo (preamp + StrongARM latch + SR latch) with
N = 200 draws per PVT point and seed 20260909 (the same seed as the DC bench). Its first
record ran a **reduced grid** (tt/ss/ff × −40/27/125 °C at 3.3 V, 9 points, kept as history); the
full 45-point grid is now measured and is the **current reference** (below). The
latch term is paired, measured on the same draw. On top of that it adds a
**derived, not simulated** load-R hand budget: σ(ΔR/R)_pair = A_R/√(WL) = 0.19 %,
from the foundry's commented-out `ppolyf_u` `par_r = 0.021 µm`. The scored variant
uses a 3× conservative A_R.

**Earlier campaign (historical, superseded by the full 45-point grid below): nine-point measured total** ([`sim/comparator-offset-tran/records/20261010-013540611508-4a4df37.md`](../sim/comparator-offset-tran/records/20261010-013540611508-4a4df37.md), fleet job `klt-sim-816fb60826f4`):

| 3σ input-referred offset (earlier nine-point run) | `tt_27c_3.30v` | 9-point range |
|---|---|---|
| DC bench, preamp only (record above) | 2.801 mV | 2.796–2.807 mV |
| whole comparator, simulated | 2.897 mV | 2.897–3.439 mV |
| **whole comparator + conservative load-R budget (scored)** | **3.146 mV** | **3.146–3.725 mV** (worst `ff_125c_3.30v`) |

The latch contribution, as a paired 1σ, is 0.333 mV at nominal and
0.203–0.608 mV across the grid. It is largest hot and fast, where the preamp gain
is lowest. The load-R term is 0.136 mV 1σ at nominal (0.409 mV conservative).
**The total is within the ≤ 15 mV target and the ≤ 8 mV stretch at 9/9 points**, so
the verdict above stands with the latch and load-R terms included. Not covered by that nine-point record:
fs/sf and the ±10 % supply points (now covered, below), and
layout-induced systematic offset (schematic DUT). The ratified bound is unchanged.

**Current reference: full 45-point grid** (issue #200;
[`sim/comparator-offset-tran/records/20261010-021500046481-d84e59d.md`](../sim/comparator-offset-tran/records/20261010-021500046481-d84e59d.md),
fleet jobs `klt-sim-ee7ad68415d2`, `klt-sim-a503009e268a`, `klt-sim-031f74d456a0`;
tt/ss/ff/fs/sf × −40/27/125 °C × 2.97/3.30/3.63 V, 45 points × N = 200, no failed unit):
the scored total (simulated whole-comparator mismatch **plus the derived, not simulated,
conservative load-R budget**) is **2.994–3.795 mV 3σ, worst `ff_125c_3.63v`**, within the ≤ 15 mV
target and the ≤ 8 mV stretch at **45/45** points; the purely simulated whole-comparator 3σ
is 2.808–3.515 mV, the paired latch 1σ 0.184–0.659 mV, the derived load-R 1σ (3×) 0.342–0.501 mV.
The ratified bound is unchanged. Item-5 scoring now uses this record for the offset row
(the preamp-only DC value stays as a separate diagnostic); the item-6 yield citation is
still the preamp-only DC samples (see `signoff/README.md`).

**The schematic passes the spread and timing tests at 0.8 V, 1.65 V and VDD − 0.4 V
across all 45 corners (issue #556).** Only the 1.65 V point is scored.
Usability between the tested points is unknown. At 0.8 V the same whole-comparator transient
Monte Carlo, on a staircase widened 5x to ±25.2 mV, gives a complete population at all
45 corners (N = 200, seed 20260909;
[`sim/comparator-offset-tran/records/20261226-063639592429-748637d.md`](../sim/comparator-offset-tran/records/20261226-063639592429-748637d.md)):
the scored total is 3.147–7.085 mV 3σ, worst `ss_-40c_3.30v`, where the preamplifier
gain has fallen to 4.3 and the latch term reads 2.14 mV 1σ. An earlier check of the
widened staircase at 1.65 V, on the same seed
([`20261226-063534694188-748637d`](../sim/comparator-offset-tran/records/20261226-063534694188-748637d.md)),
found the simulated 3σ within −3.9 % to +3.5 % per corner of the committed record
above, and the scored total observed 1.9 % higher on average; the two runs also differ in model
library and ngspice version, so that difference is not assigned to the staircase. Spread, trip shift and decision time at
each common mode are collected in
[`sim/package-pin-inputs.md`](../sim/package-pin-inputs.md), which also says which have
not been run. No bound is ratified away from 1.65 V and none is relaxed.

**VDD − 0.4 V (issue #556, unscored):** a record at VDD − 0.4 V
([`sim/comparator-offset-tran/records/20261226-102837684741-a9a89b3.md`](../sim/comparator-offset-tran/records/20261226-102837684741-a9a89b3.md),
commit `a9a89b3`, staircase ×5, N = 200, seed 20260909) gives a complete population at
all 45 corners: the scored total is 3.175–13.901 mV 3σ, within the 15 mV comparison at
45/45 and the 8 mV stretch at 44/45, worst `ss_-40c_2.97v` (10.35 mV simulated; gain 3.5,
latch term 3.36 mV 1σ there).

**Adjacent failing test points (issue #556, unscored).** The spread test fails at 0.7 V,
0.1 V below the lowest passing point, and at VDD − 0.3 V, 0.1 V above the highest. At 0.7 V, on a
staircase widened 20x to ±100.8 mV, a record
([`sim/comparator-offset-tran/records/20261226-125646495312-7ecfad8.md`](../sim/comparator-offset-tran/records/20261226-125646495312-7ecfad8.md),
commit `7ecfad8`, N = 200, seed 20260909) has a complete population at all 45 corners: the
scored total is 3.541 to 59.506 mV 3σ, over the 15 mV comparison at 6 of 45 corners
(`ss_-40c` and `sf_-40c` at each supply, worst `ss_-40c_2.97v`, where the preamplifier gain
is 0.62), within 15 mV at 39/45 and within the 8 mV stretch at 33/45. At VDD − 0.3 V, on a
staircase widened 10x to ±50.4 mV, a record
([`sim/comparator-offset-tran/records/20261226-150159190886-744c1c1.md`](../sim/comparator-offset-tran/records/20261226-150159190886-744c1c1.md),
commit `744c1c1`, N = 200, seed 20260909) has a complete population at 44 of 45 corners:
the scored total is 3.485 to 25.343 mV 3σ, and two are over 15 mV (`ss_-40c_3.30v` and
`ss_27c_2.97v`). The 15 corners of the 3.63 V supply are all within 15 mV, at most
7.747 mV at `ss_-40c_3.63v`. `ss_-40c_2.97v` returned 189 of 200 draws, 5 below and 6
above the staircase, so the bench derives no σ there and the record is a non-complete
diagnostic, not reference evidence. The record's 2.97 V and 3.30 V legs are the two
reports the second submission returned; their requests regenerate byte-identically, so
only the 3.63 V leg ran again. On a staircase widened 20x, the 2.97 V supply leg alone gives
that corner a complete population
([evidence](../sim/comparator-offset-tran/probes/20261226-d3e9c07-vdd03-spread20.md)): 3σ
93.750 mV with a preamplifier gain of 0.54 and a latch term of 24.3 mV 1σ. The same leg reads
4.468 mV at `fs_-40c_2.97v` on the 10x staircase and 15.603 mV on the 20x one, so the spread
at this common mode depends on the step. The spread verdicts apply to the 20x and 10x staircases
used at these two points. Only the 5x staircase has a comparison at 1.65 V.

The re-extracted DUT netlist (`9685506d…`) has the same devices, capacitances and
per-net resistance totals as the earlier extraction (`796431fd…`). The distribution
of resistance across each net's star legs differs. The current extraction is in
[`comparator.extract-rc.json`](../layout/lvs/comparator.extract-rc.json).

## Input-referred noise

Target: ≤ 1.0 mV rms, differential — Stretch: ≤ 0.6 mV rms, differential

ngspice `.noise` on the preamplifier with the latch held in reset, **total integrated output noise divided by measured DC gain** — the exact methodology of `gf180-sar-adc`'s [`sim/comparator-preamp-noise/`](https://github.com/2AMLogic/gf180-sar-adc/tree/main/sim/comparator-preamp-noise), whose own record documents a prior 200×-magnitude unit error from reporting ngspice's raw `sqrt(onoise_total)` directly instead of dividing by gain — this repo's future noise testbench applies the same divide-by-gain step and the same units caution. `gf180-sar-adc`'s embedded comparator measured ≈ 0.08–0.13 mV rms at its own sizing — same-PDK context on achievable magnitude, not a ported value. **First measurement of this repo's own design** ([DR-0001](decision-records/DR-0001-comparator-topology.md)): [`sim/comparator-preamp-noise/records/20260910-125200-4805118.md`](../sim/comparator-preamp-noise/records/20260910-125200-4805118.md) reports 91.25 µV rms at nominal, 128.8 µV rms worst-case across the grid (66.82 µV best-case `ss_-40c_2.97v` to 128.83 µV worst-case `ff_125c_3.63v`; the record's pass/fail column is PASS at all 45 corners). **Verdict — meets target and stretch at every corner** (scored against the ratified bound per [DR-0002](decision-records/DR-0002-target-spec-ratification.md), scoring pass tracked as [#75](https://github.com/2AMLogic/gf180-comparator/issues/75)): the worst-case corner clears the ≤ 1.0 mV rms target 7.8× and the ≤ 0.6 mV rms stretch 4.7×.

## Decision time vs. overdrive

Target: ≤ 1.5 ns at 50 mV overdrive, 3.3 V — Stretch: ≤ 0.8 ns at 50 mV overdrive

Transient decision-time-vs-overdrive sweep, methodology mirroring `gf180-sar-adc`'s [`sim/comparator-regeneration/`](https://github.com/2AMLogic/gf180-sar-adc/tree/main/sim/comparator-regeneration) (schematic-level sweep, plus a separate bespoke extracted-netlist script for post-layout margin once layout exists here). `gf180-sar-adc`'s DR-0015 provided the topology-class rationale this repo's own [DR-0001](decision-records/DR-0001-comparator-topology.md) re-derives independently. **First measurement of this repo's own design (historical — superseded as the bench's current same-DUT record by the #158 reverse-polarity re-run)**: [`sim/comparator-regeneration/records/20260910-125206-4805118.md`](../sim/comparator-regeneration/records/20260910-125206-4805118.md) reports 0.708 ns at nominal (`tt_27c_3.30v` 0.708061 ns), 0.464–1.237 ns across the grid (worst-case `ss_125c_2.97v`) — meets the target at every corner, misses the ≤ 0.8 ns stretch at 16 of 45 corners (slow/hot/low-supply slices of the grid). **Post-layout measurement** (#23): [`sim/comparator-regeneration/records/20261002-202641-baeffe5.md`](../sim/comparator-regeneration/records/20261002-202641-baeffe5.md) — the parasitic-extracted DUT (offset-referred ladder, per the methodology mirroring noted above) reports 1.158 ns at nominal (+63.6 % over schematic) and 2.034 ns worst-case at `ss_125c_2.97v` — the post-layout decision time MISSES this row's 1.5 ns target at 7 of 45 corners (1.553–2.034 ns, all slow/hot/low-supply; nominal 1.15807 ns stays inside), and the record's delta table documents the systematic layout trip-point offset (−1.8 to −21.6 mV across PVT) the extraction's routing asymmetry introduces. **Verdict — misses the ratified target at 7 of 45 post-layout corners; recorded miss, accepted as known at ratification** (scored against the ratified bound per [DR-0002](decision-records/DR-0002-target-spec-ratification.md), scoring pass tracked as [#75](https://github.com/2AMLogic/gf180-comparator/issues/75)): the schematic record meets the ≤ 1.5 ns target at all 45 corners (worst 1.237 ns) but misses the ≤ 0.8 ns stretch at 16 of 45; the post-layout record misses the ≤ 1.5 ns target at 7 of 45 corners (worst 2.034 ns) and the ≤ 0.8 ns stretch at 44 of 45 — the known gap DR-0002's Option A accepted at ratification ("accept the gap, record it as known", per that record's Consequences); this verdict records the miss against the ratified bound and relaxes nothing.
**Away from 1.65 V (issue #556, unscored):** an earlier record at a 0.8 V input common
mode ([`sim/comparator-regeneration/records/20261226-054346607220-748637d.md`](../sim/comparator-regeneration/records/20261226-054346607220-748637d.md))
and an earlier one at VDD − 0.4 V
([`sim/comparator-regeneration/records/20261226-062318757690-748637d.md`](../sim/comparator-regeneration/records/20261226-062318757690-748637d.md))
each decide correctly at 45/45 corners on the schematic: within 1.509 ns at 1 mV
overdrive and 1.150 ns at 50 mV at 0.8 V, and within 1.705 ns and 1.361 ns at
VDD − 0.4 V, worst `ss_125c_2.97v` at both. A record at 0.7 V
([`sim/comparator-regeneration/records/20261226-100414759673-a9a89b3.md`](../sim/comparator-regeneration/records/20261226-100414759673-a9a89b3.md),
commit `a9a89b3`, 45/45, no wrong decision) also decides correctly at every corner: within
1.556 ns at 1 mV overdrive and 1.184 ns at 50 mV, worst `ss_125c_2.97v`. A record at VDD − 0.3 V
([`sim/comparator-regeneration/records/20261226-152728403688-744c1c1.md`](../sim/comparator-regeneration/records/20261226-152728403688-744c1c1.md),
commit `744c1c1`, 45/45, no wrong decision) also decides correctly at every corner: within
1.829 ns at 1 mV overdrive and 1.431 ns at 50 mV, worst `ss_125c_2.97v`. No bound is
ratified at any of these common modes; the 1.5 ns figure is shown for reference only.
**Extracted, on the current netlist (issue #556, supplemental and unscored):** the
delivered layout re-extracted with the current klt gives DUT netlist `9685506d…`. Its trip
point is probed at all 45 corners at 1.65 V, 0.8 V and VDD − 0.4 V, and each forward ladder
is a record. At 1.65 V the record
([`sim/comparator-regeneration/records/20261226-191215665346-74fb68e.md`](../sim/comparator-regeneration/records/20261226-191215665346-74fb68e.md),
regraded at commit `74fb68e`, 45/45, decisions correct at 45/45) reads a trip point of −21.508 to
−1.797 mV and every corner deciding correctly at 50 mV and at 1 mV overdrive: within
2.029 ns at 50 mV (38 of 45 within the 1.5 ns comparison) and 2.724 ns at 1 mV, worst
`ss_125c_2.97v`, agreeing with the older netlist's record above to within 39 ps per corner.
At 0.8 V the record
([`20261226-191216923384-74fb68e`](../sim/comparator-regeneration/records/20261226-191216923384-74fb68e.md),
40 of 45) reads a trip point of −78.268 to −11.038 mV, measured with the probe's ramp
widened to ±100 mV because the committed ±40 mV ramp found no crossing at 9 of its 30
corners; all nine switch at −32.7 to −71.2 mV. At the 40 recorded corners every decision
at 1 mV and 50 mV is correct, within 2.483 ns and 1.887 ns. At VDD − 0.4 V the record
([`20261226-191218001373-74fb68e`](../sim/comparator-regeneration/records/20261226-191218001373-74fb68e.md),
41 of 45) reads a trip point of −21.388 to −3.598 mV; at the 41 recorded corners every
decision at 50 mV is correct, within 1.733 ns, and every decision at 1 mV within 2.227 ns.

The 0.8 V and VDD − 0.4 V records are non-complete diagnostics, and the units they leave
out are forward failures the harness does not hide. At 0.8 V, on the forward 0.1 mV rung,
`ss_-40c_2.97v`, `ss_27c_3.30v`, `ss_125c_3.30v` and `ss_125c_3.63v` are still LOW at 55 ns,
and `ss_-40c_3.63v` is already HIGH at the first strobe, a wrong decision. At VDD − 0.4 V
the first strobe already decides HIGH, so the decision is wrong, at 1 mV and 0.1 mV at
`ss_-40c_2.97v` and `ss_-40c_3.30v` (their 1 mV timing is unverified), and at 0.1 mV at
`ss_27c_2.97v` and `ss_125c_2.97v`. The record's functional rollup counts those units as missing,
not as wrong; the per-corner outcome is in the archived probe summaries
([0.8 V](../sim/comparator-regeneration/probes/20261226-360eebe-0p8v-wide.md),
[VDD − 0.4 V](../sim/comparator-regeneration/probes/20261226-88033b6-vdd04.md),
[1.65 V](../sim/comparator-regeneration/probes/20261226-360eebe-x165.md)), whose 1 mV and
50 mV delays at all 45 corners the records reproduce where they have a point.

Why these are records now. klt had marked every unit `error` because the supplemental reverse-polarity 0.1 mV card never reached its target (the probe-versus-strobed trip-point
convention of issue #164), so no point was derived although the forward rungs resolved. The
bench decided that an unreached supplemental rung does not void a unit whose forward rungs
resolved: the request declares the two reverse timing cards `on_unreached: "null"`, the recorder applies klt's
own rule to the earlier reports, nothing is inferred for the rung, and the record names it
as unavailable (0.1 mV established at 1 of 45 corners at 1.65 V, 0 of 40 at 0.8 V, 2 of 41
at VDD − 0.4 V). The three records regrade the archived fleet reports with no new
simulation; each names the original execution's manifest, commit and klt versions. No ratified bound, scored
quantity or manifest check changed, and the scored post-layout citation above stays on
`20261002-202641-baeffe5`.

## Kickback

Target: ≤ 5 mV disturbance into a 1 kΩ source impedance at the input nodes, single decision edge — Stretch: ≤ 2 mV

Drive the input nodes from a floating, high-impedance bias through a realistic RC (not an ideal voltage source, which would falsely report ≈ 0 kickback) — the methodology of `gf180-sar-adc`'s [`sim/comparator-kickback/`](https://github.com/2AMLogic/gf180-sar-adc/tree/main/sim/comparator-kickback). That repo's own preamp-isolated topology (per DR-0015) measured a near-zero kickback residual — same-PDK context that a preamp-ahead-of-latch topology *can* hit this bound, not evidence this repo's own topology will at its own sizing. **Earlier positive-node-only schematic measurement (historical) of this repo's own design** ([DR-0001](decision-records/DR-0001-comparator-topology.md); superseded as the latest schematic record by the both-node record cited under Node coverage below): [`sim/comparator-kickback/records/20260910-125341-4805118.md`](../sim/comparator-kickback/records/20260910-125341-4805118.md) reports 7.60 mV at nominal (`tt_27c_3.30v` 7.59853 mV), 4.53–10.01 mV across the grid (`kick_1k_peak_mv`, best `ss_-40c_2.97v`, worst `sf_-40c_3.63v`) — misses the ≤ 5 mV target at 44 of 45 corners and the ≤ 2 mV stretch at every corner; named in DR-0001 as the gap most likely to need revisiting first. **Post-layout measurement** (#23): [`sim/comparator-kickback/records/20261002-211343-6346fad.md`](../sim/comparator-kickback/records/20261002-211343-6346fad.md) — the parasitic-extracted DUT reports 10.03 mV at nominal (+32 % over schematic) and 8.49–14.58 mV across the grid: exactly the worsening-not-improving direction `design/README.md`'s parasitic asymmetry note predicts (input-node routing capacitance adds to the injected charge). Recorded as data per that note's own instruction — the record's delta table carries the full schematic-vs-extracted comparison. **Verdict — misses the ratified target at every post-layout corner (and at 44 of 45 schematic corners); recorded miss, accepted as known at ratification** (scored against the ratified bound per [DR-0002](decision-records/DR-0002-target-spec-ratification.md), scoring pass tracked as [#75](https://github.com/2AMLogic/gf180-comparator/issues/75)): post-layout `kick_1k_peak_mv` spans 8.49–14.58 mV (nominal 10.03 mV, +32 % over schematic), so all 45 post-layout corners exceed the ≤ 5 mV target and every corner of both records exceeds the ≤ 2 mV stretch — the known gap DR-0002's Option A accepted at ratification ("accept the gap, record it as known", per that record's Consequences); this verdict records the miss against the ratified bound and relaxes nothing. **Node coverage (#160)**: every kickback record cited above measures the positive 1 kohm input node only (partial node coverage). The bench now also measures the negative node and scores the row-facing peak as the maximum of both (see `sim/comparator-kickback/README.md`); the both-node schematic 45-corner record is [`sim/comparator-kickback/records/20261011-195826615490-7e20c78.md`](../sim/comparator-kickback/records/20261011-195826615490-7e20c78.md) (positive node sets the aggregate at 45/45 corners, negative node 4.24-9.91 mV vs positive 4.53-10.01 mV; 1/45 within target, 0/45 within stretch; no bound changed), and extracted both-node evidence remains PENDING as a further follow-up. No cited number above is reinterpreted.

**10 kΩ source, repeating 8 MHz strobe (issue #556, unscored).** A separate bench,
[`sim/comparator-kickback-10k/`](../sim/comparator-kickback-10k/README.md), covers inputs
that are package pins. It does not score this row, whose source is 1 kΩ and whose
stimulus is one decision edge. Its first 45-corner record
([`sim/comparator-kickback-10k/records/20261226-060858409396-748637d.md`](../sim/comparator-kickback-10k/records/20261226-060858409396-748637d.md),
schematic, 1.65 V) measures the settled input error at 1437.4 ns, 100 ps before the 12th
rising strobe edge, and the largest disturbance over the full cycle (decision and reset)
from 1312.4 to 1437.4 ns: with 100 fF per input the inputs recover to within −214 to
+1.5 nV, with a full-cycle maximum of 8.6 to 17.7 mV by corner; with 5 pF the full-cycle
maximum is only 0.35 to 0.71 mV but a −17.9 to −7.5 µV settled error remains. Both
instances decide correctly at 45/45 corners. No bound is ratified for this condition.

**Extracted (issue #556, unscored).** At 1.65 V common mode the bench drives a
differential voltage 1 mV above the DUT's probed trip point. The trip point ranges
from −21.488 to −1.807 mV on re-extracted netlist `9685506d…` (commit `a9a89b3`).
[`20261226-102800545992-a9a89b3`](../sim/comparator-kickback-10k/records/20261226-102800545992-a9a89b3.md)
reports a settled error at 100 fF of −10.5 to −0.31 µV per input and +0.17 to
+1.62 µV differentially. Across both inputs and all corners, the full-cycle peaks
span 12.1 to 21.9 mV per input. The differential peak spans 0.49 to 0.95 mV.
With 5 pF the settled errors are −18.1 to −5.6 µV
per input and −0.42 to +0.28 µV differentially. The full-cycle peaks are 0.47 to
0.87 mV per input and 25 to 44 µV differentially. At 100 fF the schematic per-input
settled errors are on the nanovolt scale and the extracted errors are on the microvolt
scale. Input routing capacitance (0.784455 fF per input) may contribute. The comparison
changes the entire DUT, leaving the cause unresolved. Both load cases decide correctly
at 45/45 corners. The largest convergence residual is 0.92 nV.

## Supply / power

Target: 3.3 V ±10% (`nfet_03v3`/`pfet_03v3`); ≤ 1 mW average, one decision per clock edge at a stated clock rate (TBD) — Stretch: ≤ 500 µW average

Device-flavor axis settled directly against the installed model file: gf180mcu ships exactly `nfet_03v3`/`pfet_03v3`, `nfet_05v0`/`pfet_05v0`, `nfet_06v0`/`pfet_06v0` (plus `_dss`/`_nvt` variants) — no sub-3.3 V core flavor exists in this PDK at all, per `gf180-sar-adc`'s [DR-0004](https://github.com/2AMLogic/gf180-sar-adc/blob/main/spec/decision-records/DR-0004-device-flavor.md), which greps that file directly. This corroborates this repo's own `CLAUDE.md` ("3.3 V primary; 5 V flavor only via decision record," the same rail discipline as `gf180-opamp`) independently. Power bound (≤ 1 mW target, ≤ 500 µW stretch) is first-principles engineering judgment, matching the twin set's convention. **First measurement of this repo's own design (historical)** ([DR-0001](decision-records/DR-0001-comparator-topology.md)): [`sim/comparator-regeneration/records/20260910-125206-4805118.md`](../sim/comparator-regeneration/records/20260910-125206-4805118.md) reports a 28.5 µA mean static current (27.7–29.7 µA across the grid; nominal `tt_27c_3.30v` 28.447 µA ≈ 93.9 µW at 3.3 V). **Verdict — static power meets target and stretch at every corner; the average-power bound as written is not fully scored** (scored against the ratified bound per [DR-0002](decision-records/DR-0002-target-spec-ratification.md), scoring pass tracked as [#75](https://github.com/2AMLogic/gf180-comparator/issues/75)): the measured static current alone sits ≈ 10× inside the ≤ 1 mW target and ≈ 5× inside the ≤ 500 µW stretch at every corner, but the ratified bound is *average* power for one decision per clock edge at a stated clock rate — that rate is still TBD in this row, so the dynamic (per-decision switching) component is not covered by this static measurement and no clock rate is invented here; choosing one is a spec change requiring a decision record per [`spec/README.md`](README.md).
