# Interface Comparison: SDK vs CLI

## Evaluation Matrix

| Capability | Google Antigravity SDK (`google-antigravity`) | Antigravity IDE CLI (`antigravity-ide chat`) | Legacy Gemini CLI (`gemini`) |
|---|---|---|---|
| **Primary Target** | **Yes (Official Native SDK)** | Secondary (Desktop Bridge) | Deprecated (`UNSUPPORTED_CLIENT`) |
| **Execution Boundary** | Python Native Async API / In-Process | Subprocess (Editor Launch) | Subprocess (Failed Auth) |
| **Harness Engine** | Bundled `localharness.exe` | Embedded in IDE | Node.js client bundle |
| **Authentication** | API Key / Vertex AI ADC / OpenAI base_url | Desktop Google Sign-in | Legacy OAuth (Ineligible) |
| **Headless Support** | 100% Native Headless | No (Requires IDE GUI window) | Yes (Deprecated) |
| **Streaming Output** | Chunks (`receive_chunks`) & Steps (`receive_steps`) | IDE UI only | stdout (`-o json`) |
| **Observation** | Real-time structured event stream | None programmatically | stdout text/JSON stream |
| **Interruption** | `conversation.cancel()` | Window close | SIGINT / Process kill |
| **Native Resume** | `SessionContinuationMode.RESUME` + UUID | Profile / Window session | `-r <index>` / `--session-id` |
| **Tool / Policy Control** | Fine-grained protobuf Policy Engine | IDE configuration | `--approval-mode` / `--policy` |
| **Token Tracking** | `total_usage`, `trajectory_usages` | None programmatically | `--output-format json` |
| **Suitability for MVP** | **High (Optimal Control Surface)** | Low (Desktop UI dependency) | Disqualified |

---

### Conclusion

The **Google Antigravity SDK (`google-antigravity`)** provides programmatic async control, native stream hooks, wire-level policy enforcement, and fine-grained token tracking without GUI dependencies.
