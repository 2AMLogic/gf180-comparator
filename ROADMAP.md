# gf180-comparator roadmap

A dynamic latched comparator (static differential preamplifier into a StrongARM
latch) on the open GF180MCU PDK, characterized standalone as a decision element
with a Monte-Carlo offset result on the PDK's shipped mismatch models, built to
show a fully evidenced analog block and to surface klayout-tools gaps along the
way. The deliverable it is driving toward is a T1 verdict from the pinned
grader: all 11 T1 items `met` in
[`signoff/signoff-report.json`](signoff/signoff-report.json) against the target
table ratified by
[DR-0002](spec/decision-records/DR-0002-target-spec-ratification.md), with no
ratified bound relaxed to get there.

Status as of 2026-12-21, `main` @ `df2a6a15`.

This file orders the work. The verdict of record is
[`signoff/signoff-report.json`](signoff/signoff-report.json), per-row results
are in [`spec/evidence-ledger.md`](spec/evidence-ledger.md), and the generated
snapshot of per-issue status is [`WORK_PLAN.md`](WORK_PLAN.md); where they
disagree with this file, they win.

## Where it stands

The block is **below T1: 9 of 11 T1 items graded `met`** by the pinned grader
(klayout-tools 0.8.0, report `tier: null`). Unchanged since the 2026-11-15
edition of this file; the operator's ruling to withhold T1 until the report
grades it stands (#3).

| T1 item | Grade | Evidence |
|---|---|---|
| 1 Design sources | met | `signoff/envelopes/item-1.json` |
| 2 Layout | met | `layout/lvs/comparator.extract.json` |
| 3 DRC clean | met | `layout/drc/comparator.drc.json` (coverage gaps listed in `signoff/README.md`) |
| 4 LVS clean | met | `layout/lvs/comparator.lvs.json` |
| 5 Full corner verification vs ratified spec | **unmet**, `check_failed` | cited corner matrix fails the kickback bound; average power not scored (clock rate TBD) |
| 6 Monte Carlo evidence | met | offset row, N = 200 per corner, 45 corners |
| 7 Post-layout verification | **unmet**, `check_failed` | `layout/pex/comparator.pex.json`: 7 of 675 delta rows miss the 1.5 ns decision-time target |
| 8 Characterization report | met | `measurements/characterization-report.item8.json` |
| 9 Testbenches shipped | met | `signoff/envelopes/item-9.json` |
| 10 Repo hygiene | met | `signoff/envelopes/item-10.json` |
| 11 Power delivery (structural) | met | `layout/erc/comparator.erc.json` |

Against the target table ratified by DR-0002 (bounds unchanged since; figures
from [`README.md`](README.md#target-specification-ratified-via-dr-0002)):

- **Offset** and **input-referred noise** meet target and stretch at all 45
  corners.
- **Decision time** meets the target on the schematic at 45/45 and misses it at
  7 of 45 post-layout corners (worst 2.034 ns against 1.5 ns).
- **Kickback** misses the 5 mV target at every post-layout corner
  (8.49 to 14.58 mV).
- **Supply / power**: the average-power bound is unscored because the table's
  clock rate is still TBD; the recorded static current is partial evidence
  only, not average power.

Decision records: only DR-0002 is ratified. DR-0001 (topology), DR-0003 (claim
policy for items 1, 9, 10), DR-0004 (input cascode), DR-0005 (metastability
row), DR-0006 (average-power condition, 16 MHz), DR-0007 (decision-time
levers, a negative result), DR-0008 (staged-source provenance) and DR-0009
(combined decision-time lever and parasitic budget) all read
`Status: proposed`. Both unmet items need a design or spec change that sits in
a proposed record, so the three issues that would close them — #112, #125 and
#323 — wait on ratification. That is the whole design backlog: every open
issue carries `loom:blocked`.

What landed since the last edition, all of it evidence for the proposed
records rather than a grade change:

- **DR-0006's four feasibility items are measured** (#452, closed), on the
  unscored `sim/comparator-avg-power/` bench: 45-corner records on the
  schematic and on the extracted DUT (`20261115-075832478887-79abbcc`,
  `20261116-203811672880-81544ac`), worst `P_avg` 174.487 µW and 207.376 µW at
  `ff_125c_3.63v`, plus load, overdrive and clock-rate sensitivity records.
  Nothing is scored until ratification. The live re-read of the consumer's
  clock rate that the record requires before its ceremony is committed as of
  2026-12-22 (#552) and reads 16 MHz, unchanged (see **Blocked and waiting**).
- **The extracted avg-power record is citable** (#398, closed), re-minted under
  the staged-source provenance check that proposed
  [DR-0008](spec/decision-records/DR-0008-staged-source-provenance.md) records
  (#421).
- **The pre-cascode combined-lever study is done** (#453, closed; proposed
  [DR-0009](spec/decision-records/DR-0009-combined-decision-time-lever-budget.md)).
  On the current extraction all three width levers clear 1.5 ns at the seven
  failing corners only when extracted ground capacitance is cut to 25 %
  (`f_c = 0.25`); none clears at `f_c >= 0.50`. `tail-x1.5` is the
  cascode-independent candidate (`ss_125c_2.97v`: 1.49201 ns).

## Now

Nothing is startable. The design work that remains is gated on ratification
ceremonies that agents cannot perform (see **Blocked and waiting**), and the
December harness and signoff-tooling consolidation queue (#478 to #539) has
drained with no evidence change. The one ungated kind of work left is keeping
prose in step with the evidence: at this commit the README's
verification-harness paragraph still describes `comparator-avg-power` as having
a "1-of-45 bring-up probe record", while the bench holds the 45-corner records
above.

## Next

In dependency order, each waiting on the gate named:

- **Layout, DRC, LVS, extraction and post-layout campaign for the cascode
  netlist** (#112). Done when `layout/gen_comparator.py` generates the cascode
  devices, the DRC/LVS/extract envelopes are re-pinned and a 45-point
  post-layout kickback and regeneration record exists. Gate: DR-0004
  ratification.
- **Combined decision-time lever, re-measured on the cascode layout.** DR-0009
  says the pair and pair-plus-tail levers load the nodes the cascode shields
  and must be re-measured on the cascode extraction; `tail-x1.5` still needs
  full re-extraction after the floorplan changes. Gate: #112.
- **Average-power scoring** (#125 stage 2): the transient-power bench wired
  into the item-5 corner-matrix wrapper with regressions. Gate: DR-0006
  ratification.
- **Re-grade items 5 and 7** once the cascode layout and power scoring land.
  Done when `signoff-report.json` grades both from re-pinned envelopes.

## Later

- **Close item 7 by floorplan rather than device sizing.** DR-0009 sets a
  pre-cascode budget of at most 25 % of today's extracted ground capacitance.
  Question first: after the cascode re-layout, how much of the post-layout
  delay is still on the nets the attribution study (#229) named?
- **Whole-comparator offset on the extracted netlist.** The feasibility
  question is answered. The transient Monte Carlo has run twice on the fleet
  over all 45 corners at N = 200, with 45/45 corners valid both times:
  `campaign/20261010/` (#231) and the clean-source rerun `campaign/20261011/`
  (#247), both in
  [`sim/comparator-offset-tran-extracted-feasibility/`](sim/comparator-offset-tran-extracted-feasibility/README.md).
  Both runs are experimental. They mint no record, carry
  `ratified_total_offset_verdict: null`, repin no signoff item, and use a
  feasibility-only mismatch-capable variant of the extracted netlist, because
  the committed adapter's bare MOS cards bypass the PDK mismatch subckt.
  Decision first: should the production adapter (`layout/run_extract_sim.py`)
  adopt the mismatch-capable form? Doing so re-pins the binding's netlist hash
  and every extracted record's provenance, so it needs its own decision.
- **Metastability as a scored row** (DR-0005). It needs no new simulation;
  the question is whether its deterministic small-overdrive definition is
  accepted.
- **Grader re-pin and rulebook re-vendor** (pin is klayout-tools 0.8.0;
  procedure in `signoff/README.md`). Question first: does a newer grader
  change any grade?
- **5 V flavor.** Only by decision record, per `CLAUDE.md`; nothing is drafted.

## Blocked and waiting

- **DR-0004 ratification** gates #112 and, through it, items 5 and 7
  (operator triage of 2026-10-15 on #112: stay blocked until the record is
  ratified through the independent-key process).
- **DR-0006 ratification** gates power scoring (#125). Its four feasibility
  items are measured as of #452. One thing is still missing: the two-key
  ceremony. The live re-read of the consumer's clock rate that DR-0006
  requires before ratification is committed (#552): `gf180-sar-adc` @
  `7069e9d`, read on 2026-12-22, still states 16 MHz @ 1 MS/s with a 31.25 ns
  decide phase ([`spec/consumers.md`](spec/consumers.md); dated note in the
  record). It replaces the `773f906` snapshot of 2026-09-22, and it is dated:
  for a ceremony held much later, the reviewers decide whether it is still the
  live read the record asks for. The same read found one element of the
  proposed condition that matches only in part: the record holds the input
  common mode at 1.65 V at every corner, and the consumer's is 1.485 V at its
  2.97 V supply points. The dated note records that for the reviewers; it is
  not resolved.
- **DR-0005, DR-0007, DR-0008 and DR-0009** stay proposed. DR-0007 and DR-0009
  both wait on #112 for their post-cascode half.
- **#323** needs a disposition: close as delivered (DR-0007's negative result
  plus DR-0009's pre-cascode budget), or re-scope. It has been parked since
  2026-10-18 after builders claimed and released it three times.
- **#3** (gap-to-T1 tracker) stays blocked under the withhold-T1 ruling until
  #112 and #125 resolve.
- **#123 and #1** are tooling and merge-hold records, not design work.

Agents cannot supply ratification keys. Ratification is the two-key ceremony
described in [`spec/README.md`](spec/README.md).

## Not planned

- Relaxing any DR-0002 bound to make a row pass (`CLAUDE.md`).
- Parasitic trimming alone as the item-7 fix: DR-0007 records that #264 found
  it cannot close the gap.
- T2 and above: the grader reports `tier_not_supported` for those rows.
- Fixing `gf180-sar-adc`'s embedded comparator from here; findings go to that
  repo (`CLAUDE.md`).

## Open direction questions

1. Will DR-0004 (input cascode) be put through the two-key ratification ceremony, or should the block pursue a different kickback fix? Every remaining path to items 5 and 7 runs through #112.
2. Will DR-0006 (16 MHz average-power condition) be ratified now that its four feasibility items are measured (#452), so #125 stage 2 can score the Supply / power row? The record requires a live re-read of the consumer's clock rate before the ceremony; that read is committed (#552: `7069e9d`, 2026-12-22, still 16 MHz).
3. Should #323 be closed as delivered with DR-0007 and DR-0009, or re-scoped to a buildable increment?
4. While both ratifications are pending, what should agents work on here: nothing (leave the repo idle), or a named ungated item from **Later** such as the grader re-pin? On the extracted-netlist offset the feasibility study has already run twice as an experiment (45 corners, N = 200, no record); what remains open there is whether to adopt the mismatch-capable extraction adapter for production.
5. DR-0001 (the topology the whole block is built on), DR-0003, DR-0008 and DR-0009 are all still `proposed`. Are any of them meant to be ratified, or do they stand as working records?
