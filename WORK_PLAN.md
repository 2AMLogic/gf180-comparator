# Work Plan

This roadmap is generated from the repository's current GitHub label state.

<!-- guide:plan-body:start -->
_Generated: 2026-12-25T04:02:29Z (snapshot; compare against live labels)_
## Operator Attention: Merge-Risk-Hold Pileup

Judge-approved PRs under a hold (`loom:blocked` or `loom:operator`) — a human merge decision, or the prerequisite shown, is missing.

_None._

## Very Important

`loom:very-important` (one counts per workspace); every stage takes these first.

_None._

## Important

`loom:important`; taken before unlabelled work.

- **#3**: Gap-to-T1 tracker: gf180-comparator artifact-presence survey *(held)*
- **#112**: layout/PEX/signoff re-run for the DR-0004 input-cascode netlist (follow-up to #102) *(held)*
- **#125**: Define and measure the missing average-power operating condition for T1 *(held)*
- **#568**: Committed comparator layout has 28 DRC violations under the current deck: tap contacts, ties, resistor SAB

## Ready

Human-approved issues (`loom:issue`) ready for implementation — excluding held (`loom:blocked`/`loom:operator`/`loom:frozen`), `loom:building`, and issues with an open linked PR (native admission `OPEN_PR`; listed under Issues with Open PRs).

- **#556**: Characterize offset across input voltage, and kickback into 10 kΩ, for gf180-tiny10-mcu
- **#568**: Committed comparator layout has 28 DRC violations under the current deck: tap contacts, ties, resistor SAB

## Issues with Open PRs (Not Dispatchable)

`loom:issue` issues an open linked PR already holds — native admission would refuse them (`OPEN_PR`); listed with the PR and its stage, not counted above.

_None._

## In Progress

Issues currently being built (`loom:building`).

- **#552**: Re-read consumer requirements from gf180-sar-adc before the DR-0006 ratification

## PRs Awaiting Review

PRs waiting on Judge (`loom:review-requested`).

_None._

## Approved (Awaiting Merge)

PRs that passed review (`loom:pr`); unmarked PRs are queued for Champion auto-merge, PRs marked `*(held …)*` are not (the hold decides).

_None._

## Proposed

Issues carrying `loom:curated`.

- **#3**: Gap-to-T1 tracker: gf180-comparator artifact-presence survey *(curated)* *(held)*
- **#125**: Define and measure the missing average-power operating condition for T1 *(curated)* *(held)*
- **#323**: Propose a design change that closes the 7 post-layout decision-time misses (T1 item 7) *(curated)* *(held)*
- **#552**: Re-read consumer requirements from gf180-sar-adc before the DR-0006 ratification *(curated)*
- **#556**: Characterize offset across input voltage, and kickback into 10 kΩ, for gf180-tiny10-mcu *(curated)*
- **#568**: Committed comparator layout has 28 DRC violations under the current deck: tap contacts, ties, resistor SAB *(curated)*

## Proposed (Architect / Hermit)

- **#569**: Remove the three test-only deck and request wrappers in parasitic_attribution.py *(hermit)* *(held)*

## Epics

_None._

## Backlog Balance

| Bucket | Count |
|------|-------|
| Operator merge-risk holds | 0 |
| Very important | 0 |
| Important | 4 |
| Ready (`loom:issue`, net of holds/building/open-linked-PRs) | 2 |
| In Progress (`loom:building`) | 1 |
| Held, no other bucket | 2 |
| PRs awaiting review | 0 |
| Approved PRs awaiting merge | 0 |
| Curated | 6 |
| Architect / Hermit proposals | 1 |
| Active epics | 0 |
<!-- guide:plan-body:end -->
