import asyncio
import os
os.environ["TEMPORARILY_DISABLE_PROTOBUF_VERSION_CHECK"] = "true"
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from experiments.scratch.execute_phase8d_pilot import create_task_specs
from src.policies.confinement import is_command_permitted
from src.verification.engine import VerificationEngine
from src.verification.models import VerificationSpec, VerificationStatus


def test_deterministic_proof():
    print("================================================================================")
    print("DETERMINISTIC VERIFICATION PROOF: PHASE 8D VERIFICATION PATH")
    print("================================================================================")

    # 1. Inspect all 15 task specifications
    tasks = create_task_specs()
    assert len(tasks) == 15, f"Expected 15 tasks, got {len(tasks)}"
    print(f"Loaded {len(tasks)} task specifications.")

    v_spec_default = VerificationSpec()
    engine = VerificationEngine()

    print("\n--- 1. Inspecting All 15 Verification Commands ---")
    for i, t in enumerate(tasks):
        assert len(t.verification_commands) == 1, f"Task {t.id} has != 1 verification command"
        cmd = t.verification_commands[0]
        print(f"[{i+1:02d}] {t.id:15s}: {cmd}")

        # Assert correct format
        assert cmd.startswith("python -m pytest "), f"Command for {t.id} does not start with 'python -m pytest '"
        assert not os.path.isabs(cmd.split()[0]), f"Command for {t.id} uses absolute interpreter path: {cmd}"
        assert ":" not in cmd.split()[0] and "\\" not in cmd.split()[0], f"Command {cmd} contains path separators in executable"

        # Confinement check
        permitted, reason = is_command_permitted(cmd, list(v_spec_default.allowed_commands))
        print(f"     Allowlist evaluation: permitted={permitted} | reason={reason}")
        assert permitted is True, f"Allowlist rejected command for {t.id}: {reason}"

    print("\n[CONFIRMED]: All 15 commands strictly conform to allowlisted 'python -m pytest <test_file>'.")

    # 2. Task 01 known-correct implementation proof
    print("\n--- 2. Task 01 Known-Correct Implementation ---")
    spec0 = tasks[0]
    with tempfile.TemporaryDirectory(prefix="test_t01_good_") as tmp_dir:
        for rel_path, content in spec0.initial_files.items():
            full = os.path.join(tmp_dir, rel_path)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w", encoding="utf-8") as f:
                f.write(content)

        # Write correct implementation
        with open(os.path.join(tmp_dir, "case_dict.py"), "w", encoding="utf-8") as f:
            f.write('''
class CaseInsensitiveDict(dict):
    def __init__(self, *args, **kwargs):
        super().__init__()
        self._keys = {}
        self.update(*args, **kwargs)
    def __setitem__(self, key, value):
        k_lower = key.lower() if isinstance(key, str) else key
        self._keys[k_lower] = key
        super().__setitem__(k_lower, value)
    def __getitem__(self, key):
        k_lower = key.lower() if isinstance(key, str) else key
        return super().__getitem__(k_lower)
    def __contains__(self, key):
        k_lower = key.lower() if isinstance(key, str) else key
        return super().__contains__(k_lower)
    def __delitem__(self, key):
        k_lower = key.lower() if isinstance(key, str) else key
        del self._keys[k_lower]
        super().__delitem__(k_lower)
    def keys(self):
        return list(self._keys.values())
    def __iter__(self):
        return iter(self._keys.values())
''')

        v_spec = VerificationSpec(
            name=f"verify_{spec0.id}_good",
            commands=tuple(spec0.verification_commands),
            timeout_seconds=30.0,
            working_directory=tmp_dir,
        )
        res_good = asyncio.run(engine.execute_verification(spec0.id, v_spec, tmp_dir))
        print(f"Task 01 Good Result: passed={res_good.passed} | status={res_good.status}")
        print(f"Command exit code: {res_good.command_results[0].exit_code}")
        print(f"Command stdout snip: {res_good.command_results[0].stdout.strip()[:160]}")
        assert res_good.passed is True
        assert res_good.status == VerificationStatus.PASS
        assert res_good.command_results[0].status == VerificationStatus.PASS
        assert res_good.command_results[0].exit_code == 0
        assert "passed" in res_good.command_results[0].stdout
    print("[PASS CONFIRMED]: Task 01 known-correct implementation passed pytest.")

    # 3. Task 01 known-bad implementation proof
    print("\n--- 3. Task 01 Intentionally Incorrect Implementation ---")
    with tempfile.TemporaryDirectory(prefix="test_t01_bad_") as tmp_dir:
        for rel_path, content in spec0.initial_files.items():
            full = os.path.join(tmp_dir, rel_path)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w", encoding="utf-8") as f:
                f.write(content)

        # Write broken implementation that fails assertions
        with open(os.path.join(tmp_dir, "case_dict.py"), "w", encoding="utf-8") as f:
            f.write('''
class CaseInsensitiveDict(dict):
    # Completely broken: does not handle case insensitivity
    pass
''')

        v_spec = VerificationSpec(
            name=f"verify_{spec0.id}_bad",
            commands=tuple(spec0.verification_commands),
            timeout_seconds=30.0,
            working_directory=tmp_dir,
        )
        res_bad = asyncio.run(engine.execute_verification(spec0.id, v_spec, tmp_dir))
        print(f"Task 01 Bad Result: passed={res_bad.passed} | status={res_bad.status}")
        print(f"Command exit code: {res_bad.command_results[0].exit_code}")
        print(f"Command stderr snip: {res_bad.command_results[0].stderr.strip()[:160]}")
        assert res_bad.passed is False
        assert res_bad.status == VerificationStatus.FAIL
        assert res_bad.status != VerificationStatus.BLOCKED
        assert res_bad.command_results[0].status == VerificationStatus.FAIL
        assert res_bad.command_results[0].exit_code != 0
    print("[FAIL CONFIRMED]: Task 01 known-bad implementation produced FAIL (NOT BLOCKED).")

    # 4. Exercise all 15 verification commands against initial fixtures
    print("\n--- 4. Exercising All 15 Commands Against Initial Fixtures ---")
    for i, t in enumerate(tasks):
        with tempfile.TemporaryDirectory(prefix=f"test_all_{t.id}_") as tmp_dir:
            for rel_path, content in t.initial_files.items():
                full = os.path.join(tmp_dir, rel_path)
                os.makedirs(os.path.dirname(full), exist_ok=True)
                with open(full, "w", encoding="utf-8") as f:
                    f.write(content)

            v_spec = VerificationSpec(
                name=f"verify_{t.id}_fixture",
                commands=tuple(t.verification_commands),
                timeout_seconds=30.0,
                working_directory=tmp_dir,
            )
            res = asyncio.run(engine.execute_verification(t.id, v_spec, tmp_dir))
            cmd_res = res.command_results[0]
            print(f"[{i+1:02d}] {t.id:15s}: status={res.status.value} (NOT BLOCKED: {res.status != VerificationStatus.BLOCKED}) | pytest invoked (exit_code={cmd_res.exit_code})")
            # The critical check: status must NOT be BLOCKED. It will be FAIL or PASS depending on fixture state.
            assert res.status != VerificationStatus.BLOCKED, f"Task {t.id} verification was BLOCKED!"
            assert cmd_res.status != VerificationStatus.BLOCKED, f"Task {t.id} command was BLOCKED!"
            assert cmd_res.exit_code in (0, 1, 2), f"Unexpected exit code {cmd_res.exit_code} (expected 0, 1, or 2 from pytest)"
            assert cmd_res.status in (VerificationStatus.PASS, VerificationStatus.FAIL)

    print("\n================================================================================")
    print("ALL 15 TASKS VERIFIED: PYTEST REACHES OS SUBPROCESS EXECUTION SUCESSFULLY.")
    print("================================================================================")


if __name__ == "__main__":
    test_deterministic_proof()
