# Extracted trip-point probe at a VDD − 0.4 V common mode: no record (issue #556)

The probe phase of the extracted regeneration campaign at a VDD − 0.4 V input common mode
returned one of its three supply legs inside this issue's fleet window, so no main leg was
generated and `sim/tools/klt_record.py` minted no record. The returned probe report is
stored here as the evidence of the trip shift at those 15 corners. Nothing here is a timing
or spread result, and no bound is scored.

- **What ran**: the phase-1 probe of `KLT_SIM_BACKEND=batch python3 sim/tools/klt_record.py comparator-regeneration --dut comparator-dr0001-layout --vcm vdd-0.4 --pack-vos` (`tb_vosprobe.spice`, one request per supply, 15 units each).
- **DUT**: `comparator-dr0001-layout`, extracted, adapted netlist sha256 `9685506d829bb834f956978742486de99e97c7ba17dfad2e207ea856f1a0b2ae` (the delivered layout re-extracted with klt 0.10.13).
- **Commit**: `7ecfad8f`, clean (source bundle `source-bundle.json`, staged sources under `sources/`).
- **Operating point**: input common mode `vdd-0.4` = 2.57 V at 2.97 V supply, 2.9 V at 3.30 V supply, 3.23 V at 3.63 V supply, not the binding's 1.65 V.
- **Executor**: `klt sim` batch fleet, Spot, m6i.4xlarge: 3.63 V supply job `klt-sim-6e1c2c89b0b7` launched 12:05:47Z, exit code 0, 110 s. The 2.97 V and 3.30 V supply legs were not admitted (`batch_no_capacity`).
- **Probe**: a differential ramp from −40 mV to +40 mV over 80 µs about the common mode, clock free-running. `t_flip` is the first rising crossing of the supply-normalised output through 0.5, searched from 8 µs, where the ramp is at −32 mV. A unit with no crossing errors (`out of interval`).

## Result

All 15 corners at the 3.63 V supply switched inside the search window. The trip point
ranged from −21.388 to −6.118 mV at a common mode of 3.23 V (VDD − 0.4 V). At the
same 15 corners it ranged from −21.488 to −4.658 mV at a common mode of 1.65 V, as
measured by the [10 kΩ probe on this netlist](../../comparator-kickback-10k/records/20261226-102800545992-a9a89b3.md).

The 2.97 V and 3.30 V supply legs were not admitted, so the trip shift at the other
30 corners and the 1 mV and 50 mV trip-referred timing at VDD − 0.4 V remain unmeasured.

| corner-id | supply (V) | `t_flip` (µs) | trip point (mV) | unit status |
|---|---|---|---|---|
| `ff_-40c_3.63v` | 3.63 | 28.151 | −11.849 | pass |
| `ff_125c_3.63v` | 3.63 | 18.612 | −21.388 | pass |
| `ff_27c_3.63v` | 3.63 | 24.221 | −15.779 | pass |
| `fs_-40c_3.63v` | 3.63 | 31.152 | −8.848 | pass |
| `fs_125c_3.63v` | 3.63 | 23.682 | −16.318 | pass |
| `fs_27c_3.63v` | 3.63 | 28.302 | −11.698 | pass |
| `sf_-40c_3.63v` | 3.63 | 32.682 | −7.318 | pass |
| `sf_125c_3.63v` | 3.63 | 25.572 | −14.428 | pass |
| `sf_27c_3.63v` | 3.63 | 29.832 | −10.168 | pass |
| `ss_-40c_3.63v` | 3.63 | 33.882 | −6.118 | pass |
| `ss_125c_3.63v` | 3.63 | 28.423 | −11.577 | pass |
| `ss_27c_3.63v` | 3.63 | 31.962 | −8.038 | pass |
| `tt_-40c_3.63v` | 3.63 | 32.051 | −7.949 | pass |
| `tt_125c_3.63v` | 3.63 | 24.822 | −15.178 | pass |
| `tt_27c_3.63v` | 3.63 | 29.202 | −10.798 | pass |

