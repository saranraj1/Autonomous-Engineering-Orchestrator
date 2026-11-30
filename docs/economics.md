# Economics and Execution Budget

## Principle

Autonomous systems can consume resources unpredictably.

Do not assume that a fixed subscription or model price produces predictable project cost.

## Execution Budget

The orchestrator should support:

- project budget;
- run budget;
- task budget;
- model invocation budget;
- retry budget;
- wall-clock budget.

## Provider quota vs execution budget

Execution Budget is our own control mechanism.

It is not a representation of external provider quota.

Do not invent live quota percentages.

If the runtime reports:

- rate limit;
- quota exhaustion;
- service unavailable;

treat those as runtime availability events.

## Cost record

Every metered model invocation should eventually record:

```text
provider
model
task_id
input_tokens if available
output_tokens if available
estimated_cost
actual_cost if available
latency
routing_policy_version
```

## Cost comparison

### Claude-only

Advantages:

- simpler;
- higher expected reasoning capability;
- no router failure mode.

Disadvantages:

- metered cloud usage.

### Ollama-only

Advantages:

- local;
- low marginal API cost;
- privacy benefits for suitable workloads.

Disadvantages:

- lower capability;
- local hardware constraints;
- reliability may be insufficient.

### Hybrid

Potential advantages:

- local handling of validated low-risk categories;
- reduced cloud volume.

Potential disadvantages:

- router engineering;
- local model failures;
- additional latency;
- maintenance cost.

The hybrid path must prove that its savings exceed its engineering and reliability cost.
