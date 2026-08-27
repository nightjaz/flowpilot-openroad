from __future__ import annotations

import hashlib
from pathlib import Path

from flowpilot.experiments.models import Artifact

PATTERNS = {
    "metrics": ("**/metrics.json", "**/*metrics*.json"),
    "timing": ("**/*timing*.rpt", "**/*sta*.rpt", "**/*finish*.rpt", "**/*timing*.log"),
    "area": ("**/*area*.rpt", "**/*area*.log"),
    "routing": ("**/*route*.rpt", "**/*drc*.rpt", "**/*route*.log"),
    "placement": ("**/*place*.rpt", "**/*place*.log"),
    "runtime": ("**/*runtime*.txt", "**/metrics*.json"),
    "power": ("**/6_report.json", "**/*power*.rpt", "**/*power*.log"),
    "log": ("**/*.log",),
}

def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()

def discover_artifacts(root: Path) -> list[Artifact]:
    found: dict[Path, str] = {}
    if not root.exists(): return []
    for kind, patterns in PATTERNS.items():
        for pattern in patterns:
            for path in root.glob(pattern):
                if path.is_file(): found.setdefault(path.resolve(), kind)
    return [Artifact(kind, str(path), sha256_file(path)) for path, kind in sorted(found.items())]

def read_texts(artifacts: list[Artifact], kind: str) -> list[str]:
    texts = []
    for artifact in artifacts:
        if artifact.kind == kind:
            try: texts.append(Path(artifact.path).read_text(encoding="utf-8", errors="replace"))
            except OSError: pass
    return texts
