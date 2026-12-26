# Using the comparator with inputs that are package pins

For an integrator whose comparator inputs go straight to pins, so the user picks the
input voltage and the source impedance. The first one is
[`gf180-tiny10-mcu`](https://github.com/2AMLogic/gf180-tiny10-mcu) (issue #556). It
plans to sample the comparator once per I/O clock, at up to 8 MHz.

Nothing here changes a ratified row. Those are in the
[target specification](../README.md#target-specification-ratified-via-dr-0002), at a
1.65 V input common mode and a 1 kΩ source.

## Read this first: the layout moves the switching point

At 1.65 V common mode, the [current extracted netlist `9685506d…`][xk10s] switches
**1.8 to 21.5 mV below zero differential** before random mismatch. Three corners have
a shift larger than 15 mV in magnitude, all at `ff`. They are `ff_27c_3.63v` (−16.1 mV),
`ff_125c_3.30v` (−17.9 mV) and `ff_125c_3.63v` (−21.5 mV). Across the 45 paired corners,
the largest absolute change from the [earlier netlist `796431fd…`][rl165n] is
0.134526 mV at `sf_125c_3.30v`, from −11.362674 to −11.497200 mV. The random spread
below is measured separately on the schematic.

**Absolute accuracy at the pins: unknown.** No record here measures a total error from
zero differential at the pins. A 1 mV step past the trip point shows speed, not
accuracy: +1 mV from zero can still give the wrong answer.

## Usable input common mode

A tested voltage counts as usable when all 45 PVT corners pass both tests:

1. **Spread.** The schematic 3σ mismatch spread, including the derived load-resistor
   term (`vos_3sig_total_cons_mv`), is at most 15 mV. N = 200 draws, seed 20260909.
2. **Timing.** The decision is correct within the 62.5 ns high phase of an 8 MHz
   strobe, with 1 mV of overdrive from the DUT's own trip point.

**Three tested schematic points pass both tests at all 45 corners.** They are
0.8 V, 1.65 V and VDD − 0.4 V. The highest verified point is 2.57, 2.90 or 3.23 V
at supplies of 2.97, 3.30 or 3.63 V, respectively. Both common-mode limits remain
open. At 0.7 V only timing is verified. At VDD − 0.3 V one corner has an incomplete
population and a supply leg is missing.

| input common mode | DUT | 3σ spread, total | 3σ spread, simulated only | mean offset | trip shift | delay at 1 mV | delay at 50 mV |
|---|---|---|---|---|---|---|---|
| 1.65 V | schematic | [2.994 to 3.795 mV][o165], worst `ff_125c_3.63v` | 2.808 to 3.515 mV | −0.126 to +0.118 mV | none | [0.580 to 1.673 ns][rs165], worst `ss_125c_2.97v` | 0.464 to 1.237 ns; within 1.5 ns at 45/45 |
| 1.65 V | extracted | not measured | not measured | not measured | [−21.488 to −1.807 mV][xk10s] on netlist `9685506d…` ([−21.363 to −1.799 mV][rl165n] on `796431fd…`) | [0.961 to 2.716 ns][rl165] (older netlist), worst `ss_125c_2.97v` | 0.766 to 2.034 ns (older netlist); within 1.5 ns at 38/45 |
| 0.8 V | schematic | [3.147 to 7.085 mV][o08], worst `ss_-40c_3.30v` | 2.940 to 7.044 mV | −0.156 to +0.360 mV | none | [0.585 to 1.509 ns][rs08], worst `ss_125c_2.97v` | 0.465 to 1.150 ns; within 1.5 ns at 45/45 |
| 0.8 V | extracted | not run | not run | not run | not run | not run | not run |
| VDD − 0.4 V | schematic | [3.175 to 13.901 mV][ov04], worst `ss_-40c_2.97v`; within 15 mV at 45/45 | 2.816 to 10.349 mV | −0.112 to +0.304 mV | none | [0.579 to 1.705 ns][rsv04], worst `ss_125c_2.97v` | 0.466 to 1.361 ns; within 1.5 ns at 45/45 |
| VDD − 0.4 V | extracted | not run | not run | not run | not run (trip probe returned at 1 of 3 supplies; no record) | not run | not run |
| 0.7 V | schematic | not run to a record (submitted, not admitted) | not run to a record | not run to a record | none | [0.599 to 1.556 ns][rs07], worst `ss_125c_2.97v`; decisions correct at 45/45 | 0.472 to 1.184 ns; within 1.5 ns at 45/45 |
| VDD − 0.3 V | schematic | `INCOMPLETE_POPULATION` at `ss_-40c_3.30v` (199 of 200 draws tripped, 30 of 45 corners returned) | no σ for that corner | no record | none | campaign not admitted | no record |
| VDD − 0.3 V | extracted | not run | not run | not run | not run | not run | not run |

The spacing between the three passing points is 0.85 V from 0.8 V to 1.65 V, then
0.92, 1.25 or 1.58 V to VDD − 0.4 V, depending on supply. Usability between
these points remains unknown. The table names the worst spread corner at each point. The slowest
1 mV decision occurs at `ss_125c_2.97v` at all three.

For comparison with the ratified 1.5 ns bound at 50 mV, all four schematic timing
records (including 0.7 V) are within 1.5 ns at 45/45 corners. On the older extracted netlist
at 1.65 V, 38/45 corners are within 1.5 ns, with a maximum of 2.034 ns at
`ss_125c_2.97v`.

**Three campaigns produced records on 2026-12-26.** The remaining schematic campaigns
(spread at 0.7 V, VDD − 0.4 V and VDD − 0.3 V, timing at 0.7 V and VDD − 0.3 V)
and the extracted ones (10 kΩ kickback at 1.65 V, regeneration at 1.65 V, 0.8 V
and VDD − 0.4 V) were submitted at commit
`a9a89b3` as 36 fleet jobs. The fleet admitted 14 of them between 08:34 and 10:28 UTC,
one every 2 to 28 minutes: its shared vCPU budget read −112 to −304 of 224 throughout,
with 10 to 14 launch reservations holding 320 to 448 vCPU, the oldest 31 hours old. Three
campaigns gathered all their jobs and are records; every other campaign did not, so no
other record was minted, and its requests regenerate deterministically from `a9a89b3`
with the commands in the three bench READMEs.

- **VDD − 0.4 V has a [3σ spread of 3.175 to 13.901 mV][ov04].** Every one of
  the 9,000 draws tripped inside the widened staircase. At `ss_-40c_2.97v` the
  spread is 10.35 mV simulated and 13.90 mV with the conservative load-resistor
  term. There the preamplifier gain has
  fallen to 3.5 and the latch term reads 3.36 mV 1σ. It is inside the 15 mV test at
  every corner and outside the 8 mV stretch at that one.
- **VDD − 0.3 V has no spread verdict.** The fleet returned 30 of 45 corners at
  the 3.30 V and 3.63 V supplies. At `ss_-40c_3.30v` one of 200 draws never
  tripped within the widened staircase. The bench drops that corner before deriving
  σ. The 2.97 V supply leg did not run.
- **0.7 V passes [timing][rs07] at all 45 corners.** Its spread campaign was not
  admitted, so the lower limit below 0.8 V remains undetermined.
- **The extracted DUT has a 10 kΩ record (below) and no regeneration record.** The
  regeneration probes at 1.65 V and VDD − 0.4 V each returned one supply; no main leg
  was admitted.
- **Re-extraction.** The delivered layout was re-extracted
  with klt 0.10.11 for these campaigns. The adapted DUT netlist is
  now sha256 `9685506d…` against the `796431fd…` the older extracted records cite.
  Same GDS, same 29 devices, same capacitances and same total resistance per net
  (`netlist_normalized_sha256` `6f800431…` in both); only the split of each net's
  resistance across its star legs differs, because klt's model revision 2 → 4 (klt #10571)
  no longer folds contact and via resistance into the legs. The 45-corner trip-point
  probe of the 10 kΩ record reads −21.488 to −1.807 mV at 1.65 V, against −21.363 to
  −1.799 mV on `796431fd…`. The committed extraction report is re-generated with it; the
  older records keep theirs.

**At 0.8 V the speed holds and the spread grows.** The preamplifier's gain falls from
11 to 27 at 1.65 V to 4.2 to 16 at 0.8 V. The latch's own contribution, 0.15 to 0.67 mV
1σ at 1.65 V, reaches the input less divided and reads 0.36 to 2.14 mV 1σ. The
whole-comparator 3σ spread roughly doubles at the slow corners: 7.09 mV at
`ss_-40c_3.30v` against 3.38 mV there at 1.65 V. It is still inside 15 mV at every
corner, and inside the 8 mV stretch at every corner. Every one of the 45 populations is
complete: all 9,000 draws tripped inside the widened staircase, none was lost. The mean
offset moves to −0.16 to +0.36 mV. Decision time is within 1.51 ns at 1 mV overdrive at
the worst corner, against 1.67 ns at 1.65 V, so the lower gain has not cost speed.

**The wider staircase is checked at 1.65 V.** The off-nominal records use a staircase
widened 5x, to ±25.2 mV in 0.8 mV steps, because the spread grows away from mid-supply.
Run at 1.65 V on the same seed, it reproduces the committed ±5.04 mV record
([`20261010-021500046481-d84e59d`][o165]) at every corner
([record `20261226-063534694188-748637d`][o165s5]): the simulated 3σ agrees
within −3.9 % to +3.5 % per corner (2.779 to 3.501 mV against 2.808 to 3.515 mV),
inside the 5 % precision of N = 200. The binding corner is the same. The scored total
including the derived load-resistor term was observed to read 1.9 % higher on average
(3.035 to 3.854 mV against 2.994 to 3.795 mV). The two runs also differ in toolchain
(at 3.30 V the reports record different model-library hashes and ngspice 46 against 47),
so this comparison alone does not assign that difference to the wider staircase. The
ratified 1.65 V row keeps its original record.

**What to expect beyond 0.8 V.** Speed barely changes while accuracy goes. The
input pair is NMOS, so its gain collapses at a low common mode, and the latch's own
offset then reaches the input almost undivided. One-corner scratch probes at
`ss_-40c_2.97v` gave a preamplifier gain of 26 at 1.65 V, 4.1 at 0.8 V and 0.5 at
0.7 V, and 1.3 at VDD − 0.37 V. They are not evidence. The 0.8 V record agrees with
their direction: its spread is widest at the slow, cold corner, where the gain is
lowest.

## Kickback into 10 kΩ at 8 MHz

[`comparator-kickback-10k/`](comparator-kickback-10k/) measures how far each input
still is from its source just before each decision, and the largest error within a
settled cycle. It does so at 100 fF and at 5 pF per input.

The [schematic][kb10s] and [extracted `9685506d…`][xk10s] records cover all
45 corners at 1.65 V common mode. The two sources are driven symmetrically about
1.65 V so their differential voltage is 1 mV above the DUT's own trip point.
The extracted trip point ranges from −21.488 to −1.807 mV. The 1 kΩ single-edge results are in
[`comparator-kickback/`](comparator-kickback/).

| DUT | input capacitance | settled error at each decision, per input | settled error, differential | largest error in a settled cycle, per input | largest differential error in a cycle | convergence residual | decides correctly |
|---|---|---|---|---|---|---|---|
| schematic | 100 fF | −214 to +1.5 nV | −4.5 to +33 nV | 8.6 to 17.7 mV | 0.82 to 1.54 mV | at most 1.8 nV | 45/45 |
| schematic | 5 pF | −17.9 to −7.5 µV | −0.7 to +252 nV | 0.35 to 0.71 mV | 40 to 75 µV | at most 0.5 nV | 45/45 |
| extracted | 100 fF | −10.5 to −0.31 µV | +0.17 to +1.62 µV | 12.1 to 21.9 mV | 0.49 to 0.95 mV | at most 0.92 nV | 45/45 |
| extracted | 5 pF | −18.1 to −5.6 µV | −0.42 to +0.28 µV | 0.47 to 0.87 mV | 25 to 44 µV | at most 0.43 nV | 45/45 |

- **Sample instant.** The strobe first rises at 62.5 ns and repeats every 125 ns. The
  reported settled error is read at 1437.4 ns, 100 ps before the 12th rising edge,
  after 11 decisions. The largest error is the maximum over the full cycle from
  1312.4 to 1437.4 ns, which holds one decision and one reset, so it does not by itself
  place the peak at the decision edge.
- **Convergence residual.** The largest change in the settled error between the samples
  at 1312.4 ns (after ten decisions) and 1437.4 ns (after 11), over both inputs and the differential. The bench drops a corner
  above 20 nV; none came near it.
- **Schematic settling.** At 100 fF the 1 ns RC forgets each kick before the next
  decision, so the settled error is nanovolts. The disturbance itself is large: the
  input moves up to 9 to 18 mV within a full cycle (the maximum, by corner), against the 4.5 to 10.0 mV the same
  schematic makes into 1 kΩ with the same 100 fF
  ([`20261011-195826615490-7e20c78`](comparator-kickback/records/20261011-195826615490-7e20c78.md)).
  At 5 pF the pin absorbs the charge, so the spike is 25 times smaller, but the 50 ns
  RC does not settle in the 62.5 ns half-period and a 7.5 to 18 µV error remains at
  the next decision.
- **Extracted settling.** At 100 fF each extracted input is 0.31 to 10.5 µV below
  its source at the sample instant. The schematic and extracted records compare
  the full DUTs. The [extraction report](../layout/lvs/comparator.extract-rc.json)
  gives 0.784455 fF of routing capacitance on each input, one possible contributor
  to the difference. At 5 pF the per-input settled errors overlap across the grid.
- **Not measured here.** Mismatch between the two source impedances, and an input that
  moves between decisions. The schematic differential settled error at 5 pF reaches +252 nV at
  `ss_-40c_2.97v`, where the two inputs settle 11.6 and 11.8 µV low.

## Consumer status

- **Specification read:** `gf180-tiny10-mcu`
  [`spec/target-spec.md` at `822e6d7`](https://github.com/2AMLogic/gf180-tiny10-mcu/blob/822e6d7e546e36cb63242fd6c3061c9877cbfe6e/spec/target-spec.md),
  the head of its `main`, read 2026-12-26. Its status line reads PARTIALLY RATIFIED
  on merge of its PR #11 (merged 2026-12-23), after the operator ratifies it, and
  proposed until then. The open rows O1 to O14 and every stretch entry are not
  ratified. Row A6 asks that the inputs are sampled on every I/O clock and the
  result reaches the status bit within 2 I/O clocks. Row A7 asks for at most
  15 mV (3σ). Both are open under O4, which asks for a stated source impedance and
  an error budget for the whole input path that adds offset, kickback and layout
  effects, across input voltage and with a repeating 8 MHz strobe. O4 does not name
  a 10 kΩ load; the 10 kΩ bench above is this block's own choice.
- **Registry read:** the `gf180-tiny10-mcu` entry in
  [`repos.yml` at `1d5f1db9`](https://github.com/2AMLogic/.loom/blob/1d5f1db98a72697813768d05839142ef396049d8/repos.yml#L2207-L2215)
  (head of `.loom` `main`, 2026-12-26; re-read 2026-12-26, previously `b62cdd5`) lists no
  `consumes` edge to this block, so [`spec/consumers.md`](../spec/consumers.md) has no
  section for it.

[o165]: comparator-offset-tran/records/20261010-021500046481-d84e59d.md
[rs165]: comparator-regeneration/records/20261009-194212777873-3617a0b.md
[rl165]: comparator-regeneration/records/20261002-202641-baeffe5.md
[rl165n]: comparator-avg-power/records/20261116-203811672880-81544ac.md
[rs08]: comparator-regeneration/records/20261226-054346607220-748637d.md
[o08]: comparator-offset-tran/records/20261226-063639592429-748637d.md
[o165s5]: comparator-offset-tran/records/20261226-063534694188-748637d.md
[rsv04]: comparator-regeneration/records/20261226-062318757690-748637d.md
[rs07]: comparator-regeneration/records/20261226-100414759673-a9a89b3.md
[ov04]: comparator-offset-tran/records/20261226-102837684741-a9a89b3.md
[xk10s]: comparator-kickback-10k/records/20261226-102800545992-a9a89b3.md
[kb10s]: comparator-kickback-10k/records/20261226-060858409396-748637d.md
