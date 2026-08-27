from dataclasses import dataclass
import math
from typing import Any, Callable

@dataclass(frozen=True, slots=True)
class ParameterSpec:
    name: str
    parser: Callable[[Any], Any]
    minimum: float | None
    maximum: float | None
    stage: str
    purpose: str

    def validate(self, value: Any) -> Any:
        try:
            parsed = self.parser(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{self.name} has invalid value {value!r}") from exc
        if isinstance(parsed, (int, float)) and not isinstance(parsed, bool) and not math.isfinite(parsed):
            raise ValueError(f"{self.name} must be finite")
        if self.minimum is not None and parsed < self.minimum:
            raise ValueError(f"{self.name} must be >= {self.minimum}")
        if self.maximum is not None and parsed > self.maximum:
            raise ValueError(f"{self.name} must be <= {self.maximum}")
        return parsed

def _bool(value: Any) -> bool:
    if isinstance(value, bool): return value
    value = str(value).strip().lower()
    if value in {"1", "true", "yes", "on"}: return True
    if value in {"0", "false", "no", "off"}: return False
    raise ValueError(value)

PARAMETERS = {
    "PLACE_DENSITY": ParameterSpec("PLACE_DENSITY", float, .30, .85, "placement", "global placement density"),
    "PLACE_DENSITY_LB_ADDON": ParameterSpec("PLACE_DENSITY_LB_ADDON", float, 0, .50, "placement", "density margin above the design-specific legal lower bound"),
    "CORE_UTILIZATION": ParameterSpec("CORE_UTILIZATION", float, 20, 80, "floorplan", "floorplan utilization percent"),
    "CORE_ASPECT_RATIO": ParameterSpec("CORE_ASPECT_RATIO", float, .5, 2, "floorplan", "core aspect ratio"),
    "CORE_MARGIN": ParameterSpec("CORE_MARGIN", float, 0, 50, "floorplan", "core-to-die margin"),
    "CLOCK_PERIOD": ParameterSpec("CLOCK_PERIOD", float, .1, 1000, "synthesis", "target clock period"),
    "GPL_TIMING_DRIVEN": ParameterSpec("GPL_TIMING_DRIVEN", _bool, None, None, "placement", "timing-driven placement"),
    "GPL_ROUTABILITY_DRIVEN": ParameterSpec("GPL_ROUTABILITY_DRIVEN", _bool, None, None, "placement", "routability-driven placement"),
    "CELL_PAD_IN_SITES_GLOBAL_PLACEMENT": ParameterSpec("CELL_PAD_IN_SITES_GLOBAL_PLACEMENT", int, 0, 8, "placement", "cell padding"),
    "SETUP_SLACK_MARGIN": ParameterSpec("SETUP_SLACK_MARGIN", float, 0, 1, "placement", "setup repair margin"),
    "HOLD_SLACK_MARGIN": ParameterSpec("HOLD_SLACK_MARGIN", float, 0, 1, "placement", "hold repair margin"),
    "GRT_ADJUSTMENT": ParameterSpec("GRT_ADJUSTMENT", float, .05, 1, "routing", "routing capacity adjustment"),
}

def validate_parameters(values: dict[str, Any]) -> dict[str, Any]:
    unknown = sorted(set(values) - set(PARAMETERS))
    if unknown: raise ValueError(f"unsupported parameter(s): {', '.join(unknown)}")
    return {name: PARAMETERS[name].validate(value) for name, value in values.items()}

def makefile_overrides(values: dict[str, Any]) -> list[str]:
    valid = validate_parameters(values)
    return [f"{n}={1 if v is True else 0 if v is False else v}" for n, v in valid.items()]
