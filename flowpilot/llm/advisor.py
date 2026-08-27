from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol

from flowpilot.diagnostics.engine import diagnose
from flowpilot.experiments.models import Experiment
from flowpilot.openroad.config import PARAMETERS

MAX_RECOMMENDATIONS = 5
MAX_EXPLANATION = 4000
MAX_REASON = 500


@dataclass(slots=True)
class Recommendation:
    parameter: str
    value: Any
    reason: str


@dataclass(slots=True)
class RejectedRecommendation:
    recommendation: Any
    reason: str


@dataclass(slots=True)
class Advice:
    advice_id: str
    run_id: str
    provider: str
    model: str
    explanation: str
    recommendations: list[Recommendation] = field(default_factory=list)
    rejected: list[RejectedRecommendation] = field(default_factory=list)
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    advisory_only: bool = True

    @property
    def status(self) -> str:
        if self.recommendations and self.rejected:
            return "partial"
        if not self.rejected:
            return "accepted"
        return "rejected"

    def as_dict(self) -> dict[str, Any]:
        return asdict(self) | {"status": self.status}


class AdvisorProvider(Protocol):
    name: str
    model: str

    def complete(self, context: dict[str, Any], schema: dict[str, Any]) -> dict[str, Any]: ...


def _parameter_type(name: str) -> str:
    parser = PARAMETERS[name].parser
    if parser is bool or getattr(parser, "__name__", "") == "_bool":
        return "boolean"
    if parser is int:
        return "integer"
    return "number"


def _allowed_names(exp: Experiment) -> list[str]:
    diagnosis = exp.diagnostics[0] if exp.diagnostics else diagnose(exp).as_dict()
    return [name for name in diagnosis.get("candidate_knobs", []) if name in PARAMETERS]


def _experiment_summary(exp: Experiment) -> dict[str, Any]:
    return {
        "run_id": exp.run_id,
        "status": exp.status.value,
        "parameters": exp.parameters,
        "metrics": exp.metrics.as_dict(),
        "diagnosis": exp.diagnostics[0] if exp.diagnostics else diagnose(exp).as_dict(),
    }


def build_advisor_context(exp: Experiment, recent: list[Experiment] | None = None) -> dict[str, Any]:
    """Build a bounded context from structured records—not raw, injectable logs."""
    diagnosis = exp.diagnostics[0] if exp.diagnostics else diagnose(exp).as_dict()
    allowed = {}
    for name in _allowed_names(exp):
        spec = PARAMETERS[name]
        allowed[name] = {
            "type": _parameter_type(name), "minimum": spec.minimum,
            "maximum": spec.maximum, "stage": spec.stage, "purpose": spec.purpose,
        }
    return {
        "task": "Explain this measured OpenROAD result and suggest bounded experiments only.",
        "current_experiment": _experiment_summary(exp),
        "recent_experiments": [_experiment_summary(item) for item in (recent or [])[-10:]],
        "allowed_parameters": allowed,
        "rules": [
            "Use only measured values present in this input.",
            "Recommend only allowed_parameters and values inside their declared types and ranges.",
            "Do not produce commands, Tcl, RTL changes, or claims that an unrun experiment improves QoR.",
            "Recommendations are proposals for later deterministic validation; they are never executed automatically.",
        ],
    }


def advisor_response_schema(allowed_names: list[str]) -> dict[str, Any]:
    return {
        "type": "object", "additionalProperties": False,
        "properties": {
            "explanation": {"type": "string", "maxLength": MAX_EXPLANATION},
            "recommended_experiments": {
                "type": "array", "maxItems": MAX_RECOMMENDATIONS,
                "items": {
                    "type": "object", "additionalProperties": False,
                    "properties": {
                        "parameter": {"type": "string", "enum": allowed_names},
                        "value": {"type": ["number", "integer", "boolean"]},
                        "reason": {"type": "string", "maxLength": MAX_REASON},
                    },
                    "required": ["parameter", "value", "reason"],
                },
            },
        },
        "required": ["explanation", "recommended_experiments"],
    }


def _typed_value(name: str, value: Any) -> Any:
    expected = _parameter_type(name)
    if expected == "boolean" and not isinstance(value, bool):
        raise ValueError("value must be boolean")
    if expected == "integer" and (not isinstance(value, int) or isinstance(value, bool)):
        raise ValueError("value must be an integer")
    if expected == "number" and (not isinstance(value, (int, float)) or isinstance(value, bool)):
        raise ValueError("value must be numeric")
    return PARAMETERS[name].validate(value)


