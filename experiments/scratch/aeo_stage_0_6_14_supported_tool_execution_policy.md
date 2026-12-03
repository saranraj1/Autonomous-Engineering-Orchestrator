# AEO Stage 0.6.14 — Supported Tool Execution Policy

**Project:** Autonomous Engineering Orchestrator (AEO)  
**Document:** Supported Tool Execution Policy & Boundary Matrix  
**Status:** Canonical Security Policy  
**Date:** November 10, 2026  
**Architecture:** Candidate E (Single-Worker Serialized Execution)  
**Host Platform:** Windows 11 Home Single Language  

---

## 1. Overview & General Execution Policy

Under Candidate E (Single-Worker, Strictly Serialized Execution), AEO enforces an explicit **Supported Tool Execution Policy**. 

Because sequential tasks execute under the same Windows security principal (`aeo-worker`), isolation is achieved through **application-level command wrapping, process environment whitelisting, task-local cache redirection, and Job Object process containment**.

### General Rules of Execution

1. **Untrusted In-Worktree Executables (STRICTLY PROHIBITED):**
   Any binary or script located inside the untrusted Git worktree (`<worktree>/**`) is strictly forbidden from direct execution as an interpreter or launcher. Invoking such an executable triggers an immediate `PermissionError`.
2. **Absolute Executable Paths:**
   Only absolute paths resolving to trusted system directories (`C:\Windows\System32`, trusted Python installations, or trusted Git paths) are permitted.
3. **Command Normalization & Injection:**
   All commands dispatched to the worker are pre-parsed and normalized by `resolve_and_harden_command()`. Mandatory security flags (`-s`, `-E`, `GIT_CONFIG_GLOBAL=nul`, `cmd.exe /d /c`) are non-bypassable.
4. **Task-Local State Redirection:**
   Tools must store temporary data, build artifacts, and package caches strictly inside `<worktree>/.tmp` and `<worktree>/.cache`. All such directories are deleted upon task boundary sanitization.
5. **Arbitrary Native Binaries Calling Direct Win32 APIs (OUT OF SCOPE):**
   Any arbitrary compiled binary that directly invokes Win32 registry APIs (`RegOpenKeyEx(HKEY_CURRENT_USER, ...)`) or drops persistent files in `%USERPROFILE%` cannot be contained under Candidate E and is classified as **UNSUPPORTED**.

---

## 2. Tool-Specific Policy Matrix

