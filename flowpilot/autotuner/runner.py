from __future__ import annotations

import json
import hashlib
import os
import platform
import re
import shlex
import subprocess
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from flowpilot.experiments.models import Artifact, Experiment, Metrics, RunStatus
from flowpilot.experiments.store import ExperimentStore


DEFAULT_IMAGE = "flowpilot/autotuner:orfs-6b279"


@dataclass(slots=True)
class AutoTunerTrial:
    trial_id: str
    parameters: dict[str, Any]
    metrics: Metrics
    score: float | None
    metrics_path: str | None
    status: str


@dataclass(slots=True)
class AutoTunerResult:
    experiment: str
    design: str
    platform: str
    algorithm: str
    seed: int
    budget: int
    image: str
    return_code: int
    output_log: str
    trials: list[AutoTunerTrial] = field(default_factory=list)

    @property
    def best(self) -> AutoTunerTrial | None:
        successful = [trial for trial in self.trials if trial.status == "success" and trial.score is not None]
        return min(successful, key=lambda trial: trial.score) if successful else None


def _metric_json(path: Path) -> Metrics:
    data = json.loads(path.read_text(encoding="utf-8"))
    finish = data.get("finish", {})
    route = data.get("detailedroute", {})
    floorplan = data.get("floorplan", {})
    return Metrics(
        wns=_number(finish.get("timing__setup__ws")),
        tns=_number(finish.get("timing__setup__tns")),
        standard_cell_area=_number(finish.get("design__instance__area")),
        core_area=_number(finish.get("design__core__area")),
        utilization=_fraction(finish.get("design__instance__utilization")),
        internal_power_w=_number(finish.get("power__internal__total")),
        switching_power_w=_number(finish.get("power__switching__total")),
        leakage_power_w=_number(finish.get("power__leakage__total")),
        total_power_w=_number(finish.get("power__total")),
        wirelength=_number(route.get("route__wirelength")),
        congestion=0.0 if route.get("route__drc_errors") == 0 else None,
        drc_count=_integer(route.get("route__drc_errors")),
        runtime_sec=_number(finish.get("run__flow__runtime") or data.get("run__flow__runtime")),
    )


def _number(value):
    try:
        return None if value in (None, "ERR", "N/A") else float(value)
    except (TypeError, ValueError):
        return None


def _integer(value):
    number = _number(value)
    return None if number is None else int(number)


def _fraction(value):
    number = _number(value)
    if number is not None and number > 1:
        number /= 100
    return number


def import_trials(experiment_dir: str | Path) -> list[AutoTunerTrial]:
    root = Path(experiment_dir)
    parameter_files = list(root.rglob("params.json"))
    metric_files = list(root.rglob("metrics.json"))
    trials: list[AutoTunerTrial] = []
    for params_path in parameter_files:
        trial_id = params_path.parent.name
        match = re.search(r"(\d+_\d+)", trial_id)
        token = match.group(1) if match else trial_id
        metric_path = next((path for path in metric_files if token in str(path)), None)
        result_path = params_path.parent / "result.json"
        score = None
        result_data = {}
        if result_path.is_file():
            lines = [line for line in result_path.read_text(encoding="utf-8", errors="replace").splitlines() if line.strip()]
            if lines:
                try:
                    result_data = json.loads(lines[-1])
                    score = _number(result_data.get("metric"))
                except json.JSONDecodeError:
                    pass
        parameters = json.loads(params_path.read_text(encoding="utf-8"))
        metrics = _metric_json(metric_path) if metric_path else Metrics()
        if metrics.runtime_sec is None:
            metrics.runtime_sec = _number(result_data.get("time_total_s"))
        status = "success" if metric_path and metrics.wns is not None and metrics.drc_count is not None else "failed"
        trials.append(AutoTunerTrial(token, parameters, metrics, score, str(metric_path) if metric_path else None, status))
    return trials