## Reproduce

At commit `7ecfad8f`: `python3 layout/run_extract_sim.py`, then `KLT_SIM_BACKEND=batch python3 sim/tools/klt_record.py comparator-regeneration --dut comparator-dr0001-layout --vcm vdd-0.4 --pack-vos`.

## Stored evidence

The bytes of this run are in the fleet artifact store, not in git (issue #331). Manifest: `manifests/artifacts/comparator-regeneration-20261226-7ecfad8-vdd04-probe.manifest.json` (26 objects, 201851 B). Paths above are the manifest `name`s. Fetch one, hash-verified, with:

```
klt artifact get manifests/artifacts/comparator-regeneration-20261226-7ecfad8-vdd04-probe.manifest.json#<name> -o <out>
python3 scripts/check_artifact_manifests.py verify manifests/artifacts/comparator-regeneration-20261226-7ecfad8-vdd04-probe.manifest.json
```

| name | size (B) | sha256 |
|---|---:|---|
| `sim/comparator-regeneration/probes/20261226-7ecfad8-vdd04-probe/body-v3.63.spice` | 1136 | `a40d394526a47cedbbc0fce18c1f8392c344844b15f6f9abf491ffb5366c70d5` |
| `sim/comparator-regeneration/probes/20261226-7ecfad8-vdd04-probe/design.ngspice` | 3167 | `7e222f050318388f37543a64fbd0be55cc15e4b93f57501a09f7c159c4c9e561` |
| `sim/comparator-regeneration/probes/20261226-7ecfad8-vdd04-probe/ngspice-logs/v3.63/ff_novdd_125C` | 7507 | `ea0362f648e5c5b12144ea45b4171f06de500bbd57c0585916ffc90658c77ac2` |
| `sim/comparator-regeneration/probes/20261226-7ecfad8-vdd04-probe/ngspice-logs/v3.63/ff_novdd_27C` | 7431 | `bcd606cff11a57ab4a7fc9f294acdae2e3c13e737ed23637228240f711f7fe02` |
| `sim/comparator-regeneration/probes/20261226-7ecfad8-vdd04-probe/ngspice-logs/v3.63/ff_novdd_n40C` | 7432 | `455caa85b24c75a35b93908d7c446e2680fdee4fd79d520ffbd1d89c128bd990` |
| `sim/comparator-regeneration/probes/20261226-7ecfad8-vdd04-probe/ngspice-logs/v3.63/fs_novdd_125C` | 7507 | `4eb252c7515c4feaa01bd5a04b55188d69d56c796caa046f29a2734d3c614db7` |
| `sim/comparator-regeneration/probes/20261226-7ecfad8-vdd04-probe/ngspice-logs/v3.63/fs_novdd_27C` | 7431 | `336883783b423b9ab55a39b2ae22ff0c5a2b4c380a62d1a724511497e3ce645f` |
| `sim/comparator-regeneration/probes/20261226-7ecfad8-vdd04-probe/ngspice-logs/v3.63/fs_novdd_n40C` | 7432 | `e86413215f119bb27365f5e910b11f82b4d8b0a88c0901bb52abb57b10f149ba` |
| `sim/comparator-regeneration/probes/20261226-7ecfad8-vdd04-probe/ngspice-logs/v3.63/sf_novdd_125C` | 7432 | `56543ff58ea466c8b87b779fb672305aa362ffdc526499e0dde6130e806be271` |
| `sim/comparator-regeneration/probes/20261226-7ecfad8-vdd04-probe/ngspice-logs/v3.63/sf_novdd_27C` | 7431 | `6252bce048afd017451e6142e7cd084f4d94e46c6876922f5a9ee9ae301b72a7` |
| `sim/comparator-regeneration/probes/20261226-7ecfad8-vdd04-probe/ngspice-logs/v3.63/sf_novdd_n40C` | 7432 | `0c074a0858e7a73dd1d6d2e7adfd178730abc0980a0da1222a907b9777829510` |
| `sim/comparator-regeneration/probes/20261226-7ecfad8-vdd04-probe/ngspice-logs/v3.63/ss_novdd_125C` | 7507 | `5f2116f6ea65c891b0686fb75f0e6a90a687d9a83cd7a0ad736ae48b85866914` |
| `sim/comparator-regeneration/probes/20261226-7ecfad8-vdd04-probe/ngspice-logs/v3.63/ss_novdd_27C` | 7431 | `c06c1bfd74dad6d9fa5c753d1143034a135b1ffea135c24452eec2d7be48bb4f` |
| `sim/comparator-regeneration/probes/20261226-7ecfad8-vdd04-probe/ngspice-logs/v3.63/ss_novdd_n40C` | 7432 | `23c475bbeaec95a5e76ce8fc298aa9cbae9b8a00e0c9003bbcb5d0174d205ca6` |
| `sim/comparator-regeneration/probes/20261226-7ecfad8-vdd04-probe/ngspice-logs/v3.63/tt_novdd_125C` | 7507 | `6b55afd42274e561c861bf0a51507be7d149f13aad7788a900db1d60926ef92d` |
| `sim/comparator-regeneration/probes/20261226-7ecfad8-vdd04-probe/ngspice-logs/v3.63/tt_novdd_27C` | 7431 | `29c8c847a56f77ed40d3863b0d3b0c2a0baa4e14d3bd2e768dc6ae2709cfae10` |
| `sim/comparator-regeneration/probes/20261226-7ecfad8-vdd04-probe/ngspice-logs/v3.63/tt_novdd_n40C` | 7432 | `c7876b932ffe451b7cbacd8e8975b63f73b2b189cf9bf6abd38cfa3433dbc3b7` |
| `sim/comparator-regeneration/probes/20261226-7ecfad8-vdd04-probe/report-probe-v3.63.json` | 26339 | `a2ae3fc655d4a69a48e6f5b0b6d40634f4c805d9b96fdb8ee3154835cf9c011a` |
| `sim/comparator-regeneration/probes/20261226-7ecfad8-vdd04-probe/request-probe-v3.63.json` | 1735 | `fcf6a9e02550bdf81caa6f09c285163e348761f12e0728af5dec1e672078e0c2` |
| `sim/comparator-regeneration/probes/20261226-7ecfad8-vdd04-probe/source-bundle.json` | 5027 | `13f9bc52e6f95d8f00d69512648d562a8e493e6884c76d0bdc91ec9c9a52362d` |
| `sim/comparator-regeneration/probes/20261226-7ecfad8-vdd04-probe/sources/dut-binding.json` | 1944 | `0c3561ab929e88c25421e8ec10dd3c60f2c02fe73050c2dabacbf04497316636` |
| `sim/comparator-regeneration/probes/20261226-7ecfad8-vdd04-probe/sources/dut/comparator.dut-layout.spice` | 20680 | `9685506d829bb834f956978742486de99e97c7ba17dfad2e207ea856f1a0b2ae` |
| `sim/comparator-regeneration/probes/20261226-7ecfad8-vdd04-probe/sources/testbench/tb.json` | 19484 | `50bed78e2f8eb83ad683786756dfc1796fc7c4daef67ce0161b782ba7b59cb68` |
| `sim/comparator-regeneration/probes/20261226-7ecfad8-vdd04-probe/sources/testbench/tb_regeneration.spice` | 5557 | `ef3dc3be1476a8cbacf2afc13c33abb3b116dd7e7fd7e3e81219f0f12edf66da` |
| `sim/comparator-regeneration/probes/20261226-7ecfad8-vdd04-probe/sources/testbench/tb_regeneration_reverse.spice` | 2818 | `93df669541d0407e10b8c7c712ee4b5f75de1ffe5062cbd1ea03efaa121c8476` |
| `sim/comparator-regeneration/probes/20261226-7ecfad8-vdd04-probe/sources/testbench/tb_vosprobe.spice` | 2189 | `56475d33709d034f209970fe4cecd0d8095e2b9a0c9aaa078569dadf9674a0d0` |
