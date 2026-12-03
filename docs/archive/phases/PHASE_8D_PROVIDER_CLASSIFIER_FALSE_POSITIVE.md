# INCIDENT & REMEDIATION REPORT: PROVIDER ERROR CLASSIFIER FALSE POSITIVE

**Incident Classification**: `RUNNER_DEFECT = PROVIDER_ERROR_CLASSIFIER_FALSE_POSITIVE`  
**Date**: September 12, 2026  
**Status**: REMEDIATED & REPRODUCIBLY VERIFIED  
**Live Inference During Remediation**: ZERO (0)  
**Historical Quarantined Dataset**: UNTOUCHED (`decc14ddfe51f6205b6c036b2d6b00b993ef7fa0f1f109c268d6820070c373c0`)  
**Partial Pilot Dataset (21 observations)**: PRESERVED AS FORENSIC EVIDENCE / EXCLUDED FROM INFERENCE  

---

## 1. Executive Summary & Authoritative Classification

During the execution of the pre-registered Phase 8D corrected pilot (`phase8d-corrected-pilot-01`, $N=15$ matched tasks, 45 planned executions), execution 22 (`p8d-task-08`, CONDITION_A: "Token Bucket Rate Limiter") was aborted by the runtime containment mechanism.

Investigation established that:
1. **The upstream provider was NOT unavailable or failing.** The provider was healthy, responsive, and successfully returned valid model output.
2. **The abort was caused by a runner defect in the provider-error classification path.** Specifically, `BaseAgent._call_model()` in `src/benchmarking/multi_agent/roles.py` passed raw model-generated source text directly into `classify_provider_error(res)`.
3. Because Task 8 implemented a Token Bucket Rate Limiter, the generated source code and docstring legitimately contained the phrase `"rate limit"` (`:return: True if successful, False if rate limit exceeded.`).
4. The unanchored substring classifier in `src/benchmarking/multi_agent/models.py` matched `"rate limit"` and falsely raised `ProviderQuotaExhaustedError`.
5. The downstream fail-fast containment mechanism behaved as designed *after* receiving the `ProviderQuotaExhaustedError`, immediately aborting the run without invoking INT-5 repair. However, the input classification that triggered the containment was a false positive.

**Authoritative Governance Verdict**:
> **RUNNER_DEFECT = PROVIDER_ERROR_CLASSIFIER_FALSE_POSITIVE**
> This incident is definitively NOT a provider failure. The containment behaved as designed upon receiving the classification, but the classifier itself suffered from a structural false-positive vulnerability that collided with ordinary source code.

---

## 2. Exact Affected Execution

- **Experiment ID**: `phase8d-corrected-pilot-01`
- **Completed Executions Prior to Incident**: 21 / 45 observations (7 complete matched triplets: `p8d-task-01` through `p8d-task-07` across Condition A, Condition B, and Condition C).
- **Exact Execution Index**: Run 22 / 45
- **Task ID**: `p8d-task-08`
- **Task Title**: Token Bucket Rate Limiter
- **Task Class**: `concurrency_rate_limiter`
- **Condition**: `CONDITION_A` (Single-Agent Control)
- **Log Reference**: `task-10831.log`
- **Generated Code Collision**:
  ```python
  class TokenBucketRateLimiter:
      """Thread-safe Token Bucket Rate Limiter.
      
      :return: True if successful, False if rate limit exceeded.
      """
  ```
- **False-Positive Trigger**: `classify_provider_error()` matched `"rate limit"` $\to$ raised `ProviderQuotaExhaustedError` $\to$ triggered fail-fast pilot abort.

---

## 3. Forensic Status of Completed Observations (Runs 1–21)

Prior to the false abort at Run 22, 21 observations completed successfully:
- 7 tasks $\times$ 3 conditions = 21 valid technical runs.
- Raw observation records: Preserved in `scratch/phase8d_corrected_raw.json` (21 records, SHA256: `0c565781cc4d346d464b2fe27766dbfc1b4784767a17be5ab52d6ec3cd017fc2`).

### Why the 21 Observations Are Experimentally Unusable
Under the pre-registered protocol:
1. **Pilot Completeness Invariant**: The pre-registered protocol strictly specifies an atomic, balanced $N=15$ matched design ($15 \times 3 = 45$ executions). Partial runs cannot be statistically analyzed or pooled.
2. **Exclusion from Inference**: Pooling partial runs with future runs violates the frozen randomization and sequential execution protocol.
3. **Forensic Preservation**: The 21 records remain permanently preserved in `scratch/phase8d_corrected_raw.json` as immutable forensic evidence of runner execution, but are strictly excluded from all statistical inference and Phase 8 reporting.

---

## 4. Root Cause Analysis & Collision Scope

