# Whole-comparator spread at VDD − 0.3 V: 30 of 45 corners returned, no record (issue #556)

The transient Monte Carlo of the whole comparator at a VDD − 0.3 V input common mode returned the
2.97 V and 3.30 V supply legs inside this issue's fleet window. The 3.63 V leg was not admitted, so
`sim/tools/klt_record.py` could not mint a record (it needs every supply leg). The two reports are
stored here with the statistics the committed derivation code gives for them. Nothing is scored and
no bound is ratified at this common mode.

- **What ran**: `KLT_SIM_BACKEND=batch python3 sim/tools/klt_record.py comparator-offset-tran --mc-n 200 --vcm vdd-0.3 --stair-scale 10`, one request per supply, 3,000 units each (5 processes × 3 temperatures × N = 200 draws, seed 20260909, mismatch only).
- **DUT**: `comparator-dr0001`, schematic, `design/comparator.spice` sha256 `0df618e73b1f0736aac33c786eac58e5a7381f55b3a4e41dc4eb56d9a8ad0d8a`.
- **Commit**: `7ecfad8f`, clean (source bundle `source-bundle.json`, staged sources under `sources/`).
- **Operating point**: input common mode `vdd-0.3` = 2.67 V at 2.97 V supply and 3.00 V at 3.30 V supply, not the binding's 1.65 V. Staircase widened 10x, to ±50.4 mV in 1.6 mV steps. The 10x staircase was not re-checked at 1.65 V.
- **Executor**: `klt sim` batch fleet, Spot: 2.97 V supply job `klt-sim-51e8739d771c` launched 12:58:02Z, exit code 4, 405 s; 3.30 V supply job `klt-sim-e5e585a01295` launched 12:21:48Z, exit code 0, 406 s. The 3.63 V supply leg was not admitted (`batch_no_capacity`).

## Result

29 of the 30 returned corners have a complete population of 200 draws. Their scored 3σ spread, including the derived load-resistor term, is 3.613 to 25.343 mV; the simulated-only 3σ is 2.775 to 20.333 mV and the mean offset −0.192 to 0.512 mV. 2 of the 29 are over the 15 mV comparison level: `ss_-40c_3.30v` at 25.343 mV, `ss_27c_2.97v` at 20.718 mV.

`ss_-40c_2.97v` has no σ. 189 of its 200 draws tripped inside the staircase, 5 tripped below it and
6 above it, so the bench drops the corner before deriving a σ (`INCOMPLETE_POPULATION`). A draw that
trips outside ±50.4 mV is at least that far from zero. The 15 corners of the 3.63 V supply did not
run.

VDD − 0.3 V therefore fails the spread test of `sim/package-pin-inputs.md` at the corners listed
above, each with a complete population. The corner without a σ and the 15 corners that did not run
are not verified and count as neither pass nor circuit failure.

## Derivation

`partial-derived.json` is the output of `derive_offset_tran` and `drop_incomplete_populations` in
`sim/tools/klt_record.py`, run on the two archived `report-main-v*.json` with the bundle's own
staircase parameters: the same code path a record takes, stopping before the archive step.

| corner-id | draws | 3σ total (mV) | 3σ simulated (mV) | mean (µV) | gain | latch 1σ (mV) | over 15 mV |
|---|---|---|---|---|---|---|---|
| `ff_-40c_2.97v` | 200 | 3.766 | 3.129 | -64 | 11.27 | 0.835 | no |
| `ff_-40c_3.30v` | 200 | 3.645 | 3.143 | -88 | 13.24 | 0.834 | no |
| `ff_125c_2.97v` | 200 | 4.136 | 3.597 | -8 | 9.95 | 0.863 | no |
| `ff_125c_3.30v` | 200 | 4.277 | 3.827 | -48 | 10.88 | 0.878 | no |
| `ff_27c_2.97v` | 200 | 3.725 | 3.172 | -16 | 11.37 | 0.814 | no |
| `ff_27c_3.30v` | 200 | 3.632 | 3.172 | 0 | 12.95 | 0.757 | no |
| `fs_-40c_2.97v` | 200 | 13.315 | 10.014 | -192 | 2.90 | 3.226 | no |
| `fs_-40c_3.30v` | 200 | 6.199 | 3.737 | 32 | 5.23 | 1.047 | no |
| `fs_125c_2.97v` | 200 | 6.282 | 4.360 | 64 | 4.89 | 1.220 | no |
| `fs_125c_3.30v` | 200 | 5.218 | 4.048 | 40 | 6.96 | 1.141 | no |
| `fs_27c_2.97v` | 200 | 6.444 | 3.904 | -24 | 4.63 | 1.091 | no |
| `fs_27c_3.30v` | 200 | 5.024 | 3.533 | -8 | 6.87 | 0.978 | no |
| `sf_-40c_2.97v` | 200 | 4.468 | 3.169 | 48 | 8.58 | 0.847 | no |
| `sf_-40c_3.30v` | 200 | 4.062 | 3.166 | 64 | 11.01 | 0.870 | no |
| `sf_125c_2.97v` | 200 | 4.077 | 3.219 | -72 | 9.59 | 0.798 | no |
| `sf_125c_3.30v` | 200 | 3.900 | 3.235 | -80 | 11.36 | 0.755 | no |
| `sf_27c_2.97v` | 200 | 3.812 | 2.775 | -80 | 9.85 | 0.705 | no |
| `sf_27c_3.30v` | 200 | 3.613 | 2.857 | -80 | 12.05 | 0.730 | no |
| `ss_-40c_3.30v` | 200 | 25.343 | 20.333 | 512 | 2.08 | 6.804 | yes |
| `ss_125c_2.97v` | 200 | 10.832 | 7.514 | -56 | 3.28 | 2.271 | no |
| `ss_125c_3.30v` | 200 | 6.207 | 4.215 | 40 | 5.79 | 1.112 | no |
| `ss_27c_2.97v` | 200 | 20.718 | 15.551 | -48 | 2.05 | 5.084 | yes |
| `ss_27c_3.30v` | 200 | 7.242 | 4.005 | -32 | 4.66 | 1.046 | no |
| `tt_-40c_2.97v` | 200 | 5.618 | 3.449 | 32 | 5.87 | 0.894 | no |
| `tt_-40c_3.30v` | 200 | 4.580 | 3.219 | 72 | 8.26 | 0.866 | no |
| `tt_125c_2.97v` | 200 | 5.131 | 4.076 | 40 | 7.40 | 1.093 | no |
| `tt_125c_3.30v` | 200 | 4.807 | 4.074 | 56 | 9.37 | 1.097 | no |
| `tt_27c_2.97v` | 200 | 4.732 | 3.340 | 80 | 7.38 | 0.898 | no |
| `tt_27c_3.30v` | 200 | 4.236 | 3.289 | 72 | 9.60 | 0.901 | no |
| `ss_-40c_2.97v` | 189 of 200 | no σ | no σ | | 0.48 | | not verified |

