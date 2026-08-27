# Evaluation protocol and results

All numbers below were parsed from preserved, real ORFS artifacts. They are not estimates or fabricated examples.

## M14 final power analysis

FlowPilot now parses the final OpenSTA `report_power` breakdown and stores every value in watts. Reparsed preserved artifacts show the default `gcd` run at 6.77 mW total (3.54 mW internal, 3.20 mW switching, 26.2 µW leakage) and the timing-selected FlowPilot run at 6.54 mW (3.44 mW internal, 3.08 mW switching, 25.0 µW leakage). Under the same ORFS activity assumptions, that is a 3.4% reduction in reported total power alongside the previously reported timing and area improvements. The imported counter reports 11.5 µW total.

An end-to-end four-run `--objective power` validation reused the preserved `PLACE_DENSITY_LB_ADDON` sweep and selected the 0.1 configuration at 6.26 mW: 7.5% below baseline. Its WNS is -0.172 ns, 0.001 ns worse than baseline, while cell area falls from 970 to 906. FlowPilot retains both this point and the timing-selected 6.54 mW / -0.168 ns point on the PPA Pareto frontier instead of hiding the trade-off.

These are post-route OpenSTA estimates, not measured silicon power. The comparison is meaningful because the paired runs use the same RTL, clock, Nangate45 libraries, voltage/corner setup, and ORFS activity assumptions. They do not establish workload-accurate power without realistic VCD/SAIF activity.

## M13 imported-RTL smoke test

FlowPilot imported the checked-in eight-bit counter through `flowpilot.toml`, staged its RTL and generated constraint outside the ORFS checkout, and completed the pinned Docker flow from synthesis through detailed routing. Run `counter_nangate45_20260827_155949_b8358d` finished with WNS 0.00 ns, TNS 0.00 ns, 0 setup and hold violations, cell area 95, wirelength 367, 0 routing overflow, and 0 DRC violations. Wall time was 7 seconds on the commissioning host. This proves the external-project path works for a small standard-cell RTL design; it is not a claim that arbitrary SoCs require no design-specific setup.

## M11 timing-path analysis

FlowPilot analyzed the final OpenROAD STA reports for the selected `gcd`, `ibex`, and `aes` runs. After duplicate report sections were removed, the reports contained 2, 4, and 3 unique setup paths respectively. Observed combinational depths ranged from 1 to 36 cells; the highest fanouts printed on sampled paths were 8 for `gcd`, 171 for `ibex`, and 36 for `aes`. See `docs/learning/m11_timing_graph.md` and `reports/timing_*_m11.html` for scope and details.

## M12 optional advisor validation

The optional advisor was exercised against the preserved selected `gcd` run using the checked-in offline response fixture. The bounded `SETUP_SLACK_MARGIN=0.2` proposal passed deterministic validation and was reported without execution. Separate tests rejected an invented parameter, an out-of-range value, and a wrong JSON type. This validates the integration and safety boundary, not the quality of a live model; no live API result is claimed.

## Initial single-design commissioning result

Platform: `nangate45`  
ORFS commit: `8359fde81991e6118b15b8a93fcde606b577794d`  
Container: `openroad/orfs@sha256:6b279bd4f039c2224e03a94795511a43d69fc9665f4fe33381172cf49d0ce627`  
Objective: timing, 10 configurations, duplicate experiments reused by fingerprint

| Design | Configuration | WNS (ns) | TNS (ns) | Cell area | Core area | Util. | Wirelength | Congestion | DRC | Runtime |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| gcd | ORFS baseline | -0.171 | -7.6 | 970 | 1076.768 | 90% | 6277 | 0% | 0 | 63 s |
| gcd | FlowPilot best: `PLACE_DENSITY_LB_ADDON=0.3` | **-0.168** | **-7.5** | **937** | 1076.768 | **87%** | **5842** | 0% | 0 | 71 s |

The selected run improves WNS by 0.003 ns (1.75%), TNS by 0.1 ns, cell area by 3.4%, and wirelength by 6.9%; wall time increases by 8 seconds. Setup violations remain 51. This is a small-design commissioning result, not evidence of general superiority.

The optimizer also retained nondominated alternatives. For example, `CORE_UTILIZATION=45` with the selected density add-on has worse WNS (-0.177 ns) but lower utilization (67%) and wirelength (4351), so it remains useful when floorplan/routing trade-offs matter.

