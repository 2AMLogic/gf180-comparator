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

**At every corner the 0.8 V trip point is further below zero than at 1.65 V.**
The [±40 mV probe][p08] timed 21 of the 30 corners it ran. At the same slew, the
[±100 mV probe][p08w] found the 9 missed crossings between −71.2 and −32.7 mV, below
the original search start of −32 mV. It also timed the 15 previously unrun corners on
the 3.63 V supply. Across all 45 corners the trip point ranged from −78.268 to −11.038 mV. With each
rung referred to that trip point, the extracted comparator decides correctly at 1 mV and at
50 mV at all 45 corners: in 0.966 to 2.483 ns at 1 mV, worst `ss_125c_2.97v`, and 0.765
to 1.887 ns at 50 mV. Its [record][x08r] carries 40 of the 45 corners; the other five,
all `ss`, are named below.

**The extracted ladders are records.** At 1.65 V the [record][x165r] covers all 45
corners. The record at [0.8 V][x08r] covers 40 of 45 and the one at [VDD − 0.4 V][xv04r] 41 of 45.
Both are non-complete diagnostics: at five and four `ss` corners a **forward** card never
reached its target, so the harness keeps those units failed. All three are supplemental and
unscored. At 0.8 V, on the forward 0.1 mV rung,
`ss_-40c_2.97v`, `ss_27c_3.30v`, `ss_125c_3.30v` and `ss_125c_3.63v` are still LOW at 55 ns,
and `ss_-40c_3.63v` is already HIGH at the first strobe (18 ns), a wrong decision. At
VDD − 0.4 V the first strobe already decides HIGH, so the decision is wrong, at 1 mV and
0.1 mV at `ss_-40c_2.97v` and `ss_-40c_3.30v`, and at 0.1 mV at `ss_27c_2.97v` and
`ss_125c_2.97v`. Their 1 mV and
50 mV delays, where the raw reports timed them, are in the probe summaries the table cites.

**Absolute accuracy at the pins: unknown.** No record here measures a total error from
zero differential at the pins. A 1 mV step past the trip point shows speed, not
accuracy: +1 mV from zero can still give the wrong answer.

## Usable input common mode

**The schematic passes both tests at 0.8 V, 1.65 V and VDD − 0.4 V across all 45
corners.** The rail-relative point is 2.57, 2.90 or 3.23 V at supplies of
2.97, 3.30 or 3.63 V, respectively.

A tested voltage counts as usable when all 45 PVT corners pass both tests:

1. **Spread.** The schematic 3σ mismatch spread, including the derived load-resistor
   term (`vos_3sig_total_cons_mv`), is at most 15 mV. N = 200 draws, seed 20260909.
2. **Timing.** The decision is correct within the 62.5 ns high phase of an 8 MHz
   strobe, with 1 mV of overdrive from the DUT's own trip point.

The adjacent failing test points are each 0.1 V from a passing point. At [0.7 V][o07],
0.1 V below 0.8 V, 6 of 45 corners exceed 15 mV. At [VDD − 0.3 V][ov03r], 0.1 V above
VDD − 0.4 V, 2 of the 44 corners with a complete population exceed 15 mV. One corner,
`ss_-40c_2.97v`, has no σ: 11 of its 200 draws tripped outside the 10x staircase.

Usability between the tested points is unknown. The gaps between passing points are
0.85 V from 0.8 V to 1.65 V and 0.92, 1.25 or 1.58 V from 1.65 V to VDD − 0.4 V.
The current extracted netlist has a measured trip point at all 45 corners at 1.65 V,
0.8 V and VDD − 0.4 V, and a forward ladder ran at each. Each is now a record on
`9685506d…`: [all 45 corners at 1.65 V][x165r], 40 of 45 at [0.8 V][x08r] and 41 of 45 at
[VDD − 0.4 V][xv04r]. The three were minted from the archived fleet reports without new
simulation, after the bench decided that an unreached supplemental rung does not void a
unit whose scored rungs resolved (below). The older netlist's 1.65 V record stays the
scored post-layout citation.

