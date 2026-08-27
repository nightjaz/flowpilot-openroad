from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import asdict
from pathlib import Path
from typing import Any

from flowpilot.experiments.models import Artifact, Experiment, Metrics, RunStatus

SCHEMA = """
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS designs (id INTEGER PRIMARY KEY, name TEXT NOT NULL, platform TEXT NOT NULL, UNIQUE(name, platform));
CREATE TABLE IF NOT EXISTS experiments (run_id TEXT PRIMARY KEY, design_id INTEGER NOT NULL REFERENCES designs(id), fingerprint TEXT UNIQUE NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL, completed_at TEXT, exit_code INTEGER, failed_stage TEXT, error TEXT, provenance_json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS parameters (run_id TEXT REFERENCES experiments(run_id) ON DELETE CASCADE, name TEXT, value_json TEXT NOT NULL, PRIMARY KEY(run_id,name));
CREATE TABLE IF NOT EXISTS metrics (run_id TEXT REFERENCES experiments(run_id) ON DELETE CASCADE, name TEXT, value_json TEXT NOT NULL, PRIMARY KEY(run_id,name));
CREATE TABLE IF NOT EXISTS diagnostics (run_id TEXT REFERENCES experiments(run_id) ON DELETE CASCADE, ordinal INTEGER, value_json TEXT NOT NULL, PRIMARY KEY(run_id,ordinal));
CREATE TABLE IF NOT EXISTS artifacts (run_id TEXT REFERENCES experiments(run_id) ON DELETE CASCADE, kind TEXT, path TEXT, sha256 TEXT, PRIMARY KEY(run_id,path));
CREATE TABLE IF NOT EXISTS optimization_sessions (session_id TEXT PRIMARY KEY, design TEXT NOT NULL, platform TEXT NOT NULL, objective TEXT NOT NULL, budget INTEGER NOT NULL, status TEXT NOT NULL, baseline_run_id TEXT, best_run_id TEXT, created_at TEXT NOT NULL, completed_at TEXT);
CREATE TABLE IF NOT EXISTS optimization_decisions (session_id TEXT REFERENCES optimization_sessions(session_id) ON DELETE CASCADE, ordinal INTEGER NOT NULL, run_id TEXT NOT NULL, parent_run_id TEXT, requested_json TEXT NOT NULL, effective_json TEXT NOT NULL, diagnosis TEXT NOT NULL, score REAL NOT NULL, decision TEXT NOT NULL, reason TEXT NOT NULL, PRIMARY KEY(session_id,ordinal));
CREATE TABLE IF NOT EXISTS advisor_outputs (advice_id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES experiments(run_id) ON DELETE CASCADE, provider TEXT NOT NULL, model TEXT NOT NULL, status TEXT NOT NULL, request_json TEXT NOT NULL, response_json TEXT NOT NULL, created_at TEXT NOT NULL);
"""

def fingerprint(design: str, platform: str, parameters: dict[str, Any], tool_version: str | None,
                source_hash: str | None = None) -> str:
    data = {"design": design, "platform": platform, "parameters": parameters, "tool_version": tool_version}
    if source_hash is not None: data["source_hash"] = source_hash
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()