### Root Cause
The legacy `classify_provider_error()` implementation in `src/benchmarking/multi_agent/models.py:120-140` performed naive, unanchored substring searches against the entire string representation of any object passed to it:
```python
# DEFECTIVE LEGACY IMPLEMENTATION
msg = str(target).lower() if target is not None else ""
if any(pattern in msg for pattern in ["429", "weekly usage limit", "quota", "rate limit", "too many requests"]):
    return ProviderQuotaExhaustedError(...)
if any(pattern in msg for pattern in ["401", "403", "unauthorized", "forbidden", "authentication", "api key"]):
    return ProviderAuthenticationError(...)
if any(pattern in msg for pattern in ["503", "502", "504", "connection refused", "timeout", "timed out", "service unavailable"]):
    return ProviderUnavailableError(...)
```

Concurrently, `BaseAgent._call_model()` in `src/benchmarking/multi_agent/roles.py:222` unconditionally invoked `classify_provider_error(res)` on raw model output text `res`.

### Broader Collision Surface Across Task Corpus
Inspection of the complete 15-task corpus revealed that the defect was not isolated to `"rate limit"`. Multiple standard software engineering concepts were latent false-positive triggers:
- **Task 3 (TTL Cache)**: Collides with `"timeout"`, `"timed out"`
- **Task 5 (Circuit Breaker)**: Collides with `"service unavailable"`, `"timeout"`
- **Task 8 (Token Bucket Rate Limiter)**: Collides with `"rate limit"`, `"quota"`, `"429"`, `"too many requests"` (active trigger)
- **Task 12 (Distributed Lock)**: Collides with `"timeout"`
- **Task 13 (RBAC Engine)**: Collides with `"unauthorized"`, `"forbidden"`, `"authentication"`
- **Task 14 (Connection Pool)**: Collides with `"connection refused"`, `"timeout"`
- **Task 15 (JWT Verifier)**: Collides with `"authentication"`, `"unauthorized"`, `"forbidden"`, `"api key"`
- **Numeric constants**: Application code containing `429`, `502`, or `503` (e.g. port numbers, line numbers, variable constants).

A comprehensive architectural overhaul was required, rather than merely removing `"rate limit"`.

---

## 5. Remediation Architecture

### Core Invariant Established
> **GENERATED MODEL CONTENT MUST NEVER, BY ITSELF, BE SUFFICIENT EVIDENCE OF PROVIDER INFRASTRUCTURE FAILURE.**

### Layered Remediation Implementation

1. **Pre-Check Guard in `BaseAgent._call_model()` (`roles.py`)**:
   Model responses are only evaluated for provider infrastructure failure if they are structured as JSON error envelopes (containing an top-level `"error"` key). Normal model text outputs (code, markdown, JSON file mappings) are never evaluated by loose text scanners.

