from dataclasses import fields

from flowpilot.experiments.models import Metrics
from flowpilot.parsers.physical import parse_physical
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
    return result
