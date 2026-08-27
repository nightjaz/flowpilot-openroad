from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from flowpilot.optimization.controller import OptimizationResult, optimize


Optimizer = Callable[..., OptimizationResult]


@dataclass(slots=True)
class BenchmarkResult:
    designs: list[str]
    platform: str
    objective: str
    budget_per_design: int
    results: list[OptimizationResult]

    @property
    def total_experiments(self) -> int:
        return sum(len(result.experiments) for result in self.results)


def run_benchmark(designs: list[str], *, platform: str = "nangate45", objective: str = "balanced",
                  budget: int = 4, parameters: dict[str, Any] | None = None,
                  optimizer: Optimizer = optimize, **run_options) -> BenchmarkResult:
    if len(designs) < 2:
        raise ValueError("benchmark requires at least two designs")
    if len(set(designs)) != len(designs):
        raise ValueError("benchmark design names must be unique")
    results = []
    for design in designs:
        # optimize records invalid/failed baselines and returns normally, so one
        # broken design never erases the rest of a benchmark campaign.
        results.append(optimizer(design, platform=platform, parameters=dict(parameters or {}),
                                 objective=objective, budget=budget, **run_options))
    return BenchmarkResult(list(designs), platform, objective, budget, results)
