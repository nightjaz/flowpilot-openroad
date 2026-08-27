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
        wns=_last(rf"(?:worst\s+negative\s+slack|\bwns\b)[^\d+\-.]*({NUMBER})", text),
        tns=_last(rf"(?:total\s+negative\s+slack|\btns\b)[^\d+\-.]*({NUMBER})", text),
        setup_violations=_last(r"(?:setup\s+(?:violations?|violating\s+paths?))[^\d]*(\d+)", text, int),
        hold_violations=_last(r"(?:hold\s+(?:violations?|violating\s+paths?))[^\d]*(\d+)", text, int),
        critical_path_delay=_last(rf"(?:critical\s+path\s+delay|data\s+arrival\s+time)[^\d+\-.]*({NUMBER})", text),
    )
    # Prefer the explicit OpenSTA report fields over loose console phrases.
    # Without this, `repair_tns 100` and messages such as "Repair setup and
    # hold violations" can be mistaken for measured final values.
    reported_wns = _last(rf"^\s*wns\s+(?:max|min)\s+({NUMBER})\s*$", text)
    reported_tns = _last(rf"^\s*tns\s+(?:max|min)\s+({NUMBER})\s*$", text)
    setup_count = _last(r"^\s*setup\s+violation\s+count\s+(\d+)\s*$", text, int)
    hold_count = _last(r"^\s*hold\s+violation\s+count\s+(\d+)\s*$", text, int)
    if reported_wns is not None: result.wns = reported_wns
    if reported_tns is not None: result.tns = reported_tns
    if setup_count is not None: result.setup_violations = setup_count
    if hold_count is not None: result.hold_violations = hold_count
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
    if re.search(r"\bno setup violations found\b", text, re.I) and setup_count is None:
        result.setup_violations = 0
    return result
