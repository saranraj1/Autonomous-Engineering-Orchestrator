# AEO Stage 0.6.19 — Architecture Decision Record (ADR-0619)

**Date:** November 11, 2026  
**Project:** Autonomous Engineering Orchestrator (AEO)  
**Stage:** 0.6.19 — Execution Boundary Corrections & Prototype Readiness Gate  
**Status:** Provisional Architecture Decision  
**Decision Classification:** `OPTION_C_CANDIDATE_RETAINED_PENDING_HOST_TCB_AND_EXECUTION_BOUNDARY_QUALIFICATION`  
**Current Operating Posture:** Option A Active; Option B Unprovisioned  
**Production Status:** NO-GO for unattended untrusted execution  

---

## 1. Context & Architectural Problem Statement

The Autonomous Engineering Orchestrator (AEO) requires an execution boundary capable of running arbitrary, potentially hostile project code (code builds, test executions, dependency resolutions, and repair loops) without exposing the developer's host operating system, credentials, private files, or canonical repositories to compromise.

Stage 0.6.18 designed Candidate Option C (QEMU + WHPX + immutable base image + QCOW2 overlay). However, critical review in Stage 0.6.19 identified fundamental security and resource gaps:
1. **Finding F01:** QEMU runs under the current user's security token (`tamil`). A guest escape directly exposes the user's files, DPAPI, SSH keys, and canonical repos.
2. **Finding F02:** Running returned test scripts on the host to verify guest output breaks the hypervisor isolation boundary.
3. **Finding F03:** A guest-held HMAC secret cannot authenticate a compromised guest.
4. **Finding F04:** WSL2 activity was incorrectly assumed to prove WHPX operational readiness.
5. **Finding F05:** A 2 GB guest memory proposal exceeded measured host available RAM (~0.84–1.5 GB).
6. **Finding F07:** Restricted SLIRP user networking (`restrict=on`) is topologically incompatible with a host-side forward proxy.

---

## 2. Decision Milestones Hierarchy

To maintain scientific integrity and avoid inflating confidence, six distinct architecture milestones are established:

```mermaid
flowchart LR
    M1["1. Candidate Retained<br/>(COMPLETED)"] --> M2["2. Specification Accepted<br/>(COMPLETED 0.6.19)"]
    M2 --> M3["3. Prototype Authorized<br/>(GATE BLOCKED)"]
    M3 --> M4["4. Prototype Completed<br/>(UNSTARTED)"]
    M4 --> M5["5. Boundary Qualified<br/>(UNSTARTED)"]
    M5 --> M6["6. Production Approved<br/>(UNSTARTED)"]
```

1. **Candidate Retained:** Option C is retained as an architectural candidate because it is superior to in-place profile resets or disposable Windows accounts.
2. **Specification Accepted:** The revised specifications (Two-VM validation, host-authoritative broker, archive pre-scanning, 512 MB memory baseline, 17-state lifecycle) are accepted as theoretically sound.
3. **Prototype Authorized:** **NOT AUTHORIZED.** Blocked by the unresolved host trust boundary (Finding F01).
4. **Prototype Completed:** Pending future authorization and implementation.
5. **Security Boundary Qualified:** Requires real-world adversarial escape and containment testing (Tier E3).
6. **Production Deployment Approved:** Strictly prohibited until Milestone 5 is achieved.

---

## 3. Rejected Assumptions & Revisions

Stage 0.6.19 explicitly rejects the following previous assumptions:

| Previous Assumption | Technical Reality & Flaw | Stage 0.6.19 Architectural Revision |
| :--- | :--- | :--- |
| **QEMU is isolated by Win32 Job Object** | Job Objects limit CPU and memory, but do **not** restrict filesystem or credential access. | Documented as an **unresolved P0 architecture blocker**; QEMU retains access to `tamil`'s profile. |
| **Host verifies output by running tests** | Executing returned test scripts on the Windows host executes untrusted code. | **Two-Environment Architecture:** Candidate code executes tests strictly inside an independent, clean Validation VM (VM2). Host performs static analysis only. |
| **Guest HMAC proves message authenticity** | A compromised guest extracts the secret key from memory and forges messages. | **Host-Authoritative Broker:** The host owns state, sequence numbers, and deadlines. Guest messages are strictly untrusted inputs. |
| **WSL2 proves WHPX is ready** | WSL2 uses internal Hyper-V APIs, not `WinHvPlatform.dll`. | Direct C-API inspection proved WHPX is present and functional, but restricted tokens break WHPX partition creation (`0xC0351000`). |
| **2 GB guest memory allocation is feasible** | Host has only 7.34 GB RAM with ~0.84–1.5 GB free. 2 GB induces severe swapping. | **512 MB Baseline Memory Allocation** with fail-closed preflight admission control. |
| **SLIRP `restrict=on` allows host proxy** | SLIRP drops all packets to host ports when `restrict=on` is set. | **Mode 1 (Network Disabled) Default;** dependencies pre-fetched by host into `/vendor/`. |

---

## 4. Unresolved Blockers & Residual Risks

### Blocker 1: The Non-Elevated Host Trust Boundary (P0)
On Windows 11 Home, an unprivileged standard user (`tamil`) cannot restrict the QEMU process from accessing `C:\Users\tamil` without breaking WHPX hypervisor acceleration (`0xC0351000`). Therefore, running QEMU locally under `tamil` relies entirely on hypervisor escape resistance; if a hypervisor breakout occurs, the host user context is compromised.

### Blocker 2: Host Hardware Memory Ceiling (P1)
With only 7.34 GB physical RAM and active background applications, running two sequential VMs (Execution VM followed by Validation VM) is feasible, but running any concurrent VMs or deploying a Windows guest is impossible without severe swap degradation.

---

## 5. Conditions for Prototype Authorization vs. Architectural Rejection

### Conditions Required to Authorize a Disposable VM Prototype:
1. **Operator Administrative Authorization:** The human operator must explicitly authorize downloading a standalone portable QEMU binary and testing it in an isolated directory.
2. **Host Trust Boundary Resolution:** Either:
   - Acceptance of the residual risk that QEMU runs under `tamil` on a dedicated development machine, OR
   - Administrative provisioning of a dedicated Windows service identity (`aeo-worker`) to run QEMU with separate NTFS ACLs, OR
   - Offloading the disposable execution harness to an external dedicated Linux hypervisor or cloud instance.
3. **Pre-Fetched Dependency Tooling:** Host-side tooling must be built to pre-cache Python wheels into task archives before VM launch.

### Conditions Requiring Architectural Rejection of Option C:
1. If portable QEMU on Windows 11 Home fails to achieve stable hardware acceleration under WHPX with unprivileged user tokens.
2. If host memory pressure during 512 MB VM execution causes unrecoverable host desktop freezes or paging thrashing.
3. If the operator refuses to accept the host-user execution context risk and elevation for a separate worker account is denied.

---

## 6. Formal Architectural Decision

```
OPTION_C_CANDIDATE_RETAINED_PENDING_HOST_TCB_AND_EXECUTION_BOUNDARY_QUALIFICATION
```

The disposable VM execution harness remains the most promising architecture, but is **blocked from prototype implementation** until the host-side trust boundary and operator authorization prerequisites are resolved.
