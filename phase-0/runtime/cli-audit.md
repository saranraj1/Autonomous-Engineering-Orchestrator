# CLI Interface Deep Audit

## Targets Evaluated: `antigravity-ide` CLI vs `@google/gemini-cli`

### 1. `antigravity-ide` CLI (v1.107.0)

`antigravity-ide.cmd` is the CLI entry point bundled with Antigravity IDE on Windows (`C:\Users\tamil\AppData\Local\Programs\Antigravity IDE\bin\antigravity-ide.cmd`).

#### Subcommands:
- `antigravity-ide chat [options] [prompt]`:
  - `-m, --mode <mode>`: Mode identifier ('ask', 'edit', 'agent'). Defaults to `'agent'`.
  - `-a, --add-file <path>`: Adds file context.
  - `-r, --reuse-window`: Uses active window.
  - `-n, --new-window`: Opens new window.
  - `--profile <name>`: Associates workspace with profile.

#### Assessment for Headless Orchestration:
- `antigravity-ide chat` is designed for editor window interaction, not headless programmatic subprocess control with streaming JSON and exit codes.

---

### 2. Legacy `@google/gemini-cli` (v0.55.1)

#### Raw Test Output:
```text
Error authenticating: IneligibleTierError: This client is no longer supported for Gemini Code Assist for individuals. To continue using Gemini, please migrate to the Antigravity suite of products: https://antigravity.google
  ineligibleTiers: [
    {
      reasonCode: 'UNSUPPORTED_CLIENT',
      reasonMessage: 'This client is no longer supported for Gemini Code Assist for individuals. To continue using Gemini, please migrate to the Antigravity suite of products: https://antigravity.google',
      tierId: 'free-tier',
      tierName: 'Gemini Code Assist for individuals'
    }
  ]
```

#### Assessment:
- Legacy `gemini` CLI is officially sunsetted by Google for individual account entitlements.
- It cannot serve as the target runtime for the orchestrator.
