from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest
from unittest.mock import patch

from flowpilot.diagnostics.engine import diagnose
from flowpilot.autotuner.runner import import_trials
from flowpilot.experiments.models import Experiment, Metrics, RunStatus
from flowpilot.experiments.store import ExperimentStore, fingerprint
from flowpilot.openroad.config import validate_parameters
from flowpilot.optimization.objective import score
from flowpilot.optimization.pareto import dominates, frontier
from flowpilot.optimization.controller import OptimizationResult, optimize
from flowpilot.optimization.benchmark import run_benchmark
from flowpilot.parsers import parse_metrics
from flowpilot.parsers.effective import parameter_effect, parse_effective_parameters
from flowpilot.parsers.physical import parse_physical
from flowpilot.parsers.power import parse_power
from flowpilot.parsers.runtime import parse_runtime
from flowpilot.parsers.timing import parse_timing
from flowpilot.reports.html import text_report, write_benchmark_csv, write_benchmark_html
from flowpilot.analysis.timing_graph import parse_sta_paths, TimingAnalysis
from flowpilot.llm.advisor import (OpenAIResponsesProvider, advise,
                                   build_advisor_context,
                                   validate_advisor_response)
from flowpilot.project import load_project, stage_project, write_project

REPORT = """worst negative slack -1.25e-01
total negative slack -4.7
setup violations 37
hold violations 0
critical path delay 3.92
standard cell area 12345.5
core area 20000
utilization 61.2%
total wirelength 98234
routing overflow 8.0%
DRC violations 0
elapsed 231.5
CPU time 420.0
peak memory 812.5
Placement: 42.0 s
Routing: 75.0 s
"""

STA_REPORT = """Startpoint: launch_reg (rising edge-triggered flip-flop)
Endpoint: capture_reg (rising edge-triggered flip-flop)
Path Group: core_clock
Path Type: max
Fanout Cap Slew Delay Time Description
  0.01 0.00 0.07 ^ launch_reg/CK (DFF_X1)
4 11.60 0.03 0.11 0.18 ^ launch_reg/Q (DFF_X1)
  0.03 0.00 0.18 ^ logic1/A (INV_X2)
8 7.40 0.01 0.02 0.20 v logic1/ZN (INV_X2)
  0.01 0.00 0.20 v capture_reg/D (DFF_X1)
  0.20 data arrival time
  0.10 data required time
 -0.10 slack (VIOLATED)

Startpoint: launch_reg (rising edge-triggered flip-flop)
Endpoint: capture_reg (rising edge-triggered flip-flop)
Path Group: core_clock
Path Type: max
Fanout Cap Slew Delay Time Description
4 11.60 0.03 0.11 0.18 ^ launch_reg/Q (DFF_X1)
  0.03 0.00 0.18 ^ logic1/A (INV_X2)
8 7.40 0.01 0.02 0.20 v logic1/ZN (INV_X2)
  0.01 0.00 0.20 v capture_reg/D (DFF_X1)
  0.20 data arrival time
  0.10 data required time
 -0.10 slack (VIOLATED)
"""

def make_exp(run_id="run", **metrics):
    return Experiment(run_id, "gcd", "nangate45", {}, RunStatus.SUCCESS, Metrics(**metrics), fingerprint=run_id)

