# Work Log

Chronological record of merged pull requests and closed issues. Newest entries appear first.

## Archives

- [2026-10](work_log/WORK_LOG_2026-10.md)
- [2026-09](work_log/WORK_LOG_2026-09.md)

### 2026-11-18

- **PR #447**: fix: accept the renderer's *(held)* row marker in the WORK_PLAN provenance checker
- **Issue #446** (closed): WORK_PLAN: annotate held issues in the machine-generated region (renderer + checker support)

### 2026-11-17

- **PR #443**: chore: prune 16 retired entries from the Loom install manifest
- **PR #441**: chore(loom): resync installed Loom to v0.19.1306
- **Issue #442** (closed): Loom install manifest lists 16 files that are not on disk (incl. a script an installed role prompt invokes)
- **PR #439**: ci: produce and upload item-1/item-10 signoff envelopes in CI
- **Issue #435** (closed): signoff: selftest.yml attests only item 9 — item 10 has no CI attestation path, so every inventoried-file edit forces a local re-produce

### 2026-11-16

- **PR #426**: chore(loom): resync installed Loom to v0.19.1302
- **PR #434**: sim: re-mint the extracted comparator-avg-power 45-corner record citable under DR-0008
- **Issue #398** (closed): signoff(sim): re-mint the extracted comparator-avg-power 45-corner record as citable under the corrected staged-source provenance check
- **PR #423**: fix: provenance guard checks the region's own shape, not just row titles
- **Issue #419** (closed): Provenance guard checks row titles but not section membership: an uncurated issue renders under 'Proposed' and CI stays green
- **PR #430**: fix: DR-0008 pinned guard compares a pinned binding config's selected entry, not the derived staged doc
- **Issue #429** (closed): klt_record: DR-0008 contradiction guard compares a derived staged doc for a pinned binding config
- **PR #427**: fix: classify gitignored staged sources as pinned provenance (DR-0008)
- **PR #424**: fix: name stale-pin and foreign causes in provenance row mismatch
- **Issue #421** (closed): sim/tools: accept a staged-and-committed sha256-matched source as pinned provenance (#398 ruling, option a)
- **Issue #416** (closed): Provenance guard: one title edit on any WORK_PLAN-referenced item reddens signoff CI on every open PR, and only a Guide tick can clear it
- **PR #422**: refactor(tests): replace importlib path-loading with sys.path + plain import in 15 test files
- **PR #420**: docs: identify klt 0.5.0 as the pinned pre-launch floor, not the fleet runner
- **PR #417**: docs: narrow parse_corner_id's strictness claim to the ratified temp range
- **Issue #425** (closed): Provenance guard: hoist the 447-char row-mismatch explanation out of the per-row loop
- **Issue #415** (closed): Replace importlib path-loading in 16 test files with #368's sys.path + plain import idiom
- **Issue #414** (closed): corners: parse_corner_id's "accepts exactly what corner_id emits" docstring is still an overstatement at :g's exponent boundary
- **Issue #405** (closed): docs: sim/README.md:30 still calls klt 0.5.0 'the fleet runner' (cm-window refusal floor)

### 2026-11-15