## Reproduce

At commit `7ecfad8f`: `KLT_SIM_BACKEND=batch python3 sim/tools/klt_record.py comparator-offset-tran --mc-n 200 --vcm vdd-0.3 --stair-scale 10`. With every supply leg admitted it mints a non-complete record that drops `ss_-40c_2.97v`.

## Stored evidence

The bytes of this run are in the fleet artifact store, not in git (issue #331). Manifest: `manifests/artifacts/comparator-offset-tran-20261226-7ecfad8-vdd03-spread.manifest.json` (13 objects, 18705872 B). Paths above are the manifest `name`s. Fetch one, hash-verified, with:

```
klt artifact get manifests/artifacts/comparator-offset-tran-20261226-7ecfad8-vdd03-spread.manifest.json#<name> -o <out>
python3 scripts/check_artifact_manifests.py verify manifests/artifacts/comparator-offset-tran-20261226-7ecfad8-vdd03-spread.manifest.json
```

| name | size (B) | sha256 |
|---|---:|---|
| `sim/comparator-offset-tran/probes/20261226-7ecfad8-vdd03-spread/body-v2.97.spice` | 1160 | `ebaeac91bec464c593d21b8b0a2a4562d94f0c61eff98786cc6c6ef792a42cad` |
| `sim/comparator-offset-tran/probes/20261226-7ecfad8-vdd03-spread/body-v3.30.spice` | 1158 | `b433fe77b355a21e90eb6df04e7e51c4d4eb9607111559d0b34a2024ac7b2308` |
| `sim/comparator-offset-tran/probes/20261226-7ecfad8-vdd03-spread/design.ngspice` | 3167 | `7e222f050318388f37543a64fbd0be55cc15e4b93f57501a09f7c159c4c9e561` |
| `sim/comparator-offset-tran/probes/20261226-7ecfad8-vdd03-spread/partial-derived.json` | 19012 | `41800fc886680ce7ff38f8344d0c1de21a60eaea0ecbe9e10c4a469d32b638d3` |
| `sim/comparator-offset-tran/probes/20261226-7ecfad8-vdd03-spread/report-main-v2.97.json` | 9330719 | `6e5ac63c2b31069e018775a07095a9812c0b7ddb2e7c0693d8dbf2e473e7d204` |
| `sim/comparator-offset-tran/probes/20261226-7ecfad8-vdd03-spread/report-main-v3.30.json` | 9320051 | `69259863887b916ddebd8673212623d98b658df8ae3bce6aa9c36e231cd455dd` |
| `sim/comparator-offset-tran/probes/20261226-7ecfad8-vdd03-spread/request-main-v2.97.json` | 2294 | `dffafbeadb5196e7509efd66421852d5f942bc960f76b9a342e7432b3f8804bb` |
| `sim/comparator-offset-tran/probes/20261226-7ecfad8-vdd03-spread/request-main-v3.30.json` | 2294 | `378aa313b5fd30a3b4c67a5dcadbf57dca2dda37b447c70cba6f4c6fe53ac179` |
| `sim/comparator-offset-tran/probes/20261226-7ecfad8-vdd03-spread/source-bundle.json` | 4113 | `2ffbc651160e3a308b6b71c4d29738f802eba3b67fb80af738d5008ee945ab07` |
| `sim/comparator-offset-tran/probes/20261226-7ecfad8-vdd03-spread/sources/dut-binding.json` | 1111 | `9ed024b2e635e241570e47b0e48c2fbe8719c0c4dbd38c92b7e97c1b06e49701` |
| `sim/comparator-offset-tran/probes/20261226-7ecfad8-vdd03-spread/sources/dut/comparator.spice` | 8743 | `0df618e73b1f0736aac33c786eac58e5a7381f55b3a4e41dc4eb56d9a8ad0d8a` |
| `sim/comparator-offset-tran/probes/20261226-7ecfad8-vdd03-spread/sources/testbench/tb.json` | 5786 | `23c8438924697d63ab0d29e79d3ce118dc8968cc5ca42268fbe5dc789b3257d9` |
| `sim/comparator-offset-tran/probes/20261226-7ecfad8-vdd03-spread/sources/testbench/tb_offset_tran.spice` | 6264 | `6d23afaf84b3e8da55fad7cce2518a12bd8ffd63712b0f8c256cd61e2f351f23` |
