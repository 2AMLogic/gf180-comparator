# Work Log

Chronological record of merged pull requests and closed issues. Newest entries appear first.

## Archives

- [2026-10](work_log/WORK_LOG_2026-10.md)
- [2026-09](work_log/WORK_LOG_2026-09.md)

## Entries

### 2026-12-30

- **PR #602**: signoff: reuse the grader release preflight in regeneration
- **PR #600**: Share the candidate DRC verdict between generation and routing
- **PR #599**: layout: remove unused routing pin fields and require Metal1 stub emission
- **Issue #601** (closed): Reuse the grader release preflight in signoff regeneration
- **Issue #587** (closed): Share the candidate DRC verdict between generation and standalone routing
- **Issue #576** (closed): Remove unused routing pin fields and require Metal1 stub emission

### 2026-12-29

- **PR #597**: chore(loom): resync installed Loom to v0.20.203
- **PR #595**: chore(loom): resync installed Loom to v0.20.200
- **Issue #123** (closed): Auditor Capability Request: Python interpreter unavailable for local harness validation

### 2026-12-28

- **PR #594**: chore(loom): resync installed Loom to v0.20.199
- **PR #592**: chore(loom): resync installed Loom to v0.20.196
- **PR #590**: docs: cite completed sensitivity sweeps in the DR-0006 checklist
- **PR #591**: fix(claim-drift): a successor must share the cited record's operating point (#588)
- **Issue #589** (closed): Update the DR-0006 ceremony checklist to reflect the completed sensitivity records
- **Issue #588** (closed): Disambiguate the 1.65 V offset citation after merging the common-mode sweeps into #554

### 2026-12-27

- **PR #585**: chore(loom): resync installed Loom to v0.20.192

### 2026-12-26

- **PR #584**: List what the package-pin records do not measure and re-stamp the consumer reads (issue #556)
- **PR #583**: Decide the unreached supplemental rung and record the extracted ladders at 1.65 V, 0.8 V and VDD-0.4 V (issue #556)
- **PR #582**: refactor: retire the test-only #229 deck and request wrappers
- **PR #580**: Resolve the 0.8 V crossings, record VDD-0.3 V, and archive the extracted ladders (issue #556)
- **PR #581**: chore(loom): resync installed Loom to v0.20.187
- **PR #579**: Bracket both common-mode edges and record the extracted probes
- **PR #578**: Record VDD − 0.4 V as usable, the 0.7 V timing and the extracted 10 kΩ kickback
- **Issue #556** (closed): Characterize offset across input voltage, and kickback into 10 kΩ, for gf180-tiny10-mcu
- **Issue #569** (closed): Remove the three test-only deck and request wrappers in parasitic_attribution.py
- **PR #575**: Record the 0.8 V common-mode point, the widened-staircase check and the 10 kΩ kickback
- **PR #574**: chore(loom): resync installed Loom to v0.20.186

### 2026-12-25

- **PR #573**: fix: wire comparator taps and regrade DRC on the delivered layout
- **PR #572**: docs(sim): re-stamp the MCU spec and registry reads on the package-pin page
- **PR #571**: chore(loom): resync installed Loom to v0.20.184
- **Issue #568** (closed): Committed comparator layout has 28 DRC violations under the current deck: tap contacts, ties, resistor SAB

### 2026-12-24

- **PR #566**: chore(loom): resync installed Loom to v0.20.176
- **PR #563**: feat: record the klt toolchain in the LEF abstract evidence
- **Issue #562** (closed): layout/comparator.abstract.json pins the LEF to the GDS but not to the klt that generated it
- **PR #561**: feat: publish the routed comparator outline and LEF abstract
- **Issue #559** (closed): COMPARATOR needs 326.1 x 88.2 um, 40 % more than the published envelope; record the outline and a LEF abstract

### 2026-12-23

- **PR #551**: Bump Repo Skills 0.29.20 -> 0.29.29
- **PR #558**: feat(sim): run the offset and decision-time benches at any input common mode, and add a 10 kohm kickback bench

### 2026-12-22

- **PR #553**: chore(loom): resync installed Loom to v0.20.165
- **PR #549**: chore(loom): resync installed Loom to v0.20.164

### 2026-12-21