def validate_advisor_response(raw: Any, exp: Experiment,
                              recent: list[Experiment] | None = None,
                              *, provider: str = "unknown", model: str = "unknown") -> Advice:
    if not isinstance(raw, dict) or set(raw) != {"explanation", "recommended_experiments"}:
        raise ValueError("advisor response must contain exactly explanation and recommended_experiments")
    explanation = raw["explanation"]
    recommendations = raw["recommended_experiments"]
    if not isinstance(explanation, str) or not explanation.strip() or len(explanation) > MAX_EXPLANATION:
        raise ValueError(f"explanation must be a non-empty string of at most {MAX_EXPLANATION} characters")
    if not isinstance(recommendations, list) or len(recommendations) > MAX_RECOMMENDATIONS:
        raise ValueError(f"recommended_experiments must be an array of at most {MAX_RECOMMENDATIONS} items")

    allowed = set(_allowed_names(exp))
    tried = {tuple(sorted(item.parameters.items())) for item in (recent or [])}
    tried.add(tuple(sorted(exp.parameters.items())))
    accepted: list[Recommendation] = []
    rejected: list[RejectedRecommendation] = []
    seen: set[str] = set()
    for item in recommendations:
        reason = ""
        try:
            if not isinstance(item, dict) or set(item) != {"parameter", "value", "reason"}:
                raise ValueError("recommendation must contain exactly parameter, value, and reason")
            name, value, reason = item["parameter"], item["value"], item["reason"]
            if not isinstance(name, str) or name not in allowed:
                raise ValueError("parameter is not in the diagnosis-derived allowlist")
            if name in seen:
                raise ValueError("duplicate parameter recommendation")
            if not isinstance(reason, str) or not reason.strip() or len(reason) > MAX_REASON:
                raise ValueError(f"reason must be a non-empty string of at most {MAX_REASON} characters")
            value = _typed_value(name, value)
            if exp.parameters.get(name) == value:
                raise ValueError("value is unchanged from the current experiment")
            proposal = dict(exp.parameters); proposal[name] = value
            if tuple(sorted(proposal.items())) in tried:
                raise ValueError("experiment has already been tried")
            seen.add(name)
            accepted.append(Recommendation(name, value, reason.strip()))
        except (TypeError, ValueError) as exc:
            rejected.append(RejectedRecommendation(item, str(exc)))
    return Advice(f"advice_{uuid.uuid4().hex[:12]}", exp.run_id, provider, model,
                  explanation.strip(), accepted, rejected)


class OpenAIResponsesProvider:
    """Small opt-in adapter; the core project has no SDK dependency."""
    name = "openai"
    endpoint = "https://api.openai.com/v1/responses"

    def __init__(self, model: str, *, api_key: str | None = None, timeout: float = 60):
        if not model:
            raise ValueError("an explicit OpenAI model is required")
        self.model = model
        self.api_key = api_key or os.environ.get("OPENAI_API_KEY")
        self.timeout = timeout
        if not self.api_key:
            raise ValueError("OPENAI_API_KEY is required for --provider openai")

    def complete(self, context: dict[str, Any], schema: dict[str, Any]) -> dict[str, Any]:
        payload = {
            "model": self.model, "store": False,
            "input": [
                {"role": "developer", "content": [{"type": "input_text", "text":
                    "You are an advisory-only physical-design report explainer. Return only the requested schema. Never invent metrics, parameters, commands, Tcl, or RTL edits."}]},
                {"role": "user", "content": [{"type": "input_text", "text": json.dumps(context, sort_keys=True)}]},
            ],
            "text": {"format": {"type": "json_schema", "name": "flowpilot_advice",
                                  "strict": True, "schema": schema}},
        }
        request = urllib.request.Request(self.endpoint, data=json.dumps(payload).encode(), method="POST",
                                         headers={"Authorization": f"Bearer {self.api_key}",
                                                  "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                body = json.loads(response.read().decode())
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode(errors="replace")[:1000]
            raise ValueError(f"OpenAI Responses API returned HTTP {exc.code}: {detail}") from exc
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise ValueError(f"OpenAI Responses API request failed: {exc}") from exc
        for output in body.get("output", []):
            for content in output.get("content", []):
                if content.get("type") == "refusal":
                    raise ValueError(f"model refused the advisor request: {content.get('refusal', '')}")
                if content.get("type") == "output_text":
                    try:
                        return json.loads(content["text"])
                    except (KeyError, json.JSONDecodeError) as exc:
                        raise ValueError("model returned invalid JSON text") from exc
        raise ValueError("OpenAI response did not contain output_text")


def advise(exp: Experiment, recent: list[Experiment], provider: AdvisorProvider) -> tuple[Advice, dict[str, Any], dict[str, Any]]:
    context = build_advisor_context(exp, recent)
    schema = advisor_response_schema(list(context["allowed_parameters"]))
    raw = provider.complete(context, schema)
    result = validate_advisor_response(raw, exp, recent, provider=provider.name, model=provider.model)
    return result, context, raw


def load_advisor_response(path: str | Path) -> dict[str, Any]:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot load advisor response {path}: {exc}") from exc