class FlowPilotTests(unittest.TestCase):
    def test_user_project_create_load_and_stage(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            rtl = root / "counter.v"
            rtl.write_text("module counter(input clk); endmodule\n")
            project_file = write_project(root / "flowpilot.toml", name="counter",
                                         top_module="counter", platform="nangate45",
                                         rtl=[rtl], clock_port="clk", clock_period_ns=10)
            project = load_project(project_file)
            self.assertEqual((project.name, project.top_module, project.clock_period_ns),
                             ("counter", "counter", 10))
            run_root = root / "run"
            config = stage_project(project, run_root, docker=True)
            text = config.read_text()
            self.assertIn("export VERILOG_FILES = /work/input/counter.v", text)
            self.assertIn("export SDC_FILE = /work/input/constraint.sdc", text)
            self.assertIn("create_clock -name clk -period 10", (run_root / "input" / "constraint.sdc").read_text())
            self.assertIn("set_output_delay 0", (run_root / "input" / "constraint.sdc").read_text())

    def test_user_project_hash_changes_with_rtl(self):
        project = load_project(Path(__file__).parents[1] / "examples" / "counter" / "flowpilot.toml")
        first = project.content_hashes()
        self.assertEqual(len(first[0]), 64)
        self.assertEqual(project.die_area, (0, 0, 50, 50))
        with TemporaryDirectory() as directory:
            root = Path(directory); rtl = root / "counter.v"
            rtl.write_text(project.rtl[0].read_text() + "// changed\n")
            file = write_project(root / "flowpilot.toml", name="counter", top_module="counter",
                                 platform="nangate45", rtl=[rtl], clock_port="clk", clock_period_ns=10)
            self.assertNotEqual(first[0], load_project(file).content_hashes()[0])

    def test_openai_advisor_uses_strict_responses_schema(self):
        captured = {}
        class Response:
            def __enter__(self): return self
            def __exit__(self, *_): pass
            def read(self):
                return json.dumps({"output": [{"content": [{"type": "output_text", "text":
                    '{"explanation":"Measured result.","recommended_experiments":[]}'}]}]}).encode()
        def fake_urlopen(request, timeout):
            captured["payload"] = json.loads(request.data)
            captured["timeout"] = timeout
            return Response()
        provider = OpenAIResponsesProvider("explicit-test-model", api_key="test-key", timeout=7)
        with patch("urllib.request.urlopen", fake_urlopen):
            result = provider.complete({"measured": True}, {"type": "object"})
        self.assertEqual(result["explanation"], "Measured result.")
        self.assertFalse(captured["payload"]["store"])
        output_format = captured["payload"]["text"]["format"]
        self.assertEqual((output_format["type"], output_format["strict"]), ("json_schema", True))
        self.assertEqual(captured["timeout"], 7)

    def test_llm_advisor_accepts_only_validated_bounded_proposals(self):
        run = make_exp("advised", wns=-.1, tns=-2, congestion=0, utilization=.5, drc_count=0)
        raw = {"explanation": "Measured timing is negative; test bounded placement-stage changes.",
               "recommended_experiments": [
                   {"parameter": "SETUP_SLACK_MARGIN", "value": .2, "reason": "bounded setup repair test"},
                   {"parameter": "SHELL_COMMAND", "value": 1, "reason": "must be rejected"},
                   {"parameter": "PLACE_DENSITY_LB_ADDON", "value": 9, "reason": "out of range"},
                   {"parameter": "GPL_TIMING_DRIVEN", "value": "yes", "reason": "wrong strict type"},
               ]}
        advice_result = validate_advisor_response(raw, run, provider="fake", model="test")
        self.assertEqual([(item.parameter, item.value) for item in advice_result.recommendations],
                         [("SETUP_SLACK_MARGIN", .2)])
        self.assertEqual(len(advice_result.rejected), 3)
        self.assertTrue(advice_result.advisory_only)

    def test_llm_advisor_provider_context_and_audit(self):
        run = make_exp("advised", wns=-.1, tns=-2, congestion=0, utilization=.5, drc_count=0)
        class FakeProvider:
            name, model = "fake", "test"
            def complete(self, context, schema):
                self.context, self.schema = context, schema
                return {"explanation": "The canonical metrics show negative setup timing.",
                        "recommended_experiments": []}
        provider = FakeProvider()
        result, context, raw = advise(run, [], provider)
        self.assertNotIn("artifacts", context["current_experiment"])
        self.assertIn("SETUP_SLACK_MARGIN", context["allowed_parameters"])
        with TemporaryDirectory() as directory:
            database = Path(directory) / "advisor.db"
            with ExperimentStore(database) as store:
                store.save(run); store.save_advice(result, context, raw)
                row = store.connection.execute("SELECT status,provider,model FROM advisor_outputs").fetchone()
                self.assertEqual(tuple(row), ("accepted", "fake", "test"))

    def test_sta_path_graph_parser_deduplicates_and_scopes_data_path(self):
        paths = parse_sta_paths(STA_REPORT)
        self.assertEqual(len(paths), 1)
        self.assertEqual((paths[0].startpoint, paths[0].endpoint, paths[0].slack),
                         ("launch_reg", "capture_reg", -.1))
        self.assertEqual(paths[0].cells, ["launch_reg", "logic1", "capture_reg"])
        self.assertEqual(paths[0].depth, 1)
        analysis = TimingAnalysis(paths, ["fixture.rpt"], "max")
        self.assertEqual(analysis.high_fanout()[0], ("logic1", 8))
        self.assertEqual(analysis.repeated_cells()[0][1], 1)
        graph = analysis.graph()
        self.assertEqual((len(graph["nodes"]), len(graph["edges"])), (4, 3))
        self.assertEqual(graph["edges"][0]["worst_slack"], -.1)

    def test_timing_parser_scientific_and_missing(self):
        parsed = parse_timing(REPORT)
        self.assertAlmostEqual(parsed.wns, -.125); self.assertAlmostEqual(parsed.tns, -4.7)
        self.assertEqual(parsed.setup_violations, 37); self.assertIsNone(parse_timing("malformed").wns)

    def test_explicit_sta_timing_beats_repair_command_text(self):
        text = """tns max 0.00
wns max 0.00
setup violation count 0
hold violation count 0
repair_timing -repair_tns 100
Repair setup and hold violations...
[INFO RSZ-0098] No setup violations found
"""
        parsed = parse_timing(text)
        self.assertEqual((parsed.wns, parsed.tns, parsed.setup_violations,
                          parsed.hold_violations), (0, 0, 0, 0))

    def test_physical_and_runtime_parsers(self):
        physical, runtime = parse_physical(REPORT), parse_runtime(REPORT)
        self.assertAlmostEqual(physical.standard_cell_area, 12345.5)
        self.assertAlmostEqual(physical.utilization, .612); self.assertAlmostEqual(physical.congestion, .08)
        self.assertEqual(physical.drc_count, 0); self.assertAlmostEqual(runtime.runtime_sec, 231.5)
        self.assertEqual(runtime.stage_runtimes["placement"], 42)

    def test_power_parser_breakdown_json_precedence_and_units(self):
        report = """finish report_power
Group Internal Switching Leakage Total Power (Watts)
Total 8.32e-06 1.80e-06 1.39e-06 1.15e-05 100.0%
Total power: 99 mW
"finish__power__internal__total": 8.31979e-06,
"finish__power__switching__total": 1.79975e-06,
"finish__power__leakage__total": 1.38841e-06,
"finish__power__total": 1.1508e-05
"""
        power = parse_power(report)
        self.assertEqual((power.internal_power_w, power.switching_power_w,
                          power.leakage_power_w, power.total_power_w),
                         (8.31979e-06, 1.79975e-06, 1.38841e-06, 1.1508e-05))
        self.assertEqual(parse_power("Total power: 6.41e-03 W").total_power_w, .00641)
        self.assertEqual(parse_metrics([report]).total_power_w, 1.1508e-05)
        exp = make_exp(total_power_w=1.1508e-05, internal_power_w=8.31979e-06,
                       switching_power_w=1.79975e-06, leakage_power_w=1.38841e-06)
        rendered = text_report(exp)
        self.assertIn("Total: 11.51 µW", rendered)
        self.assertIn("OpenSTA report_power", rendered)

    def test_real_orfs_counter_power_fixture(self):
        text = (Path(__file__).parent / "fixtures" / "orfs_counter_power_real_excerpt.rpt").read_text()
        power = parse_power(text)
        self.assertEqual((power.internal_power_w, power.switching_power_w,
                          power.leakage_power_w, power.total_power_w),
                         (8.32e-06, 1.80e-06, 1.39e-06, 1.15e-05))

    def test_final_routing_congestion_overrides_weighted_cost(self):
        text = """Routability final weighted congestion: 0.8058
Final congestion report:
Layer Resource Demand Usage (%) Max H / Max V / Total Congestion
Total 309040 94036 30.43% 0 / 0 / 0
"""
        self.assertEqual(parse_physical(text).congestion, 0)

    def test_canonical_parser(self):
        metrics = parse_metrics([REPORT])
        self.assertAlmostEqual(metrics.wns, -.125); self.assertEqual(metrics.wirelength, 98234)
        self.assertEqual(metrics.peak_memory_mb, 812.5)

    def test_real_orfs_gcd_fixture(self):
        text = (Path(__file__).parent / "fixtures" / "orfs_gcd_nangate45_real_excerpt.log").read_text()
        metrics = parse_metrics([text])
        self.assertEqual((metrics.wns, metrics.tns, metrics.setup_violations), (-.168, -7.5, 51))
        self.assertEqual((metrics.standard_cell_area, metrics.core_area), (937, 1076.768))
        self.assertEqual((metrics.wirelength, metrics.congestion, metrics.drc_count), (5842, 0, 0))
        self.assertEqual((metrics.runtime_sec, metrics.peak_memory_mb), (71, 1223))

    def test_parameter_validation(self):
        self.assertEqual(validate_parameters({"PLACE_DENSITY": "0.60"}), {"PLACE_DENSITY": .6})
        with self.assertRaises(ValueError): validate_parameters({"PLACE_DENSITY": .99})
        with self.assertRaises(ValueError): validate_parameters({"PLACE_DENSITY_LB_ADDON": "nan"})
        with self.assertRaises(ValueError): validate_parameters({"ARBITRARY_TCL": "danger"})

    def test_effective_parameter_detection(self):
        text = "Placement density is 0.828, computed from PLACE_DENSITY_LB_ADDON 0.3 and lower bound 0.528"
        effective = parse_effective_parameters(text)
        self.assertEqual(effective, {"PLACE_DENSITY": .828, "PLACE_DENSITY_LB_ADDON": .3})
        self.assertIn("ORFS applied=0.828", parameter_effect({"PLACE_DENSITY": .6}, effective)[0])

    def test_store_round_trip(self):
        with TemporaryDirectory() as directory:
            run = make_exp(wns=-.1, tns=-2, drc_count=0); run.parameters = {"PLACE_DENSITY": .6}
            run.diagnostics = [{"type": "TIMING_DOMINATED"}]
            with ExperimentStore(Path(directory) / "db.sqlite") as store:
                store.save(run); loaded = store.get("run")
                self.assertEqual(loaded.metrics.wns, -.1); self.assertEqual(loaded.parameters["PLACE_DENSITY"], .6)
                self.assertEqual(store.by_fingerprint("run").run_id, "run")
        self.assertEqual(fingerprint("gcd","nangate45",{"x":1},"sha"), fingerprint("gcd","nangate45",{"x":1},"sha"))

    def test_power_objective_and_pareto(self):
        base = make_exp("base", wns=-.1, total_power_w=.010,
                        standard_cell_area=100, congestion=0, runtime_sec=10, drc_count=0)
        lower = make_exp("lower", wns=-.1, total_power_w=.006,
                         standard_cell_area=100, congestion=0, runtime_sec=10, drc_count=0)
        self.assertGreater(score(lower, base, "power"), score(base, base, "power"))
        self.assertTrue(dominates(lower, base))
        self.assertEqual(frontier([base, lower]), [lower])
        missing = make_exp("missing", wns=-.1, standard_cell_area=100,
                           congestion=0, runtime_sec=10, drc_count=0)
        self.assertEqual(score(missing, base, "power"), float("-inf"))

    def test_diagnosis(self):
        result = diagnose(make_exp(wns=-.2, tns=-3, congestion=.16, utilization=.77, drc_count=0))
        self.assertEqual(result.type, "CONGESTION_LIMITED_TIMING"); self.assertIn("PLACE_DENSITY_LB_ADDON", result.candidate_knobs)

    def test_objective_and_pareto(self):
        base = make_exp("base", wns=-.2, standard_cell_area=100, congestion=.10, runtime_sec=10, drc_count=0)
        timing = make_exp("timing", wns=.01, standard_cell_area=120, congestion=.11, runtime_sec=10, drc_count=0)
        area = make_exp("area", wns=-.05, standard_cell_area=80, congestion=.08, runtime_sec=10, drc_count=0)
        bad = make_exp("bad", wns=.5, standard_cell_area=50, congestion=.01, runtime_sec=5, drc_count=2)
        self.assertGreater(score(timing, base), score(base, base)); self.assertEqual(score(bad, base), float("-inf"))
        self.assertFalse(dominates(timing, area)); self.assertFalse(dominates(area, timing))
        self.assertEqual({e.run_id for e in frontier([base,timing,area,bad])}, {"timing", "area"})

    def test_optimizer_runs_bounded_families_and_records_decisions(self):
        with TemporaryDirectory() as directory:
            counter = {"value": 0}
            def fake_runner(design, platform, parameters, **_options):
                counter["value"] += 1
                addon = float(parameters.get("PLACE_DENSITY_LB_ADDON", 0))
                exp = make_exp(f"run{counter['value']}", wns=-.2 + addon * .1,
                               tns=-4 + addon, standard_cell_area=100 + addon,
                               congestion=0, runtime_sec=10, drc_count=0)
                exp.parameters = parameters
                exp.diagnostics = [{"type": "TIMING_DOMINATED"}]
                return exp
            database = Path(directory) / "optimizer.db"
            result = optimize("gcd", objective="timing", budget=4, runner=fake_runner, database=database)
            self.assertEqual(len(result.experiments), 4)
            self.assertEqual(result.best.parameters["PLACE_DENSITY_LB_ADDON"], .3)
            self.assertEqual(len(result.decisions), 3)
            with ExperimentStore(database) as store:
                session = store.connection.execute("SELECT status,best_run_id FROM optimization_sessions").fetchone()
                self.assertEqual(tuple(session), ("complete", result.best.run_id))

    def test_optimizer_stops_after_failed_baseline(self):
        with TemporaryDirectory() as directory:
            calls = []
            def failed_runner(design, platform, parameters, **_options):
                calls.append(parameters)
                exp = make_exp("failed", drc_count=None)
                exp.status = RunStatus.FAILED
                return exp
            result = optimize("broken", budget=4, runner=failed_runner,
                              database=Path(directory) / "failed.db")
            self.assertEqual(len(calls), 1)
            self.assertEqual(len(result.experiments), 1)

    def test_multi_design_benchmark_and_reports(self):
        def fake_optimizer(design, **options):
            base = make_exp(f"{design}_base", wns=-.2, standard_cell_area=100,
                            wirelength=1000, congestion=0, runtime_sec=10, drc_count=0)
            base.design = design
            best = make_exp(f"{design}_best", wns=-.1, standard_cell_area=90,
                            wirelength=900, congestion=0, runtime_sec=11, drc_count=0)
            best.design = design
            return OptimizationResult(f"opt_{design}", options["objective"], base, [base, best], best, [best], [])
        result = run_benchmark(["gcd", "ibex"], objective="timing", budget=2, optimizer=fake_optimizer)
        self.assertEqual(result.total_experiments, 4)
        with TemporaryDirectory() as directory:
            html = write_benchmark_html(result, Path(directory) / "benchmark.html")
            csv = write_benchmark_csv(result, Path(directory) / "benchmark.csv")
            self.assertIn("ibex", html.read_text())
            self.assertIn("wns_improvement_pct", csv.read_text())
            self.assertIn("power_improvement_pct", csv.read_text())

    def test_autotuner_metrics_import(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            ray_trial = root / "variant-AutoTunerBase-28906_00000-ray"
            physical = root / "variant-AutoTunerBase-28906_00000-or-0"
            ray_trial.mkdir(); physical.mkdir()
            (ray_trial / "params.json").write_text('{"PLACE_DENSITY_LB_ADDON": 0.2}')
            (ray_trial / "result.json").write_text('{"metric": 1.25}\n')
            (physical / "metrics.json").write_text(json.dumps({
                "finish": {"timing__setup__ws": -0.02, "timing__setup__tns": -1.1,
                           "design__instance__area": 900, "design__core__area": 1100,
                           "design__instance__utilization": 81.8,
                           "power__internal__total": .003, "power__switching__total": .002,
                           "power__leakage__total": .001, "power__total": .006},
                "detailedroute": {"route__drc_errors": 0, "route__wirelength": 5000}
            }))
            trials = import_trials(root)
            self.assertEqual(len(trials), 1)
            self.assertEqual((trials[0].score, trials[0].metrics.wns, trials[0].metrics.drc_count), (1.25, -.02, 0))
            self.assertEqual(trials[0].metrics.total_power_w, .006)

if __name__ == "__main__": unittest.main()
