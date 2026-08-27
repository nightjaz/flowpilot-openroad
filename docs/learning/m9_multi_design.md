# M9 — Multi-design benchmark

## What was built

`flowpilot benchmark` runs the same deterministic optimizer, objective, platform, and maximum experiment budget across two or more designs. It produces aggregate HTML/CSV files plus the full per-design decision and Pareto reports. Failed baselines are stored and stop only that design; the rest of the suite continues.

## Why it matters in physical design

A flow knob that helps a tiny arithmetic block may hurt a processor or a wide datapath. Comparing structurally different designs is the minimum protection against cherry-picking and shows whether a diagnostic rule generalizes beyond one netlist.

## OpenROAD stages involved

Each benchmark point is a complete synthesis, floorplan, placement, CTS, routing, and final-report run. FlowPilot currently reruns the whole flow when a parameter changes because safe checkpoint reuse has not yet been proven.

## Metrics and decisions

- WNS is the worst setup slack; a less-negative value is better.
- TNS sums all negative setup slack and captures the breadth of timing failure.
- Cell area and wirelength expose physical cost.
- Congestion and DRC count protect routability and legality.
- Runtime and failure count expose optimization cost and unsafe regions.
- Pareto points preserve configurations where no other run is better in timing, area, and congestion simultaneously.

## Tuned parameter

The first four-run campaign concentrates on `PLACE_DENSITY_LB_ADDON`, the documented margin above ORFS's design-specific legal placement-density lower bound. Unlike a raw `PLACE_DENSITY` override, this value is effective in the pinned ORFS flow. If the configured default already equals a proposal, FlowPilot detects and skips that redundant experiment.

## Failure cases

Invalid designs, synthesis errors, timeouts, routing failures, and nonzero DRC results remain in SQLite. A failed baseline is never treated as an optimization opportunity and does not abort unrelated designs.

## What the code does

The benchmark coordinator invokes the existing closed-loop optimizer once per design. Every optimizer session has its own persisted decisions. The aggregate reporter normalizes improvements against each design's own baseline, never across incomparable absolute design sizes.

## Observed result

The first real campaign completed 12/12 fixed-budget runs. `gcd` improved by 0.003 ns WNS; `aes` improved by 0.001 ns while reducing cell area and wirelength; `ibex` kept its already timing-clean baseline. Every selected run finished with zero final routing overflow and zero DRC violations. During evaluation, a parser initially confused placement's dimensionless weighted-congestion cost with final routing overflow. Preserved artifacts allowed every run to be reparsed after fixing the semantic distinction, without rerunning physical implementation.

## Likely interview questions

1. Why are absolute area and timing values not comparable across different RTL designs?
2. How does a fixed per-design budget prevent cherry-picking?
3. Why should a failed baseline stop optimization for only that design?
4. Why is a Pareto frontier more honest than reporting one weighted score?
5. What structural differences make `gcd`, `ibex`, and `aes` a useful initial suite?