2. **Source Code & Artifact Awareness in `classify_provider_error()` (`models.py`)**:
   - `_is_model_generated_content()`: Detects markdown fences (` ``` `), docstrings (`"""`, `'''`), standard Python statements (`def `, `class `, `import `, `from `, `async def `, `raise `, `@`), and keyword density. If detected, classification immediately returns `None`.
   - `_is_file_or_artifact_mapping()`: Recognizes multi-file JSON mappings (e.g. keys ending in `.py`, `.json`, `.md`, etc.) and agent schemas (`"plan"`, `"verdict"`, `"files"`). If no top-level `"error"` key exists, classification immediately returns `None`.

3. **Structured Exception Priority**:
   - Inspects Python exception types: `TimeoutError`, `asyncio.TimeoutError`, `ConnectionRefusedError`, `ConnectionResetError`, `BrokenPipeError` map directly to `ProviderUnavailableError`.
   - Inspects exception attributes: `.status_code`, `.status`, `.response.status_code` map directly to `ProviderQuotaExhaustedError` (429), `ProviderAuthenticationError` (401/403), or `ProviderUnavailableError` (500/502/503/504).
   - Known runtime exceptions (`AuthenticationError`, `RuntimeTimeoutError`) map directly to their corresponding domain errors.

4. **Contextually Anchored HTTP Status & Error Pattern Matching**:
   When evaluating raw error strings or error envelope contents, regexes require explicit HTTP status context:
   - **HTTP 429**: Requires `\bhttp(?:/[0-9\.]+)?\s*[:=]?\s*429\b` or `\b429\s+too many requests\b` or unambiguous phrases (`"weekly usage limit"`, `"usage limit reached"`, `"quota exceeded"`, `"quota exhausted"`, `"rate limit exceeded"`, `"resource_exhausted"`). Does NOT match bare numbers or variable assignments (`quota = 100`, `port = 429`).
   - **HTTP 401/403**: Requires `\bhttp(?:/[0-9\.]+)?\s*[:=]?\s*40[13]\b` or `\b40[13]\s+(?:unauthorized|forbidden)\b` or unambiguous auth failure phrases (`"invalid api key"`, `"authentication failed"`). Does NOT match bare auth terms (`api_key = req.headers...`).
   - **HTTP 502/503/504**: Requires `\bhttp(?:/[0-9\.]+)?\s*[:=]?\s*50[234]\b` or `\b50[234]\s+(?:bad gateway|service unavailable|gateway timeout)\b` or transport phrases (`"connection refused"`, `"connection reset by peer"`, `"task timed out after"`). Does NOT match bare timeouts or status assignments (`status = 502`, `timeout = 30`).

---

## 6. Verification & Test Evidence

A dedicated, comprehensive test suite was implemented in `tests/test_phase8_provider_classification_robustness.py`:

### Summary of Robustness Suite (41 Tests)
- **Exact Task 8 Regression Test**: 
  Successful generation of `ratelimit/limiter.py` with docstring `:return: True if successful, False if rate limit exceeded.` returns `None` and completes through `ImplementerAgent._call_model()` without raising `ProviderQuotaExhaustedError`.
- **Adversarial Negative Tests (25 parameterizations)**:
  - `"rate limit"` in variables, functions, comments $\to$ `None`
  - `"quota"` in variable assignments, storage calculations, class definitions, documentation $\to$ `None`
  - `"429"` as port, typed assignment, compiler log, bare string $\to$ `None`
  - `"too many requests"` in JSON message payload, app exception, documentation $\to$ `None`
  - `"timeout"` in variable, parameter, comment, socket config $\to$ `None`
  - `"502"` / `"503"` in status variables, error IDs, bare strings $\to$ `None`
  - Auth keywords (`"unauthorized"`, `"forbidden"`, `"authentication"`, `"api key"`) in middleware classes, header extraction, app exceptions $\to$ `None`
  - Circuit breaker returning `"service unavailable"` in application logic $\to$ `None`
- **Agent Orchestration Schema Tests (4 tests)**:
  - Planner schemas containing rate limit, timeout, quota steps $\to$ `None`
  - Reviewer verdicts containing rate limit, quota, timeout feedback $\to$ `None`
  - Multi-file mappings containing files like `errors/handler.py` $\to$ `None`
  - Application-level error JSON responses (`{"error": "user_not_found", "status": 404}`) $\to$ `None`
- **Positive Provider Infrastructure Tests (8 tests)**:
  - String formats: `"HTTP 429: Too Many Requests"`, `"Weekly usage limit reached"`, `"HTTP 401 Unauthorized: Invalid API key"`, `"HTTP 502 Bad Gateway"`, `"503 Service Unavailable"`, `"Task timed out after 180.0 seconds"` $\to$ Correctly classified.
  - JSON error envelopes: `{"error": "HTTP 429: Weekly usage limit reached"}` $\to$ Correctly classified.
  - Transport exception types: `TimeoutError`, `asyncio.TimeoutError`, `ConnectionRefusedError`, `ConnectionResetError` $\to$ Correctly classified.
  - Exception attributes: `.status_code = 429`, `.status_code = 503`, `.response.status_code = 401` $\to$ Correctly classified.
- **Fail-Fast Containment Invariant Tests (3 tests)**:
  - `ExperimentController.run_task()` immediately halts on genuine HTTP 429 quota exhaustion without calling INT-5 repair.
  - `ExperimentController.run_task()` immediately halts on genuine provider timeout without calling INT-5 repair.
  - `verify_provider_health()` passes on `"HEALTH_OK"` and immediately aborts on genuine HTTP 429 or HTTP 502.

### Full Phase 8 Regression Results
```
tests/test_phase8_adversarial_safety.py                    24 passed
tests/test_phase8_baseline_parity.py                        8 passed
tests/test_phase8_experimental_equivalence.py               7 passed
tests/test_phase8_multi_agent_orchestration.py             18 passed
tests/test_phase8_output_safety.py                          6 passed
tests/test_phase8_provider_classification_robustness.py    41 passed
tests/test_phase8_provider_containment.py                   8 passed
tests/test_phase8_provider_routing.py                       7 passed
tests/test_phase8_role_authority.py                         6 passed
tests/test_phase8_tool_contracts.py                         6 passed
----------------------------------------------------------------------
TOTAL: 131 passed, 0 failed in 5.54s
```

---

## 7. Operational & Protocol Safeguards Audit

1. **Live Model Calls During Remediation**: ZERO (0). All tests ran deterministically using offline mocks, structured synthetic envelopes, and AST validations.
2. **Historical Quarantined Dataset**: UNTOUCHED.
   - File: `scratch/phase8d_pilot_raw.json`
   - Records: 45
   - SHA256: `decc14ddfe51f6205b6c036b2d6b00b993ef7fa0f1f109c268d6820070c373c0` (verified matching pre-experiment state).
3. **Partial Pilot Dataset**: PRESERVED.
   - File: `scratch/phase8d_corrected_raw.json`
   - Records: 21
   - SHA256: `0c565781cc4d346d464b2fe27766dbfc1b4784767a17be5ab52d6ec3cd017fc2`
   - Excluded from inference and analysis per protocol.
4. **Frozen Protocol Integrity**: Hypotheses, $N=15$ task corpus, Condition definitions, $K_{\max}=1$, token ceilings, budgets, concurrency ($=1$), timeouts, and statistical plans remain completely unchanged.

---

## 8. Conclusion

The runner defect has been fully resolved and verified. Generated model content can no longer trigger provider infrastructure failure classification under any circumstances, while genuine upstream provider failures remain reliably detected and contained fail-fast.
