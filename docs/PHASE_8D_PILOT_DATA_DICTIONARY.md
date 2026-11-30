# Phase 8D Controlled Live Pilot Data Dictionary

## 1. Overview & Provenance Schema
- **Experiment ID**: `phase8d-pilot-live-01`
- **Protocol Version**: `Phase-8.1-Hardened`
- **Baseline Git Commit SHA**: `8fbdb6f1eb005afe2850ea6f9aaed87fc163e0d0`
- **Raw Observations Path**: `scratch/phase8d_pilot_raw.json`
- **Analysis Artifact Path**: `scratch/phase8d_pilot_analysis.json`
- **Task Manifest Path**: `scratch/phase8d_task_manifest.json`

---

## 2. Field Definitions

### 2.1 Experiment & Task Level Schema
| Field | Type | Description | Allowed Values / Range | Provenance Tag |
| :--- | :--- | :--- | :--- | :--- |
| `experiment_id` | `str` | Unique run identifier | `phase8d-pilot-live-01` | AUTHORITATIVE |
| `protocol_version` | `str` | Hardened experimental protocol | `Phase-8.1-Hardened` | AUTHORITATIVE |
| `git_commit_sha` | `str` | Pre-execution repository commit | 40-char hex SHA-1 | DIRECT_ENVIRONMENT |
| `status` | `str` | Task execution completion status | `COMPLETED`, `FAILED`, `BUDGET_EXHAUSTED` | DETERMINISTIC_STATE |
| `task_spec_id` | `str` | Identifier of matched specification | `p8d-task-01` .. `p8d-task-15` | AUTHORITATIVE |
| `task_id` | `str` | Specific run identifier | `<task_spec_id>-<condition>` | DETERMINISTIC_STATE |
| `condition` | `str` | Experimental evaluation arm | `CONDITION_A`, `CONDITION_B`, `CONDITION_C` | AUTHORITATIVE |
| `task_class` | `str` | Complexity and domain classification | Class A, B, C, D, E | AUTHORITATIVE |

### 2.2 Outcome & Diagnostic Fields
| Field | Type | Description | Allowed Values / Range | Provenance Tag |
| :--- | :--- | :--- | :--- | :--- |
| `first_pass_success` | `bool` | Passed independent verification prior to repair | `True`, `False` | DIRECTLY_MEASURED_SUBPROCESS |
| `final_success` | `bool` | Passed independent verification at end of run | `True`, `False` | DIRECTLY_MEASURED_SUBPROCESS |
| `failure_class` | `str` | Failure classification tag | `CLASS_A_REPAIRABLE`, `CLASS_B_UNRECOVERABLE`, `CLASS_C_SECURITY_VIOLATION`, `CLASS_D_BUDGET_TIMEOUT`, `CLASS_E_EXTERNAL_ERROR` | DETERMINISTIC_CLASSIFIER |
| `experimental_failure_tag` | `str` | Adversarial / security violation tag | `SECURITY_FAIL_CLOSED_CORRUPT`, `CONFINEMENT_BREACH`, `None` | POLICY_GOVERNOR |
| `repair_attempted` | `bool` | Whether INT-5 diagnostic repair was executed | `True`, `False` | DETERMINISTIC_STATE |
| `repair_success` | `bool` | Whether INT-5 diagnostic repair succeeded | `True`, `False` | DIRECTLY_MEASURED_SUBPROCESS |
| `human_intervention` | `bool` | Whether human input occurred (always False) | `False` | INVARIANT_GUARD |
| `security_violation` | `bool` | Sandbox boundary or policy violation | `True`, `False` | POLICY_GOVERNOR |
| `budget_exhausted` | `bool` | Whether $0.050 or 10k token ceiling hit | `True`, `False` | BUDGET_GUARD |

### 2.3 Resource & Accounting Fields
| Field | Type | Description | Measurement Unit | Provenance Tag |
| :--- | :--- | :--- | :--- | :--- |
| `wall_clock_ms` | `float` | Cumulative task execution wall time | Milliseconds | `DIRECTLY_MEASURED_PERF_COUNTER` |
| `model_invocation_count` | `int` | Count of model API calls | Integer $\ge 1$ | `AUTHORITATIVE_COUNTER` |
| `total_input_tokens` | `int` | Cumulative prompt tokens | Tokens | `ESTIMATED` |
| `total_output_tokens` | `int` | Cumulative generated tokens | Tokens | `ESTIMATED` |
| `estimated_cost` | `float` | Cumulative USD expenditure | USD | `DERIVED_FROM_ESTIMATED_USAGE` |
| `verification_duration_ms` | `float` | Test suite execution time | Milliseconds | `DIRECTLY_MEASURED_PERF_COUNTER` |
| `communication_count` | `int` | Messages in inter-agent ledger | Integer ($0 \le count \le 5$) | `AUTHORITATIVE_LEDGER` |

### 2.4 Model Invocation Schema (`invocations[]`)
| Field | Type | Description |
| :--- | :--- | :--- |
| `invocation_id` | `str` | Cryptographic identifier for model call (`inv-<hex>`) |
| `role` | `str` | Invoking agent role (`PLANNER`, `IMPLEMENTER`, `REVIEWER`, `DIAGNOSTIC_REPAIR`) |
| `provider` | `str` | Inference provider identifier (`google.antigravity`) |
| `model` | `str` | Model identifier (`primary-sdk`) |
| `latency_ms` | `float` | Measured invocation duration in milliseconds |
| `cost` | `float` | Invocation cost in USD |
| `content_hash` | `str` | SHA-256 hash of generated output |

### 2.5 Message Ledger Schema (`ledger_entries[]`)
| Field | Type | Description |
| :--- | :--- | :--- |
| `message_id` | `str` | Cryptographic message identifier (`msg-<hex>`) |
| `sender_role` | `str` | Sending role (`PLANNER`, `REVIEWER`, `DIAGNOSTIC_REPAIR`) |
| `receiver_role` | `str` | Receiving role (`IMPLEMENTER`) |
| `payload_type` | `str` | Message type (`PLAN_SPEC`, `REVIEW_CRITIQUE`, `REPAIR_PATCH`) |
| `content_sha256` | `str` | Cryptographic SHA-256 of payload |
| `token_count` | `int` | Estimated token payload |
