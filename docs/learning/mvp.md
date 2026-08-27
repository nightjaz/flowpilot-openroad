# M1–M8 deterministic MVP learning notes

## What was built

A bounded ORFS runner, tolerant report parsers, canonical metrics, SQLite experiment history, CLI/HTML reporting, diagnostic rules, targeted search, normalized objectives, and Pareto filtering.

## Why it matters in physical design

Physical-design variables interact. Placement density can reduce geometric distance yet remove routing whitespace; timing repair can insert or resize cells and increase area; floorplan choices propagate through placement, CTS, and routing. A useful optimizer must preserve the full experiment context and distinguish broad timing failure from congestion-limited timing.

## Stages and controls

- Synthesis: `CLOCK_PERIOD` affects mapping and timing targets.
- Floorplan: utilization, aspect ratio, and margins establish core geometry and available whitespace.
- Placement: density, timing/routability modes, padding, and repair margins influence positions and inserted cells.
- CTS: constructs the clock distribution network; upstream placement changes its feasible solution.
- Routing: `GRT_ADJUSTMENT` conservatively changes global-route capacity assumptions.
- Final STA: produces WNS, TNS, setup, and hold evidence after routed parasitics.

## Metrics and failure cases

WNS describes the single worst endpoint; TNS describes aggregate negative slack. Area, utilization, overflow, wirelength, DRCs, runtime, CPU, and memory expose costs that a timing-only optimizer could hide. Timeouts, invalid configs, process failures, missing reports, malformed reports, and routing failures are stored instead of discarded. Missing values stay missing.

## What the code actually does

The runner validates named values against a closed schema, fingerprints the configuration and ORFS version, invokes Make with an isolated `FLOW_VARIANT`, retains stdout/stderr and discovered files, parses metrics, applies deterministic rules, and persists the record. The controller proposes a small relevant parameter change, compares it with the real baseline, and retains nondominated configurations. It does not edit RTL or arbitrary Tcl.

## Likely interview questions

1. Why can higher placement density worsen both congestion and timing?
2. Why are WNS and TNS both necessary?
3. How does CTS change setup and hold behavior?
4. Why is Pareto dominance more credible than one PPA scalar?
5. How does diagnosis-driven search differ from generic hyperparameter tuning?
6. Why are routing overflow and DRC violations different signals?
7. When is stage checkpoint reuse unsafe?
8. Why can timing repair increase area and congestion?
9. Why does AutoTuner not make FlowPilot redundant?
10. How does the fingerprint make interrupted optimization resumable?