| input common mode | DUT | 3σ spread, total | 3σ spread, simulated only | mean offset | trip shift | delay at 1 mV | delay at 50 mV |
|---|---|---|---|---|---|---|---|
| 1.65 V | schematic | [2.994 to 3.795 mV][o165], worst `ff_125c_3.63v` | 2.808 to 3.515 mV | −0.126 to +0.118 mV | none | [0.580 to 1.673 ns][rs165], worst `ss_125c_2.97v` | 0.464 to 1.237 ns; within 1.5 ns at 45/45 |
| 1.65 V | extracted | not measured | not measured | not measured | [−21.508 to −1.797 mV][x165p] at all 45 corners on netlist `9685506d…` ([−21.488 to −1.807 mV][xk10s] by the 10 kΩ probe; [−21.363 to −1.799 mV][rl165n] on `796431fd…`) | [0.958 to 2.724 ns][x165p], worst `ss_125c_2.97v`; decisions correct at 45/45; [record][x165r] at 45/45 on `9685506d…`. [0.961 to 2.716 ns][rl165] is the older netlist's record | 0.761 to 2.029 ns; within 1.5 ns at 38/45; record at 45/45 (older netlist's record: 0.766 to 2.034 ns, 38/45) |
| 0.8 V | schematic | [3.147 to 7.085 mV][o08], worst `ss_-40c_3.30v` | 2.940 to 7.044 mV | −0.156 to +0.360 mV | none | [0.585 to 1.509 ns][rs08], worst `ss_125c_2.97v` | 0.465 to 1.150 ns; within 1.5 ns at 45/45 |
| 0.8 V | extracted | not measured | not measured | not measured | [−78.268 to −11.038 mV][p08w] at all 45 corners on the widened ±100 mV ramp (the ±40 mV probe timed 21: [−31.107 to −11.038 mV][p08]) | [0.966 to 2.483 ns][p08w], worst `ss_125c_2.97v`; decisions correct at 45/45; [record][x08r] at 40/45; five `ss` corners fail the forward 0.1 mV rung | 0.765 to 1.887 ns; within 1.5 ns at 38/45; record at 40/45 |
| VDD − 0.4 V | schematic | [3.175 to 13.901 mV][ov04], worst `ss_-40c_2.97v`; within 15 mV at 45/45 | 2.816 to 10.349 mV | −0.112 to +0.304 mV | none | [0.579 to 1.705 ns][rsv04], worst `ss_125c_2.97v` | 0.466 to 1.361 ns; within 1.5 ns at 45/45 |
| VDD − 0.4 V | extracted | not measured | not measured | not measured | [−21.388 to −3.598 mV][pxv04r] at all 45 corners, by supply −14.488 to −3.598, −17.908 to −4.948 and −21.388 to −6.118 mV | [0.953 to 2.676 ns][pxv04r], worst `ss_125c_2.97v`; decisions correct at 43/45 (`ss_-40c_2.97v` and `ss_-40c_3.30v` decide wrong at 1 mV); [record][xv04r] at 41/45 | 0.756 to 2.092 ns; within 1.5 ns at 37/45; decisions correct at 45/45; record at 41/45 |
| 0.7 V | schematic | [3.541 to 59.506 mV][o07], worst `ss_-40c_2.97v`; **over 15 mV at 6/45 corners** | 2.897 to 59.502 mV | −0.320 to +2.560 mV | none | [0.599 to 1.556 ns][rs07], worst `ss_125c_2.97v`; decisions correct at 45/45 | 0.472 to 1.184 ns; within 1.5 ns at 45/45 |
| VDD − 0.3 V | schematic | [3.485 to 25.343 mV][ov03r], worst `ss_-40c_3.30v`; **over 15 mV at 2/44 corners with a σ**; no σ at `ss_-40c_2.97v` (189 of 200 draws inside the 10x staircase; [93.750 mV on the 20x][ov03s20]) | 2.775 to 20.333 mV (44 corners) | −0.192 to +0.512 mV (44 corners) | none | [0.583 to 1.829 ns][rsv03], worst `ss_125c_2.97v`; decisions correct at 45/45 | 0.470 to 1.431 ns; within 1.5 ns at 45/45 |
| VDD − 0.3 V | extracted | not run | not run | not run | not run | not run | not run |

The table names the worst spread corner and the slowest 1 mV decision at each point.
The slowest 1 mV decision occurs at `ss_125c_2.97v` at every point with a timing record.
The widest spread occurs at `ss_-40c` at every point except 1.65 V.

For comparison with the ratified 1.5 ns bound at 50 mV, all five schematic timing
records (including 0.7 V and VDD − 0.3 V) are within 1.5 ns at 45/45 corners. On the older extracted
netlist at 1.65 V, 38/45 corners are within 1.5 ns, with a maximum of 2.034 ns at
`ss_125c_2.97v`.

