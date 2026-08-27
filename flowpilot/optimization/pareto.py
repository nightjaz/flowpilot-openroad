from flowpilot.experiments.models import Experiment
from flowpilot.optimization.objective import feasible

def _values(exp: Experiment):
    m = exp.metrics
    return (-(m.wns if m.wns is not None else float("-inf")),
            m.total_power_w if m.total_power_w is not None else float("inf"),
            m.standard_cell_area if m.standard_cell_area is not None else float("inf"),
            m.congestion if m.congestion is not None else float("inf"))

def dominates(a: Experiment, b: Experiment) -> bool:
    if not feasible(a): return False
    if not feasible(b): return True
    av, bv = _values(a), _values(b)
    return all(x <= y for x, y in zip(av, bv)) and any(x < y for x, y in zip(av, bv))

def frontier(experiments: list[Experiment]) -> list[Experiment]:
    runs = [e for e in experiments if feasible(e)]
    return [candidate for candidate in runs if not any(dominates(other, candidate) for other in runs if other is not candidate)]
