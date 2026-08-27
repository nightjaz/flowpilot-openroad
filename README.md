# FlowPilot

FlowPilot is a deterministic, explainable experimentation framework for OpenROAD Flow Scripts (ORFS). It runs RTL-to-GDS configurations, converts reports into canonical metrics, diagnoses physical-design bottlenecks, and explores only relevant, documented flow knobs. An LLM is neither used nor required.

> Status: M1–M12 are operational: real `gcd`, `ibex`, and `aes` evaluation, a pinned equal-budget OpenROAD AutoTuner comparison, STA timing-path graph analysis, and a strictly validated optional LLM advisor. The deterministic system does not require an LLM, and FlowPilot never fabricates QoR.

## Real result at a glance

In a fixed four-run-per-design campaign, FlowPilot improved `gcd` WNS from -0.171 to -0.168 ns, kept the already timing-clean `ibex` baseline at +0.001 ns, and improved `aes` from +0.001 to +0.002 ns while reducing its area 2.29%. All 12 selected-budget runs completed with zero final routing overflow and zero DRCs. See `docs/results.md` for provenance, costs, and Pareto alternatives.

## Architecture

```text
RTL + constraints -> isolated ORFS run -> artifact discovery -> report parsers
                                                            |
                         HTML/CLI <- diagnostics <- canonical metrics
                              |                             |
                              +--- SQLite experiment store -+
                                             |
                          targeted search + Pareto frontier
```

## Quick start

Requirements: Python 3.10+, GNU Make, and a pinned checkout of `OpenROAD-flow-scripts`.

```bash
git clone https://github.com/The-OpenROAD-Project/OpenROAD-flow-scripts.git external/OpenROAD-flow-scripts
git -C external/OpenROAD-flow-scripts checkout <PINNED_COMMIT>
python -m pip install -e .
flowpilot baseline gcd --platform nangate45 --orfs external/OpenROAD-flow-scripts
```

The exact ORFS commit is read from Git and stored with every experiment. Set `ORFS_ROOT` instead of passing `--orfs` if preferred.

```bash
flowpilot sweep gcd --platform nangate45 --orfs "$ORFS_ROOT" \
  --param PLACE_DENSITY_LB_ADDON --values 0.0,0.1,0.3
flowpilot optimize gcd --platform nangate45 --orfs "$ORFS_ROOT" \
  --objective timing --budget 10
flowpilot benchmark gcd ibex aes --platform nangate45 --orfs "$ORFS_ROOT" \
  --objective timing --budget 4
docker build -f docker/autotuner.Dockerfile -t flowpilot/autotuner:orfs-6b279 .
flowpilot autotuner-compare gcd --platform nangate45 --orfs "$ORFS_ROOT" \
  --config benchmarks/autotuner/gcd_density.json --budget 4 --seed 42
flowpilot timing-analysis <run-id> --orfs "$ORFS_ROOT"
flowpilot advise <run-id> --provider openai --model <model-id>
flowpilot history gcd
flowpilot report <run-id> --html report.html
flowpilot compare <run-1> <run-2>
flowpilot knobs
```

Runs, including failures, live under `.flowpilot/runs/`; normalized records and optimization decisions live in `.flowpilot/experiments.db`. A configuration fingerprint prevents accidental duplicate work. `optimize` automatically writes an HTML experiment history and Pareto plot under `.flowpilot/reports/`. `benchmark` applies the same objective and budget to every named design and generates aggregate HTML/CSV plus per-design reports. Pass the Python API's `force=True` only when a deliberate repeat is required.

`autotuner-compare` runs the pinned official AutoTuner source inside a reproducible derived ORFS image, imports all trials into SQLite, and compares canonical physical metrics. Use `--reuse-experiment NAME` to regenerate reports from a completed AutoTuner campaign without consuming another run budget.

`timing-analysis` parses final OpenROAD STA paths into a pin/cell graph and reports worst endpoints, logic-depth distribution, recurring critical cells, and fanout observed on sampled paths. It emits HTML and JSON and never substitutes its analysis for STA.

`advise` is an optional explanation layer. It sends only structured experiment records and a diagnosis-derived parameter allowlist, requires strict structured output, revalidates every proposal locally, writes an audit record, and never executes recommendations. `--provider file --response-file FILE` supports offline validation/replay without an API key.

## Supported knobs

V1 has bounded parameters for floorplanning, placement, timing repair, and one routing control: `CORE_UTILIZATION`, `CORE_ASPECT_RATIO`, `CORE_MARGIN`, `PLACE_DENSITY`, timing/routability-driven placement, cell padding, `CLOCK_PERIOD`, setup/hold margins, and `GRT_ADJUSTMENT`. Run `flowpilot knobs` for ranges, stages, and purposes.

## Diagnostics and optimization

Rules classify runs as timing-dominated, congestion-limited timing, congestion-dominated, overutilized, hold-dominated, routing failure, general flow failure, or balanced. Each diagnosis records evidence, likely stage, candidate knobs, and irrelevant knobs. The optimizer then changes one relevant family in a small bounded batch and scores only successful, zero-DRC runs. Timing, area, congestion, and runtime remain available as an explicit Pareto frontier.

## Reproducibility and failure handling

Each experiment records parameters, artifacts and hashes, timestamps, host details, ORFS/FlowPilot commits, exit status, failed stage, diagnostics, and metrics. Timeouts, missing configs, nonzero exits, and partial artifacts remain queryable. Stage-aware invalidation metadata exists, but V1 intentionally reruns the complete flow until safe ORFS checkpoint reuse can be proven.

## Limitations

- ORFS is not vendored or installed automatically; its heavyweight toolchain is an environment prerequisite.
- Report formats vary by ORFS version. Parsers are tolerant, but a new pinned release should add fixtures before use.
- Timing graph structures cover the paths emitted by the selected STA report, not every full-chip path, and are not an STA replacement.
- LLM explanations may be wrong. They are advisory only; unknown, irrelevant, malformed, repeated, and out-of-range experiment proposals are rejected deterministically.
- AutoTuner and multi-design benchmark results must be produced on real hardware with equivalent budgets; `docs/results.md` provides the evaluation protocol.

## Repository map

The runner is in `flowpilot/openroad`, parsers in `flowpilot/parsers`, SQLite records in `flowpilot/experiments`, rules in `flowpilot/diagnostics`, search/Pareto logic in `flowpilot/optimization`, and CLI/HTML output in `flowpilot/cli` and `flowpilot/reports`.