class ExperimentStore:
    def __init__(self, path: str | Path = ".flowpilot/experiments.db"):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(self.path)
        self.connection.row_factory = sqlite3.Row
        self.connection.executescript(SCHEMA)

    def close(self): self.connection.close()
    def __enter__(self): return self
    def __exit__(self, *_): self.close()

    def save(self, exp: Experiment) -> None:
        provenance = {key: getattr(exp, key) for key in ("orfs_commit", "openroad_commit", "flowpilot_commit", "rtl_hash", "constraint_hash", "host", "effective_parameters")}
        with self.connection:
            self.connection.execute("INSERT OR IGNORE INTO designs(name,platform) VALUES (?,?)", (exp.design, exp.platform))
            design_id = self.connection.execute("SELECT id FROM designs WHERE name=? AND platform=?", (exp.design, exp.platform)).fetchone()[0]
            self.connection.execute("INSERT INTO experiments VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(run_id) DO UPDATE SET status=excluded.status,completed_at=excluded.completed_at,exit_code=excluded.exit_code,failed_stage=excluded.failed_stage,error=excluded.error,provenance_json=excluded.provenance_json", (exp.run_id, design_id, exp.fingerprint, exp.status.value, exp.created_at, exp.completed_at, exp.exit_code, exp.failed_stage, exp.error, json.dumps(provenance)))
            self.connection.execute("DELETE FROM parameters WHERE run_id=?", (exp.run_id,))
            self.connection.executemany("INSERT INTO parameters VALUES (?,?,?)", [(exp.run_id,k,json.dumps(v)) for k,v in exp.parameters.items()])
            self.connection.execute("DELETE FROM metrics WHERE run_id=?", (exp.run_id,))
            self.connection.executemany("INSERT INTO metrics VALUES (?,?,?)", [(exp.run_id,k,json.dumps(v)) for k,v in exp.metrics.as_dict().items() if v is not None])
            self.connection.execute("DELETE FROM diagnostics WHERE run_id=?", (exp.run_id,))
            self.connection.executemany("INSERT INTO diagnostics VALUES (?,?,?)", [(exp.run_id,i,json.dumps(v)) for i,v in enumerate(exp.diagnostics)])
            self.connection.execute("DELETE FROM artifacts WHERE run_id=?", (exp.run_id,))
            self.connection.executemany("INSERT INTO artifacts VALUES (?,?,?,?)", [(exp.run_id,a.kind,a.path,a.sha256) for a in exp.artifacts])

    def by_fingerprint(self, value: str) -> Experiment | None:
        row = self.connection.execute("SELECT run_id FROM experiments WHERE fingerprint=?", (value,)).fetchone()
        return self.get(row[0]) if row else None

    def get(self, run_id: str) -> Experiment | None:
        row = self.connection.execute("SELECT e.*,d.name design,d.platform FROM experiments e JOIN designs d ON d.id=e.design_id WHERE run_id=?", (run_id,)).fetchone()
        if not row: return None
        params = {r[0]: json.loads(r[1]) for r in self.connection.execute("SELECT name,value_json FROM parameters WHERE run_id=?", (run_id,))}
        metric_data = {r[0]: json.loads(r[1]) for r in self.connection.execute("SELECT name,value_json FROM metrics WHERE run_id=?", (run_id,))}
        diagnostics = [json.loads(r[0]) for r in self.connection.execute("SELECT value_json FROM diagnostics WHERE run_id=? ORDER BY ordinal", (run_id,))]
        artifacts = [Artifact(r[0],r[1],r[2]) for r in self.connection.execute("SELECT kind,path,sha256 FROM artifacts WHERE run_id=?", (run_id,))]
        p = json.loads(row["provenance_json"])
        return Experiment(run_id, row["design"], row["platform"], params, RunStatus(row["status"]), Metrics(**metric_data), diagnostics, artifacts, row["fingerprint"], **p, exit_code=row["exit_code"], failed_stage=row["failed_stage"], error=row["error"], created_at=row["created_at"], completed_at=row["completed_at"])

    def start_optimization(self, session_id: str, design: str, platform: str, objective: str, budget: int, created_at: str) -> None:
        with self.connection:
            self.connection.execute(
                "INSERT OR REPLACE INTO optimization_sessions VALUES (?,?,?,?,?,'running',NULL,NULL,?,NULL)",
                (session_id, design, platform, objective, budget, created_at),
            )

    def save_decision(self, session_id: str, decision) -> None:
        with self.connection:
            self.connection.execute(
                "INSERT OR REPLACE INTO optimization_decisions VALUES (?,?,?,?,?,?,?,?,?,?)",
                (session_id, decision.ordinal, decision.run_id, decision.parent_run_id,
                 json.dumps(decision.requested_parameters, sort_keys=True),
                 json.dumps(decision.effective_parameters, sort_keys=True), decision.diagnosis,
                 decision.score, decision.decision, decision.reason),
            )

    def finish_optimization(self, session_id: str, baseline_run_id: str, best_run_id: str, completed_at: str) -> None:
        with self.connection:
            self.connection.execute(
                "UPDATE optimization_sessions SET status='complete',baseline_run_id=?,best_run_id=?,completed_at=? WHERE session_id=?",
                (baseline_run_id, best_run_id, completed_at, session_id),
            )

    def save_advice(self, advice, request: dict[str, Any], raw_response: Any) -> None:
        response = {"raw": raw_response, "validated": advice.as_dict()}
        with self.connection:
            self.connection.execute(
                "INSERT INTO advisor_outputs VALUES (?,?,?,?,?,?,?,?)",
                (advice.advice_id, advice.run_id, advice.provider, advice.model,
                 advice.status, json.dumps(request, sort_keys=True),
                 json.dumps(response, sort_keys=True), advice.created_at),
            )

    def history(self, design: str | None = None) -> list[Experiment]:
        sql = "SELECT e.run_id FROM experiments e JOIN designs d ON d.id=e.design_id"
        args: tuple = ()
        if design: sql += " WHERE d.name=?"; args = (design,)
        sql += " ORDER BY e.created_at"
        return [self.get(row[0]) for row in self.connection.execute(sql,args)]