- **PR #547**: docs: update bench summaries for 45-corner power and offset campaigns
- **PR #545**: docs: refresh the roadmap to 2026-12-21
- **Issue #546** (closed): docs: update bench summaries to reflect the 45-corner power and extracted-offset campaigns
- **Issue #95** (closed): Auditor guard decision: keep unresolved-variable worktree writes flagged
- **Issue #94** (closed): Auditor guard decision: keep stash-scope:create-redirect flagged
- **Issue #83** (closed): Guard friction: gh api raw-field body literal at-path
- **PR #536**: refactor: share one grader resolver between preflight and verifier
- **PR #531**: refactor(sim): remove unchecked collect() parser from klt_record
- **Issue #535** (closed): Share grader selection between regrade preflight and report verification
- **Issue #456** (closed): Remove the unchecked fleet report parser from klt_record.py
- **Issue #452** (closed): Run DR-0006's unrun sensitivity sweeps and fold all four validation results into the proposed record (T1 item 5, average power)
- **Issue #494** (closed): Share stored-evidence manifest validator and HTTP broker client between evidence_store.py and check_artifact_manifests.py

### 2026-12-19

- **Issue #482** (closed): Isolate Loom test fixtures before changing Git remotes
- **Issue #448** (closed): WORK_PLAN hold marker: upstream renderer half of #446 and the follow-up Guide re-render are untracked

### 2026-12-18

- **PR #541**: refactor: move fixed-corner attribution tests to the run command
- **Issue #539** (closed): Exercise fixed-corner attribution through the CLI and retire its test-only runner

### 2026-12-17

- **PR #540**: Bump Repo Skills 0.27.8 -> 0.29.20

### 2026-12-16

- **PR #538**: refactor: share staged-file integrity check across evidence ingests
- **PR #534**: chore(loom): resync installed Loom to v0.20.144
- **PR #533**: chore(loom): resync installed Loom to v0.20.136
- **Issue #537** (closed): Share staged-file integrity checks across fleet and paired-noise ingest

### 2026-12-13

- **PR #532**: chore(loom): resync installed Loom to v0.20.125

### 2026-12-08

- **PR #530**: chore(loom): resync installed Loom to v0.20.112

### 2026-12-07

- **PR #529**: chore(loom): resync installed Loom to v0.20.108
- **PR #528**: chore(loom): resync installed Loom to v0.20.103
- **PR #527**: refactor: drop 20 unreferenced re-exports from parasitic_attribution
- **PR #525**: chore(loom): resync installed Loom to v0.20.101
- **Issue #526** (closed): Remove the 20 unreferenced compatibility re-exports in parasitic_attribution.py

### 2026-12-06

- **PR #524**: chore(loom): resync installed Loom to v0.20.95

### 2026-12-05

- **PR #523**: chore(loom): resync installed Loom to v0.20.92

### 2026-12-04

- **PR #522**: test: collect each avg-power manifest check once under discovery
- **PR #520**: Install Repo Skills 0.27.8
- **PR #519**: refactor: share the PDK-free runner warning check
- **PR #517**: chore(loom): resync installed Loom to v0.20.87
- **PR #516**: chore(loom): resync installed Loom to v0.20.86
- **Issue #521** (closed): Run each average-power manifest check once under unittest discovery
- **Issue #518** (closed): Use one ResourceWarning check for named steps and single-file PDK-free runs

### 2026-12-03

- **PR #515**: chore(loom): resync installed Loom to v0.20.84
- **PR #514**: chore(loom): resync installed Loom to v0.20.82
- **PR #509**: chore(loom): resync installed Loom to v0.20.78
- **PR #513**: test: move unittest entry points to EOF in recorder and runner tests
- **PR #511**: fix: read DUT subckt headers as SPICE logical cards in harness
- **PR #508**: refactor: split qualification and summary helpers out of klt_record
- **PR #505**: refactor: share PEX netlist editing and stage execution across studies
- **Issue #512** (closed): Move two unittest entry points to EOF so direct runs include 86 skipped tests
- **Issue #510** (closed): Remove the DUT loader’s line-based SPICE header parser so continued pins are checked
- **Issue #507** (closed): Split qualification and summary modules out of klt_record.py
- **Issue #504** (closed): Split shared PEX netlist editor and ladder-stage engine out of parasitic_attribution.py

### 2026-12-02

