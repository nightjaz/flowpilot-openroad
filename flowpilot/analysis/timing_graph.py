from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path

NUMBER = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?"


@dataclass(slots=True)
class TimingPoint:
    pin: str
    cell: str
    cell_type: str
    incremental_delay: float | None = None
    arrival: float | None = None
    fanout: int | None = None


@dataclass(slots=True)
class TimingArc:
    source: str
    target: str
    delay: float | None
    worst_slack: float
    path_count: int = 1


@dataclass(slots=True)
class TimingPath:
    startpoint: str
    endpoint: str
    path_group: str
    path_type: str
    slack: float
    arrival_time: float | None
    required_time: float | None
    points: list[TimingPoint] = field(default_factory=list)

    @property
    def cells(self) -> list[str]:
        cells: list[str] = []
        for point in self.points:
            if point.cell and (not cells or cells[-1] != point.cell):
                cells.append(point.cell)
        return cells

    @property
    def depth(self) -> int:
        """Number of combinational cells on the sampled data path."""
        sequential = re.compile(r"(?:DFF|SDFF|LATCH)", re.I)
        seen: set[str] = set()
        depth = 0
        for point in self.points:
            if point.cell in seen:
                continue
            seen.add(point.cell)
            if point.cell_type not in {"in", "out"} and not sequential.search(point.cell_type):
                depth += 1
        return depth


@dataclass(slots=True)
class TimingAnalysis:
    paths: list[TimingPath]
    source_reports: list[str]
    path_type: str

    @property
    def worst_slack(self) -> float | None:
        return min((path.slack for path in self.paths), default=None)

    def repeated_cells(self, limit: int = 10) -> list[tuple[str, int]]:
        counts = Counter(cell for path in self.paths for cell in set(path.cells))
        return sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:limit]

    def high_fanout(self, limit: int = 10) -> list[tuple[str, int]]:
        observed: dict[str, int] = {}
        for path in self.paths:
            for point in path.points:
                if point.fanout is not None:
                    observed[point.cell] = max(point.fanout, observed.get(point.cell, 0))
        return sorted(observed.items(), key=lambda item: (-item[1], item[0]))[:limit]

    def path_depths(self) -> list[int]:
        return [path.depth for path in self.paths]

    def graph(self) -> dict:
        """Return a sampled pin graph assembled from consecutive STA points."""
        nodes: dict[str, dict] = {}
        edges: dict[tuple[str, str], TimingArc] = {}
        for path in self.paths:
            for point in path.points:
                node = nodes.setdefault(point.pin, {
                    "pin": point.pin, "cell": point.cell, "cell_type": point.cell_type,
                    "max_reported_fanout": point.fanout, "path_count": 0,
                })
                node["path_count"] += 1
                if point.fanout is not None:
                    node["max_reported_fanout"] = max(point.fanout, node["max_reported_fanout"] or 0)
            for source, target in zip(path.points, path.points[1:]):
                key = (source.pin, target.pin)
                if key in edges:
                    edge = edges[key]
                    edge.path_count += 1
                    edge.worst_slack = min(edge.worst_slack, path.slack)
                else:
                    edges[key] = TimingArc(source.pin, target.pin, target.incremental_delay,
                                           path.slack)
        return {"nodes": list(nodes.values()), "edges": [asdict(edge) for edge in edges.values()]}

    def as_dict(self) -> dict:
        graph = self.graph()
        return {
            "path_type": self.path_type,
            "source_reports": self.source_reports,
            "sampled_path_count": len(self.paths),
            "worst_slack": self.worst_slack,
            "path_depths": self.path_depths(),
            "repeated_cells": [{"cell": cell, "path_count": count} for cell, count in self.repeated_cells()],
            "high_fanout": [{"cell": cell, "fanout": fanout} for cell, fanout in self.high_fanout()],
            "graph": graph,
            "paths": [asdict(path) | {"depth": path.depth, "cells": path.cells} for path in self.paths],
            "scope_note": "Fanout and recurrence cover only paths printed by OpenROAD STA; they are not a full-chip connectivity analysis.",
        }


def _value(block: str, label: str) -> float | None:
    matches = re.findall(rf"^\s*({NUMBER})\s+{re.escape(label)}\b", block, re.M | re.I)
    return float(matches[-1]) if matches else None


