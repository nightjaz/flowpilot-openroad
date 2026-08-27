# FlowPilot

FlowPilot is a deterministic, explainable RTL-to-GDS analysis and PPA optimization tool for OpenROAD Flow Scripts (ORFS). It converts final timing, power, area, routing, and runtime reports into canonical metrics, diagnoses physical-design bottlenecks, and explores only relevant, documented flow knobs. An LLM is neither used nor required.

> Status: M1–M14 are operational. Final OpenSTA power is tracked as internal, switching, leakage, and total watts; `power` is an optimization objective and a Pareto dimension. A new user can run a checked-in design or import their own RTL without modifying the OpenROAD repository. FlowPilot never fabricates QoR.

## Real result at a glance

In a fixed four-run-per-design campaign, FlowPilot improved `gcd` WNS from -0.171 to -0.168 ns, kept the already timing-clean `ibex` baseline at +0.001 ns, and improved `aes` from +0.001 to +0.002 ns while reducing its area 2.29%. A separate four-run power objective selected a `gcd` point at 6.26 mW, 7.5% below its 6.77 mW baseline, while retaining its slight timing trade-off on the Pareto frontier. All selected runs completed with zero final routing overflow and zero DRCs. See `docs/results.md` for provenance and limitations.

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

The easiest supported environment is Ubuntu 24.04, including Ubuntu under WSL 2, with Git, Python 3.10+, and Docker already installed. The setup script installs FlowPilot, checks out the exact tested ORFS revision, and downloads the exact tested container image.

```bash
git clone https://github.com/nightjaz/flowpilot-openroad.git
cd flowpilot-openroad
bash scripts/setup.sh
source .venv/bin/activate
flowpilot doctor --orfs external/OpenROAD-flow-scripts
flowpilot demo --orfs external/OpenROAD-flow-scripts
```

`doctor` explains any missing prerequisite. `demo` runs the ORFS `gcd` design and writes `.flowpilot/reports/demo_gcd.html`. The OpenROAD container is several gigabytes, so the first setup takes much longer than later runs.

## Run your own RTL

This is the important tool workflow. Create a small project file that points at your Verilog, then run it:

```bash
flowpilot init-design --name my_chip --rtl rtl/my_chip.v --top my_chip \
  --clock-port clk --clock-period 10
flowpilot baseline --project flowpilot.toml \
  --orfs external/OpenROAD-flow-scripts
flowpilot optimize --project flowpilot.toml \
  --orfs external/OpenROAD-flow-scripts --objective timing --budget 4
```

FlowPilot copies the source files into an isolated run directory, creates a basic clock constraint when no SDC is supplied, generates the ORFS configuration, runs the pinned container, parses the output, saves the experiment, and produces a report. It does **not** copy files into or edit the ORFS checkout. Edit `flowpilot.toml` to list more RTL files, provide `sdc = "constraints/design.sdc"`, or choose another installed ORFS platform. The checked-in [`examples/counter/flowpilot.toml`](examples/counter/flowpilot.toml) is a complete working example.

The exact ORFS commit, container digest, source hashes, and effective parameters are stored with every experiment. Set `ORFS_ROOT` instead of passing `--orfs` if preferred.

## More commands

```bash
flowpilot sweep gcd --platform nangate45 --orfs "$ORFS_ROOT" \
  --param PLACE_DENSITY_LB_ADDON --values 0.0,0.1,0.3
flowpilot optimize gcd --platform nangate45 --orfs "$ORFS_ROOT" \
  --objective timing --budget 10
flowpilot optimize gcd --platform nangate45 --orfs "$ORFS_ROOT" \
  --objective power --budget 10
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

Runs, including failures, live under `.flowpilot/runs/`; normalized records and optimization decisions live in `.flowpilot/experiments.db`. A configuration fingerprint prevents accidental duplicate work. `optimize` supports `timing`, `power`, `area`, and `balanced` objectives and writes an HTML experiment history and Pareto plot under `.flowpilot/reports/`. The Pareto test uses performance (WNS), total power, cell area, and congestion. `benchmark` applies the same objective and budget to every named design and generates aggregate HTML/CSV plus per-design reports. Pass the Python API's `force=True` only when a deliberate repeat is required.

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

- Docker and enough disk space for the OpenROAD image are still prerequisites; `scripts/setup.sh` installs repository dependencies but does not install Docker itself.
- The generated SDC is intentionally basic and assumes one clock. Designs with generated clocks, I/O exceptions, multiple clock domains, macros, custom libraries, or special power requirements should supply their own SDC and ORFS-compatible configuration details.
- Power is OpenSTA's post-route estimate, not a chip measurement. Switching power is only comparable when runs use the same clock, input activity assumptions, libraries, voltage, and process corner. Workload-accurate power requires realistic activity data such as VCD/SAIF in an ORFS flow configured to read it.
- Automatic floorplanning can be unsuitable for extremely small designs. The example counter shows optional fixed `die_area` and `core_area` entries.
- Report formats vary by ORFS version. Parsers are tolerant, but a new pinned release should add fixtures before use.
- Timing graph structures cover the paths emitted by the selected STA report, not every full-chip path, and are not an STA replacement.
- LLM explanations may be wrong. They are advisory only; unknown, irrelevant, malformed, repeated, and out-of-range experiment proposals are rejected deterministically.
- AutoTuner and multi-design benchmark results must be produced on real hardware with equivalent budgets; `docs/results.md` provides the evaluation protocol.

## Repository map

The runner is in `flowpilot/openroad`, parsers in `flowpilot/parsers`, SQLite records in `flowpilot/experiments`, rules in `flowpilot/diagnostics`, search/Pareto logic in `flowpilot/optimization`, and CLI/HTML output in `flowpilot/cli` and `flowpilot/reports`.