- **PR #500**: refactor: share artifact manifest validator and HTTP broker client
- **PR #502**: fix: validate signoff evidence consistently under optimized Python
- **PR #501**: fix: validate probe inputs and unify KLT request generation
- **PR #495**: refactor: share SPICE netlist parsers and the device-geometry census
- **PR #497**: refactor: share PEX bench pins, stage runner and factor validation
- **PR #499**: fix: verify preamp noise DUT hashes and close dispatch streams
- **PR #492**: fix: compare supply rails when choosing record replay guidance
- **PR #490**: fix: gate regrade on the pinned klt release and honor $KLT
- **PR #484**: refactor(klt_record): share common-mode ingest helpers, gate cm-index full coverage
- **PR #486**: refactor: share pex probe trip-point rule and stage verify across studies
- **PR #479**: refactor: share ladder stage output and verify budget tables
- **Issue #496** (closed): Deduplicate DR-0002 row bounds, wrapper validators, and assert gates in make_item5_envelope.py and make_item8_envelope.py
- **Issue #493** (closed): Share finite-number checks, leg/request builders, and corner parsing across mk_klt_request.py, cm_tolerance_probe.py, and regen_reverse_control.py
- **Issue #487** (closed): Share SPICE netlist parsers, layout constants, and device-geometry census across layout/ and extracted_tran_feasibility.py
- **Issue #491** (closed): Share PEX bench-pin checks, #229 stage wrappers, and factor validation across pex_measure.py, parasitic_attribution.py, and design_lever_study.py
- **Issue #489** (closed): Share fleet constants, report-hash/body-sha checks, and finite-positive helpers across preamp_noise_pvt.py and preamp_noise_probe.py
- **Issue #488** (closed): Preserve a supply-only grid restriction in record reproduction guidance
- **Issue #485** (closed): run-pdk-free-tests.sh: regrade step is red on hosts whose klt is not the pinned 0.8.0 grader
- **Issue #480** (closed): Share common-mode ingest pipeline and request/executor validators in klt_record.py
- **Issue #483** (closed): Share probe trip-point derivation and fixed-corner runner/verifier helpers across layout/pex
- **Issue #478** (closed): Share stage analysis and verification helpers across the three ladder studies

### 2026-11-28

- **PR #472**: chore: resync installed Loom surfaces

### 2026-11-24

- **PR #466**: refactor: share the DUT fragment-compatibility scan between local and fleet guards
- **PR #471**: feat: record pre-cascode combined lever and RC budget in DR-0009
- **Issue #465** (closed): Share the DUT fragment compatibility check between local and fleet simulations
- **Issue #453** (closed): DR-0007 follow-up: measure pair + tail levers combined with parasitic reduction on the current extracted netlist and state the td_od50 parasitic budget (T1 item 7)

### 2026-11-23

- **PR #470**: fix: report bundle overdrive in extracted probe resolution
- **PR #457**: feat: screen combined latch sizing and parasitic budgets on the pre-cascode DUT
- **PR #460**: fix: derive the extracted referral's probe-resolution period from the bundle's t_per override
- **PR #458**: Land the DR-0006 item-4 sensitivity records (0/100 fF, 1/50 mV, 32 MHz) on both DUTs
- **PR #467**: fix: thread the claim-drift count threshold through walk() per call
- **Issue #468** (closed): Decide the disclosure policy for client-local paths and AWS execution detail in committed fleet evidence
- **Issue #469** (closed): Extracted referral's overdrive figure quotes nominal v_od under a --v-od sensitivity override
- **Issue #459** (closed): avg-power recorder: dut_vos referral quantisation note quotes nominal t_per in t_per-overridden sensitivity records
- **Issue #454** (closed): Remove the shared count threshold from the claim-drift checker

### 2026-11-22

- **PR #464**: refactor: delegate fixed-corner parasitic attribution builders to the budget builders
- **PR #462**: test: move shared klt evidence fixtures into harness.tests.klt_record_fixtures
- **Issue #463** (closed): Reuse the budget study’s deck and request builders for fixed-corner parasitic attribution
- **Issue #461** (closed): Decouple average-power sensitivity tests from the recorder test suite

### 2026-11-21

- **PR #455**: feat: sensitivity overrides and corner subsets for the avg-power fleet recorder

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

