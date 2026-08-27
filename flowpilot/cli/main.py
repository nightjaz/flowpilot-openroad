from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path

from flowpilot.diagnostics.engine import diagnose
from flowpilot.doctor import (PINNED_ORFS_IMAGE, doctor_text, healthy,
                              run_checks)
from flowpilot.analysis.timing_graph import analyze_timing, write_timing_json
from flowpilot.llm.advisor import (OpenAIResponsesProvider, advise,
                                   build_advisor_context,
                                   load_advisor_response,
                                   validate_advisor_response)
from flowpilot.llm.report import advice_text_report, write_advice_html, write_advice_json
from flowpilot.autotuner.runner import load_autotuner, persist_autotuner, run_autotuner
from flowpilot.experiments.store import ExperimentStore
from flowpilot.openroad.config import PARAMETERS
from flowpilot.openroad.runner import run_flow
from flowpilot.optimization.controller import optimize, sweep
from flowpilot.optimization.benchmark import run_benchmark
from flowpilot.parsers import parse_metrics
from flowpilot.parsers.effective import parse_effective_parameters
from flowpilot.project import load_project, write_project
from flowpilot.reports.html import (text_report, write_benchmark_csv,
                                    write_benchmark_html, write_html,
                                    write_method_comparison, write_optimization_html,
                                    timing_text_report, write_timing_html)

def _params(values: list[str]) -> dict[str, object]:
    result = {}
    for item in values:
        if "=" not in item: raise argparse.ArgumentTypeError(f"parameter must be NAME=VALUE: {item}")
        name, value = item.split("=", 1); result[name] = value
    return result

def _values(text: str) -> list[float]:
    if ":" not in text: return [float(value) for value in text.split(",")]
    start, stop, step = map(float, text.split(":")); values=[]; current=start
    while current <= stop + step/1000: values.append(round(current, 10)); current += step
    return values

def _common(parser, *, allow_project=True, runner_image=True):
    parser.add_argument("design", nargs="?" if allow_project else None)
    if allow_project: parser.add_argument("--project", help="flowpilot.toml for a user RTL design")
    parser.add_argument("--platform", default="nangate45")
    parser.add_argument("--orfs"); parser.add_argument("--db", default=".flowpilot/experiments.db")
    parser.add_argument("--backend", choices=("auto", "docker", "native"), default="auto")
    if runner_image: parser.add_argument("--orfs-image", default=PINNED_ORFS_IMAGE)
    parser.add_argument("--timeout", type=float, default=7200); parser.add_argument("-p", "--parameter", action="append", default=[], metavar="NAME=VALUE")

