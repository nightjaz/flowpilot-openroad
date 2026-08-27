# M14: real power in PPA

## What “power” means here

OpenROAD calls OpenSTA after routing. OpenSTA uses the placed-and-routed netlist, parasitics, timing libraries, clock, and signal-activity assumptions to run `report_power`. FlowPilot reads that output; it does not guess power from area or invent a formula.

The four stored values are:

- internal power: energy used inside cells when they change state;
- switching power: energy used to charge and discharge nets;
- leakage power: power consumed even when cells are not switching;
- total power: the sum reported by OpenSTA.

All canonical values are stored in watts. Human-readable reports automatically display W, mW, or µW.

## What was built

- A parser for exact final ORFS JSON fields, OpenSTA power tables, and unit-aware fallback summaries.
- SQLite persistence for all four power values.
- Power in CLI, HTML, benchmark CSV, and AutoTuner comparison reports.
- A `power` optimization objective that gives total power the main weight while retaining timing, area, congestion, and runtime guardrails.
- Total power as a fourth Pareto dimension beside WNS, cell area, and congestion.
- Parameter-to-power correlation output.

## Real validation

Reparsing preserved final reports produced:

| Run | Internal | Switching | Leakage | Total |
|---|---:|---:|---:|---:|
| `gcd` ORFS baseline | 3.54 mW | 3.20 mW | 26.2 µW | 6.77 mW |
| `gcd` timing-selected run | 3.44 mW | 3.08 mW | 25.0 µW | 6.54 mW |
| `gcd` power-selected run | 3.37 mW | 2.86 mW | 24.0 µW | 6.26 mW |
| imported counter | 8.32 µW | 1.80 µW | 1.39 µW | 11.5 µW |

In an end-to-end four-run validation, `--objective power` selected the 6.26 mW point, 7.5% below baseline. Its WNS is -0.172 ns rather than the baseline -0.171 ns, so the lower-power and better-timing runs remain separate Pareto choices. This is the trade-off PPA analysis is supposed to expose.

## Honest boundary

This is a real tool-generated post-route estimate, but it is not measured silicon power. Switching power strongly depends on how often signals toggle. A fair comparison must keep RTL, clocks, libraries, voltage, process corner, and activity assumptions fixed. A workload-accurate claim needs representative VCD or SAIF activity and an ORFS setup that reads it. FlowPilot reports the estimate and its components; it does not claim accuracy that the input activity cannot support.
