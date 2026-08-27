from __future__ import annotations

import html
import json
import csv
from collections import Counter
from pathlib import Path

from flowpilot.experiments.models import Experiment
from flowpilot.optimization.objective import score
from flowpilot.analysis.timing_graph import TimingAnalysis

def _power_value(watts):
    if watts is None: return "N/A"
    if abs(watts) < 1e-3: return f"{watts * 1e6:.4g} µW"
    if abs(watts) < 1: return f"{watts * 1e3:.4g} mW"
    return f"{watts:.4g} W"

def text_report(exp: Experiment) -> str:
    m = exp.metrics
    value = lambda x, unit="": "N/A" if x is None else f"{x:.4g}{unit}"
    stages = "\n".join(f"  {k.title():12} {v:.2f} s" for k,v in m.stage_runtimes.items()) or "  N/A"
    return f"""Design: {exp.design}
Platform: {exp.platform}
Run: {exp.run_id}
Status: {exp.status.value}

Timing
------
WNS: {value(m.wns, ' ns')}
TNS: {value(m.tns, ' ns')}
Setup violations: {value(m.setup_violations)}
Hold violations: {value(m.hold_violations)}

Physical
--------
Standard-cell area: {value(m.standard_cell_area)}
Core area: {value(m.core_area)}
Utilization: {value(None if m.utilization is None else 100*m.utilization, '%')}
Wirelength: {value(m.wirelength)}
Congestion: {value(None if m.congestion is None else 100*m.congestion, '%')}
DRC violations: {value(m.drc_count)}

Power
-----
Total: {_power_value(m.total_power_w)}
Internal: {_power_value(m.internal_power_w)}
Switching: {_power_value(m.switching_power_w)}
Leakage: {_power_value(m.leakage_power_w)}
Method: OpenSTA report_power using the activity assumptions in the ORFS run

Runtime
-------
Total: {value(m.runtime_sec, ' s')}
CPU: {value(m.cpu_sec, ' s')}
Peak memory: {value(m.peak_memory_mb, ' MB')}
{stages}
"""

def write_html(exp: Experiment, destination: str | Path) -> Path:
    destination = Path(destination); destination.parent.mkdir(parents=True, exist_ok=True)
    diagnosis = exp.diagnostics[0] if exp.diagnostics else {}
    body = html.escape(text_report(exp))
    kind = html.escape(str(diagnosis.get("type", "Unavailable")).replace("_", " ").title())
    confidence = float(diagnosis.get("confidence", 0)) * 100
    evidence = "".join(f"<li>{html.escape(str(item))}</li>" for item in diagnosis.get("evidence", []))
    knobs = ", ".join(f"<code>{html.escape(str(item))}</code>" for item in diagnosis.get("candidate_knobs", [])) or "None"
    params = "".join(f"<tr><td><code>{html.escape(str(key))}</code></td><td>{html.escape(str(value))}</td></tr>" for key, value in exp.parameters.items()) or "<tr><td colspan='2'>Baseline defaults</td></tr>"
    destination.write_text(f"<!doctype html><html><head><meta charset='utf-8'><title>FlowPilot {html.escape(exp.run_id)}</title><style>body{{font:16px system-ui;max-width:900px;margin:40px auto;color:#172033}}pre,.card{{background:#f4f7fb;padding:24px;border-radius:12px}}code{{display:inline-block;color:#6246ea;background:#eeeaff;padding:3px 7px;border-radius:5px;margin:3px}}table{{border-collapse:collapse;width:100%}}td{{padding:8px;border-bottom:1px solid #dde3ed}}.label{{color:#5d6778}}</style></head><body><h1>FlowPilot run report</h1><pre>{body}</pre><h2>Parameters</h2><div class='card'><table>{params}</table></div><h2>Diagnosis</h2><div class='card'><h3>{kind}</h3><p class='label'>Confidence: {confidence:.0f}% · Likely stage: {html.escape(str(diagnosis.get('likely_stage') or 'unknown').title())}</p><ul>{evidence}</ul><p><strong>Candidate knobs</strong><br>{knobs}</p></div></body></html>", encoding="utf-8")
    return destination


