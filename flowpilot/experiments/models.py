from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


class RunStatus(str, Enum):
    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"
    TIMEOUT = "timeout"
    INVALID_CONFIG = "invalid_config"


@dataclass(slots=True)
class Metrics:
    wns: float | None = None
    tns: float | None = None
    setup_violations: int | None = None
    hold_violations: int | None = None
    critical_path_delay: float | None = None
    standard_cell_area: float | None = None
    core_area: float | None = None
    utilization: float | None = None
    wirelength: float | None = None
    congestion: float | None = None
    drc_count: int | None = None
    internal_power_w: float | None = None
    switching_power_w: float | None = None
    leakage_power_w: float | None = None
    total_power_w: float | None = None
    runtime_sec: float | None = None
    cpu_sec: float | None = None
    peak_memory_mb: float | None = None
    stage_runtimes: dict[str, float] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class Artifact:
    kind: str
    path: str
    sha256: str | None = None


@dataclass(slots=True)
class Experiment:
    run_id: str
    design: str
    platform: str
    parameters: dict[str, Any]
    status: RunStatus = RunStatus.RUNNING
    metrics: Metrics = field(default_factory=Metrics)
    diagnostics: list[dict[str, Any]] = field(default_factory=list)
    artifacts: list[Artifact] = field(default_factory=list)
    fingerprint: str = ""
    orfs_commit: str | None = None
    openroad_commit: str | None = None
    flowpilot_commit: str | None = None
    rtl_hash: str | None = None
    constraint_hash: str | None = None
    host: dict[str, Any] = field(default_factory=dict)
    exit_code: int | None = None
    failed_stage: str | None = None
    error: str | None = None
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    completed_at: str | None = None
    effective_parameters: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class OptimizationDecision:
    ordinal: int
    run_id: str
    parent_run_id: str | None
    requested_parameters: dict[str, Any]
    effective_parameters: dict[str, Any]
    diagnosis: str
    score: float
    decision: str
    reason: str
