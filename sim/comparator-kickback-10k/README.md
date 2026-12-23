# `sim/comparator-kickback-10k/`

**How far each input still is from its source when the next decision starts**,
with 10 kΩ sources and a strobe that repeats at 8 MHz.

This bench is supplemental and unscored. The ratified kickback row in
[`README.md`](../../README.md#target-specification-ratified-via-dr-0002) is a
1 kΩ source and a single decision edge, measured by
[`comparator-kickback/`](../comparator-kickback/). That row, its bound and its
records are unchanged. This bench answers a different question, raised by a
prospective microcontroller integrator whose comparator inputs are package pins
(issue #556).

## Method

| instance | source | input capacitance | RC |
|---|---|---|---|
| A | 10 kΩ per input | 100 fF, the same as the 1 kΩ bench | 1 ns |
| B | 10 kΩ per input | 5 pF, a realistic pin | 50 ns |

- **Input.** A static 1 mV differential above the DUT's own trip point, applied
  symmetrically about the DUT binding's common mode. An extracted DUT is probed
  first (`tb_vosprobe.spice`), so its 1 mV is measured from its real trip point.
- **Strobe.** 125 ns period, 50 % duty.
- **Settled error.** Each input is compared with its own source 100 ps before a
  rising strobe edge, after ten earlier decisions. The result is given per input
  (`err_p_*`, `err_n_*`) and differentially (`err_d_*`), in nanovolts.
- **Largest error in a cycle.** `pk_p_*`, `pk_n_*` and `pk_d_*` are the largest
  magnitudes over one whole settled cycle, from the same run, in millivolts.
- **Guards.** The last two cycles must agree within 20 nV (`conv_*`), and both
  instances must still decide correctly (`dout_*_end`). The ingest drops a corner
  that fails either one.

**Where 5 pF comes from.** 3 pF is the most the
[`gf180-io-ring`](https://github.com/2AMLogic/gf180-io-ring) README (at
`8abeb9a`) targets for a pad in input mode. The other 2 pF is an allowance for
package and board. It is an assumption: no package figure was found.

**Why 5 pF settles worse but peaks lower.** At 5 pF the 50 ns time constant is
close to the 62.5 ns half-period, so charge moved at one clock edge has not fully
decayed by the next decision. At 100 fF it decays completely, but the same charge
on a smaller capacitor makes a much larger spike.

Mismatch is off, as in the 1 kΩ bench. Kickback in silicon also depends on source
mismatch between the two inputs, which this bench does not vary.

## Reproduce

Fleet only. The bench is not part of `characterize.sh`.

```bash
# schematic, 45 points
KLT_SIM_BACKEND=batch python3 sim/tools/klt_record.py comparator-kickback-10k

# extracted, 45 points: probes each trip point, then runs about it
python3 layout/run_extract_sim.py
KLT_SIM_BACKEND=batch python3 sim/tools/klt_record.py comparator-kickback-10k \
    --dut comparator-dr0001-layout --pack-vos
```

`--pack-vos` sends each supply's 15 points as one fleet job. Without it the
extracted main phase is 45 jobs with the same decks.

## Records

Results, and which campaigns have not run yet, are in
[`sim/package-pin-inputs.md`](../package-pin-inputs.md).
