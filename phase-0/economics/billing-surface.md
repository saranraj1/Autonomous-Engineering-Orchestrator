# Billing Surface, Quotas & Identity Architecture (Task 0.9 Final)

## 1. Five-Dimensional Access & Economics Taxonomy

To avoid conflating authentication, subscriptions, and API entitlements, the orchestrator distinguishes five distinct layers:

```text
┌──────────────────────────────────────────────────────────────────┐
│ A. Authentication Identity                                       │
│    Who the user is (Google Account OAuth, API Key, Service Acct) │
├──────────────────────────────────────────────────────────────────┤
│ B. Model / Runtime Entitlement                                   │
│    What product rights exist (Google AI Pro/Ultra, Free, Vertex) │
├──────────────────────────────────────────────────────────────────┤
│ C. Provider Quota                                                │
│    Rate limits & volume caps (RPM, TPM, RPD)                     │
├──────────────────────────────────────────────────────────────────┤
│ D. Billing Surface                                               │
│    Where charges land (Consumer Sub vs Google Cloud Invoice)     │
├──────────────────────────────────────────────────────────────────┤
│ E. Programmatic API-Key Requirement                              │
│    Whether an out-of-band secret string is mandatory            │
└──────────────────────────────────────────────────────────────────┘
```

---

## 2. Empirical Matrix Across Antigravity Surfaces

| Dimension | Desktop Antigravity IDE | Official SDK (`LocalAgentConfig`) | Official SDK (`LocalOpenAIAgentConfig`) | Legacy Gemini CLI |
|---|---|---|---|---|
| **A. Auth Identity** | Google Account OAuth | Gemini API Key / Vertex ADC | Local Endpoint / Proxy Auth | Legacy Code Assist OAuth |
| **B. Entitlement** | Google AI Pro / Ultra Sub | Gemini Developer / Vertex Cloud | Local Engine (e.g. Ollama/Proxy) | Sunsetted (`UNSUPPORTED_CLIENT`) |
| **C. Provider Quota** | Subscription UI Quota | Gemini API Tier Quota | Local Hardware / Server Limits | N/A (Disallowed) |
| **D. Billing Surface** | Consumer Subscription | Google Cloud / AI Studio Bill | Internal / Local Compute | N/A |
| **E. API Key Required** | No (OAuth flow in IDE) | **YES** (`GEMINI_API_KEY` or Vertex) | **NO** (Connects via `base_url`) | No (OAuth, but rejected) |

---

## 3. The Decisive Entitlement Question

> **Question**: *"Can the officially supported `google-antigravity` SDK execute through the user's existing Antigravity/Google AI Pro entitlement without requiring a separate Gemini API key or unexpected GCP billing?"*

### **Final Determination: NOT AVAILABLE in SDK v0.1.12**

**Exhaustive Source Audit Findings (`google.antigravity` v0.1.12)**:
1. `GeminiAPIEndpoint.validate_endpoint()` explicitly enforces:
   ```python
   if not (self.api_key or os.environ.get("GEMINI_API_KEY")):
       raise ValueError(
           "A Gemini API key is required. Set it via GEMINI_API_KEY environment variable or via LocalAgentConfig(api_key=...)."
       )
   ```
2. `VertexEndpoint.validate_endpoint()` explicitly enforces either `project` + `location` (GCP ADC) or Express `api_key`.
3. The SDK does **not** implement an interactive Google OAuth browser flow, gcloud user credential bridge, or Antigravity IDE desktop credential importer.
4. Desktop Antigravity IDE encapsulates its OAuth session inside the Electron client, which is not exported as a headless CLI credential store for third-party processes.

### **Architectural Policy**:
- We officially conclude the investigation for consumer-entitlement-based API-key-free headless execution under the current SDK version.
- Phase 1 and the orchestrator control plane are configured to support:
  1. `GEMINI_API_KEY` / Vertex AI credentials for direct Google API connectivity.
  2. `LocalOpenAIAgentConfig` for local/proxy/gateway endpoints.
  3. Strict internal `ExecutionBudget` controls.
