# Model Routing

## Status

Experimental. Not part of MVP critical-path success.

## Purpose

Use the cheapest capable model for low-risk tasks while preserving a stronger model for difficult or high-risk reasoning.

## Initial design

```text
Request
  |
  v
Routing policy
  |
  +--> Claude by default
  |
  +--> Ollama only for benchmark-cleared categories
```

The router is not allowed to silently downgrade high-risk work.

## Initial category policy

Before benchmarking:

| Category | Default |
|---|---|
| Security decisions | Claude |
| Production changes | Claude + human gate |
| Architecture | Claude |
| Complex debugging | Claude |
| Database migrations | Claude + verification |
| Simple classification | Claude until Ollama clears benchmark |
| Extraction | Claude until Ollama clears benchmark |
| Summarization | Claude until Ollama clears benchmark |
| Log compression | Claude until Ollama clears benchmark |
| Structured output | Claude until Ollama clears benchmark |
| Deterministic checks | Tools, not an LLM |

## Confidence

Self-reported model confidence is not authoritative.

Do not route a high-risk task solely because a local model says confidence is high.

If confidence is used, it is one routing signal among:

- category;
- risk;
- context size;
- historical performance;
- schema validity;
- deterministic evidence.

## Raw evidence rule

Never replace raw evidence with a local-model summary.

If logs are summarized:

```text
raw evidence -> persisted
raw evidence -> optional Ollama summary
raw evidence + summary -> Claude when escalated
```

The summary is an auxiliary artifact.

## Routing policy version

Every checkpoint involving model selection must record the routing-policy version.

This prevents resumed tasks from silently changing behavior because routing rules changed.

## Post-deployment audit

Once a category is locally routed, sample a percentage of high-confidence local decisions against a stronger reference.

Track:

- local decision;
- reference decision;
- outcome;
- routing policy version.

## Promotion criteria

A local category is promoted only after benchmark evidence.

A category is demoted if real-world verification shows unacceptable error rates.

## MVP simplification

Do not build a dynamic model capability registry.

Use a manually maintained mapping such as:

```python
LOCAL_CATEGORIES = {
    # enabled only after benchmark approval
}
```

Promote to a richer registry only when real routing history justifies it.