def timing_text_report(exp: Experiment, analysis: TimingAnalysis, limit: int = 10) -> str:
    value = lambda number: "N/A" if number is None else f"{number:.4g}"
    depths = analysis.path_depths()
    lines = [
        f"Design: {exp.design}", f"Run: {exp.run_id}", f"Path type: {analysis.path_type}",
        f"Unique sampled paths: {len(analysis.paths)}", f"Worst sampled slack: {value(analysis.worst_slack)} ns",
        f"Logic depth: min={min(depths) if depths else 'N/A'} max={max(depths) if depths else 'N/A'}",
        "", "Worst endpoints", "---------------",
    ]
    for path in analysis.paths[:limit]:
        lines.append(f"{path.slack:8.4f} ns  depth={path.depth:2d}  {path.endpoint}  <-  {path.startpoint}")
    lines.extend(["", "Repeated cells", "--------------"])
    lines.extend(f"{count:3d} paths  {cell}" for cell, count in analysis.repeated_cells(limit))
    lines.extend(["", "Observed high fanout", "--------------------"])
    lines.extend(f"fanout={fanout:3d}  {cell}" for cell, fanout in analysis.high_fanout(limit))
    lines.extend(["", "Scope: sampled OpenROAD report_checks paths only; this is not a full-chip connectivity graph."])
    return "\n".join(lines)


def write_timing_html(exp: Experiment, analysis: TimingAnalysis, destination: str | Path, limit: int = 10) -> Path:
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    paths = analysis.paths[:limit]
    path_rows = "".join(
        "<tr>" + "".join(f"<td>{html.escape(str(value))}</td>" for value in
                           (f"{path.slack:.4f}", path.depth, path.path_group, path.startpoint,
                            path.endpoint, f"{path.arrival_time:.4f}" if path.arrival_time is not None else "N/A",
                            f"{path.required_time:.4f}" if path.required_time is not None else "N/A")) + "</tr>"
        for path in paths
    ) or "<tr><td colspan='7'>No matching paths parsed</td></tr>"
    repeated = "".join(f"<tr><td><code>{html.escape(cell)}</code></td><td>{count}</td></tr>"
                       for cell, count in analysis.repeated_cells(limit)) or "<tr><td colspan='2'>None</td></tr>"
    fanout = "".join(f"<tr><td><code>{html.escape(cell)}</code></td><td>{count}</td></tr>"
                     for cell, count in analysis.high_fanout(limit)) or "<tr><td colspan='2'>None</td></tr>"
    depths = Counter(analysis.path_depths())
    graph = analysis.graph()
    max_count = max(depths.values(), default=1)
    bars = "".join(
        f"<div class='barrow'><span>{depth}</span><div style='width:{280 * count / max_count:.0f}px'></div><b>{count}</b></div>"
        for depth, count in sorted(depths.items())
    ) or "No path depths available"
    source_items = "".join(f"<li><code>{html.escape(source)}</code></li>" for source in analysis.source_reports)
    destination.write_text(f"""<!doctype html><html><head><meta charset='utf-8'><title>FlowPilot timing analysis {html.escape(exp.run_id)}</title><style>body{{font:14px system-ui;margin:32px;max-width:1200px;color:#172033}}.summary{{display:flex;gap:14px;flex-wrap:wrap}}.card{{background:#f4f7fb;padding:16px;border-radius:12px;min-width:150px}}table{{border-collapse:collapse;width:100%;margin:12px 0 26px}}th,td{{padding:8px;border-bottom:1px solid #dbe2ea;text-align:left;vertical-align:top}}code{{color:#6246ea}}.note{{border-left:4px solid #f59e0b;padding:10px 14px;background:#fffbeb}}.barrow{{display:flex;align-items:center;gap:10px;margin:7px}}.barrow span{{width:28px;text-align:right}}.barrow div{{height:18px;background:#6246ea;border-radius:3px}}</style></head><body><h1>Timing-path analysis</h1><div class='summary'><div class='card'><b>Design</b><br>{html.escape(exp.design)}</div><div class='card'><b>Run</b><br>{html.escape(exp.run_id)}</div><div class='card'><b>Path type</b><br>{html.escape(analysis.path_type)}</div><div class='card'><b>Unique sampled paths</b><br>{len(analysis.paths)}</div><div class='card'><b>Sampled graph</b><br>{len(graph['nodes'])} pins / {len(graph['edges'])} arcs</div><div class='card'><b>Worst sampled slack</b><br>{analysis.worst_slack if analysis.worst_slack is not None else 'N/A'} ns</div></div><p class='note'><b>Scope:</b> This analyzes paths printed by OpenROAD STA. Fanout is the value reported on those paths; recurrence is within this sample. It does not replace STA or claim full-chip graph coverage.</p><h2>Worst endpoints</h2><table><thead><tr><th>Slack (ns)</th><th>Logic depth</th><th>Group</th><th>Startpoint</th><th>Endpoint</th><th>Arrival</th><th>Required</th></tr></thead><tbody>{path_rows}</tbody></table><h2>Logic-depth distribution</h2>{bars}<h2>Repeated cells across sampled paths</h2><table><thead><tr><th>Cell</th><th>Path count</th></tr></thead><tbody>{repeated}</tbody></table><h2>High fanout observed on sampled paths</h2><table><thead><tr><th>Cell</th><th>Maximum reported fanout</th></tr></thead><tbody>{fanout}</tbody></table><details><summary>Source reports</summary><ul>{source_items}</ul></details></body></html>""", encoding="utf-8")
    return destination


