from __future__ import annotations

from math import sqrt
from typing import Iterable

from flowpilot.experiments.models import Experiment

def _ranks(values: list[float]) -> list[float]:
    order = sorted(range(len(values)), key=values.__getitem__); ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]: j += 1
        rank = (i + j) / 2 + 1
        for k in range(i, j + 1): ranks[order[k]] = rank
        i = j + 1
    return ranks

def spearman(x: list[float], y: list[float]) -> float | None:
    if len(x) != len(y) or len(x) < 2: return None
    rx, ry = _ranks(x), _ranks(y); mx, my = sum(rx)/len(rx), sum(ry)/len(ry)
    numerator = sum((a-mx)*(b-my) for a,b in zip(rx,ry))
    denominator = sqrt(sum((a-mx)**2 for a in rx)*sum((b-my)**2 for b in ry))
    return numerator/denominator if denominator else None

def parameter_correlations(experiments: Iterable[Experiment], parameter: str) -> dict[str, float | None]:
    result = {}
    for metric in ("wns", "tns", "total_power_w", "standard_cell_area", "congestion", "runtime_sec"):
        pairs = [(float(e.parameters[parameter]), float(getattr(e.metrics, metric))) for e in experiments if parameter in e.parameters and isinstance(e.parameters[parameter], (int,float)) and getattr(e.metrics, metric) is not None]
        result[metric] = spearman([p[0] for p in pairs], [p[1] for p in pairs])
    return result