**Why the spread increases away from 1.65 V.** The NMOS input pair has less gain at
the outer test points. The decision stage's own offset reaches the input divided by
that gain. At 1.65 V the preamplifier gain is 11.5 to 26.7 over the grid; at 0.8 V it is
4.2 to 15.9, at VDD − 0.4 V 3.5 to 22.4, and at 0.7 V 0.62 to 9.1. At `ss_-40c_2.97v`
the latch term reads 0.18 mV 1σ at 1.65 V, 2.13 mV at 0.8 V and 19.8 mV at 0.7 V.
Speed holds while accuracy goes: at 0.7 V the decision at 1 mV overdrive is still within
1.56 ns at every corner. The corners over 15 mV at 0.7 V are `ss_-40c` and `sf_-40c` at
all three supplies; the other 39 are within 15 mV and 33 within 8 mV. At VDD − 0.3 V the
two corners over 15 mV are `ss_-40c_3.30v` (25.343 mV, gain 2.1, latch term 6.8 mV 1σ)
and `ss_27c_2.97v` (20.718 mV, gain 2.1). At `ss_-40c_2.97v` the gain over the returned
draws is 0.48 and 11 of 200 draws tripped outside ±50.4 mV, so no σ is derived there on
the 10x staircase. On the [20x staircase][ov03s20] all 200 draws of that corner trip
inside ±100.8 mV: the gain is 0.54, the latch term 24.3 mV 1σ, and the 3σ is 93.750 mV.

**The staircase at the edges.** The off-nominal records widen the input staircase,
because the spread grows away from mid-supply. VDD − 0.4 V uses 5x (±25.2 mV in 0.8 mV
steps), VDD − 0.3 V 10x (±50.4 mV in 1.6 mV steps) and 0.7 V 20x (±100.8 mV in 3.2 mV
steps). Every one of the 9,000 draws at 0.7 V tripped inside its staircase; the largest
trip is 64.0 mV. Both spread columns use the same quantized trip points and subtract
the step's quantization variance (step²/12) before computing 3σ. At VDD − 0.3 V,
`ss_27c_2.97v` gives 20.718 mV total and 15.551 mV simulated-only on the 10x
staircase. The two failures at VDD − 0.3 V and the six at 0.7 V apply to the 10x
and 20x staircases, respectively. Their sensitivity to step size is unmeasured.
Only the 5x staircase was compared with the original at 1.65 V.

**At 0.8 V the speed holds and the spread grows.** The latch's own contribution, 0.15 to
0.67 mV 1σ at 1.65 V, reaches the input less divided and reads 0.36 to 2.14 mV 1σ. The
whole-comparator 3σ spread roughly doubles at the slow corners: 7.09 mV at
`ss_-40c_3.30v` against 3.38 mV there at 1.65 V. It is still inside 15 mV at every
corner, and inside the 8 mV stretch at every corner. Every one of the 45 populations is
complete: all 9,000 draws tripped inside the widened staircase, none was lost. The mean
offset moves to −0.16 to +0.36 mV. Decision time is within 1.51 ns at 1 mV overdrive at
the worst corner, against 1.67 ns at 1.65 V, so the lower gain has not cost speed.

**The wider staircase is checked at 1.65 V.** Run at 1.65 V on the same seed, the 5x
staircase reproduces the committed ±5.04 mV record
([`20261010-021500046481-d84e59d`][o165]) at every corner
([record `20261226-063534694188-748637d`][o165s5]): the simulated 3σ agrees
within −3.9 % to +3.5 % per corner (2.779 to 3.501 mV against 2.808 to 3.515 mV),
inside the 5 % precision of N = 200. The binding corner is the same. The scored total
including the derived load-resistor term was observed to read 1.9 % higher on average
(3.035 to 3.854 mV against 2.994 to 3.795 mV). The two runs also differ in toolchain
(at 3.30 V the reports record different model-library hashes and ngspice 46 against 47),
so this comparison alone does not assign that difference to the wider staircase. The
ratified 1.65 V row keeps its original record.

**Three campaigns produced records in the first submission on 2026-12-26.** The
remaining schematic campaigns (spread at 0.7 V, VDD − 0.4 V and VDD − 0.3 V, timing at
0.7 V and VDD − 0.3 V) and the extracted ones (10 kΩ kickback at 1.65 V, regeneration at
1.65 V, 0.8 V and VDD − 0.4 V) were submitted at commit `a9a89b3` as 36 fleet jobs. The
fleet admitted 14 of them between 08:34 and 10:28 UTC, one every 2 to 28 minutes: its
shared vCPU budget read −112 to −304 of 224 throughout, with 10 to 14 launch
reservations holding 320 to 448 vCPU, the oldest 31 hours old. Three campaigns gathered
all their jobs and are records; every other campaign did not, so no other record was
minted, and its requests regenerate deterministically from `a9a89b3` with the commands in
the three bench READMEs.

