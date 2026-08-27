import re
from dataclasses import dataclass

NUMBER = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?"

@dataclass(slots=True)
class PhysicalMetrics:
    standard_cell_area: float | None = None
    core_area: float | None = None
    utilization: float | None = None
    wirelength: float | None = None
    congestion: float | None = None
    drc_count: int | None = None

def _last(pattern: str, text: str, cast=float):
    values = re.findall(pattern, text, re.IGNORECASE | re.MULTILINE)
    return cast(values[-1]) if values else None

def parse_physical(text: str) -> PhysicalMetrics:
    utilization = _last(rf"(?:core\s+)?utilization[^\d+\-.]*({NUMBER})\s*%?", text)
    if utilization is not None and utilization > 1: utilization /= 100
    # A bare OpenROAD "weighted congestion" value is an optimizer cost, not a
    # percentage. Only accept explicitly percent-labelled generic metrics here.
    congestion = _last(rf"routing\s+(?:congestion|overflow)[^\d+\-.]*({NUMBER})\s*%", text)
    if congestion is not None and congestion > 1: congestion /= 100
    result = PhysicalMetrics(
        standard_cell_area=_last(rf"(?:design|standard\s*cell|total\s*cell)\s+area[^\d+\-.]*({NUMBER})", text),
        core_area=_last(rf"core\s+area[^\d+\-.]*({NUMBER})", text), utilization=utilization,
        wirelength=_last(rf"(?:total\s+)?wirelength[^\d+\-.]*({NUMBER})", text), congestion=congestion,
        drc_count=_last(r"(?:drc\s+(?:violations?|count)|total\s+violations)[^\d]*(\d+)", text, int),
    )
    # Prefer routed values over global-placement estimates and table headings.
    routed_wirelength = _last(rf"^Total wire length\s*=\s*({NUMBER})", text)
    if routed_wirelength is not None: result.wirelength = routed_wirelength
    total_overflow = _last(rf"Total routing overflow\s*:\s*({NUMBER})", text)
    if total_overflow is not None: result.congestion = total_overflow
    # Prefer the final global-routing table. Its final field is the total
    # overflow count; normalize by available routing resources.
    grt_rows = re.findall(
        rf"Final congestion report:.*?^Total\s+(\d+)\s+\d+\s+{NUMBER}%\s+\d+\s*/\s*\d+\s*/\s*(\d+)",
        text, re.I | re.M | re.S,
    )
    if grt_rows:
        resource, overflow = map(float, grt_rows[-1])
        result.congestion = overflow / resource if resource else None
    rows = re.findall(rf"^Design area\s+({NUMBER})\s+um\^2\s+({NUMBER})%\s+utilization", text, re.I | re.M)
    if rows:
        result.standard_cell_area = float(rows[-1][0]); result.utilization = float(rows[-1][1]) / 100
    core = _last(rf"Core area:\s*({NUMBER})\s+um\^2", text)
    if core is not None: result.core_area = core
    violations = re.findall(r"Number of violations\s*=\s*(\d+)", text, re.I)
    if violations: result.drc_count = int(violations[-1])
    return result
