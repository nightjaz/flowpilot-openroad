from __future__ import annotations

from dataclasses import asdict, dataclass, field

from flowpilot.experiments.models import Experiment, RunStatus

@dataclass(slots=True)
class Diagnosis:
    type: str
    confidence: float
    evidence: list[str] = field(default_factory=list)
    likely_stage: str | None = None
    candidate_knobs: list[str] = field(default_factory=list)
    irrelevant_knobs: list[str] = field(default_factory=list)
    def as_dict(self): return asdict(self)

def diagnose(exp: Experiment) -> Diagnosis:
    m = exp.metrics
    if exp.status != RunStatus.SUCCESS:
        kind = "ROUTING_FAILURE" if exp.failed_stage == "routing" else "FLOW_FAILURE"
        knobs = ["PLACE_DENSITY", "CORE_UTILIZATION", "GRT_ADJUSTMENT"] if kind == "ROUTING_FAILURE" else []
        return Diagnosis(kind, .95, [exp.error or f"flow status is {exp.status.value}"], exp.failed_stage, knobs)
    timing_bad = (m.wns or 0) < 0 or (m.tns or 0) < 0
    congestion_high = m.congestion is not None and m.congestion > .10
    utilization_high = m.utilization is not None and m.utilization > .75
    hold_bad = (m.hold_violations or 0) > 0
    if hold_bad:
        return Diagnosis("HOLD_DOMINATED", .9, [f"{m.hold_violations} hold violations"], "final", ["HOLD_SLACK_MARGIN"], ["CORE_ASPECT_RATIO"])
    if timing_bad and congestion_high:
        return Diagnosis("CONGESTION_LIMITED_TIMING", .9, [f"WNS={m.wns}", f"congestion={m.congestion:.1%}"], "placement", ["PLACE_DENSITY_LB_ADDON", "GPL_ROUTABILITY_DRIVEN", "CELL_PAD_IN_SITES_GLOBAL_PLACEMENT"])
    if congestion_high:
        return Diagnosis("CONGESTION_DOMINATED", .85, [f"congestion={m.congestion:.1%}"], "placement", ["PLACE_DENSITY", "CORE_UTILIZATION", "GRT_ADJUSTMENT"])
    if timing_bad:
        evidence = [f"WNS={m.wns}", f"TNS={m.tns}", "routing overflow is low"]
        if utilization_high: evidence.append(f"final utilization is high at {m.utilization:.1%}, but routing completed cleanly")
        return Diagnosis("TIMING_DOMINATED", .9, evidence, "placement", ["CORE_UTILIZATION", "PLACE_DENSITY_LB_ADDON", "GPL_TIMING_DRIVEN", "SETUP_SLACK_MARGIN"], ["GRT_ADJUSTMENT", "CLOCK_PERIOD"])
    if utilization_high:
        return Diagnosis("OVERUTILIZATION", .8, [f"utilization={m.utilization:.1%}"], "floorplan", ["CORE_UTILIZATION", "CORE_MARGIN", "PLACE_DENSITY_LB_ADDON"])
    if (m.drc_count or 0) > 0:
        return Diagnosis("ROUTING_FAILURE", .85, [f"DRC violations={m.drc_count}"], "routing", ["PLACE_DENSITY", "GRT_ADJUSTMENT"])
    return Diagnosis("BALANCED", .75, ["timing closes and no dominant physical violation was detected"], "final", ["PLACE_DENSITY"])
