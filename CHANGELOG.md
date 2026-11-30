# Changelog

All notable changes to this project will be documented in this file.

## [1.0.0] - 2026-11-30

### Added
- **Control-Plane Web Workbench (`aeo ui`):** React 19 + FastAPI + SSE live UI with interactive Task Graph, Worktree & Diff inspection, Living Docs Audit, Economics & Policy Governance, and Morning Engineering Dossier.
- **Morning Dossier Mermaid Rendering:** Embedded `mermaid` SVG rendering (`MermaidDiagram.tsx`) for Execution DAG Flowcharts, Repair Sequence Diagrams, and Attempts XY Charts.
- **STRIDE Security Hardening:** Fail-closed session secrets, GitHub OAuth + RBAC (`ADMIN`, `OPERATOR`, `REVIEWER`, `VIEWER`), scoped API tokens, CSRF origin validation, SSRF URL checks, GitHub webhook replay protection, and command/path confinement.
- **Multi-Provider LLM Fallback:** `AntigravitySDKAdapter`, multi-key `GeminiProviderAdapter` (`x-goog-api-key` header), `DahlInferenceProviderAdapter`, custom OpenAI-compatible endpoints, and local runtimes.
- **Crash-Safe Persistence & Recovery:** SQLite WAL durability + migrations (`PostgreSQLBackend` via `[postgres]` extra), durable dispatch outbox, worker heartbeat watchdog, and atomic staging quotas.
- **Open-Source Packaging:** MIT License (`LICENSE.md`), `CODE_OF_CONDUCT.md`, vulnerability reporting in `SECURITY.md`, and bundled `aeo` CLI entry point with static UI assets.

## Unreleased

### Architecture

- Initial autonomous engineering orchestrator design.
- Runtime abstraction established as a core architectural boundary.
- Execution Budget replaces dependence on undocumented live quota introspection.
- Verification-as-evidence established as a core principle.
- Consumer Antigravity GUI automation explicitly excluded.
- Model routing designed as optional infrastructure pending benchmark validation.