- **PR #413**: ci: verify WORK_PLAN.md's generated region against this repo's forge state
- **PR #412**: fix: enforce canonical corner ids in parse_corner_id
- **PR #409**: docs: drop stale backlog quantifier from ROADMAP DR-status paragraph
- **PR #401**: docs: attribute fleet request-schema gaps to the schema, not klt 0.5.0
- **PR #392**: fix: pin the cross-run counterparty by sha256 and restrict --compare-local to committed records
- **Issue #411** (closed): Guide's WORK_PLAN regeneration wrote asap7-stdcells's label state into this repo's roadmap (PR #410)
- **Issue #408** (closed): ROADMAP.md:50 claims ratification-gated work 'holds most of the open backlog'; measured, it is 3 of 15 open issues
- **Issue #406** (closed): corners.parse_corner_id is not the strict inverse its docstring claims: non-canonical temperatures parse
- **Issue #385** (closed): docs: comparator-avg-power README attributes the fleet `let` gap to klt 0.5.0, but the runner is 0.9.0
- **Issue #384** (closed): sim: cross_run_agreement cites its local record by basename, with no content hash
- **PR #407**: docs: refresh ROADMAP.md forward-looking sections against landed work
- **PR #402**: refactor: single-source the corner id format and parser in harness.corners
- **Issue #400** (closed): ROADMAP.md's Now/Next/Blocked sections present six closed issues as pending work at their own as-of commit
- **Issue #375** (closed): Consolidate the five hand-copied corner-id formatters and three divergent parsers onto sim/harness/corners.py
- **PR #399**: docs(sim): reconcile comparator-avg-power coverage prose with the committed extracted-DUT records
- **PR #393**: docs: drop volatile queue-label claims from ROADMAP.md
- **Issue #394** (closed): docs(sim): comparator-avg-power coverage prose still says the extracted-DUT campaign has not run (#374 landed)
- **Issue #379** (closed): ROADMAP.md's per-issue queue-label claims go stale within hours and nothing re-verifies them
- **Issue #364** (closed): Run the 45-corner comparator-avg-power campaign (plus the extracted DUT) that DR-0006's feasibility item 1 actually asks for
- **PR #397**: test: cover the missing-sim/harness/dut.py diagnostic in the integrator suite
- **PR #396**: signoff: inventory five omitted harness files for item 9 and refresh the CI-produced envelope
- **PR #390**: sim: commit 45-corner avg-power PVT fleet campaign record
- **PR #389**: feat(sim): extracted-binding two-phase dut_vos referral + the 45-point extracted fleet record
- **PR #388**: fix(pex): derive run_stage resume exemption from generated_by, not a hardcoded key
- **PR #386**: harness: echo restricting flags in the record Reproduce line
- **PR #381**: refactor: deduplicate the stage source_sha256 core behind one helper
- **PR #380**: refactor: replace importlib path-import blocks with the repo's sys.path import idiom
- **Issue #395** (closed): manifests/test-verify-integrator.py: no case covers the missing-sim/harness/dut.py diagnostic
- **Issue #374** (closed): sim: extracted-DUT comparator-avg-power coverage — fleet probe leg, first tb_vosprobe run, and the 45-corner extracted record
- **Issue #373** (closed): sim: run and commit the 45-corner comparator-avg-power campaign on the schematic DUT
- **Issue #371** (closed): Deduplicate the stage source_sha256 core hand-typed in all three parasitic-study manifest builders
- **Issue #368** (closed): Remove 7 hand-rolled importlib path-import blocks: the repo's own sys.path idiom already does this
- **Issue #367** (closed): signoff item 9: add four omitted harness files to the inventory and refresh the envelope from a green selftest run
- **Issue #366** (closed): run_stage's append-only check hardcodes one code-hash exemption, so resuming a lever stage after a source edit aborts
- **Issue #362** (closed): Record Reproduce line omits the run's corner-selection flags, so a subset record tells the reader to run the full grid
- **PR #387**: refactor: share the per-corner decision-time cell across the three ladder studies
- **PR #382**: Remove dead REQUIRED_POSITIVE constant in preamp_noise_pvt.py
- **PR #378**: sim: wire comparator-avg-power onto the fleet dispatch path (schematic binding)
- **PR #377**: refactor: share the duplicated item-5 source validators; fail closed on non-object derived entries
- **PR #376**: docs: reconcile signoff README verdicts with the graded report (items 1, 9, 10 are met)
- **PR #353**: docs: roadmap as of 2026-11-13
- **Issue #372** (closed): sim: wire comparator-avg-power onto the Spot-batch fleet path (schematic binding)
- **Issue #370** (closed): Consolidate the duplicated item-5 source validators in make_item5_envelope.py (the copy drifted fail-open)
- **Issue #360** (closed): Remove dead REQUIRED_POSITIVE constant in preamp_noise_pvt.py: names an invariant nothing reads
- **Issue #359** (closed): Share the per-corner decision-time cell builder: three copies of the 1.5 ns pass/fail rule derive committed evidence independently
- **Issue #354** (closed): signoff/README.md: reconcile the "Current verdict" section with the graded report (items 1, 9, 10 are met)

### 2026-11-14

- **PR #369**: evidence(noise): measure the 45-corner cascode preamp noise grid on the batch fleet
- **PR #365**: refactor(pex): classify stage.json code hashes by rule, not a fixed tuple
- **PR #361**: sim: add unscored periodic-clock bench for DR-0006's reset, supply-charge and window validation
- **Issue #363** (closed): item-9 attestation inventory omits four harness files its own scope covers, so they can change unattested
- **Issue #358** (closed): Derive the stage.json provenance key set by rule: the hardcoded allowlist already misses design_lever_study_py (#249 regression)
- **Issue #356** (closed): Add an unscored periodic-clock bench for DR-0006's pre-ratification validation (reset completion, supply charge per cycle)
- **Issue #355** (closed): Run the 45-corner preamp noise grid on the DR-0004 cascode experiment netlist

### 2026-11-13

- **Issue #88** (closed): Auditor Capability Request: worker ngspice 42 below pinned floor 46, selftest cannot run

### 2026-11-06

- **PR #350**: fix: re-pin open_pdks to f6eeac7 with ciel 2.6.1 and check tree revision
- **Issue #349** (closed): Re-pin sim open_pdks to f6eeac7 via ciel, with a revision-checked PDK search

### 2026-11-05

- **PR #346**: data: add complete 45-point paired preamp noise PVT campaign
- **Issue #209** (closed): Extend paired extracted preamp noise measurement to full PVT coverage

### 2026-11-02

- **PR #343**: feat(signoff): attest T1 item 9 with the selftest.yml-produced klt envelope
- **Issue #322** (closed): Re-audit T1 items 1, 9 and 10 under DR-0003 and attest them with klt signoff --attest

### 2026-10-29

- **Issue #67** (closed): README: embed the fleet burndown chart (one line)

### 2026-10-26

- **PR #339**: fix(kickback): nest 4-arg max() for ngspice 46 compatibility
- **Issue #336** (closed): selftest.yml: nominal comparator-kickback bench completes no points on the CI toolchain

### 2026-10-25

- **PR #337**: feat(selftest): surface failed nominal-bench ngspice logs and upload on failure
- **PR #335**: ci(selftest): attest item 9 on the toolchain runner and fix ngspice download
- **PR #334**: feat(signoff): attest T1 items 1 and 10 with klt 0.8.0 envelopes

### 2026-10-23

- **PR #332**: feat: store new sim evidence in the artifact store, commit manifests only
- **Issue #331** (closed): Adopt the common artifact store for sim evidence (manifests in git, bytes via klt artifact)

