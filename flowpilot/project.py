from __future__ import annotations

import hashlib
import re
import shutil
try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    import tomli as tomllib
from dataclasses import dataclass
from pathlib import Path

NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*$")
IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*$")
STAGING_VERSION = 3


@dataclass(frozen=True, slots=True)
class FlowProject:
    name: str
    top_module: str
    platform: str
    rtl: tuple[Path, ...]
    clock_port: str
    clock_period_ns: float
    source: Path
    sdc: Path | None = None
    die_area: tuple[float, float, float, float] | None = None
    core_area: tuple[float, float, float, float] | None = None

    def content_hashes(self) -> tuple[str, str]:
        rtl_digest = hashlib.sha256()
        for path in self.rtl:
            rtl_digest.update(path.name.encode())
            rtl_digest.update(path.read_bytes())
        if self.sdc:
            constraint = hashlib.sha256(self.sdc.read_bytes()).hexdigest()
        else:
            constraint = hashlib.sha256(
                f"{self.clock_port}:{self.clock_period_ns}".encode()
            ).hexdigest()
        return rtl_digest.hexdigest(), constraint


def _safe_name(value: object, label: str, pattern: re.Pattern[str]) -> str:
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise ValueError(f"{label} must match {pattern.pattern}")
    return value


def load_project(path: str | Path = "flowpilot.toml") -> FlowProject:
    source = Path(path).expanduser().resolve()
    if not source.is_file():
        raise ValueError(f"project file not found: {source}")
    try:
        data = tomllib.loads(source.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ValueError(f"cannot read project file {source}: {exc}") from exc
    design = data.get("design")
    clock = data.get("clock")
    if not isinstance(design, dict) or not isinstance(clock, dict):
        raise ValueError("project requires [design] and [clock] sections")
    name = _safe_name(design.get("name"), "design.name", NAME)
    top = _safe_name(design.get("top_module"), "design.top_module", IDENTIFIER)
    platform = _safe_name(design.get("platform", "nangate45"), "design.platform", NAME)
    clock_port = _safe_name(clock.get("port"), "clock.port", IDENTIFIER)
    try:
        period = float(clock.get("period_ns"))
    except (TypeError, ValueError) as exc:
        raise ValueError("clock.period_ns must be a number") from exc
    if not 0.1 <= period <= 1000:
        raise ValueError("clock.period_ns must be between 0.1 and 1000")
    rtl_values = design.get("rtl")
    if not isinstance(rtl_values, list) or not rtl_values or not all(isinstance(item, str) for item in rtl_values):
        raise ValueError("design.rtl must be a non-empty array of paths")
    base = source.parent
    rtl = tuple((base / item).resolve() for item in rtl_values)
    missing = [str(item) for item in rtl if not item.is_file()]
    if missing:
        raise ValueError(f"RTL file(s) not found: {', '.join(missing)}")
    unsupported = [str(item) for item in rtl if item.suffix.lower() not in {".v", ".sv"}]
    if unsupported:
        raise ValueError(f"RTL files must end in .v or .sv: {', '.join(unsupported)}")
    sdc_value = design.get("sdc")
    sdc = (base / sdc_value).resolve() if isinstance(sdc_value, str) else None
    if sdc and not sdc.is_file():
        raise ValueError(f"SDC file not found: {sdc}")
    floorplan = data.get("floorplan", {})
    if not isinstance(floorplan, dict): raise ValueError("[floorplan] must be a table")
    def area(key: str):
        value = floorplan.get(key)
        if value is None: return None
        if not isinstance(value, list) or len(value) != 4 or not all(isinstance(item, (int, float)) for item in value):
            raise ValueError(f"floorplan.{key} must contain four numbers")
        result = tuple(float(item) for item in value)
        if result[0] >= result[2] or result[1] >= result[3]:
            raise ValueError(f"floorplan.{key} must be [lower_x, lower_y, upper_x, upper_y]")
        return result
    die_area, core_area = area("die_area"), area("core_area")
    if (die_area is None) != (core_area is None):
        raise ValueError("floorplan.die_area and floorplan.core_area must be provided together")
    if die_area and core_area and not (die_area[0] <= core_area[0] < core_area[2] <= die_area[2]
                                       and die_area[1] <= core_area[1] < core_area[3] <= die_area[3]):
        raise ValueError("floorplan.core_area must fit inside floorplan.die_area")
    return FlowProject(name, top, platform, rtl, clock_port, period, source, sdc,
                       die_area, core_area)


def write_project(destination: str | Path, *, name: str, top_module: str,
                  platform: str, rtl: list[str | Path], clock_port: str,
                  clock_period_ns: float, sdc: str | Path | None = None,
                  force: bool = False) -> Path:
    destination = Path(destination).expanduser().resolve()
    if destination.exists() and not force:
        raise ValueError(f"project file already exists: {destination}; pass --force to replace it")
    _safe_name(name, "design name", NAME)
    _safe_name(top_module, "top module", IDENTIFIER)
    _safe_name(platform, "platform", NAME)
    _safe_name(clock_port, "clock port", IDENTIFIER)
    if not 0.1 <= float(clock_period_ns) <= 1000:
        raise ValueError("clock period must be between 0.1 and 1000 ns")
    if not rtl:
        raise ValueError("at least one --rtl file is required")
    base = destination.parent
    resolved = [Path(item).expanduser().resolve() for item in rtl]
    missing = [str(item) for item in resolved if not item.is_file()]
    if missing:
        raise ValueError(f"RTL file(s) not found: {', '.join(missing)}")
    def relative(item: Path) -> str:
        try: return item.relative_to(base).as_posix()
        except ValueError: return item.as_posix()
    rtl_text = ", ".join(f'"{relative(item)}"' for item in resolved)
    lines = ["[design]", f'name = "{name}"', f'top_module = "{top_module}"',
             f'platform = "{platform}"', f"rtl = [{rtl_text}]"]
    if sdc:
        sdc_path = Path(sdc).expanduser().resolve()
        if not sdc_path.is_file(): raise ValueError(f"SDC file not found: {sdc_path}")
        lines.append(f'sdc = "{relative(sdc_path)}"')
    lines.extend(["", "[clock]", f'port = "{clock_port}"',
                  f"period_ns = {float(clock_period_ns):g}", ""])
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text("\n".join(lines), encoding="utf-8")
    load_project(destination)
    return destination


def stage_project(project: FlowProject, run_root: Path, *, docker: bool) -> Path:
    """Copy project inputs into one run and return its generated ORFS config."""
    input_dir = run_root / "input"
    input_dir.mkdir(parents=True, exist_ok=True)
    staged_rtl: list[Path] = []
    used: set[str] = set()
    for index, source in enumerate(project.rtl):
        name = source.name
        if name in used:
            name = f"{index}_{name}"
        used.add(name)
        target = input_dir / name
        shutil.copy2(source, target)
        staged_rtl.append(target)
    sdc = input_dir / "constraint.sdc"
    if project.sdc:
        shutil.copy2(project.sdc, sdc)
    else:
        sdc.write_text(
            f"create_clock -name {project.clock_port} -period {project.clock_period_ns:g} "
            f"[get_ports {{{project.clock_port}}}]\n"
            f"set_output_delay 0 -clock {project.clock_port} [all_outputs]\n",
            encoding="utf-8",
        )
    def visible(path: Path) -> str:
        return f"/work/{path.relative_to(run_root).as_posix()}" if docker else path.as_posix()
    lines = [
        f"export DESIGN_NICKNAME = {project.name}",
        f"export DESIGN_NAME = {project.top_module}",
        f"export PLATFORM = {project.platform}",
        "export VERILOG_FILES = " + " ".join(visible(item) for item in staged_rtl),
        f"export SDC_FILE = {visible(sdc)}",
        "export PLACE_DENSITY_LB_ADDON ?= 0.20",
        "export TNS_END_PERCENT ?= 100",
    ]
    if any(item.suffix.lower() == ".sv" for item in staged_rtl):
        lines.append("export SYNTH_HDL_FRONTEND = slang")
    if project.die_area and project.core_area:
        lines.extend([
            "export DIE_AREA = " + " ".join(f"{item:g}" for item in project.die_area),
            "export CORE_AREA = " + " ".join(f"{item:g}" for item in project.core_area),
        ])
    else:
        lines.append("export CORE_UTILIZATION ?= 50")
    config = input_dir / "config.mk"
    config.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return config