def write_optimization_html(result, destination: str | Path) -> Path:
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    decision_by_run = {d.run_id: d for d in result.decisions}
    rows = []
    points = []
    usable = [e for e in result.experiments if e.metrics.wns is not None and e.metrics.standard_cell_area is not None]
    if usable:
        areas = [e.metrics.standard_cell_area for e in usable]
        slacks = [e.metrics.wns for e in usable]
        amin, amax, smin, smax = min(areas), max(areas), min(slacks), max(slacks)
        for exp in usable:
            x = 45 + 650 * (exp.metrics.standard_cell_area - amin) / max(amax - amin, 1)
            y = 285 - 235 * (exp.metrics.wns - smin) / max(smax - smin, .001)
            color = "#16a34a" if exp in result.pareto else "#94a3b8"
            points.append(f"<circle cx='{x:.1f}' cy='{y:.1f}' r='6' fill='{color}'><title>{html.escape(exp.run_id)}: area {exp.metrics.standard_cell_area:.1f}, WNS {exp.metrics.wns:.3f}</title></circle>")
    for index, exp in enumerate(result.experiments):
        m = exp.metrics
        decision = decision_by_run.get(exp.run_id)
        verdict = "BASELINE" if index == 0 else decision.decision
        reason = "reference configuration" if index == 0 else decision.reason
        parameters = json.dumps(exp.parameters, sort_keys=True) or "defaults"
        pareto = "yes" if exp in result.pareto else ""
        rows.append("<tr>" + "".join(f"<td>{html.escape(str(value))}</td>" for value in (
            index, exp.run_id, parameters, m.wns, m.tns, m.total_power_w, m.standard_cell_area,
            m.wirelength, m.congestion, m.drc_count, m.runtime_sec,
            f"{score(exp, result.baseline, result.objective):.4f}", verdict, pareto, reason,
        )) + "</tr>")
    headers = ("#", "Run", "Requested parameters", "WNS", "TNS", "Power (W)", "Cell area", "Wirelength", "Congestion", "DRC", "Runtime (s)", "Score", "Decision", "Pareto", "Explanation")
    destination.write_text(f"""<!doctype html><html><head><meta charset='utf-8'><title>FlowPilot optimization {html.escape(result.session_id)}</title><style>body{{font:14px system-ui;margin:32px;color:#172033}}.summary{{display:flex;gap:18px}}.card{{background:#f4f7fb;padding:18px;border-radius:12px}}table{{border-collapse:collapse;width:100%;margin-top:18px}}th,td{{padding:8px;border-bottom:1px solid #dbe2ea;text-align:left;vertical-align:top}}th{{position:sticky;top:0;background:white}}code{{color:#6246ea}}svg{{max-width:760px;width:100%;background:#f8fafc;border-radius:12px}}.axis{{stroke:#475569;stroke-width:1}}</style></head><body><h1>FlowPilot autonomous optimization</h1><div class='summary'><div class='card'><b>Session</b><br>{html.escape(result.session_id)}</div><div class='card'><b>Objective</b><br>{html.escape(result.objective)}</div><div class='card'><b>Baseline</b><br>{html.escape(result.baseline.run_id)}</div><div class='card'><b>Best</b><br>{html.escape(result.best.run_id)}</div></div><h2>Pareto view</h2><p>Green points are nondominated across WNS, total power, cell area, and congestion. The visible projection uses area and WNS; exact power values are in the table. Horizontal: lower area is better. Vertical: higher WNS is better.</p><svg viewBox='0 0 740 320' role='img' aria-label='WNS versus standard-cell area'><line class='axis' x1='45' y1='285' x2='710' y2='285'/><line class='axis' x1='45' y1='285' x2='45' y2='35'/>{''.join(points)}<text x='330' y='312'>standard-cell area →</text><text x='8' y='170' transform='rotate(-90 8 170)'>WNS →</text></svg><h2>Experiment history</h2><table><thead><tr>{''.join(f'<th>{h}</th>' for h in headers)}</tr></thead><tbody>{''.join(rows)}</tbody></table><p><small>Power is the final OpenSTA report_power estimate and depends on the activity assumptions used by ORFS.</small></p></body></html>""", encoding="utf-8")
    return destination


