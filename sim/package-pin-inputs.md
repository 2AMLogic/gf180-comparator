# Using the comparator with inputs that are package pins

For an integrator whose comparator inputs go straight to pins, so the user picks the
input voltage and the source impedance. The first one is
[`gf180-tiny10-mcu`](https://github.com/2AMLogic/gf180-tiny10-mcu) (issue #556). It
plans to sample the comparator once per I/O clock, at up to 8 MHz.

Nothing here changes a ratified row. Those are in the
[target specification](../README.md#target-specification-ratified-via-dr-0002), at a
1.65 V input common mode and a 1 kΩ source.

## Read this first: the layout moves the switching point

The extracted layout does not switch at zero differential. Its trip point is
**1.8 to 21.6 mV below zero** at 1.65 V, depending on the corner, before any random
mismatch. Three of the 45 corners are more than 15 mV off, all at `ff`:
`ff_27c_3.63v` (−16.17 mV), `ff_125c_3.30v` (−18.00 mV) and `ff_125c_3.63v`
(−21.57 mV). The random spread below is measured on the schematic, which has no such
shift. The two are separate numbers and this page does not add them.

**Absolute accuracy at the pins: unknown.** No record here measures a total error from
zero differential at the pins. A 1 mV step past the trip point shows speed, not
accuracy: +1 mV from zero can still give the wrong answer.

## Usable input common mode

A tested voltage counts as usable when all 45 PVT corners pass both tests:

1. **Spread.** The schematic 3σ mismatch spread, including the derived load-resistor
   term (`vos_3sig_total_cons_mv`), is at most 15 mV. N = 200 draws, seed 20260909.
2. **Timing.** The decision is correct within the 62.5 ns high phase of an 8 MHz
   strobe, with 1 mV of overdrive from the DUT's own trip point.

**Tested so far: 1.65 V only. It passes both tests. No range is claimed yet.**

| input common mode | DUT | 3σ spread, total | 3σ spread, simulated only | mean offset | trip shift | delay at 1 mV | delay at 50 mV |
|---|---|---|---|---|---|---|---|
| 1.65 V | schematic | [2.994 to 3.795 mV][o165], worst `ff_125c_3.63v` | 2.808 to 3.515 mV | −0.126 to +0.118 mV | none | [0.580 to 1.673 ns][rs165], worst `ss_125c_2.97v` | 0.464 to 1.237 ns; within 1.5 ns at 45/45 |
| 1.65 V | extracted | not measured | not measured | not measured | [−21.568 to −1.827 mV][rl165] | [0.961 to 2.716 ns][rl165], worst `ss_125c_2.97v` | 0.766 to 2.034 ns; within 1.5 ns at 38/45 |
| 0.7 V, 0.8 V | both | not run | not run | not run | not run | not run | not run |
| VDD − 0.4 V, VDD − 0.3 V | both | not run | not run | not run | not run | not run | not run |

1.5 ns at 50 mV is the ratified decision-time bound. It is shown for reference and is
not one of the two tests.

**What to expect away from 1.65 V.** Speed barely changes while accuracy goes. The
input pair is NMOS, so its gain collapses at a low common mode, and the latch's own
offset then reaches the input almost undivided. One-corner scratch probes at
`ss_-40c_2.97v` gave a preamplifier gain of 26 at 1.65 V, 4.1 at 0.8 V and 0.5 at
0.7 V, and 1.3 at VDD − 0.37 V. They are not evidence. They are why the campaigns
above are placed there.

## Kickback into 10 kΩ at 8 MHz

[`comparator-kickback-10k/`](comparator-kickback-10k/) measures how far each input
still is from its source just before each decision, and the largest error within a
settled cycle. It does so at 100 fF and at 5 pF per input.

**No 45-corner record exists yet, for either DUT.** The 1 kΩ single-edge results are
in [`comparator-kickback/`](comparator-kickback/).

## Consumer status

- **Specification read:** `gf180-tiny10-mcu`
  [`spec/target-spec.md` at `bf1982e`](https://github.com/2AMLogic/gf180-tiny10-mcu/blob/bf1982e37db9769f8e68b10b08b930e708dadcda/spec/target-spec.md),
  the head of its `main`, read 2026-12-25. Its status line reads PARTIALLY RATIFIED
  on merge of its PR #11 (merged 2026-12-23), after the operator ratifies it, and
  proposed until then. The open rows O1 to O14 and every stretch entry are not
  ratified. Row A6 asks that the inputs are sampled on every I/O clock and the
  result reaches the status bit within 2 I/O clocks. Row A7 asks for at most
  15 mV (3σ). Both are open under O4, which asks for a stated source impedance and
  an error budget for the whole input path that adds offset, kickback and layout
  effects, across input voltage and with a repeating 8 MHz strobe. O4 does not name
  a 10 kΩ load; the 10 kΩ bench above is this block's own choice.
- **Registry read:** the `gf180-tiny10-mcu` entry in
  [`repos.yml` at `0b5aaeb`](https://github.com/2AMLogic/.loom/blob/0b5aaeb6045588214828e97bda8b2d03a30081a7/repos.yml#L2196-L2205)
  lists no `consumes` edge to this block, so [`spec/consumers.md`](../spec/consumers.md)
  has no section for it.

[o165]: comparator-offset-tran/records/20261010-021500046481-d84e59d.md
[rs165]: comparator-regeneration/records/20260910-125206-4805118.md
[rl165]: comparator-regeneration/records/20261002-202641-baeffe5.md
