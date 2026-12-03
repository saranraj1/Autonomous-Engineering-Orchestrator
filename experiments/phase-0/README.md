# Phase 0 Feasibility Study: Antigravity Execution Runtime

## Overview

This directory contains the complete empirical feasibility investigation, architecture audits, security configurations, and decision records for Phase 0 of the Autonomous Engineering Orchestrator.

---

## Directory Index

- **Runtime & Environment Audits**:
  - [`runtime/environment.md`](runtime/environment.md): Discovered binaries, versions, and system environment.
  - [`runtime/sdk-audit.md`](runtime/sdk-audit.md): Deep architecture audit of `google-antigravity` Python SDK and bundled `localharness.exe`.
  - [`runtime/cli-audit.md`](runtime/cli-audit.md): Audit of Antigravity IDE CLI and deprecation evidence of legacy Gemini CLI.
  - [`runtime/interface-comparison.md`](runtime/interface-comparison.md): Feature matrix comparing SDK vs CLI.
  - [`runtime/security-permissions.md`](runtime/security-permissions.md): Fail-closed sandbox policy configuration and deny rules.
  - [`runtime/three-tier-resume.md`](runtime/three-tier-resume.md): 3-tier resume architecture (Runtime session, Orchestrator DB, Git recovery).

- **Economics & Quotas**:
  - [`economics/billing-surface.md`](economics/billing-surface.md): Authentication boundaries and internal execution budget mapping.

- **Decisions**:
  - [`decisions/runtime-decision.md`](decisions/runtime-decision.md): Formal Gate A decision record selecting `GO — Google Antigravity SDK`.
