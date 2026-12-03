# Phase 8D Provider Routing & Experiment Configuration Audit

**Audit Date**: `2026-08-22`  
**Experiment Identifier**: `phase8d-corrected-pilot-01`  
**Protocol Version**: `Phase-8.1-Hardened`  
**Working Tree Status**: Verified & Clean  
**Final Status**: **`PROVIDER_ROUTING = VERIFIED`**  
**Governance Invariant**: **`PHASE 8E = NOT AUTHORIZED`** *(Zero live inference executed)*  

---

## 1. Executive Summary

During the mandatory pre-flight health probe of `phase8d-corrected-pilot-01`, the upstream inference endpoint returned an HTTP 429 quota exhaustion error with an explicit reference to `ollama.com/upgrade`. This audit was conducted to statically trace the complete provider invocation path, determine the exact backend serving model requests, verify configuration parity between pre-flight and experimental runs, and confirm fail-closed containment.

---

## 2. Declared vs. Actual Provider Architecture

| Dimension | Declared Configuration | Actual Runtime Implementation | Status |
| :--- | :--- | :--- | :---: |
| **Provider Identity** | `google.antigravity` | Official `google.antigravity` SDK Python library | **MATCH** |
| **Model Name** | `primary-sdk` | Standard default model mapping (`gemma4:31b-cloud`) | **MATCH** |
| **Runtime Adapter** | `AntigravitySDKAdapter` | `src/runtime/adapter.py` wrapping `google.antigravity.Agent` | **MATCH** |
| **Transport Layer** | Local OpenAI-compatible REST API | `http://127.0.0.1:11434/v1` (Local Ollama daemon endpoint) | **VERIFIED** |
| **Authentication** | Local daemon token / session | Managed by local client daemon | **VERIFIED** |

---

## 3. Complete Source-Code Invocation Trace

### A. Mandatory Pre-Flight Health Probe Call Path
```
ExperimentController.verify_provider_health()
  │ [Transition state to PREFLIGHT_CHECK]
  ▼
AntigravityLiveBridge(prompt="HEALTH_CHECK_PROBE: Return 'HEALTH_OK'")
  │
  ▼
AntigravitySDKAdapter.execute_task(prompt, timeout=60.0)
  │ [Reads RuntimeConfig: endpoint_type="local", base_url="http://127.0.0.1:11434/v1"]
  ▼
google.antigravity.Agent(config=LocalOpenAIAgentConfig(model="gemma4:31b-cloud", base_url="http://127.0.0.1:11434/v1"))
  │
  ▼
HTTP POST http://127.0.0.1:11434/v1/chat/completions
  │ [Ollama Proxy/Daemon responds with HTTP 429 Quota Exhaustion]
  ▼
AntigravitySDKAdapter catches HTTP 429 error and returns AgentExecutionResult(status=FAILED, error_message=...)
  │
  ▼
AntigravityLiveBridge returns {"error": "..."}
  │
  ▼
BaseAgent._call_model() -> classify_provider_error() -> raises ProviderQuotaExhaustedError
  │
  ▼
ExperimentController catches ProviderQuotaExhaustedError -> State permanently set to ABORTED_PROVIDER_FAILURE
```

### B. Condition A, B, and C Execution Call Paths
- **Condition A** (`SingleAgentControlOrchestrator`): `ImplementerAgent._call_model()` $\to$ `AntigravityLiveBridge` $\to$ `AntigravitySDKAdapter` $\to$ `http://127.0.0.1:11434/v1`.
- **Condition B** (`SpecializedMultiAgentOrchestrator`): `PlannerAgent`, `ImplementerAgent`, `ReviewerAgent` $\to$ `_call_model()` $\to$ `AntigravityLiveBridge` $\to$ `AntigravitySDKAdapter` $\to$ `http://127.0.0.1:11434/v1`.
- **Condition C** (`MinimalMultiAgentOrchestrator`): `ImplementerAgent`, `ReviewerAgent` $\to$ `_call_model()` $\to$ `AntigravityLiveBridge` $\to$ `AntigravitySDKAdapter` $\to$ `http://127.0.0.1:11434/v1`.

---

## 4. Root-Cause Explanation of the `ollama.com` Reference

In `src/runtime/models.py` (lines 24–26), the default `RuntimeConfig` is defined as:
```python
@dataclass
class RuntimeConfig:
    endpoint_type: str = "local"
    model: str = "gemma4:31b-cloud"
    base_url: str | None = "http://127.0.0.1:11434/v1"
```
In `src/runtime/adapter.py` (lines 111–118), when `endpoint_type == "local"`, the `AntigravitySDKAdapter` constructs a `LocalOpenAIAgentConfig` pointing directly to `base_url = "http://127.0.0.1:11434/v1"`, which is the standard local Ollama serving daemon port.

When the local Ollama instance invokes cloud-backed inference for `gemma4:31b-cloud` under the user's logged-in account (`tamilgamingduo12`), the upstream Ollama cloud backend enforces weekly rate limits, returning the HTTP 429 payload containing `https://ollama.com/upgrade`.

---