def _delta(best, baseline, *, higher_is_better=False):
    if best is None or baseline in (None, 0):
        return None
    value = 100 * (best - baseline) / abs(baseline)
    return value if higher_is_better else -value


def benchmark_rows(result):
    rows = []
    for optimization in result.results:
        baseline, best = optimization.baseline, optimization.best
        b, m = baseline.metrics, best.metrics
        rows.append({
            "design": baseline.design, "status": baseline.status.value,
            "baseline_run": baseline.run_id, "best_run": best.run_id,
            "baseline_wns": b.wns, "best_wns": m.wns,
            "wns_delta_ns": None if m.wns is None or b.wns is None else m.wns - b.wns,
            # Percentages around zero slack are numerically misleading (for
            # example 1 ps to 2 ps appears as +100%). Publish the ns delta.
            "wns_improvement_pct": None if b.wns is None or abs(b.wns) < .01 else _delta(m.wns, b.wns, higher_is_better=True),
            "baseline_tns": b.tns, "best_tns": m.tns,
            "baseline_power_w": b.total_power_w, "best_power_w": m.total_power_w,
            "power_improvement_pct": _delta(m.total_power_w, b.total_power_w),
            "baseline_area": b.standard_cell_area, "best_area": m.standard_cell_area,
            "area_improvement_pct": _delta(m.standard_cell_area, b.standard_cell_area),
            "baseline_wirelength": b.wirelength, "best_wirelength": m.wirelength,
            "wirelength_improvement_pct": _delta(m.wirelength, b.wirelength),
            "best_congestion": m.congestion, "best_drc": m.drc_count,
            "experiments": len(optimization.experiments),
            "failures": sum(e.status.value != "success" for e in optimization.experiments),
            "measured_runtime_sec": sum(e.metrics.runtime_sec or 0 for e in optimization.experiments),
            "pareto_points": len(optimization.pareto),
        })
    return rows


def write_benchmark_csv(result, destination: str | Path) -> Path:
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    rows = benchmark_rows(result)
    with destination.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]) if rows else ["design"])
        writer.writeheader()
        writer.writerows(rows)
    return destination


def write_benchmark_html(result, destination: str | Path) -> Path:
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    rows = benchmark_rows(result)
    columns = ("design", "status", "baseline_wns", "best_wns", "wns_delta_ns", "wns_improvement_pct",
               "baseline_power_w", "best_power_w", "power_improvement_pct",
               "baseline_area", "best_area", "area_improvement_pct", "baseline_wirelength",
               "best_wirelength", "best_congestion", "best_drc", "experiments", "failures",
               "measured_runtime_sec", "pareto_points")
    body = "".join("<tr>" + "".join(f"<td>{html.escape(str(row[column]))}</td>" for column in columns) + "</tr>" for row in rows)
    destination.write_text(f"""<!doctype html><html><head><meta charset='utf-8'><title>FlowPilot benchmark</title><style>body{{font:14px system-ui;margin:32px;color:#172033}}.card{{display:inline-block;background:#f4f7fb;padding:18px;margin:0 12px 18px 0;border-radius:12px}}table{{border-collapse:collapse;width:100%}}th,td{{padding:9px;border-bottom:1px solid #dbe2ea;text-align:left}}th{{background:#f8fafc}}.note{{color:#526071}}</style></head><body><h1>FlowPilot multi-design benchmark</h1><div class='card'><b>Platform</b><br>{html.escape(result.platform)}</div><div class='card'><b>Objective</b><br>{html.escape(result.objective)}</div><div class='card'><b>Budget/design</b><br>{result.budget_per_design}</div><div class='card'><b>Total experiments</b><br>{result.total_experiments}</div><p class='note'>Improvement columns are percentages relative to each design's baseline. Runtime is the sum of measured ORFS run times, even when this invocation reused cached experiments. Power is the final OpenSTA estimate and depends on identical activity assumptions for a fair comparison.</p><table><thead><tr>{''.join(f'<th>{html.escape(column)}</th>' for column in columns)}</tr></thead><tbody>{body}</tbody></table></body></html>""", encoding="utf-8")
    return destination