The automatic decision history and Pareto plot are generated in `reports/autonomous_gcd_timing.html`.

## M9 multi-design benchmark

Command: `flowpilot benchmark gcd ibex aes --platform nangate45 --objective timing --budget 4`

The same four-run maximum was applied to each design. Duplicate configurations were reused by fingerprint, every result was reparsed with the final-routing congestion parser, and no design or failed point was omitted.

| Design | Structure | Baseline WNS | Selected WNS | WNS Δ | Area Δ | Wirelength Δ | Final overflow | DRC | Runs | Failures | Measured runtime |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| gcd | small arithmetic/control | -0.171 | **-0.168** | +0.003 ns | -3.40% | -6.93% | 0% | 0 | 4 | 0 | 271 s |
| ibex | processor/control-heavy | **+0.001** | **+0.001** | 0 ns | 0% | 0% | 0% | 0 | 4 | 0 | 1699 s |
| aes | datapath-heavy | +0.001 | **+0.002** | +0.001 ns | -2.29% | -3.54% | 0% | 0 | 4 | 0 | 1378 s |

The `ibex` outcome is deliberately retained: FlowPilot found no scalar timing-objective improvement and kept the ORFS baseline, while preserving two Pareto alternatives. A result where the optimizer declines to change a clean design is evidence against cherry-picking, not a failed demonstration.

The fixed-budget dataset represents 3348 seconds (55.8 minutes) of measured ORFS runtime. The aggregate report is `reports/benchmark_gcd_ibex_aes.html`; the adjacent CSV contains exact run IDs and unrounded metrics.

## Remaining controlled evaluation

For at least three public designs, compare default ORFS, FlowPilot, and OpenROAD AutoTuner with the same experiment or wall-time budget. Preserve failures and report baseline/best WNS, TNS, cell/core area, utilization, congestion, wirelength, DRC count, runtime, run count, and failure rate. Publish the nondominated frontier instead of cherry-picking only a scalar winner.

| Design | Method | Baseline WNS | Best WNS | Area delta | Congestion delta | Runs | Runtime |
|---|---|---:|---:|---:|---:|---:|---:|
| gcd | FlowPilot | -0.171 | -0.168 | -3.40% | 0 pp | 4 | 271 s |
| ibex | FlowPilot | +0.001 | +0.001 | 0% | 0 pp | 4 | 1699 s |
| aes | FlowPilot | +0.001 | +0.002 | -2.29% | 0 pp | 4 | 1378 s |

Store the ORFS commit, platform, host, RTL/constraint hashes, and budgets beside the completed table.

## M10 initial AutoTuner comparison

The first controlled comparison uses `gcd`, `nangate45`, four full-flow trials per optimizer, the same `PLACE_DENSITY_LB_ADDON` range `[0.0, 0.3]`, and the same pinned ORFS container lineage. AutoTuner uses its official seeded random search (`seed=42`, one concurrent job); FlowPilot uses deterministic diagnosis-driven coordinate choices. Default ORFS is the shared reference.

| Method | Trials | Selected add-on | WNS | TNS | Cell area | Wirelength | DRC | Selected-run time | Campaign measured time |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Default ORFS | 1 | configured default | -0.171 | -7.6 | 970.000 | 6277 | 0 | 63 s | — |
| FlowPilot | 4 | 0.300000 | **-0.168** | **-7.5** | 937.000 | 5842 | 0 | **71 s** | **271 s** |
| OpenROAD AutoTuner | 4 | 0.209210 | -0.170294 | -7.5104 | **935.256** | **5812** | 0 | 94.35 s | 354.70 s |

FlowPilot found the better timing point and used less measured campaign time. AutoTuner found a slightly smaller-area, shorter-wirelength point. Neither result dominates the other, and both are retained. This is a single-design, single-knob, four-trial comparison; it demonstrates reproducible integration and budget accounting, not general superiority over AutoTuner.

The exact canonical comparison is in `reports/autotuner_comparison_gcd.csv`, with an HTML rendering beside it. AutoTuner image ID: `sha256:452e36a42415cabe654434a20cadb8db258a93f0796e35761b29adca57929fc0` (2.12 GB).
