# M13: clone-and-use workflow

## Goal

Turn FlowPilot from a repository containing experiments into a command-line tool another person can clone and use on their own RTL.

## What was added

- `scripts/setup.sh` installs FlowPilot, checks out the tested ORFS commit, and pulls the tested container image.
- `flowpilot doctor` checks Python, Git, Docker, the Docker service, disk space, ORFS, its revision, and the pinned image.
- `flowpilot demo` runs a known ORFS design and creates an HTML report.
- `flowpilot init-design` writes a readable `flowpilot.toml` project file.
- `baseline`, `sweep`, and `optimize` accept `--project flowpilot.toml`.
- User RTL and constraints are copied into each isolated run directory. The ORFS checkout is not modified.
- Source and constraint hashes become part of the duplicate-run fingerprint, so changing RTL causes a new experiment.
- GitHub Actions runs the unit suite on Python 3.10 and 3.12.

## Real validation

The checked-in `examples/counter` design was run using the same public commands a new user receives. The first attempts exposed three real integration problems: a tiny automatically computed floorplan did not fit the platform power grid, one SDC command was unsupported by the pinned OpenSTA, and explicit die/core coordinates conflicted with automatic utilization. The final example therefore uses a simple portable SDC and explicit 50-by-50 die coordinates without automatic core utilization.

The successful run, `counter_nangate45_20260827_155949_b8358d`, completed synthesis, floorplanning, placement, clock-tree building, global and detailed routing, fill, and final reporting. Its final metrics were WNS 0.00 ns, TNS 0.00 ns, zero setup/hold violations, area 95, wirelength 367, zero overflow, and zero DRCs.

During validation, the parser also mistook the ORFS option `repair_tns 100` for a measured TNS. The parser now requires `tns` and `wns` as whole labels and gives explicit final OpenSTA report fields priority. A regression test preserves that fix.

## Honest boundary

This milestone makes FlowPilot usable for ordinary small Verilog/SystemVerilog standard-cell designs supported by an installed ORFS platform. It cannot automatically invent the design knowledge needed for a complex chip: multi-clock constraints, memories or macros, custom libraries, power intent, and special floorplans still need explicit input from the designer.
