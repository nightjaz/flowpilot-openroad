import json
import re
from dataclasses import dataclass, field

NUMBER = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?"

@dataclass(slots=True)
class RuntimeMetrics:
    runtime_sec: float | None = None
    cpu_sec: float | None = None
    peak_memory_mb: float | None = None
    stage_runtimes: dict[str, float] = field(default_factory=dict)

def parse_runtime(text: str) -> RuntimeMetrics:
    try:
        value = json.loads(text)
        if isinstance(value, dict):
            return RuntimeMetrics(
                _number(value, "runtime_sec", "total_runtime", "elapsed"),
                _number(value, "cpu_sec", "cpu_time"), _number(value, "peak_memory_mb", "max_memory"),
                {str(k): float(v) for k, v in value.get("stage_runtimes", {}).items()},
            )
    except (json.JSONDecodeError, TypeError, ValueError): pass
    def match(pattern):
        found = re.findall(pattern, text, re.IGNORECASE)
        return float(found[-1]) if found else None
    stages = {name.lower(): float(seconds) for name, seconds in re.findall(rf"(synthesis|floorplan|placement|cts|routing|route|final)\s*[:=]\s*({NUMBER})\s*s", text, re.I)}
    # Parse the final ORFS stage summary instead of the last stage's timer.
    summary_start = text.rfind("\nLog                       Ext")
    summary_text = text[summary_start:] if summary_start >= 0 else text
    summary_rows = re.findall(r"^\s*(\d(?:_\d+)?_[A-Za-z0-9_]+)\s+(?:\.\w+\s+)?(\d+)\s+(\d+)\s+", summary_text, re.M)
    grouped = {"synthesis": 0.0, "floorplan": 0.0, "placement": 0.0, "cts": 0.0, "routing": 0.0, "final": 0.0}
    groups = {"1": "synthesis", "2": "floorplan", "3": "placement", "4": "cts", "5": "routing", "6": "final"}
    for name, elapsed, _peak in summary_rows:
        grouped[groups[name[0]]] += float(elapsed)
    if summary_rows: stages = grouped
    totals = re.findall(r"^Total\s+(\d+)\s+(\d+)\s*$", summary_text, re.M)
    if totals:
        total, peak = totals[-1]
        cpu_pairs = re.findall(rf"CPU time:\s*user\s+({NUMBER})\s+sys\s+({NUMBER})", text, re.I)
        cpu_total = sum(float(user) + float(system) for user, system in cpu_pairs) if cpu_pairs else None
        return RuntimeMetrics(float(total), cpu_total, float(peak), stages)
    return RuntimeMetrics(match(rf"(?:elapsed|wall(?:-clock)?|total runtime)[^\d+\-.]*({NUMBER})"),
                          match(rf"cpu(?: time)?[^\d+\-.]*({NUMBER})"),
                          match(rf"(?:peak|max)\s+(?:resident\s+set|memory)[^\d+\-.]*({NUMBER})"), stages)

def _number(data, *keys):
    for key in keys:
        if key in data and data[key] is not None: return float(data[key])
    return None