def method_comparison_rows(flowpilot_result, autotuner_result):
    baseline = flowpilot_result.baseline
    auto_best = autotuner_result.best
    candidates = [
        ("Default ORFS", baseline.metrics, 1, baseline.run_id, "reference"),
        ("FlowPilot", flowpilot_result.best.metrics, len(flowpilot_result.experiments),
         flowpilot_result.best.run_id, flowpilot_result.objective),
    ]
    if auto_best:
        candidates.append(("OpenROAD AutoTuner", auto_best.metrics, len(autotuner_result.trials),
                           auto_best.trial_id, f"{autotuner_result.algorithm}, seed={autotuner_result.seed}"))
    rows = []
    for method, metrics, trials, run_id, policy in candidates:
        rows.append({"method": method, "run_or_trial": run_id, "policy": policy, "trials": trials,
                     "wns": metrics.wns, "tns": metrics.tns,
                     "total_power_w": metrics.total_power_w,
                     "internal_power_w": metrics.internal_power_w,
                     "switching_power_w": metrics.switching_power_w,
                     "leakage_power_w": metrics.leakage_power_w,
                     "cell_area": metrics.standard_cell_area, "core_area": metrics.core_area,
                     "utilization": metrics.utilization, "wirelength": metrics.wirelength,
                     "congestion": metrics.congestion, "drc": metrics.drc_count,
                     "runtime_sec": metrics.runtime_sec})
    return rows


def write_method_comparison(flowpilot_result, autotuner_result, destination: str | Path) -> tuple[Path, Path]:
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    rows = method_comparison_rows(flowpilot_result, autotuner_result)
    csv_path = destination.with_suffix(".csv")
    with csv_path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader(); writer.writerows(rows)
    columns = tuple(rows[0])
    body = "".join("<tr>" + "".join(f"<td>{html.escape(str(row[column]))}</td>" for column in columns) + "</tr>" for row in rows)
    destination.write_text(f"""<!doctype html><html><head><meta charset='utf-8'><title>FlowPilot vs AutoTuner</title><style>body{{font:14px system-ui;margin:36px;color:#172033}}.card{{background:#f4f7fb;padding:18px;border-radius:12px;margin-bottom:20px}}table{{border-collapse:collapse;width:100%}}th,td{{padding:10px;border-bottom:1px solid #dbe2ea;text-align:left}}th{{background:#f8fafc}}code{{color:#6246ea}}</style></head><body><h1>Default ORFS vs FlowPilot vs OpenROAD AutoTuner</h1><div class='card'>Design: <b>{html.escape(flowpilot_result.baseline.design)}</b> · Platform: <b>{html.escape(flowpilot_result.baseline.platform)}</b><br>FlowPilot budget: {len(flowpilot_result.experiments)} · AutoTuner budget: {autotuner_result.budget} · AutoTuner algorithm: {html.escape(autotuner_result.algorithm)} · Seed: {autotuner_result.seed}<br><small>Method-specific scalar scores are not compared because they encode different objective functions. The table compares canonical physical results. Power comparisons require identical OpenSTA activity assumptions.</small></div><table><thead><tr>{''.join(f'<th>{html.escape(column)}</th>' for column in columns)}</tr></thead><tbody>{body}</tbody></table></body></html>""", encoding="utf-8")
    return destination, csv_path
