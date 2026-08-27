# M10 — OpenROAD AutoTuner comparison

## What was built

FlowPilot can run the pinned OpenROAD AutoTuner in a reproducible derived Docker image, import its Ray trials and METRICS2.1 artifacts into FlowPilot's SQLite schema, and generate a canonical Default ORFS vs FlowPilot vs AutoTuner report. Completed AutoTuner experiments can be re-imported without rerunning ORFS.

## Why it matters

AutoTuner is an established generic flow tuner. Comparing against it prevents the project from claiming novelty merely for using search. FlowPilot's differentiator is diagnosis-driven, explainable experiment selection and physical-design-specific keep/reject reasoning.

## Fairness controls

- Same `gcd` RTL, `nangate45` platform, ORFS commit, and container lineage.
- Same single effective knob and numeric bounds.
- Four full-flow trials per optimizer.
- AutoTuner seed 42, one concurrent job.
- Zero-DRC results only.
- Raw physical metrics are compared; incompatible internal scalar scores are not.

## Observed result

FlowPilot selected WNS -0.168 ns, area 937, and wirelength 5842. AutoTuner selected WNS -0.170294 ns, area 935.256, and wirelength 5812. Both had zero DRCs. FlowPilot had better timing and lower campaign runtime; AutoTuner had slightly better area and wirelength. These are nondominated trade-offs.

## Failure cases handled

The initial integration encountered two packaging incompatibilities in the pinned AutoTuner project and then a trial-ID mapping mismatch. No ORFS trial was fabricated or discarded: pre-run failures imported zero trials, the official source was used directly through `PYTHONPATH`, and the four completed trials were re-imported after correcting the mapping.

## Likely interview questions

1. Why is comparing the two optimizers' scalar scores invalid?
2. How did you make the experiment budgets equivalent?
3. Why is a single-design result insufficient to claim superiority?
4. What does FlowPilot add beyond AutoTuner's search algorithms?
5. Why are the two selected configurations both Pareto-relevant?