- **VDD − 0.4 V has a [3σ spread of 3.175 to 13.901 mV][ov04].** Every one of
  the 9,000 draws tripped inside the widened staircase. At `ss_-40c_2.97v` the
  spread is 10.35 mV simulated and 13.90 mV with the conservative load-resistor
  term. There the preamplifier gain has
  fallen to 3.5 and the latch term reads 3.36 mV 1σ. It is inside the 15 mV test at
  every corner and outside the 8 mV stretch at that one.
- **VDD − 0.3 V returned 30 of 45 corners at the 3.30 V and 3.63 V supplies**, with
  one of 200 draws at `ss_-40c_3.30v` outside the 5x staircase, so that corner had no
  σ. The second submission below re-ran it on a 10x staircase.
- **0.7 V passes [timing][rs07] at all 45 corners.** Its spread campaign was not
  admitted in this submission; the second one below ran it.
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

**The second submission, after #578.** At commit `7ecfad8`, 18 fleet jobs were sent for
six campaigns: spread at 0.7 V and VDD − 0.3 V, timing at VDD − 0.3 V, and the extracted
probe-and-ladder flow at 1.65 V, 0.8 V and VDD − 0.4 V. The fleet admitted 10 of
them between 11:55 and 13:08 UTC, one every 2 to 10 minutes and not in submission
order. Its shared vCPU budget read −16 to −304 of 224 throughout, with two
durable requests of finished jobs holding 64 vCPU (2am#10251) and up to 14 launch
reservations outstanding. The three extracted campaigns and the two spread campaigns
each need every supply leg before a record can be minted; only the 0.7 V spread gathered
all three.

- **0.7 V fails the spread test** ([record][o07], staircase 20x, 45/45 corners complete).
  The scored 3σ is 3.541 to 59.506 mV. Six corners are over 15 mV: `ss_-40c` at 59.506,
  55.641 and 53.584 mV and `sf_-40c` at 33.666, 32.553 and 31.085 mV, at the 2.97, 3.30
  and 3.63 V supplies. With its [timing record][rs07] the point passes test 2 and fails
  test 1, so it is not usable.
- **VDD − 0.3 V fails the spread test at two corners and is unverified at 16**
  ([evidence][ov03], staircase 10x, 2.97 V and 3.30 V supplies). 29 of the 30 returned
  corners have 200 draws each; `ss_-40c_3.30v` and `ss_27c_2.97v` are over 15 mV.
  `ss_-40c_2.97v` returned 189 of 200 draws, 5 below and 6 above the staircase, so it has
  no σ. The 3.63 V supply leg and the timing campaign did not gather to a record.
- **The extracted 0.8 V probe failed**, as described at the top of this page
  ([evidence][p08]). No ladder was built.
- **The extracted probe at VDD − 0.4 V returned one supply**: the trip shift is
  −21.388 to −6.118 mV at the 15 corners of the 3.63 V supply ([evidence][pxv04]).
- **The extracted 1.65 V campaign returned one probe leg** (the 2.97 V supply, 15 of 15
  flipped). No main leg was generated, so 1.65 V still has no timing record on
  `9685506d…`.

The requests of every campaign that did not gather regenerate deterministically from
`7ecfad8` with the commands in the bench READMEs under "Away from 1.65 V".

**The third submission, after #579.** At commit `744c1c1` every request of the second
submission regenerates byte-identically: the sources are unchanged, and the layout
re-extracted on the worker to the same adapted netlist `9685506d…`. So each leg that had
returned was fetched from the artifact store and hash-verified, and only the missing legs
were sent. Each request was its own client waiting up to 600 s for capacity and
resubmitting while refused. The fleet admitted all 22 jobs between 14:43 and 16:15
UTC, with its shared vCPU budget reading +16 to −96 of 224 throughout and 4 to 7 launch
reservations holding 128 to 224 vCPU, the oldest 36 to 38 hours old.

- **VDD − 0.3 V now has both a spread record and a timing record on the schematic.**
  The 10x spread [record][ov03r] covers 44 of 45 corners and fails at 2; the timing
  [record][rsv03] passes at 45/45. The point passes test 2 and fails test 1, so it is
  not usable. The corner without a σ reads 93.750 mV on the [20x staircase][ov03s20].
- **The extracted trip point is measured at all 45 corners at 1.65 V, 0.8 V and VDD − 0.4 V**,
  and a forward ladder ran at each. **At that submission none of the three minted a
  record.** At 1.65 V and 0.8 V the supplemental reverse-polarity 0.1 mV rung does not
  cross at 44 of 45 units, at VDD − 0.4 V at 42 of 45; klt marked those units `error`, and
  no point was derived. The forward delays are in the archived reports: [1.65 V][x165p],
  [0.8 V][p08w], [VDD − 0.4 V][pxv04r]. The bench has since decided the question (below),
  and the three are now records: [1.65 V][x165r] at 45/45, [0.8 V][x08r] at 40/45 and
  [VDD − 0.4 V][xv04r] at 41/45.
- **The 0.8 V probe was rerun with its ramp widened to ±100 mV** and timed all 45 corners,
  where the ±40 mV probe had timed 21 of 30. The wider ramp is a staged copy only; the
  committed deck is unchanged.
- **At VDD − 0.4 V, `ss_-40c_2.97v` and `ss_-40c_3.30v` decide wrong at 1 mV** although
  each decides correctly at 50 mV. At both, the first strobe 1 mV below the probed trip
  point already decides HIGH. These are the lowest-gain corners; their 1 mV timing is
  unverified ([evidence][pxv04r]).

**An unreached supplemental rung does not void a unit whose forward rungs resolved.** The
reverse ladder times the HIGH→LOW decision 0.1 mV below the probed trip point. Its first
strobe sits 0.1 mV above that point, and at 44 of 45 units at 1.65 V and 0.8 V, and 42 of
45 at VDD − 0.4 V, that decision comes out LOW, so the output is already low when the rung
should fall. Issue #164 traced this to the probe-versus-strobed trip-point convention on an
extracted DUT, not to a broken simulation; the forward 0.1 mV rung, which flips the other
way from a settled state, resolves at 45 of 45 at 1.65 V. The bench's decision:

- The request declares the two reverse timing cards, `tdr_b` (1 mV) and `tdr_c` (0.1 mV),
  `on_unreached: "null"`, which is how klt grades a card the completed analysis never
  reached (`not_reached`) instead of erroring the unit. The cards and the deck are
  unchanged; only their grading changed. The
  schematic binding, where the rung crosses at every corner, and every other bench keep
  the error.
- The recorder applies klt's own rule to the reports graded before that declaration. It
  keeps a unit only when the error diagnostics name exactly the absent declared cards,
  each with klt's `measurement` code and the out-of-interval, not-a-simulator-failure classification, every
  other measurement grade is `pass`, and the engine exited cleanly. A unit klt graded
  itself needs the `not_reached` grade and a clean engine. Anything else still fails the
  unit. That rule is what holds the `ss` units out of the 0.8 V and VDD − 0.4 V records.
- Each reverse rung counts only where it was timed **and** its own HIGH-then-LOW proof
  holds; otherwise its delay and everything derived from it are left out, never inferred.
  The 0.1 mV rung is established at 1 of 45 corners at 1.65 V, 0 of 40 at 0.8 V and 2 of
  41 at VDD − 0.4 V. The 1 mV rung is established at every recorded corner except
  `ss_125c_3.63v` at VDD − 0.4 V, and the 50 mV rung at every recorded corner. Where
  established, the reverse direction is the faster one.
- The forward decision check is unchanged: the six `dout_*_first` and `dout_*_end` proofs
  still gate the record's functional claim. The reverse polarity pairs are
  rung-establishment proofs and are reported in the supplemental section, not folded into
  the forward claim.

The three records are a regrade of archived fleet reports; no simulation was repeated.
Each record identifies the execution manifest, the original bundle commit and the klt
versions in the archived reports. The recorder verifies each report and original request
against the manifest, and checks the regrade request against the one that ran. The main
requests add `on_unreached: "null"` on `tdr_b` and `tdr_c` and rename the SPICE body.
Every body matches the digest in its original request bundle entry. The replay commands
in the three records restore both archives from the artifact store. The 1.65 V record's forward delays agree
with the older netlist's record to within 39 ps per corner. No ratified bound, scored
quantity or manifest check changed. `sim/harness/tests/test_reverse_unreached.py` pins each
clause of the rule, including the negative ones.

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

## Not measured

The limits of the records above, for an integrator writing an error budget. Each is a
missing record, neither a pass nor a fail.

- **Between and beyond the tested common modes.** No whole-comparator record exists
  between 0.8 V and 1.65 V, between 1.65 V and VDD − 0.4 V, below 0.7 V or above
  VDD − 0.3 V. The lowest tested point, 0.7 V, and the highest, VDD − 0.3 V, both fail
  the spread test.
- **The extracted DUT at other common modes.** The delivered layout has ladder records at
  1.65 V, 0.8 V and VDD − 0.4 V only. Of the 45 corners, 5 at 0.8 V and 4 at
  VDD − 0.4 V lack a ladder record.
- **Random spread on the production extracted netlist.** The delivered netlist has no
  whole-comparator mismatch record. The adapter's MOS devices bypass the PDK mismatch
  subcircuits, so the trip shifts above measure only the fixed shift. Two experimental
  Monte Carlo campaigns used a separate mismatch-capable netlist. Each returned 200 valid
  draws at all 45 corners. Both runs are feasibility evidence with no ratified total-offset verdict.
  [Feasibility results and replay](comparator-offset-tran-extracted-feasibility/README.md)
- **Absolute accuracy at the pins.** Unknown (above): +1 mV from zero differential can
  still give the wrong answer.
- **10 kΩ behavior away from 1.65 V.** Both 10 kΩ records are at 1.65 V.
- **10 kΩ with unlike or moving sources.** Mismatched source impedances, an input that
  moves between decisions, and any input capacitance other than 100 fF and 5 pF (above).

## Consumer status

- **Specification read:** `gf180-tiny10-mcu`
  [`spec/target-spec.md` at `b4faf0a`](https://github.com/2AMLogic/gf180-tiny10-mcu/blob/b4faf0a4c08ac495fcf3e0ae2efe7c1e824918e5/spec/target-spec.md),
  the last commit to touch that file on its `main` (head `cf6ba599`), read 2026-12-26 and
  re-read the same day after #578, #579, #580 and #583; the file's blob is unchanged since
  the `822e6d7` read. Its status line reads PARTIALLY RATIFIED
  on merge of its PR #11 (merged 2026-12-23), after the operator ratifies it, and
  proposed until then. The open rows O1 to O14 and every stretch entry are not
  ratified. Row A6 asks that the inputs are sampled on every I/O clock and the
  result reaches the status bit within 2 I/O clocks. Row A7 asks for at most
  15 mV (3σ). Both are open under O4, which asks for a stated source impedance and
  an error budget for the whole input path that adds offset, kickback and layout
  effects, across input voltage and with a repeating 8 MHz strobe. O4 does not name
  a 10 kΩ load; the 10 kΩ bench above is this block's own choice.
- **Registry read:** the `gf180-tiny10-mcu` entry in
  [`repos.yml` at `279d6393`](https://github.com/2AMLogic/.loom/blob/279d63931e2dfd878c4048993370562a09fe1276/repos.yml#L2207-L2215)
  (head of `.loom` `main`, re-read 2026-12-26 after #580 and #583, previously `9afd1085`)
  lists no `consumes` edge to this block, so [`spec/consumers.md`](../spec/consumers.md)
  has no section for it.

[o07]: comparator-offset-tran/records/20261226-125646495312-7ecfad8.md
[ov03]: comparator-offset-tran/probes/20261226-7ecfad8-vdd03-spread.md
[ov03r]: comparator-offset-tran/records/20261226-150159190886-744c1c1.md
[ov03s20]: comparator-offset-tran/probes/20261226-d3e9c07-vdd03-spread20.md
[rsv03]: comparator-regeneration/records/20261226-152728403688-744c1c1.md
[p08]: comparator-regeneration/probes/20261226-7ecfad8-0p8v-probe.md
[p08w]: comparator-regeneration/probes/20261226-360eebe-0p8v-wide.md
[pxv04]: comparator-regeneration/probes/20261226-7ecfad8-vdd04-probe.md
[pxv04r]: comparator-regeneration/probes/20261226-88033b6-vdd04.md
[o165]: comparator-offset-tran/records/20261010-021500046481-d84e59d.md
[rs165]: comparator-regeneration/records/20261009-194212777873-3617a0b.md
[x165p]: comparator-regeneration/probes/20261226-360eebe-x165.md
[x165r]: comparator-regeneration/records/20261226-191215665346-74fb68e.md
[x08r]: comparator-regeneration/records/20261226-191216923384-74fb68e.md
[xv04r]: comparator-regeneration/records/20261226-191218001373-74fb68e.md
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
