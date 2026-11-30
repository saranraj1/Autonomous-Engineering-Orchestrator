# AEO Stage 0.6.19 — Network Security Architecture & SLIRP Topology Resolution

**Date:** November 11, 2026  
**Project:** Autonomous Engineering Orchestrator (AEO)  
**Stage:** 0.6.19 — Execution Boundary Corrections & Prototype Readiness Gate  
**Priority:** P1 Network Architecture Resolution (Finding F07)  
**Default Network Mode:** Mode 1 — Network Disabled (`-net none`)  

---

## 1. Executive Summary & Defect Remediation (Finding F07)

Stage 0.6.18 proposed Mode 2 (Restricted Outbound Access) using:
```bash
-netdev user,id=net0,restrict=on -device virtio-net-pci,netdev=net0
```
alongside a host-side forward proxy to allow package downloads from allowlisted registries. Stage 0.6.19 identifies an operational and architectural contradiction:

> **The SLIRP Restrict Contradiction:** In QEMU user-mode networking (SLIRP), the `restrict=on` flag instructs QEMU to isolate the guest completely from all external networks and the host. The guest can communicate only with built-in SLIRP virtual servers (DHCP on `10.0.2.2`, DNS on `10.0.2.3`). Outbound TCP connections to a host-side proxy listening on `10.0.2.2:8080` or `127.0.0.1` are blocked by SLIRP's filter.
> 
> Furthermore, opening an arbitrary TCP listening port on the host for the untrusted guest to connect creates a direct network attack surface against the host. Domain allowlisting alone does not prevent arbitrary data exfiltration via HTTP `POST` or `PUT` payloads to allowed domains.

Stage 0.6.19 resolves this contradiction by establishing a **Zero-Network Default** and replacing dynamic guest networking with **Host Pre-Fetched Dependency Bundling**.

---

## 2. Technical Evaluation of QEMU Networking Modes

```mermaid
flowchart TD
    subgraph M1 ["Mode 1: Network Disabled (MANDATORY DEFAULT)"]
        M1_QEMU["QEMU: -net none"]
        M1_Guest["Guest OS: Loopback 127.0.0.1 Only"]
        M1_Sec["ZERO Inbound / ZERO Outbound / ZERO Host Attack Surface"]
    end

    subgraph M2_Vendor ["Preferred Dependency Resolution: Host Pre-Fetching"]
        HostFetch["Host Fetches Wheels / Crates into Input Archive (/vendor/)"]
        ArchiveTransfer["task_input.tar.gz contains /vendor/ packages"]
        OfflineInstall["Guest: pip install --no-index --find-links=vendor/"]
    end

    subgraph M2_SLIRP ["Rejected Mode 2: SLIRP restrict=on with Host Proxy"]
        SLIRP_QEMU["QEMU: -netdev user,restrict=on"]
        SLIRP_Block["SLIRP Drops TCP Traffic to Host Proxy Port (10.0.2.2)"]
        SLIRP_Risk["Exposing Host Port Allows SSRF / Host Service Probing"]
    end

    M1_QEMU --> M1_Guest --> M1_Sec
    HostFetch --> ArchiveTransfer --> OfflineInstall --> M1_QEMU
    SLIRP_QEMU -.-> SLIRP_Block
```

| Network Mode | QEMU Parameters | Connectivity Observed | Security Properties & Residual Risks | Operational Recommendation |
| :--- | :--- | :--- | :--- | :--- |
| **Mode 1: Network Disabled** | `-net none` | Guest sees only loopback (`127.0.0.1`). | **ZERO RISK:** Exfiltration, C2 beacons, SSRF, and LAN probing are physically impossible. | **MANDATORY DEFAULT for all tasks.** |
| **Host Pre-Fetched Vendor Bundle** | `-net none` | Pure offline installation from `/workspace/vendor/`. | **EXCELLENT:** Dependencies verified and hashed by host prior to injection. No guest network required. | **APPROVED WORKAROUND for dependencies.** |
| **Mode 2: SLIRP with `restrict=on`** | `-netdev user,restrict=on` | Guest isolated; cannot reach host proxy on `10.0.2.2:8080`. | **DEFECTIVE:** Traffic to host proxy is dropped unless complex port-forwarding (`guestfwd`) is configured. | **DEFERRED (Infeasible without custom SLIRP rules).** |
| **Mode 2 Alternative: Socket Forward (`guestfwd`)** | `-netdev user,guestfwd=tcp:10.0.2.100:8080-cmd:...` | Guest connects to virtual IP `10.0.2.100:8080`. | **COMPLEX:** Spawns host command on every connection; high attack surface on host. | **REJECTED (Host command execution risk).** |
| **Mode 3: General Outbound** | `-netdev user,id=net0` | Direct outbound NAT to internet. | **CRITICAL HAZARD:** Attacker can exfiltrate source code, attack LAN, or download exploits. | **STRICTLY PROHIBITED for untrusted code.** |

---

## 3. The Host Pre-Fetching Architecture

To completely eliminate the need for guest network access during dependency installation, AEO adopts the **Host Pre-Fetched Vendor Pattern**:

```mermaid
sequenceDiagram
    autonumber
    participant Orch as Host Orchestrator (TCB)
    participant PyPI as Upstream Registry (pypi.org)
    participant Archive as Task Input Packager
    participant VM as Disposable VM (-net none)

    Orch->>Orch: 1. Parse project requirements.txt / pyproject.toml
    Orch->>PyPI: 2. Host queries and downloads signed wheel packages
    Orch->>Orch: 3. Verify SHA-256 digests against lockfile / PyPI hash
    Orch->>Archive: 4. Bundle verified .whl files into /vendor/ inside input archive
    Archive->>VM: 5. Stream task_input.tar.gz via Virtio-Serial
    VM->>VM: 6. Execute: pip install --no-index --find-links=/vendor/
    VM->>VM: 7. Run engineering tests in complete network isolation (-net none)
```

### 3.1 Security Invariants of the Pre-Fetching Model
1. **Network Boundary Preserved:** The VM executes under `-net none` throughout its entire lifecycle.
2. **Cryptographic Validation:** The host verifies package hashes against the project's lockfile (`poetry.lock`, `Pipfile.lock`, `requirements.txt --hash`) before packaging.
3. **No Dynamic Exfiltration:** Because the guest kernel has no network interface drivers initialized (`lo` only), untrusted code has zero network access.

---

## 4. Policy Decision & Implementation Deferral

1. **Default Enforcement:** All disposable VM workloads run under **Mode 1 (Network Disabled, `-net none`)**.
2. **Disposition of Mode 2 (Restricted Proxy):** Dynamic host-brokered proxying over restricted SLIRP is **DEFERRED** due to protocol inconsistency and host attack surface risks.
3. **Disposition of Mode 3 (General Outbound):** **REJECTED** for autonomous untrusted workloads.
