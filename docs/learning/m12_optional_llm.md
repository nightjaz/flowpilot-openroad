# M12 — Optional LLM advisor

## Boundary

The deterministic FlowPilot runner, parsers, database, diagnostics, optimizer, Pareto analysis, benchmarks, and timing graph remain authoritative. The M12 layer can only explain a stored experiment and return proposed parameter/value pairs. It cannot execute a flow, invoke a shell, edit Tcl or RTL, add parameters, or write measured QoR.

The advisor receives only structured data:

- canonical metrics from SQLite;
- the deterministic diagnosis;
- up to ten structured recent experiments;
- diagnosis-relevant parameters from FlowPilot's existing whitelist, including type, range, stage, and purpose.

Raw reports and RTL are not placed in the prompt. This narrows prompt-injection and data-exposure risk.

## Strict output and validation

The OpenAI adapter requests a strict JSON Schema through the Responses API `text.format` field, following the [official Structured Outputs documentation](https://developers.openai.com/api/docs/guides/structured-outputs). FlowPilot then validates the result independently; API-side schema enforcement is not treated as the safety boundary.

Every recommendation must contain exactly:

```json
{
  "parameter": "SETUP_SLACK_MARGIN",
  "value": 0.2,
  "reason": "Try a bounded setup-repair experiment."
}
```

FlowPilot rejects unknown or diagnosis-irrelevant parameters, wrong JSON types, values outside the configured safe range, unchanged values, already-tried configurations, duplicate recommendations, unexpected fields, oversized strings, and more than five proposals. Accepted proposals are still not executed.

Both raw and validated responses are stored in the `advisor_outputs` SQLite table with provider, model, status, timestamp, run ID, and request context.

## Commands

Live use is explicitly opt-in and requires an API key plus an explicit model:

```bash
export OPENAI_API_KEY="..."
flowpilot advise <run-id> --provider openai --model <model-id>
```

FlowPilot has no OpenAI SDK dependency; the small adapter calls the official Responses endpoint using Python's standard library. It sends `store: false`.

Offline replay validates a saved response without a network call:

```bash
flowpilot advise gcd_nangate45_20260825_214011_6ed071 \
  --provider file \
  --response-file benchmarks/advisor/gcd_sample_response.json \
  --model offline-validation-fixture
```

This command generated `reports/advice_gcd_m12.html` and `.json` and added an audit row. The checked-in response is clearly labeled an offline fixture; it is not represented as a live API result.

## Verification

All 18 tests pass. Advisor tests demonstrate that a valid bounded setup-margin proposal is accepted while an invented shell parameter, an out-of-range value, an incorrectly typed value, and non-finite numeric configuration are rejected. A fake provider verifies the provider contract, strict Responses API payload, bounded context, and SQLite audit path without network access.

## Remaining limitation

Natural-language explanations can still be incomplete or wrong. They are visibly labeled advisory and never become canonical metrics. A proposed experiment gains evidence only after the deterministic runner executes it through the normal validated flow command.
