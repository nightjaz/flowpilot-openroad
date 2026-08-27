# Architecture

FlowPilot separates execution, measurement, diagnosis, and search. `runner.py` is the only subsystem that launches ORFS. It validates a bounded parameter schema, creates a collision-resistant `FLOW_VARIANT`, captures process output with a timeout, and preserves partial artifacts. Parsers consume artifacts and populate one canonical `Metrics` record; optimization code never regexes logs.

SQLite tables normalize designs, experiments, parameters, metrics, diagnostics, and artifacts. The fingerprint covers design, platform, sorted parameters, and tool version. This allows resume/reuse without confusing results from different ORFS commits.

Parameter-to-stage metadata describes the earliest invalidated stage. It is analysis-only in V1: complete reruns are safer than silently reusing a stale checkpoint.

