from __future__ import annotations

import re
from dataclasses import dataclass

NUMBER = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?"


@dataclass(slots=True)
class PowerMetrics:
    internal_power_w: float | None = None
    switching_power_w: float | None = None
    leakage_power_w: float | None = None
    total_power_w: float | None = None


def _last(pattern: str, text: str) -> float | None:
    matches = re.findall(pattern, text, re.IGNORECASE | re.MULTILINE)
    return float(matches[-1]) if matches else None


def _json_value(text: str, name: str) -> float | None:
    # ORFS stage JSON is the highest-precision source. Parse the exact final
    # keys without requiring the surrounding file to contain only JSON.
    return _last(rf'"finish__power__{re.escape(name)}"\s*:\s*({NUMBER})', text)


def _watts(number: str, unit: str | None) -> float:
    scale = {"w": 1.0, "mw": 1e-3, "uw": 1e-6, "µw": 1e-6, "nw": 1e-9}
    return float(number) * scale.get((unit or "w").lower(), 1.0)


def parse_power(text: str) -> PowerMetrics:
    """Parse final ORFS/OpenSTA power in watts.

    Exact ``finish__power__*`` JSON fields take priority, followed by the
    four-column ``report_power`` Total row. A simple ``Total power:`` line is
    used only as a fallback because IR-drop logs do not include a breakdown.
    """
    exact = PowerMetrics(
        internal_power_w=_json_value(text, "internal__total"),
        switching_power_w=_json_value(text, "switching__total"),
        leakage_power_w=_json_value(text, "leakage__total"),
        total_power_w=_json_value(text, "total"),
    )
    if exact.total_power_w is not None:
        return exact

    rows = re.findall(
        rf"Group\s+Internal\s+Switching\s+Leakage\s+Total[\s\S]{{0,2000}}?"
        rf"^\s*Total\s+({NUMBER})\s+({NUMBER})\s+({NUMBER})\s+({NUMBER})(?:\s+100(?:\.0)?%)?\s*$",
        text, re.IGNORECASE | re.MULTILINE,
    )
    if rows:
        internal, switching, leakage, total = map(float, rows[-1])
        return PowerMetrics(internal, switching, leakage, total)

    fallback = re.findall(
        rf"^\s*Total\s+power\s*:\s*({NUMBER})\s*(W|mW|uW|µW|nW)?\s*$",
        text, re.IGNORECASE | re.MULTILINE,
    )
    if fallback:
        number, unit = fallback[-1]
        return PowerMetrics(total_power_w=_watts(number, unit))
    return PowerMetrics()
