import re
from dataclasses import dataclass

NUMBER = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?"

@dataclass(slots=True)
class TimingMetrics:
    wns: float | None = None
    tns: float | None = None
    setup_violations: int | None = None
    hold_violations: int | None = None
    critical_path_delay: float | None = None

def _last(pattern: str, text: str, cast=float):
    matches = re.findall(pattern, text, re.IGNORECASE | re.MULTILINE)
    return cast(matches[-1]) if matches else None

def parse_timing(text: str) -> TimingMetrics:
    result = TimingMetrics(
        wns=_last(rf"(?:worst\s+negative\s+slack|wns)[^\d+\-.]*({NUMBER})", text),
        tns=_last(rf"(?:total\s+negative\s+slack|tns)[^\d+\-.]*({NUMBER})", text),
        setup_violations=_last(r"(?:setup\s+(?:violations?|violating\s+paths?))[^\d]*(\d+)", text, int),
        hold_violations=_last(r"(?:hold\s+(?:violations?|violating\s+paths?))[^\d]*(\d+)", text, int),
        critical_path_delay=_last(rf"(?:critical\s+path\s+delay|data\s+arrival\s+time)[^\d+\-.]*({NUMBER})", text),
    )
    # ORFS resizer tables contain the most useful timing snapshot available in
    # the normal console log: Area | WNS | Start TNS | End TNS | Violations.
    final_rows = [line for line in text.splitlines() if re.match(r"^\s*final\s*\|", line, re.I)]
    if final_rows:
        columns = [column.strip() for column in final_rows[-1].split("|")]
        if len(columns) >= 11:
            try:
                result.wns = float(columns[7].rstrip("%"))
                result.tns = float(columns[9].rstrip("%"))
                result.setup_violations = int(columns[10])
            except ValueError:
                pass
    if re.search(r"\bno hold violations found\b", text, re.I):
        result.hold_violations = 0
    return result