def build_parser():
    parser = argparse.ArgumentParser(prog="flowpilot", description="Explainable OpenROAD flow optimization")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("run", "baseline"): _common(sub.add_parser(name, help="run one ORFS experiment"))
    p = sub.add_parser("sweep", help="deterministic one-parameter sweep"); _common(p); p.add_argument("--param", required=True); p.add_argument("--values", "--range", dest="values", required=True)
    p = sub.add_parser("optimize", help="diagnosis-driven bounded search"); _common(p); p.add_argument("--objective", choices=("balanced","timing","power","area"), default="balanced"); p.add_argument("--budget", type=int, default=8); p.add_argument("--html", help="optimization report path")
    p = sub.add_parser("benchmark", help="optimize multiple designs with the same budget")
    p.add_argument("designs", nargs="+"); p.add_argument("--platform", default="nangate45")
    p.add_argument("--orfs"); p.add_argument("--db", default=".flowpilot/experiments.db")
    p.add_argument("--backend", choices=("auto", "docker", "native"), default="auto")
    p.add_argument("--timeout", type=float, default=7200); p.add_argument("-p", "--parameter", action="append", default=[], metavar="NAME=VALUE")
    p.add_argument("--objective", choices=("balanced", "timing", "power", "area"), default="balanced")
    p.add_argument("--budget", type=int, default=4, help="maximum runs per design")
    p.add_argument("--html", help="aggregate HTML path"); p.add_argument("--csv", help="aggregate CSV path")
    p = sub.add_parser("autotuner-compare", help="controlled FlowPilot vs OpenROAD AutoTuner comparison")
    _common(p, allow_project=False, runner_image=False); p.add_argument("--config", required=True); p.add_argument("--budget", type=int, default=4)
    p.add_argument("--algorithm", choices=("random", "hyperopt", "ax", "optuna", "pbt"), default="random")
    p.add_argument("--seed", type=int, default=42); p.add_argument("--jobs", type=int, default=1)
    p.add_argument("--openroad-threads", type=int, default=8); p.add_argument("--image", default="flowpilot/autotuner:orfs-6b279")
    p.add_argument("--reuse-experiment", help="import an existing completed AutoTuner experiment name")
    p.add_argument("--html", default="reports/autotuner_comparison.html")
    p = sub.add_parser("report"); p.add_argument("run_id"); p.add_argument("--db", default=".flowpilot/experiments.db"); p.add_argument("--html")
    p = sub.add_parser("timing-analysis", help="analyze critical paths from OpenROAD STA reports")
    p.add_argument("run_id"); p.add_argument("--db", default=".flowpilot/experiments.db")
    p.add_argument("--orfs", help="ORFS root, used to locate the run's final timing report")
    p.add_argument("--report-file", action="append", default=[], help="explicit STA report path (repeatable)")
    p.add_argument("--path-type", choices=("max", "min"), default="max")
    p.add_argument("--top", type=int, default=10); p.add_argument("--html"); p.add_argument("--json")
    p = sub.add_parser("advise", help="optional validated LLM explanation and experiment proposals")
    p.add_argument("run_id"); p.add_argument("--db", default=".flowpilot/experiments.db")
    p.add_argument("--provider", choices=("openai", "file"), default="openai")
    p.add_argument("--model", help="explicit model name (or set FLOWPILOT_LLM_MODEL)")
    p.add_argument("--response-file", help="offline JSON response to validate with --provider file")
    p.add_argument("--recent", type=int, default=5); p.add_argument("--timeout", type=float, default=60)
    p.add_argument("--html"); p.add_argument("--json")
    p = sub.add_parser("doctor", help="check whether this machine is ready to run FlowPilot")
    p.add_argument("--orfs"); p.add_argument("--image", default=PINNED_ORFS_IMAGE)
    p = sub.add_parser("demo", help="run the small built-in ORFS gcd demonstration")
    p.add_argument("--orfs"); p.add_argument("--db", default=".flowpilot/experiments.db")
    p.add_argument("--backend", choices=("auto", "docker", "native"), default="docker")
    p.add_argument("--image", default=PINNED_ORFS_IMAGE); p.add_argument("--timeout", type=float, default=1800)
    p.add_argument("--html", default=".flowpilot/reports/demo_gcd.html")
    p = sub.add_parser("init-design", help="create flowpilot.toml for a user RTL design")
    p.add_argument("--name", required=True); p.add_argument("--rtl", action="append", required=True)
    p.add_argument("--top", required=True); p.add_argument("--clock-port", required=True)
    p.add_argument("--clock-period", type=float, required=True); p.add_argument("--platform", default="nangate45")
    p.add_argument("--sdc"); p.add_argument("--output", default="flowpilot.toml"); p.add_argument("--force", action="store_true")
    p = sub.add_parser("reparse", help="re-read artifacts for an existing run"); p.add_argument("run_id"); p.add_argument("--db", default=".flowpilot/experiments.db")
    p = sub.add_parser("history"); p.add_argument("design", nargs="?"); p.add_argument("--db", default=".flowpilot/experiments.db")
    p = sub.add_parser("compare"); p.add_argument("run_ids", nargs="+"); p.add_argument("--db", default=".flowpilot/experiments.db")
    sub.add_parser("knobs", help="show supported safe parameters")
    return parser

def _options(args):
    options = {"orfs_dir": args.orfs, "database": args.db, "timeout": args.timeout, "backend": args.backend}
    if hasattr(args, "project"): options["project"] = args.project
    if hasattr(args, "orfs_image"): options["image"] = args.orfs_image
    return options

def _target(args):
    if getattr(args, "project", None):
        project = load_project(args.project)
        if args.design and args.design != project.name:
            raise ValueError(f"design {args.design!r} does not match project name {project.name!r}")
        return project.name, project.platform
    if not args.design: raise ValueError("design is required unless --project is provided")
    return args.design, args.platform

