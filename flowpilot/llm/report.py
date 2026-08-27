from __future__ import annotations

import html
import json
from pathlib import Path

from flowpilot.experiments.models import Experiment
from flowpilot.llm.advisor import Advice


def advice_text_report(exp: Experiment, advice: Advice) -> str:
    lines = [
        f"Design: {exp.design}", f"Run: {exp.run_id}",
        f"Advisor: {advice.provider}/{advice.model}", f"Validation: {advice.status}",
        "", "Explanation", "-----------", advice.explanation,
        "", "Validated experiment proposals", "------------------------------",
    ]
    if advice.recommendations:
        lines.extend(f"{item.parameter}={item.value} -- {item.reason}" for item in advice.recommendations)
    else:
        lines.append("None")
    if advice.rejected:
        lines.extend(["", "Rejected model output", "---------------------"])
        lines.extend(f"{item.reason}: {json.dumps(item.recommendation, sort_keys=True)}" for item in advice.rejected)
    lines.extend(["", "ADVISORY ONLY: no experiment was executed and no design or flow source was changed by this advice."])
    return "\n".join(lines)


def write_advice_json(advice: Advice, destination: str | Path) -> Path:
    destination = Path(destination); destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(advice.as_dict(), indent=2), encoding="utf-8")
    return destination


def write_advice_html(exp: Experiment, advice: Advice, destination: str | Path) -> Path:
    destination = Path(destination); destination.parent.mkdir(parents=True, exist_ok=True)
    accepted = "".join(
        f"<tr><td><code>{html.escape(item.parameter)}</code></td><td>{html.escape(str(item.value))}</td><td>{html.escape(item.reason)}</td></tr>"
        for item in advice.recommendations
    ) or "<tr><td colspan='3'>No recommendation passed deterministic validation.</td></tr>"
    rejected = "".join(
        f"<li><b>{html.escape(item.reason)}</b><pre>{html.escape(json.dumps(item.recommendation, indent=2, sort_keys=True))}</pre></li>"
        for item in advice.rejected
    ) or "<li>None</li>"
    destination.write_text(f"""<!doctype html><html><head><meta charset='utf-8'><title>FlowPilot advisor {html.escape(exp.run_id)}</title><style>body{{font:15px system-ui;max-width:1000px;margin:36px auto;color:#172033}}.summary{{display:flex;gap:14px;flex-wrap:wrap}}.card{{background:#f4f7fb;padding:16px;border-radius:12px;min-width:150px}}.warning{{border-left:5px solid #dc2626;background:#fef2f2;padding:14px;margin:22px 0}}table{{border-collapse:collapse;width:100%}}th,td{{padding:9px;border-bottom:1px solid #dbe2ea;text-align:left}}code{{color:#6246ea}}pre{{white-space:pre-wrap;background:#f8fafc;padding:10px}}</style></head><body><h1>Optional LLM advisor</h1><div class='summary'><div class='card'><b>Design</b><br>{html.escape(exp.design)}</div><div class='card'><b>Run</b><br>{html.escape(exp.run_id)}</div><div class='card'><b>Provider/model</b><br>{html.escape(advice.provider)} / {html.escape(advice.model)}</div><div class='card'><b>Validation</b><br>{html.escape(advice.status)}</div></div><div class='warning'><b>Advisory only.</b> FlowPilot did not execute these proposals, alter RTL/Tcl, or use this text as a source of measured QoR.</div><h2>Explanation</h2><p>{html.escape(advice.explanation)}</p><h2>Deterministically validated proposals</h2><table><thead><tr><th>Parameter</th><th>Value</th><th>Model reason</th></tr></thead><tbody>{accepted}</tbody></table><details><summary>Rejected model output ({len(advice.rejected)})</summary><ul>{rejected}</ul></details><p><small>Advice ID: {html.escape(advice.advice_id)} · Created: {html.escape(advice.created_at)}</small></p></body></html>""", encoding="utf-8")
    return destination
