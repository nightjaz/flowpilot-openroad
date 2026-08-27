from __future__ import annotations

import hashlib
import os
import platform as host_platform
import re
import subprocess
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from flowpilot.diagnostics.engine import diagnose
from flowpilot.experiments.models import Experiment, RunStatus
from flowpilot.experiments.store import ExperimentStore, fingerprint
from flowpilot.openroad.artifacts import discover_artifacts
from flowpilot.openroad.config import makefile_overrides, validate_parameters
from flowpilot.parsers import parse_metrics
from flowpilot.parsers.effective import parameter_effect, parse_effective_parameters

def _git_sha(path: Path) -> str | None:
    try: return subprocess.run(["git", "-C", str(path), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=10, check=True).stdout.strip()
    except (OSError, subprocess.SubprocessError): return None

def _run_id(design: str, platform: str) -> str:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return f"{design}_{platform}_{stamp}_{uuid.uuid4().hex[:6]}"

def _last_stage(text: str) -> tuple[str | None, str | None]:
    stages = [("synthesis", r"synth|yosys"), ("floorplan", r"floorplan"), ("placement", r"place"), ("cts", r"cts|clock tree"), ("routing", r"route"), ("final", r"finish|final")]
    seen = [name for name, pattern in stages if re.search(pattern, text, re.I)]
    last = seen[-1] if seen else None
    return last, None if last == "final" else last

def run_flow(design: str, platform: str = "nangate45", parameters: dict[str, Any] | None = None,
             *, orfs_dir: str | Path | None = None, workspace: str | Path = ".flowpilot/runs",
             database: str | Path = ".flowpilot/experiments.db", timeout: float = 7200,
             force: bool = False, backend: str = "auto") -> Experiment:
    parameters = validate_parameters(parameters or {})
    orfs = Path(orfs_dir or os.environ.get("ORFS_ROOT", "")).expanduser().resolve()
    if not str(orfs_dir or os.environ.get("ORFS_ROOT", "")):
        raise ValueError("ORFS root is required: pass --orfs or set ORFS_ROOT")
    flow_dir = orfs / "flow" if (orfs / "flow").is_dir() else orfs
    if not (flow_dir / "Makefile").is_file(): raise ValueError(f"ORFS Makefile not found under {flow_dir}")
    if backend not in {"auto", "docker", "native"}: raise ValueError(f"unknown execution backend: {backend}")
    docker_shell = flow_dir / "util" / "docker_shell"
    use_docker = backend == "docker" or (backend == "auto" and docker_shell.is_file())
    if use_docker and not docker_shell.is_file(): raise ValueError(f"ORFS docker_shell not found: {docker_shell}")
    orfs_commit = _git_sha(orfs)
    fp = fingerprint(design, platform, parameters, orfs_commit)
    store = ExperimentStore(database)
    existing = store.by_fingerprint(fp)
    if existing and not force:
        # Rules evolve independently of expensive physical-design artifacts.
        # Always re-run deterministic diagnosis when reusing a measured run so
        # an optimizer never follows stale advice stored by an older version.
        existing.diagnostics = [diagnose(existing).as_dict()]
        store.save(existing)
        store.close(); return existing
    if existing and force:
        fp = f"{fp}:repeat:{uuid.uuid4().hex}"
    run_id = _run_id(design, platform)
    run_root = Path(workspace).resolve() / run_id
    run_root.mkdir(parents=True, exist_ok=False)
    exp = Experiment(run_id, design, platform, parameters, fingerprint=fp, orfs_commit=orfs_commit,
                     flowpilot_commit=_git_sha(Path.cwd()), host={"hostname": host_platform.node(), "os": host_platform.platform(), "python": host_platform.python_version()})
    store.save(exp)
    config = flow_dir / "designs" / platform / design / "config.mk"
    if not config.is_file():
        exp.status = RunStatus.INVALID_CONFIG; exp.error = f"design config not found: {config}"; exp.completed_at = datetime.now(timezone.utc).isoformat(); store.save(exp); store.close(); return exp
    if use_docker:
        # docker_shell runs from /OpenROAD-flow-scripts/flow inside the image.
        # LEC is disabled to avoid the official image's AVX-512 SIGILL defect on
        # common consumer CPUs; physical implementation and signoff still run.
        container_config = f"./designs/{platform}/{design}/config.mk"
        cmd = [str(docker_shell), "env", "LEC_CHECK=0", "make", f"DESIGN_CONFIG={container_config}", f"FLOW_VARIANT={run_id}", *makefile_overrides(parameters)]
        command_cwd = flow_dir
    else:
        cmd = ["make", "-C", str(flow_dir), f"DESIGN_CONFIG={config}", f"FLOW_VARIANT={run_id}", *makefile_overrides(parameters)]
        command_cwd = None
    stdout_path, stderr_path = run_root / "stdout.log", run_root / "stderr.log"
    try:
        with stdout_path.open("w", encoding="utf-8") as stdout, stderr_path.open("w", encoding="utf-8") as stderr:
            completed = subprocess.run(cmd, cwd=command_cwd, stdout=stdout, stderr=stderr, text=True, timeout=timeout, check=False)
        exp.exit_code = completed.returncode
        exp.status = RunStatus.SUCCESS if completed.returncode == 0 else RunStatus.FAILED
    except subprocess.TimeoutExpired:
        exp.status = RunStatus.TIMEOUT; exp.error = f"flow exceeded {timeout} seconds"
    except OSError as exc:
        exp.status = RunStatus.FAILED; exp.error = str(exc)
    output = stdout_path.read_text(errors="replace") + "\n" + stderr_path.read_text(errors="replace")
    _, exp.failed_stage = _last_stage(output)
    if exp.status == RunStatus.SUCCESS: exp.failed_stage = None
    candidate_roots = [run_root, flow_dir / "reports" / platform / design / run_id, flow_dir / "results" / platform / design / run_id, flow_dir / "logs" / platform / design / run_id]
    exp.artifacts = []
    for root in candidate_roots: exp.artifacts.extend(discover_artifacts(root))
    texts = []
    for artifact in exp.artifacts:
        try: texts.append(Path(artifact.path).read_text(encoding="utf-8", errors="replace"))
        except OSError: pass
    # The combined console log is chronological and ends with ORFS's final
    # summary, so give it final precedence over individual stage reports.
    texts.append(output)
    exp.metrics = parse_metrics(texts)
    exp.effective_parameters = parse_effective_parameters(output)
    exp.diagnostics = [diagnose(exp).as_dict()]
    notes = parameter_effect(exp.parameters, exp.effective_parameters)
    if notes:
        exp.diagnostics[0]["parameter_effects"] = notes
    exp.completed_at = datetime.now(timezone.utc).isoformat()
    store.save(exp); store.close()
    return exp
