from __future__ import annotations

import math
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

from flowpilot.experiments.models import Experiment, OptimizationDecision
from flowpilot.experiments.store import ExperimentStore
from flowpilot.openroad.config import PARAMETERS
from flowpilot.openroad.runner import run_flow
from flowpilot.optimization.objective import score
from flowpilot.optimization.pareto import frontier

Runner = Callable[..., Experiment]


@dataclass(slots=True)
class OptimizationResult:
    session_id: str
    objective: str
    baseline: Experiment
    experiments: list[Experiment]
    best: Experiment
    pareto: list[Experiment] = field(default_factory=list)
    decisions: list[OptimizationDecision] = field(default_factory=list)


def sweep(design: str, parameter: str, values: list[Any], *, platform="nangate45", base_parameters=None, runner: Runner = run_flow, **run_options) -> list[Experiment]:
    if parameter not in PARAMETERS:
        raise ValueError(f"unsupported parameter: {parameter}")
    experiments = []
    for value in values:
        params = dict(base_parameters or {})
        params[parameter] = value
        experiments.append(runner(design, platform, params, **run_options))
    return experiments


def _key(parameters: dict[str, Any]) -> tuple[tuple[str, Any], ...]:
    return tuple(sorted(parameters.items()))


def _matches_parent_effective(proposal: dict[str, Any], parent: Experiment) -> bool:
    changed = {key: value for key, value in proposal.items() if parent.parameters.get(key) != value}
    return bool(changed) and all(parent.effective_parameters.get(key) == value for key, value in changed.items())


def _families(diagnosis: str):
    """Yield small, documented coordinate-search families."""
    if diagnosis in {"CONGESTION_DOMINATED", "CONGESTION_LIMITED_TIMING", "OVERUTILIZATION", "ROUTING_FAILURE"}:
        yield lambda parent: [{**parent, "PLACE_DENSITY_LB_ADDON": v} for v in (0.0, 0.1, 0.2)]
        yield lambda parent: [{**parent, "CORE_UTILIZATION": v} for v in (40.0, 45.0, 50.0)]
        yield lambda parent: [{**parent, "GPL_ROUTABILITY_DRIVEN": v} for v in (False, True)]
    elif diagnosis == "HOLD_DOMINATED":
        yield lambda parent: [{**parent, "HOLD_SLACK_MARGIN": v} for v in (0.025, 0.05, 0.10)]
        yield lambda parent: [{**parent, "PLACE_DENSITY_LB_ADDON": v} for v in (0.0, 0.1, 0.2)]
    else:
        # Current ORFS derives PLACE_DENSITY from a legal lower bound. Tune the
        # supported add-on instead of issuing PLACE_DENSITY values it ignores.
        yield lambda parent: [{**parent, "PLACE_DENSITY_LB_ADDON": v} for v in (0.0, 0.1, 0.3)]
        yield lambda parent: [{**parent, "SETUP_SLACK_MARGIN": v} for v in (0.05, 0.10, 0.15)]
        yield lambda parent: [{**parent, "CORE_UTILIZATION": v} for v in (45.0, 50.0, 60.0)]


def _decision(candidate: Experiment, parent: Experiment, baseline: Experiment, objective: str, ordinal: int) -> OptimizationDecision:
    candidate_score = score(candidate, baseline, objective)
    parent_score = score(parent, baseline, objective)
    if not math.isfinite(candidate_score):
        verdict, reason = "REJECT", f"infeasible run: status={candidate.status.value}, DRC={candidate.metrics.drc_count}"
    elif candidate_score > parent_score + 1e-9:
        verdict, reason = "KEEP", f"normalized {objective} score improved from {parent_score:.4f} to {candidate_score:.4f}"
    else:
        verdict, reason = "REJECT", f"normalized {objective} score did not improve ({candidate_score:.4f} vs {parent_score:.4f})"
    return OptimizationDecision(
        ordinal, candidate.run_id, parent.run_id, dict(candidate.parameters),
        dict(candidate.effective_parameters),
        candidate.diagnostics[0].get("type", "UNKNOWN") if candidate.diagnostics else "UNKNOWN",
        candidate_score, verdict, reason,
    )


def optimize(design: str, *, platform="nangate45", parameters=None, objective="balanced", budget=8,
             runner: Runner = run_flow, **run_options) -> OptimizationResult:
    if budget < 1:
        raise ValueError("budget must be at least 1")
    session_id = f"opt_{design}_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
    database = run_options.get("database", ".flowpilot/experiments.db")
    created = datetime.now(timezone.utc).isoformat()
    with ExperimentStore(database) as store:
        store.start_optimization(session_id, design, platform, objective, budget, created)

    baseline = runner(design, platform, dict(parameters or {}), **run_options)
    experiments = [baseline]
    decisions: list[OptimizationDecision] = []
    if not math.isfinite(score(baseline, baseline, objective)):
        result = OptimizationResult(session_id, objective, baseline, experiments, baseline, [], decisions)
        with ExperimentStore(database) as store:
            store.finish_optimization(session_id, baseline.run_id, baseline.run_id, datetime.now(timezone.utc).isoformat())
        return result
    diagnosis = baseline.diagnostics[0].get("type", "BALANCED") if baseline.diagnostics else "BALANCED"
    parent = baseline
    tried = {_key(baseline.parameters)}

    for build_family in _families(diagnosis):
        if len(experiments) >= budget:
            break
        family: list[Experiment] = []
        family_parent = parent
        for proposal in build_family(parent.parameters):
            if len(experiments) >= budget or _key(proposal) in tried or _matches_parent_effective(proposal, parent):
                continue
            tried.add(_key(proposal))
            candidate = runner(design, platform, proposal, **run_options)
            experiments.append(candidate)
            family.append(candidate)
            decision = _decision(candidate, family_parent, baseline, objective, len(decisions) + 1)
            decisions.append(decision)
            with ExperimentStore(database) as store:
                store.save_decision(session_id, decision)
        if family:
            parent = max([family_parent, *family], key=lambda e: score(e, baseline, objective))

    best = max(experiments, key=lambda e: score(e, baseline, objective))
    result = OptimizationResult(session_id, objective, baseline, experiments, best, frontier(experiments), decisions)
    with ExperimentStore(database) as store:
        store.finish_optimization(session_id, baseline.run_id, best.run_id, datetime.now(timezone.utc).isoformat())
    return result
