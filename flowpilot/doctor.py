from __future__ import annotations

import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

PINNED_ORFS_COMMIT = "8359fde81991e6118b15b8a93fcde606b577794d"
PINNED_ORFS_IMAGE = "openroad/orfs@sha256:6b279bd4f039c2224e03a94795511a43d69fc9665f4fe33381172cf49d0ce627"


@dataclass(frozen=True, slots=True)
class Check:
    name: str
    ok: bool
    detail: str
    required: bool = True


def _command(args: list[str], timeout: float = 10) -> tuple[bool, str]:
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False)
        output = (result.stdout or result.stderr).strip().splitlines()
        return result.returncode == 0, output[0] if output else f"exit {result.returncode}"
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)


def run_checks(orfs_dir: str | Path | None = None,
               image: str = PINNED_ORFS_IMAGE) -> list[Check]:
    raw_orfs = str(orfs_dir or os.environ.get("ORFS_ROOT", "external/OpenROAD-flow-scripts"))
    orfs = Path(raw_orfs).expanduser().resolve()
    flow = orfs / "flow" if (orfs / "flow").is_dir() else orfs
    checks = [Check("Python", sys.version_info >= (3, 10), sys.version.split()[0])]
    git_ok, git_detail = _command(["git", "--version"])
    checks.append(Check("Git", git_ok, git_detail))
    docker_ok, docker_detail = _command(["docker", "--version"])
    checks.append(Check("Docker CLI", docker_ok, docker_detail))
    daemon_ok, daemon_detail = _command(["docker", "info", "--format", "{{.ServerVersion}}"])
    checks.append(Check("Docker daemon", daemon_ok, daemon_detail))
    checkout_ok = (flow / "Makefile").is_file() and (flow / "util" / "docker_shell").is_file()
    checks.append(Check("ORFS checkout", checkout_ok, str(orfs)))
    if checkout_ok:
        commit_ok, commit = _command(["git", "-C", str(orfs), "rev-parse", "HEAD"])
        pinned = commit_ok and commit == PINNED_ORFS_COMMIT
        checks.append(Check("ORFS pinned commit", pinned,
                            commit if commit_ok else "cannot read Git commit", required=False))
    image_ok, image_detail = _command(["docker", "image", "inspect", image, "--format", "{{.Id}}"])
    checks.append(Check("ORFS Docker image", image_ok, image_detail if image_ok else image))
    free_gb = shutil.disk_usage(Path.cwd()).free / 1024**3
    checks.append(Check("Free disk space", free_gb >= 5, f"{free_gb:.1f} GB free", required=False))
    return checks


def doctor_text(checks: list[Check]) -> str:
    lines = []
    for check in checks:
        mark = "PASS" if check.ok else "WARN" if not check.required else "FAIL"
        lines.append(f"[{mark:4}] {check.name:20} {check.detail}")
    required_ok = all(item.ok for item in checks if item.required)
    lines.append("\nReady to run FlowPilot." if required_ok else
                 "\nNot ready. Fix the FAIL items, then run flowpilot doctor again.")
    return "\n".join(lines)


def healthy(checks: list[Check]) -> bool:
    return all(item.ok for item in checks if item.required)