def _points(block: str, startpoint: str, endpoint: str) -> list[TimingPoint]:
    data_section = block.split("data arrival time", 1)[0]
    points: list[TimingPoint] = []
    pattern = re.compile(r"([\^v])\s+(\S+)\s+\(([^()]+)\)\s*$")
    for line in data_section.splitlines():
        match = pattern.search(line)
        if not match:
            continue
        pin, cell_type = match.group(2), match.group(3)
        numbers = re.findall(NUMBER, line[:match.start()])
        delay = float(numbers[-2]) if len(numbers) >= 2 else None
        arrival = float(numbers[-1]) if numbers else None
        fanout = int(numbers[0]) if len(numbers) >= 5 and re.match(r"^\s*\d+\s", line) else None
        cell = pin.rsplit("/", 1)[0] if "/" in pin else pin
        points.append(TimingPoint(pin, cell, cell_type, delay, arrival, fanout))

    def is_start(point: TimingPoint) -> bool:
        if point.pin == startpoint:
            return True
        return point.pin.startswith(startpoint + "/") and point.pin.rsplit("/", 1)[-1].upper() not in {"CK", "CLK", "CLOCK"}

    def is_end(point: TimingPoint) -> bool:
        if point.pin == endpoint:
            return True
        return point.pin.startswith(endpoint + "/") and point.pin.rsplit("/", 1)[-1].upper() not in {"CK", "CLK", "CLOCK"}

    starts = [index for index, point in enumerate(points) if is_start(point)]
    if not starts:
        return points
    start = starts[-1] if any(point.pin.endswith(("/Q", "/QN")) for point in points) else starts[0]
    ends = [index for index, point in enumerate(points[start:], start) if is_end(point)]
    return points[start:(ends[-1] + 1 if ends else len(points))]


def parse_sta_paths(text: str, path_type: str = "max") -> list[TimingPath]:
    """Parse OpenSTA ``report_checks`` paths without attempting to redo STA."""
    chunks = re.split(r"(?=^Startpoint:\s*)", text, flags=re.M)
    paths: list[TimingPath] = []
    seen: set[tuple] = set()
    for block in chunks:
        start = re.search(r"^Startpoint:\s*(.+?)(?:\s+\(|$)", block, re.M)
        end = re.search(r"^Endpoint:\s*(.+?)(?:\s+\(|$)", block, re.M)
        group = re.search(r"^Path Group:\s*(\S+)", block, re.M)
        kind = re.search(r"^Path Type:\s*(\S+)", block, re.M)
        slack_matches = re.findall(rf"^\s*({NUMBER})\s+slack(?:\s+\([^)]+\))?", block, re.M | re.I)
        if not (start and end and kind and slack_matches) or kind.group(1).lower() != path_type.lower():
            continue
        startpoint, endpoint = start.group(1).strip(), end.group(1).strip()
        slack = float(slack_matches[-1])
        points = _points(block, startpoint, endpoint)
        key = (startpoint, endpoint, group.group(1) if group else "unknown", kind.group(1), slack,
               tuple(point.pin for point in points))
        if key in seen:
            continue
        seen.add(key)
        paths.append(TimingPath(startpoint, endpoint, group.group(1) if group else "unknown",
                                kind.group(1).lower(), slack, _value(block, "data arrival time"),
                                _value(block, "data required time"), points))
    return sorted(paths, key=lambda path: path.slack)


def analyze_timing(reports: list[str | Path], path_type: str = "max") -> TimingAnalysis:
    paths: list[TimingPath] = []
    sources: list[str] = []
    seen: set[tuple] = set()
    for report in reports:
        path = Path(report)
        text = path.read_text(encoding="utf-8", errors="replace")
        sources.append(str(path.resolve()))
        for timing_path in parse_sta_paths(text, path_type):
            key = (timing_path.startpoint, timing_path.endpoint, timing_path.path_group,
                   timing_path.path_type, timing_path.slack, tuple(timing_path.cells))
            if key not in seen:
                seen.add(key)
                paths.append(timing_path)
    paths.sort(key=lambda item: item.slack)
    return TimingAnalysis(paths, sources, path_type)


def write_timing_json(analysis: TimingAnalysis, destination: str | Path) -> Path:
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(analysis.as_dict(), indent=2), encoding="utf-8")
    return destination
