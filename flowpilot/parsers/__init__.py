from dataclasses import fields

from flowpilot.experiments.models import Metrics
from flowpilot.parsers.physical import parse_physical
from flowpilot.parsers.power import parse_power
from flowpilot.parsers.runtime import parse_runtime
from flowpilot.parsers.timing import parse_timing

def parse_metrics(texts: list[str]) -> Metrics:
    result = Metrics()
    names = {field.name for field in fields(Metrics)}
    for text in texts:
        for parsed in (parse_timing(text), parse_physical(text), parse_runtime(text)):
            for name in getattr(parsed, "__slots__", ()):
                value = getattr(parsed, name)
                if name in names and value not in (None, {}): setattr(result, name, value)
    # Parse power once across the complete artifact set so the exact final JSON
    # fields win over rounded report tables and IR-drop console summaries.
    parsed_power = parse_power("\n".join(texts))
    for name in getattr(parsed_power, "__slots__", ()):
        value = getattr(parsed_power, name)
        if name in names and value is not None: setattr(result, name, value)
    return result
