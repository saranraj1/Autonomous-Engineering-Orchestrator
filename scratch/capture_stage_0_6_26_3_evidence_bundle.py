"""AEO Stage 0.6.26.3 - Raw Evidence Capture & Bundle Generator.

Captures real command executions, logs, JUnit XML reports, and JSON artifacts:
1. tests/test_stage0_6_26_3_clock_statistics.py
2. tests/test_stage0_6_26_3_provenance_attack_matrix.py
3. tests/test_stage0_6_26_3_metric_semantics.py
4. tests/test_stage0_6_26_3_evidence_registry.py

Copies JSON evidence artifacts:
- scratch/stage_0_6_26_3_clock_results.json
- scratch/stage_0_6_26_3_provenance_attack_results.json
- scratch/stage_0_6_26_3_evidence_registry.json
- scratch/stage_0_6_26_3_baseline_manifest.json

Generates scratch/evidence/stage_0_6_26_3/evidence_manifest.json.
"""

import sys
import os
import shutil
import subprocess
import time
import json
import xml.etree.ElementTree as ET
from pathlib import Path
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parent.parent
EVIDENCE_DIR = ROOT / "scratch" / "evidence" / "stage_0_6_26_3"

TEST_SUITES = [
    {
        "name": "clock_statistics",
        "file": "tests/test_stage0_6_26_3_clock_statistics.py",
        "basetemp": "scratch/_pt_ev_clk",
    },
    {
        "name": "provenance_attack_matrix",
        "file": "tests/test_stage0_6_26_3_provenance_attack_matrix.py",
        "basetemp": "scratch/_pt_ev_prov",
    },
    {
        "name": "metric_semantics",
        "file": "tests/test_stage0_6_26_3_metric_semantics.py",
        "basetemp": "scratch/_pt_ev_metric",
    },
    {
        "name": "evidence_registry",
        "file": "tests/test_stage0_6_26_3_evidence_registry.py",
        "basetemp": "scratch/_pt_ev_reg",
    },
]

def run_suite(suite_info: dict) -> dict:
    name = suite_info["name"]
    test_file = suite_info["file"]
    basetemp = suite_info["basetemp"]

    log_path = EVIDENCE_DIR / f"{name}.log"
    xml_path = EVIDENCE_DIR / f"{name}_junit.xml"

    cmd = [
        sys.executable,
        "-m",
        "pytest",
        f"--basetemp={basetemp}",
        f"--junitxml={str(xml_path)}",
        "-v",
        test_file,
    ]

    t0_iso = datetime.now(timezone.utc).isoformat()
    t0_perf = time.perf_counter()

    proc = subprocess.run(
        cmd,
        cwd=str(ROOT),
        capture_output=True,
        text=True,
    )

    t1_perf = time.perf_counter()
    t1_iso = datetime.now(timezone.utc).isoformat()
    duration_s = round(t1_perf - t0_perf, 4)

    # Write log
    full_output = f"=== COMMAND: {' '.join(cmd)} ===\n"
    full_output += f"=== START: {t0_iso} ===\n"
    full_output += f"=== END: {t1_iso} (Duration: {duration_s}s) ===\n"
    full_output += f"=== EXIT CODE: {proc.returncode} ===\n\n"
    full_output += "--- STDOUT ---\n"
    full_output += proc.stdout
    if proc.stderr:
        full_output += "\n--- STDERR ---\n"
        full_output += proc.stderr

    log_path.write_text(full_output, encoding="utf-8")

    # Parse JUnit XML if generated
    tests_count = 0
    failures_count = 0
    errors_count = 0
    skipped_count = 0
    if xml_path.exists():
        try:
            tree = ET.parse(xml_path)
            root = tree.getroot()
            # Root can be testsuites or testsuite
            suite_elem = root if root.tag == "testsuite" else root.find("testsuite")
            if suite_elem is not None:
                tests_count = int(suite_elem.attrib.get("tests", 0))
                failures_count = int(suite_elem.attrib.get("failures", 0))
                errors_count = int(suite_elem.attrib.get("errors", 0))
                skipped_count = int(suite_elem.attrib.get("skipped", 0))
        except Exception as e:
            print(f"[!] Error parsing JUnit XML {xml_path}: {e}")

    # Clean basetemp
    bt_path = ROOT / basetemp
    if bt_path.exists():
        try:
            shutil.rmtree(bt_path)
        except Exception:
            pass

    return {
        "suite_name": name,
        "test_file": test_file,
        "command": " ".join(cmd),
        "working_directory": str(ROOT),
        "python_executable": sys.executable,
        "python_version": sys.version,
        "start_time_utc": t0_iso,
        "end_time_utc": t1_iso,
        "duration_seconds": duration_s,
        "exit_code": proc.returncode,
        "tests_count": tests_count,
        "passed_count": tests_count - failures_count - errors_count - skipped_count,
        "failures_count": failures_count,
        "errors_count": errors_count,
        "skipped_count": skipped_count,
        "log_artifact": str(log_path.relative_to(ROOT)),
        "junit_xml_artifact": str(xml_path.relative_to(ROOT)),
    }

def main():
    print(f"[*] Initializing Evidence Directory: {EVIDENCE_DIR}")
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)

    suite_records = []
    for s in TEST_SUITES:
        print(f"[*] Running and capturing: {s['name']}...")
        rec = run_suite(s)
        suite_records.append(rec)
        print(f"    Exit: {rec['exit_code']} | Duration: {rec['duration_seconds']}s | "
              f"Passed: {rec['passed_count']}/{rec['tests_count']}")

    # Copy JSON evidence files
    json_artifacts = [
        "scratch/stage_0_6_26_3_clock_results.json",
        "scratch/stage_0_6_26_3_provenance_attack_results.json",
        "scratch/stage_0_6_26_3_evidence_registry.json",
        "scratch/stage_0_6_26_3_baseline_manifest.json",
    ]
    copied_artifacts = []
    for rel_path in json_artifacts:
        src = ROOT / rel_path
        if src.exists():
            dst = EVIDENCE_DIR / src.name
            shutil.copyfile(src, dst)
            copied_artifacts.append(str(dst.relative_to(ROOT)))
            print(f"[+] Staged JSON artifact: {dst.name}")
        else:
            print(f"[!] Warning: missing artifact {src}")

    manifest = {
        "milestone": "Stage 0.6.26.3",
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "evidence_directory": str(EVIDENCE_DIR.relative_to(ROOT)),
        "suite_executions": suite_records,
        "copied_artifacts": copied_artifacts,
        "totals": {
            "total_suites": len(suite_records),
            "total_tests": sum(s["tests_count"] for s in suite_records),
            "total_passed": sum(s["passed_count"] for s in suite_records),
            "total_failed": sum(s["failures_count"] for s in suite_records),
            "total_errors": sum(s["errors_count"] for s in suite_records),
            "total_skipped": sum(s["skipped_count"] for s in suite_records),
            "all_suites_exit_zero": all(s["exit_code"] == 0 for s in suite_records),
        }
    }

    manifest_file = EVIDENCE_DIR / "evidence_manifest.json"
    manifest_file.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"[+] Evidence manifest saved to: {manifest_file}")
    print(f"[+] Total Tests Executed & Captured: {manifest['totals']['total_passed']}/{manifest['totals']['total_tests']} passed.")

if __name__ == "__main__":
    main()