| Tool Ecosystem | Support Status | Executable Trust Policy | Configuration Roots | Persistent State | Cache Roots | Isolation Strategy | Known Limitations & Boundary |
|---|---|---|---|---|---|---|---|
| **Python (`python.exe`, `python3.exe`)** | **Supported with Restrictions** | Resolved to trusted `sys.executable`; in-worktree binaries rejected. | `pyvenv.cfg`, `pip.ini` | `AppData\Roaming\Python\site-packages`, `HKCU\Software\Python` | `.cache/pip`, `.cache/pycache` | Injects `-s` (no user-site) and `-E` (ignore env); redirects `PIP_CACHE_DIR` and `PYTHONPYCACHEPREFIX`. | Native C-extensions calling Win32 registry APIs directly bypass environment whitelisting. |
| **Windows Python Launcher (`py.exe`)** | **Supported with Restrictions** | Trusted `C:\Windows\py.exe`. | None | Uses installed Python runtimes | `.cache/pip` | Injects `-s -E` while preserving version flags (`-3`, `-3.11`). | Relies on underlying Python runtime honoring `-s -E`. |
| **Git (`git.exe`)** | **Supported with Restrictions** | Trusted Git directory (e.g. `C:\Program Files\Git\cmd\git.exe`). | `~/.gitconfig`, `.git/config` | `~/.gitconfig`, `~/.git-credentials` | Git object cache, alternate object db | Injects `GIT_CONFIG_GLOBAL=nul`, `GIT_CONFIG_NOSYSTEM=1`, `-c core.hooksPath=NUL`, `-c core.fsmonitor=false`. | Custom external diff tools or credential helpers could execute outside boundary if configured. |
| **Command Shell (`cmd.exe`)** | **Supported with Restrictions** | Trusted `C:\Windows\System32\cmd.exe`. | `HKCU\Software\Microsoft\Command Processor` | `AutoRun` registry string | None | Always invoked with `/d /c` to suppress `AutoRun` registry script execution. | Built-in commands run with standard user token; cannot be isolated from `HKCU`. |
| **PowerShell (`powershell.exe`, `pwsh.exe`)** | **Supported with Restrictions** | Trusted `C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe`. | `$PROFILE` in `%USERPROFILE%\Documents` | PowerShell module cache | PowerShell gallery cache | Invocations must pass `-NoProfile -NonInteractive -ExecutionPolicy Bypass`. | User-installed PowerShell modules in `%USERPROFILE%` accessible if profile is loaded. |
| **Node.js Package Manager (`npm`)** | **Supported with Restrictions** | Trusted Node installation path; wrapper rewritten to module. | `~/.npmrc`, `package.json` | Global packages in `%APPDATA%\npm` | `.cache/npm` | `npm_config_cache` redirected inside worktree; `npm_config_prefix` locked to worktree. | Global package installation (`npm install -g`) must be rejected or redirected. |
| **Yarn Package Manager (`yarn`)** | **Supported with Restrictions** | Trusted Yarn binary. | `~/.yarnrc`, `.yarnrc.yml` | Global packages | `.cache/yarn` | `YARN_CACHE_FOLDER` redirected inside worktree. | Plug'n'Play global caches must be disabled or local. |
| **pnpm Package Manager (`pnpm`)** | **Supported with Restrictions** | Trusted pnpm binary. | `~/.pnpm-config` | Hard-linked global content-addressable store | Store path inside worktree | Must pass `--store-dir <worktree>/.pnpm-store` to prevent shared store poisoning. | Default shared store allows cross-task artifact sharing if unconfigured. |
| **Rust / Cargo (`cargo.exe`, `rustc.exe`)** | **Supported with Restrictions** | Trusted `C:\Users\...\.cargo\bin\cargo.exe` or system install. | `~/.cargo/config.toml` | Crates in `~/.cargo` | `.cargo` inside worktree | `CARGO_HOME` explicitly redirected inside `<worktree>/.cargo`. | Builds calling build scripts (`build.rs`) can execute arbitrary code under worker SID. |
| **CMake (`cmake.exe`)** | **Supported with Restrictions** | Trusted system CMake install. | `CMakeCache.txt` | Generator cache | Build directory | Build tree strictly isolated inside worktree build folder. | External package finding (`find_package`) may probe `%LOCALAPPDATA%`. |
| **C/C++ Compilers (`cl.exe`, `gcc.exe`, `clang.exe`)** | **Supported with Restrictions** | Trusted compiler toolchain path; in-worktree compilers rejected. | Compiler spec files | Intermediate `.obj` / `.o` files | `.cache/ccache` | `CCACHE_DIR` redirected inside worktree; system include paths locked. | MSVC queries `HKCU\Software\Microsoft\VisualStudio` for SDK registries. |
| **Python Test Runners (`pytest`)** | **Supported** | Rewritten to `[sys.executable, "-s", "-E", "-m", "pytest"]`. | `pytest.ini`, `setup.cfg` | `.pytest_cache` | Worktree root `.pytest_cache` | Rewritten to trusted Python execution with user-site disabled. | Test code executes with standard worker permissions. |
| **Node Test Runners (`jest`, `vitest`)** | **Supported** | Executed via local `npx` or local `node_modules/.bin`. | Config files in worktree | Coverage / temp caches | Worktree `.cache` | All output and temp directories restricted to worktree. | None beyond general Node.js boundary. |
| **Custom Project Shell / Batch Scripts** | **Supported with Restrictions** | Must be invoked via hardened shell (`cmd.exe /d /c` or `python -s -E`). | None | None | None | Executed with sterile environment; script must reside in worktree. | Script code can execute any standard user Win32 API. |
| **Arbitrary Untrusted Compiled Binaries** | **UNSUPPORTED (OUT OF SCOPE)** | Rejection enforced by `resolve_and_harden_command`. | Uncontrolled | Direct Win32 registry and filesystem writes | Uncontrolled | Cannot be contained under Candidate E. | **Requires Candidate E4 (Identity Pool) or E5 (Virtualization).** |

---

## 3. Tool Classification Tiers

### Tier 1: Fully Supported
Tools whose execution is completely wrapped, whose caches are 100% redirected into the task worktree, and whose command lines are normalized with security flags:
- `pytest`
- `pip` (under `-m pip`)
- `git` (standard CLI commands)
- `python` / `py.exe` scripts

### Tier 2: Supported with Restrictions
Tools that require specific environment variables and configuration redirects to prevent profile leakage:
- `npm`, `yarn`, `pnpm`
- `cargo`, `rustc`
- `cmd.exe`, `powershell.exe`
- `cmake`, `ninja`, `ccache`

### Tier 3: Requires Stronger Isolation / Unsupported
Workloads that cannot be safely executed under Candidate E because they can access direct Win32 APIs or bypass user-space whitelisting:
- Arbitrary untrusted compiled executables (`.exe`, `.dll`)
- Native binaries with direct Windows Registry hooks
- Tools requiring interactive GUI logons or Administrator privileges
