# M11 — Timing-path graph analysis

## What was built

FlowPilot now parses OpenROAD/OpenSTA `report_checks` output into structured timing paths. Each path records its startpoint, endpoint, path group/type, slack, arrival and required times, and the data-path pins/cells with incremental delay and reported fanout.

The command below finds the final ORFS timing report for an experiment already stored in FlowPilot, removes duplicate path sections, and writes both a human-readable HTML report and machine-readable JSON:

```bash
flowpilot timing-analysis <run-id> --orfs ~/OpenROAD-flow-scripts
```

Use `--path-type min` for hold paths, `--top N` to control displayed rows, or `--report-file FILE` to analyze an explicit STA report.

## Analyses

- worst critical endpoints, ordered by sampled slack;
- combinational logic depth for each path and a depth histogram;
- cells recurring across multiple sampled critical paths;
- maximum fanout OpenROAD reported for cells on those paths;
- complete structured path/pin data in JSON.
- a sampled pin graph whose edges carry incremental delay, worst path slack, and recurrence count.

FlowPilot deliberately analyzes only paths printed by STA. It does not recompute timing, infer unreported paths, or describe sampled fanout as a full-chip connectivity graph.

## Real validation

The parser was run on the selected M9 benchmark artifacts, without another RTL-to-GDS run:

| Design | Unique setup paths in final report | Worst printed slack | Logic-depth range | Largest observed fanout |
|---|---:|---:|---:|---:|
| gcd | 2 | -0.18 ns | 11–14 | 8 |
| ibex | 4 | 0.00 ns | 2–36 | 171 |
| aes | 3 | -0.01 ns | 1–14 | 36 |

The path report prints two decimal places, so its displayed slack may differ slightly from the higher-precision canonical WNS stored in FlowPilot. The canonical experiment metric remains authoritative for optimization.

Generated reports:

- `reports/timing_gcd_m11.html` and `.json`
- `reports/timing_ibex_m11.html` and `.json`
- `reports/timing_aes_m11.html` and `.json`

## Verification

The test suite has 15 passing tests. The M11 test checks duplicate removal, removal of launch-clock pins from the data path, cell-depth calculation, recurrence, and reported-fanout extraction.

## Limitation and next improvement

The pinned ORFS final report emits only its default worst path per timing group, so “top 10” means up to ten paths available in that report. A later extension can run a read-only post-route STA script with a larger `group_count`/`endpoint_count`; that must load exactly the saved ODB, SDC, parasitics, and libraries before its results can be considered equivalent.