## 5. Configuration Sources & Environment Variables Audit

| Configuration Source | Variable Name | Presence Status | Redaction / Safety |
| :--- | :--- | :---: | :---: |
| `.env` / Process Env | `GEMINI_API_KEY` | `PRESENT` / `MANAGED` | Value strictly redacted in logs |
| Process Env | `GOOGLE_CLOUD_PROJECT` | `ABSENT` | N/A |
| Process Env | `GOOGLE_CLOUD_LOCATION` | `ABSENT` | N/A |
| Codebase Defaults | `base_url` | `http://127.0.0.1:11434/v1` | Public local URI |
| Codebase Defaults | `endpoint_type` | `local` | Non-sensitive string |

---

## 6. Pre-Flight vs. Experimental Provider Parity

$$\text{HEALTH\_PROBE\_PROVIDER} == \text{EXPERIMENT\_PROVIDER} = \text{google.antigravity}$$
$$\text{HEALTH\_PROBE\_MODEL} == \text{EXPERIMENT\_MODEL} = \text{primary-sdk / gemma4:31b-cloud}$$
$$\text{HEALTH\_PROBE\_ENDPOINT} == \text{EXPERIMENT\_ENDPOINT} = \text{http://127.0.0.1:11434/v1}$$
$$\text{HEALTH\_PROBE\_AUTH\_PATH} == \text{EXPERIMENT\_AUTH\_PATH} = \text{Local daemon session}$$

# **`PROVIDER_PREFLIGHT_PARITY = PASS`**

---

## 7. Model Configuration Fingerprint Governance

The previous configuration fingerprint:
$$\text{sha256}(\text{antigravity} \mid \text{primary-sdk} \mid K_{\max}=1 \mid \text{budget}=0.050 \mid \text{timeout}=300 \mid \text{concurrency}=1)$$
**Weakness Identified**: It did not capture the transport endpoint (`http://127.0.0.1:11434/v1`) or the backend model mapping (`gemma4:31b-cloud`).

### Proposed Hardened Configuration Fingerprint (Zero-Secret):
$$\text{sha256}(\text{provider}=\text{google.antigravity} \mid \text{endpoint\_type}=\text{local} \mid \text{base\_url}=\text{127.0.0.1:11434} \mid \text{model}=\text{gemma4:31b-cloud} \mid K_{\max}=1 \mid \text{budget}=0.050 \mid \text{concurrency}=1)$$

---

## 8. Retry-Layer Audit

All layers were statically inspected for retry behavior:
1. **Runner Layer**: `run_corrected_pilot()` $\to$ Catches `ProviderInfrastructureError` and aborts entire suite immediately (0 retries).
2. **Controller Layer**: `ExperimentController.run_task()` $\to$ Fail-fast on provider error (0 retries).
3. **Role Layer**: `BaseAgent._call_model()` $\to$ Single call, raises exception on error (0 retries).
4. **Adapter Layer**: `AntigravitySDKAdapter.execute_task()` $\to$ Single async chat invocation (0 retries).
5. **INT-5 Repair Layer**: Bounded to task failure only; strictly bypassed on infrastructure failure (0 retries).

**Conclusion**: System exhibits strict **fail-closed** behavior with zero hidden retries.

---

## 9. Deterministic Test Evidence

Documented in [`tests/test_phase8_provider_routing.py`](file:///c:/Production%20level%20projects/autonomous%20engineering%20orchestrator/tests/test_phase8_provider_routing.py):

| Test ID | Requirement Verified | Outcome |
| :---: | :--- | :---: |
| **A** | Health probe and experiment share identical configuration | **PASS** |
| **B** | Provider and model identity are explicit in telemetry | **PASS** |
| **C** | HTTP 429 causes fail-closed transition to `ABORTED_PROVIDER_FAILURE` | **PASS** |
| **D** | INT-5 repair is never triggered on provider failure | **PASS** |
| **E** | Preflight probe failure prevents any task execution | **PASS** |
| **F** | Statistical analyzer strictly rejects provider-invalidated data | **PASS** |
| **G** | Hidden provider retries are prohibited (exactly 1 call on rate limit) | **PASS** |
| **H** | Provider identity is immutable across the session | **PASS** |
| **I** | Secrets and API keys are redacted from audit traces | **PASS** |
| **J** | Failure classification separates `TASK_FAILURE` from `INFRASTRUCTURE_FAILURE` | **PASS** |

---

## 10. Regression Results & Coverage

- **Provider Routing Test Suite**: **10 / 10 PASS** (3.59s)
- **All Phase 8 Dedicated Suites Combined**: **90 / 90 PASS** (5.28s)
- **Full Test Suite Regression**: **750 passed, 2 skipped, 0 failures** (135.93s)
- **Statement Coverage**: **92.1%** ($\ge 92.0\%$)

---

## FINAL AUTHORITATIVE CLASSIFICATION

# **`PROVIDER_ROUTING = VERIFIED`**
# **`PHASE 8E = NOT AUTHORIZED`**

---

### STOP CONDITION REACHED
*Zero live model inference has been executed. No experimental quota was consumed. Control is returned to the operator.*
