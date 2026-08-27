from __future__ import annotations

import re
from typing import Any


NUMBER = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?"


def parse_effective_parameters(text: str) -> dict[str, Any]:
    """Extract values ORFS reports after resolving defaults and derived knobs."""
    effective: dict[str, Any] = {}
    density = re.findall(
        rf"Placement density is\s*({NUMBER}).*?PLACE_DENSITY_LB_ADDON\s+({NUMBER})",
        text,
        re.IGNORECASE,
    )
    if density:
        effective["PLACE_DENSITY"] = float(density[-1][0])
        effective["PLACE_DENSITY_LB_ADDON"] = float(density[-1][1])
    else:
        targets = re.findall(rf"Placement target density:\s*({NUMBER})", text, re.IGNORECASE)
        if targets:
            effective["PLACE_DENSITY"] = float(targets[-1])
    return effective


def parameter_effect(explicit: dict[str, Any], effective: dict[str, Any]) -> list[str]:
    """Explain requested values that ORFS replaced with a derived value."""
    notes: list[str] = []
    requested = explicit.get("PLACE_DENSITY")
    actual = effective.get("PLACE_DENSITY")
    if requested is not None and actual is not None and abs(float(requested) - float(actual)) > 1e-6:
        notes.append(f"PLACE_DENSITY requested={requested} but ORFS applied={actual}")
    return notes
