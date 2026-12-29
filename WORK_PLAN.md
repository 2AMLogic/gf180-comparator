# Work Plan

This roadmap is generated from the repository's current GitHub label state.

<!-- guide:plan-body:start -->
_Generated: 2026-12-29T14:37:04Z (snapshot; compare against live labels)_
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

## Ready

Human-approved issues (`loom:issue`) ready for implementation — excluding held (`loom:blocked`/`loom:operator`/`loom:frozen`), `loom:building`, and issues with an open linked PR (native admission `OPEN_PR`; listed under Issues with Open PRs).

_None._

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

PRs that passed review (`loom:pr`); unmarked PRs are queued for Champion auto-merge, PRs marked `*(held …)*` are not (the hold decides), and PRs marked `*(draft: not queued)*` are drafts the Champion queue skips.

_None._

## Proposed

Issues carrying `loom:curated`.

- **#3**: Gap-to-T1 tracker: gf180-comparator artifact-presence survey *(curated)* *(held)*
- **#125**: Define and measure the missing average-power operating condition for T1 *(curated)* *(held)*
- **#323**: Propose a design change that closes the 7 post-layout decision-time misses (T1 item 7) *(curated)* *(held)*
- **#552**: Re-read consumer requirements from gf180-sar-adc before the DR-0006 ratification *(curated)*

## Proposed (Architect / Hermit)

- **#576**: Remove unused routing pin fields and require Metal1 stub emission *(hermit)* *(held)*
- **#587**: Share the candidate DRC verdict between generation and standalone routing *(hermit)* *(held)*
- **#593**: Pass PDK-free test step arguments directly to the runner *(hermit)*

## Epics

_None._

## Backlog Balance

| Bucket | Count |
|------|-------|
| Operator merge-risk holds | 0 |
| Very important | 0 |
| Important | 3 |
| Ready (`loom:issue`, net of holds/building/open-linked-PRs) | 0 |
| In Progress (`loom:building`) | 1 |
| Held, no other bucket | 1 |
| PRs awaiting review | 0 |
| Approved PRs awaiting merge | 0 |
| Curated | 4 |
| Architect / Hermit proposals | 3 |
| Active epics | 0 |
<!-- guide:plan-body:end -->