def run_autotuner(design: str, *, platform_name: str = "nangate45", orfs_dir: str | Path,
                  config: str | Path, budget: int = 4, seed: int = 42, algorithm: str = "random",
                  jobs: int = 1, openroad_threads: int = 8, trial_timeout_hours: float = 1,
                  image: str = DEFAULT_IMAGE, output_dir: str | Path = ".flowpilot/autotuner") -> AutoTunerResult:
    if budget < 1 or jobs < 1:
        raise ValueError("AutoTuner budget and jobs must be positive")
    orfs = Path(orfs_dir).expanduser().resolve()
    config_path = Path(config).resolve()
    if not (orfs / "flow" / "designs" / platform_name / design / "config.mk").is_file():
        raise ValueError(f"ORFS design not found: {platform_name}/{design}")
    if not config_path.is_file():
        raise ValueError(f"AutoTuner config not found: {config_path}")
    experiment = f"flowpilot_{design}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    output_dir = Path(output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    log_path = output_dir / f"{experiment}.log"
    container_config = f"/flowpilot-config/{config_path.name}"
    command = " ".join(map(shlex.quote, [
        "python3", "-m", "autotuner.distributed", "--design", design,
        "--platform", platform_name, "--config", container_config,
        "--experiment", experiment, "--jobs", str(jobs),
        "--openroad_threads", str(openroad_threads), "--timeout", str(trial_timeout_hours),
        "tune", "--algorithm", algorithm, "--samples", str(budget),
        "--iterations", "1", "--seed", str(seed),
    ]))
    docker = [
        "docker", "run", "--rm", "--shm-size=2g", "-u", f"{os.getuid()}:{os.getgid()}",
        "-e", "HOME=/tmp/autotuner-home", "-e", "LEC_CHECK=0",
        "-e", "PYTHONPATH=/OpenROAD-flow-scripts/tools/AutoTuner/src",
        "-v", f"{orfs / 'flow'}:/OpenROAD-flow-scripts/flow",
        "-v", f"{orfs / 'tools' / 'AutoTuner'}:/OpenROAD-flow-scripts/tools/AutoTuner",
        "-v", f"{config_path.parent}:/flowpilot-config:ro", image, "bash", "-lc",
        "mkdir -p /tmp/autotuner-home && cd /OpenROAD-flow-scripts/tools/AutoTuner && " + command,
    ]
    with log_path.open("w", encoding="utf-8") as output:
        completed = subprocess.run(docker, stdout=output, stderr=subprocess.STDOUT, text=True, check=False)
    experiment_dir = orfs / "flow" / "logs" / platform_name / design / f"{experiment}-tune"
    return AutoTunerResult(experiment, design, platform_name, algorithm, seed, budget, image,
                           completed.returncode, str(log_path), import_trials(experiment_dir))


def persist_autotuner(result: AutoTunerResult, database: str | Path, *, orfs_commit: str | None = None) -> list[Experiment]:
    experiments = []
    with ExperimentStore(database) as store:
        for trial in result.trials:
            run_id = f"autotuner_{result.experiment}_{trial.trial_id}".replace("/", "_")
            digest = hashlib.sha256(run_id.encode()).hexdigest()
            exp = Experiment(
                run_id, result.design, result.platform, dict(trial.parameters),
                RunStatus.SUCCESS if trial.status == "success" else RunStatus.FAILED,
                trial.metrics,
                diagnostics=[{"type": "EXTERNAL_AUTOTUNER", "score": trial.score,
                              "algorithm": result.algorithm, "seed": result.seed}],
                artifacts=[Artifact("autotuner_metrics", trial.metrics_path)] if trial.metrics_path else [],
                fingerprint=digest, orfs_commit=orfs_commit,
                host={"source": "OpenROAD AutoTuner", "container": result.image,
                      "host_os": platform.platform()}, exit_code=0 if trial.status == "success" else result.return_code,
                completed_at=datetime.now().astimezone().isoformat(),
            )
            store.save(exp)
            experiments.append(exp)
    return experiments


def load_autotuner(experiment: str, *, design: str, platform_name: str, orfs_dir: str | Path,
                   budget: int, seed: int = 42, algorithm: str = "random",
                   image: str = DEFAULT_IMAGE, output_log: str = "") -> AutoTunerResult:
    root = Path(orfs_dir).expanduser().resolve() / "flow" / "logs" / platform_name / design / f"{experiment}-tune"
    if not root.is_dir():
        raise ValueError(f"AutoTuner experiment not found: {root}")
    return AutoTunerResult(experiment, design, platform_name, algorithm, seed, budget,
                           image, 0, output_log, import_trials(root))
