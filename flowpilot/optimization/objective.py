from __future__ import annotations

from flowpilot.experiments.models import Experiment, RunStatus

WEIGHTS = {
    "balanced": {"timing": .40, "power": .15, "congestion": .15, "area": .20, "runtime": .10},
    "timing": {"timing": .75, "power": 0, "congestion": .15, "area": .05, "runtime": .05},
    "power": {"timing": .15, "power": .65, "congestion": .05, "area": .10, "runtime": .05},
    "area": {"timing": .20, "power": 0, "congestion": .20, "area": .55, "runtime": .05},
}

def feasible(exp: Experiment) -> bool:
    return exp.status == RunStatus.SUCCESS and (exp.metrics.drc_count or 0) == 0

def _lower(value, baseline):
    if value is None or baseline in (None, 0): return 0.0
    return (baseline - value) / abs(baseline)

def score(exp: Experiment, baseline: Experiment, objective: str = "balanced") -> float:
    if objective not in WEIGHTS: raise ValueError(f"unknown objective: {objective}")
    if not feasible(exp): return float("-inf")
    m, b, w = exp.metrics, baseline.metrics, WEIGHTS[objective]
    if objective == "power" and (m.total_power_w is None or b.total_power_w is None):
        return float("-inf")
    timing = ((m.wns or 0) - (b.wns or 0)) / max(abs(b.wns or 0), .01)
    return (w["timing"] * timing + w["power"] * _lower(m.total_power_w, b.total_power_w)
            + w["congestion"] * _lower(m.congestion, b.congestion)
            + w["area"] * _lower(m.standard_cell_area, b.standard_cell_area)
            + w["runtime"] * _lower(m.runtime_sec, b.runtime_sec))