def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        if args.command == "doctor":
            checks = run_checks(args.orfs, args.image); print(doctor_text(checks))
            return 0 if healthy(checks) else 2
        if args.command == "init-design":
            result = write_project(args.output, name=args.name, top_module=args.top,
                                   platform=args.platform, rtl=args.rtl,
                                   clock_port=args.clock_port, clock_period_ns=args.clock_period,
                                   sdc=args.sdc, force=args.force)
            print(f"Created: {result}\nNext: flowpilot baseline --project {result.name} --orfs <ORFS_ROOT>")
            return 0
        if args.command == "demo":
            checks = run_checks(args.orfs, args.image)
            if not healthy(checks):
                print(doctor_text(checks)); return 2
            exp = run_flow("gcd", "nangate45", {}, orfs_dir=args.orfs,
                           database=args.db, timeout=args.timeout, backend=args.backend,
                           image=args.image)
            print(text_report(exp)); print(f"HTML: {write_html(exp, args.html)}")
            return 0 if exp.status.value == "success" else 2
        if args.command == "knobs":
            for spec in PARAMETERS.values(): print(f"{spec.name:40} {spec.stage:10} [{spec.minimum},{spec.maximum}] {spec.purpose}")
            return 0
        if args.command in {"run", "baseline"}:
            design, platform = _target(args)
            exp = run_flow(design, platform, _params(args.parameter), **_options(args)); print(text_report(exp)); return 0 if exp.status.value == "success" else 2
        if args.command == "sweep":
            design, platform = _target(args)
            runs = sweep(design, args.param, _values(args.values), platform=platform, base_parameters=_params(args.parameter), **_options(args))
            for exp in runs: print(f"{exp.run_id}\t{exp.status.value}\tWNS={exp.metrics.wns}\tcongestion={exp.metrics.congestion}")
            return 0
        if args.command == "optimize":
            design, platform = _target(args)
            result = optimize(design, platform=platform, parameters=_params(args.parameter), objective=args.objective, budget=args.budget, **_options(args))
            for decision in result.decisions:
                print(f"{decision.ordinal:02d} {decision.decision:6} {decision.run_id} -- {decision.reason}")
            report = args.html or f".flowpilot/reports/{result.session_id}.html"
            write_optimization_html(result, report)
            print(f"Baseline: {result.baseline.run_id}\nBest: {result.best.run_id}\nExperiments: {len(result.experiments)}\nPareto: {', '.join(e.run_id for e in result.pareto)}\nHTML: {report}")
            return 0
        if args.command == "benchmark":
            result = run_benchmark(args.designs, platform=args.platform, parameters=_params(args.parameter),
                                   objective=args.objective, budget=args.budget, **_options(args))
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            report = Path(args.html or f"reports/benchmark_{args.platform}_{stamp}.html")
            csv_path = Path(args.csv or report.with_suffix(".csv"))
            write_benchmark_html(result, report); write_benchmark_csv(result, csv_path)
            for optimization in result.results:
                detail = report.with_name(f"{report.stem}_{optimization.baseline.design}.html")
                write_optimization_html(optimization, detail)
                print(f"{optimization.baseline.design:16} baseline={optimization.baseline.metrics.wns} best={optimization.best.metrics.wns} runs={len(optimization.experiments)} failures={sum(e.status.value != 'success' for e in optimization.experiments)}")
            print(f"HTML: {report}\nCSV: {csv_path}")
            return 0
        if args.command == "autotuner-compare":
            flow_result = optimize(args.design, platform=args.platform, parameters=_params(args.parameter),
                                   objective="timing", budget=args.budget, **_options(args))
            if args.reuse_experiment:
                auto_result = load_autotuner(args.reuse_experiment, design=args.design,
                                              platform_name=args.platform, orfs_dir=args.orfs,
                                              budget=args.budget, seed=args.seed,
                                              algorithm=args.algorithm, image=args.image)
            else:
                auto_result = run_autotuner(args.design, platform_name=args.platform, orfs_dir=args.orfs,
                                            config=args.config, budget=args.budget, seed=args.seed,
                                            algorithm=args.algorithm, jobs=args.jobs,
                                            openroad_threads=args.openroad_threads, image=args.image,
                                            trial_timeout_hours=args.timeout / 3600)
            imported = persist_autotuner(auto_result, args.db, orfs_commit=flow_result.baseline.orfs_commit)
            html_path, csv_path = write_method_comparison(flow_result, auto_result, args.html)
            print(f"FlowPilot best: {flow_result.best.run_id} WNS={flow_result.best.metrics.wns}")
            if auto_result.best:
                print(f"AutoTuner best: {auto_result.best.trial_id} WNS={auto_result.best.metrics.wns} score={auto_result.best.score}")
            print(f"AutoTuner trials imported: {len(imported)}/{args.budget}\nHTML: {html_path}\nCSV: {csv_path}\nLog: {auto_result.output_log}")
            return 0 if auto_result.return_code == 0 and auto_result.best else 2
        with ExperimentStore(args.db) as store:
            if args.command == "reparse":
                exp = store.get(args.run_id)
                if not exp: raise ValueError(f"run not found: {args.run_id}")
                texts = []
                for artifact in exp.artifacts:
                    try: texts.append(Path(artifact.path).read_text(encoding="utf-8", errors="replace"))
                    except OSError: pass
                stdout = next((Path(a.path) for a in exp.artifacts if Path(a.path).name == "stdout.log"), None)
                if stdout and stdout.is_file(): texts.append(stdout.read_text(encoding="utf-8", errors="replace"))
                if not texts: raise ValueError("no readable artifacts found")
                exp.metrics = parse_metrics(texts); exp.effective_parameters = parse_effective_parameters("\n".join(texts)); exp.diagnostics = [diagnose(exp).as_dict()]; store.save(exp)
                print(text_report(exp))
            elif args.command == "timing-analysis":
                exp = store.get(args.run_id)
                if not exp: raise ValueError(f"run not found: {args.run_id}")
                reports = [Path(item).expanduser() for item in args.report_file]
                reports.extend(Path(a.path) for a in exp.artifacts
                               if a.kind == "timing" and Path(a.path).suffix == ".rpt")
                if args.orfs:
                    orfs = Path(args.orfs).expanduser()
                    flow = orfs / "flow" if (orfs / "flow").is_dir() else orfs
                    report_dir = flow / "reports" / exp.platform / exp.design / exp.run_id
                    final_report = report_dir / "6_finish.rpt"
                    if final_report.is_file(): reports.append(final_report)
                reports = list(dict.fromkeys(path.resolve() for path in reports if path.is_file()))
                if not reports:
                    raise ValueError("no STA report found; pass --orfs or --report-file")
                analysis = analyze_timing(reports, args.path_type)
                if not analysis.paths:
                    raise ValueError(f"no {args.path_type} report_checks paths found in {len(reports)} report(s)")
                html_path = Path(args.html or f"reports/timing_{exp.run_id}_{args.path_type}.html")
                json_path = Path(args.json or html_path.with_suffix(".json"))
                write_timing_html(exp, analysis, html_path, args.top); write_timing_json(analysis, json_path)
                print(timing_text_report(exp, analysis, args.top))
                print(f"HTML: {html_path}\nJSON: {json_path}")
            elif args.command == "advise":
                exp = store.get(args.run_id)
                if not exp: raise ValueError(f"run not found: {args.run_id}")
                if args.recent < 0 or args.recent > 10:
                    raise ValueError("--recent must be between 0 and 10")
                recent = [item for item in store.history(exp.design) if item.run_id != exp.run_id][-args.recent:] if args.recent else []
                if args.provider == "file":
                    if not args.response_file: raise ValueError("--provider file requires --response-file")
                    context = build_advisor_context(exp, recent)
                    raw = load_advisor_response(args.response_file)
                    advice_result = validate_advisor_response(raw, exp, recent, provider="file",
                                                              model=args.model or "offline-replay")
                else:
                    if args.response_file: raise ValueError("--response-file is only valid with --provider file")
                    model = args.model or os.environ.get("FLOWPILOT_LLM_MODEL")
                    if not model: raise ValueError("pass --model or set FLOWPILOT_LLM_MODEL")
                    advice_result, context, raw = advise(exp, recent, OpenAIResponsesProvider(
                        model, timeout=args.timeout))
                store.save_advice(advice_result, context, raw)
                html_path = Path(args.html or f"reports/advice_{exp.run_id}.html")
                json_path = Path(args.json or html_path.with_suffix(".json"))
                write_advice_html(exp, advice_result, html_path); write_advice_json(advice_result, json_path)
                print(advice_text_report(exp, advice_result))
                print(f"HTML: {html_path}\nJSON: {json_path}\nAudit ID: {advice_result.advice_id}")
            elif args.command == "report":
                exp = store.get(args.run_id)
                if not exp: raise ValueError(f"run not found: {args.run_id}")
                print(text_report(exp))
                if args.html: print(f"HTML: {write_html(exp, args.html)}")
            elif args.command == "history":
                for exp in store.history(args.design): print(f"{exp.run_id}\t{exp.design}\t{exp.platform}\t{exp.status.value}\tWNS={exp.metrics.wns}")
            elif args.command == "compare":
                for run_id in args.run_ids:
                    exp = store.get(run_id)
                    if not exp: raise ValueError(f"run not found: {run_id}")
                    print(f"{run_id}: " + json.dumps(exp.metrics.as_dict(), sort_keys=True))
        return 0
    except (ValueError, OSError) as exc:
        print(f"flowpilot: error: {exc}", file=sys.stderr); return 2
