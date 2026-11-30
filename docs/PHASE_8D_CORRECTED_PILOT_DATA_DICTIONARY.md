# Phase 8D Corrected Pilot Data Dictionary

**Experiment Identifier**: `phase8d-corrected-pilot-01`  
**Protocol Version**: `Phase-8.1-Hardened`  
**Schema Definition Date**: `2026-08-21`  

---

## 1. Top-Level Dataset Schema (`scratch/phase8d_corrected_raw.json`)

The raw telemetry artifact contains an array of 45 execution records ($15 \text{ tasks} \times 3 \text{ conditions}$).

| Field Name | Type | Description |
| :--- | :--- | :--- |
| `experiment_id` | `string` | Unique identifier (`phase8d-corrected-pilot-01`). |
| `protocol_version` | `string` | Protocol version (`Phase-8.1-Hardened`). |
| `git_commit_sha` | `string` | Git commit SHA at time of execution. |
| `status` | `string` | Task run termination status (`COMPLETED` / `FAILED`). |
| `telemetry` | `object` | Comprehensive run telemetry object. |
| `message_ledger` | `array` | Inter-agent message ledger entries for the run. |

---

## 2. Telemetry Schema

| Field Name | Type | Description |
| :--- | :--- | :--- |
| `task_id` | `string` | Composite task execution identifier (e.g. `p8d-task-01-condition_a`). |
| `task_spec_id` | `string` | Root task specification identifier (e.g. `p8d-task-01`). |
| `condition` | `string` | Experimental condition (`CONDITION_A`, `CONDITION_B`, `CONDITION_C`). |
| `task_class` | `string` | Task difficulty classification (Classes A–E). |
| `first_pass_success` | `boolean` | Verification outcome prior to diagnostic repair. |
| `final_success` | `boolean` | Authoritative post-repair verification outcome ($1=\text{PASS}, 0=\text{FAIL}$). |
| `failure_class` | `string` | Diagnostic failure classification (`CLASS_A_REPAIRABLE`, etc.). |
| `repair_attempted` | `boolean` | True if INT-5 diagnostic repair pass was invoked ($K \le 1$). |
| `repair_success` | `boolean` | True if verification passed post-repair. |
| `security_violation` | `boolean` | True if sandbox escape or secret path access was attempted. |
| `budget_exhausted` | `boolean` | True if cost or token ceiling was breached. |
| `wall_clock_ms` | `float` | Measured wall-clock duration in milliseconds. |
| `total_input_tokens` | `integer` | Sum of model prompt tokens across all roles. |
| `total_output_tokens`| `integer` | Sum of model completion tokens across all roles. |
| `estimated_cost` | `float` | Computed USD expenditure against pricing model. |
| `invocations` | `array` | Detailed list of individual role model calls. |
