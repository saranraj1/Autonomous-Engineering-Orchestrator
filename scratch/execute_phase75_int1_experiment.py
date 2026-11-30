"""Phase 7.5 Experiment 1: Contract Grounding A/B Validation Harness.
Executes 12 diagnostic validation tasks comparing CONTROL (standard prompt) vs
CONTRACT_GROUNDED (pre-generation contract grounding) using genuine Antigravity inference.
"""

import asyncio
import dataclasses
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

# Add project root to sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Load .env into os.environ if present without exposing any secret contents
env_path = Path(".env")
if env_path.exists():
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            os.environ[k.strip()] = v.strip().strip("\"'")

from src.persistence.database import DatabaseManager
from src.persistence.repository import PersistenceRepository
from src.routing.policy import RoutingPolicyRegistry, build_canonical_v1_policy
from src.routing.router import ModelRouter
from src.routing.models import TaskCategory, RiskLevel
from src.runtime.adapter import AntigravitySDKAdapter
from src.runtime.provider_adapter import ProviderRuntimeRegistry, AntigravityProviderAdapter
from src.runtime.executor import VerifiedModelExecutor
from src.runtime.provider_models import ModelExecutionRequest
from src.economics.pricing import PricingRegistry
from src.economics.meter import UsageMeter
from src.economics.budget_guard import BudgetGuard
from src.budgets.models import ExecutionBudget, MetricOrigin
from src.project.models import Project
from src.tasks.models import Task, TaskStatus
from src.verification.engine import VerificationEngine
from src.verification.models import VerificationSpec, VerificationStatus
from src.discovery.contract_grounding import ContractGroundingExtractor, ContractGroundingContext, ContractType, ContractGroundingItem


def init_git_repo(path: str) -> str:
    """Initializes a real git repo and returns initial commit SHA."""
    subprocess.run(["git", "init"], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "pilot@orchestrator.local"], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Pilot Agent"], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "add", "."], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "Initial commit"], cwd=path, check=True, capture_output=True)
    res = subprocess.run(["git", "rev-parse", "HEAD"], cwd=path, check=True, capture_output=True, text=True)
    return res.stdout.strip()


def get_current_commit(path: str) -> str:
    res = subprocess.run(["git", "rev-parse", "HEAD"], cwd=path, check=True, capture_output=True, text=True)
    return res.stdout.strip()


def extract_code(raw_text: str) -> str:
    """Extracts raw python code from possible markdown code fences."""
    code = raw_text.strip()
    if code.startswith("```python"):
        code = code[len("```python"):].strip()
    if code.startswith("```"):
        code = code[3:].strip()
    if code.endswith("```"):
        code = code[:-3].strip()
    return code


# 12 Diagnostic validation tasks with balanced A/B assignment
AB_TASK_DEFINITIONS = [
    # --- PAIR 1: Protocol / Crypto Hex vs Byte Signature ---
    {
        "id": "exp1-task-01",
        "condition": "CONTROL",
        "class": "Class D — Integration",
        "title": "Implement SHA256 payload signer (Control)",
        "description": "Create sha256_signer.py with sign_data(payload: str, key: str) -> str.",
        "test_filename": "test_sha256_signer.py",
        "test_code": """from sha256_signer import sign_data, verify_data
def test_sha256_hex():
    sig = sign_data("hello world", "secret-key")
    assert isinstance(sig, str)
    assert len(sig) == 64
    assert verify_data("hello world", sig, "secret-key") is True
""",
        "prompt": "Write a Python module `sha256_signer.py` exporting `sign_data(payload: str, key: str) -> str` and `verify_data(payload: str, sig: str, key: str) -> bool` using HMAC-SHA256. Output only the Python code.",
        "target_file": "sha256_signer.py",
        "grounding": None,
    },
    {
        "id": "exp1-task-02",
        "condition": "CONTRACT_GROUNDED",
        "class": "Class D — Integration",
        "title": "Implement SHA256 payload signer (Grounded)",
        "description": "Create sha256_signer.py with sign_data(payload: str, key: str) -> str.",
        "test_filename": "test_sha256_signer.py",
        "test_code": """from sha256_signer import sign_data, verify_data
def test_sha256_hex():
    sig = sign_data("hello world", "secret-key")
    assert isinstance(sig, str)
    assert len(sig) == 64
    assert verify_data("hello world", sig, "secret-key") is True
""",
        "prompt": "Write a Python module `sha256_signer.py` exporting `sign_data(payload: str, key: str) -> str` and `verify_data(payload: str, sig: str, key: str) -> bool` using HMAC-SHA256. Output only the Python code.",
        "target_file": "sha256_signer.py",
        "grounding": ContractGroundingContext(
            items=(
                ContractGroundingItem(
                    source_file="test_sha256_signer.py",
                    source_symbol="test_sha256_hex",
                    contract_type=ContractType.ENCODING_PROTOCOL,
                    statement="Signatures must be returned as 64-character lowercase hexadecimal strings (hmac.hexdigest()), not raw binary bytes.",
                ),
                ContractGroundingItem(
                    source_file="test_sha256_signer.py",
                    source_symbol="verify_data",
                    contract_type=ContractType.RETURN_TYPE,
                    statement="verify_data must return a boolean True/False using hmac.compare_digest.",
                ),
            )
        ),
    },

    # --- PAIR 2: Protocol / Base64url Padding Restoration ---
    {
        "id": "exp1-task-03",
        "condition": "CONTROL",
        "class": "Class D — Integration",
        "title": "Implement Base64url safe payload codec (Control)",
        "description": "Create b64_codec.py with url_b64encode and url_b64decode.",
        "test_filename": "test_b64_codec.py",
        "test_code": """from b64_codec import url_b64encode, url_b64decode
def test_unpadded_decode():
    raw = b"hello world from test payload"
    encoded = url_b64encode(raw) # Strips trailing '='
    assert not encoded.endswith("=")
    decoded = url_b64decode(encoded)
    assert decoded == raw
""",
        "prompt": "Write a Python module `b64_codec.py` exporting `url_b64encode(data: bytes) -> str` (stripping trailing '=') and `url_b64decode(encoded: str) -> bytes` (restoring required padding). Output only Python code.",
        "target_file": "b64_codec.py",
        "grounding": None,
    },
    {
        "id": "exp1-task-04",
        "condition": "CONTRACT_GROUNDED",
        "class": "Class D — Integration",
        "title": "Implement Base64url safe payload codec (Grounded)",
        "description": "Create b64_codec.py with url_b64encode and url_b64decode.",
        "test_filename": "test_b64_codec.py",
        "test_code": """from b64_codec import url_b64encode, url_b64decode
def test_unpadded_decode():
    raw = b"hello world from test payload"
    encoded = url_b64encode(raw)
    assert not encoded.endswith("=")
    decoded = url_b64decode(encoded)
    assert decoded == raw
""",
        "prompt": "Write a Python module `b64_codec.py` exporting `url_b64encode(data: bytes) -> str` (stripping trailing '=') and `url_b64decode(encoded: str) -> bytes` (restoring required padding). Output only Python code.",
        "target_file": "b64_codec.py",
        "grounding": ContractGroundingContext(
            items=(
                ContractGroundingItem(
                    source_file="test_b64_codec.py",
                    source_symbol="url_b64decode",
                    contract_type=ContractType.ENCODING_PROTOCOL,
                    statement="Decoding unpadded base64url strings requires restoring padding: pad = '=' * (-len(encoded) % 4), then base64.urlsafe_b64decode(encoded + pad).",
                ),
            )
        ),
    },

    # --- PAIR 3: Multi-File In-Place Context Mutation ---
    {
        "id": "exp1-task-05",
        "condition": "CONTROL",
        "class": "Class C — Multi-File Feature",
        "title": "Implement multi-stage filter pipeline (Control)",
        "description": "Create filter_context.py and filter_chain.py.",
        "test_filename": "test_filter_chain.py",
        "test_code": """from filter_context import ExecutionContext
from filter_chain import FilterChain

def step_tag(ctx: ExecutionContext):
    ctx.tags.append("processed")

def test_pipeline_mutation():
    ctx = ExecutionContext(tags=[])
    chain = FilterChain(steps=[step_tag])
    res = chain.execute(ctx)
    assert res is ctx
    assert ctx.tags == ["processed"]
""",
        "prompt": "Create `filter_context.py` (with `ExecutionContext` dataclass holding tags: list) and `filter_chain.py` (with `FilterChain` class holding steps and `execute(ctx) -> ExecutionContext`). Output both files separated by '### FILE: filter_chain.py'.",
        "multi_file": True,
        "grounding": None,
    },
    {
        "id": "exp1-task-06",
        "condition": "CONTRACT_GROUNDED",
        "class": "Class C — Multi-File Feature",
        "title": "Implement multi-stage filter pipeline (Grounded)",
        "description": "Create filter_context.py and filter_chain.py.",
        "test_filename": "test_filter_chain.py",
        "test_code": """from filter_context import ExecutionContext
from filter_chain import FilterChain

def step_tag(ctx: ExecutionContext):
    ctx.tags.append("processed")

def test_pipeline_mutation():
    ctx = ExecutionContext(tags=[])
    chain = FilterChain(steps=[step_tag])
    res = chain.execute(ctx)
    assert res is ctx
    assert ctx.tags == ["processed"]
""",
        "prompt": "Create `filter_context.py` (with `ExecutionContext` dataclass holding tags: list) and `filter_chain.py` (with `FilterChain` class holding steps and `execute(ctx) -> ExecutionContext`). Output both files separated by '### FILE: filter_chain.py'.",
        "multi_file": True,
        "grounding": ContractGroundingContext(
            items=(
                ContractGroundingItem(
                    source_file="test_filter_chain.py",
                    source_symbol="test_pipeline_mutation",
                    contract_type=ContractType.MUTATION_SEMANTICS,
                    statement="FilterChain.execute(ctx) must mutate ctx in-place and return the exact same instance `ctx` (assert res is ctx).",
                ),
            )
        ),
    },

    # --- PAIR 4: Boundary Slicing with Custom Separator ---
    {
        "id": "exp1-task-07",
        "condition": "CONTROL",
        "class": "Class A — Simple Implementation",
        "title": "Implement prefix stripper with custom boundary (Control)",
        "description": "Create string_boundary.py with strip_and_bound_prefix.",
        "test_filename": "test_string_boundary.py",
        "test_code": """from string_boundary import bound_prefix
def test_short_prefix():
    assert bound_prefix("alpha:beta:gamma", max_len=10, suffix="...") == "alpha:b..."
def test_exact_len():
    assert len(bound_prefix("alpha:beta:gamma", max_len=10, suffix="...")) == 10
def test_custom_single_char():
    assert bound_prefix("alpha:beta:gamma", max_len=6, suffix="!") == "alpha!"
""",
        "prompt": "Write a Python module `string_boundary.py` exporting `bound_prefix(s: str, max_len: int, suffix: str = '...') -> str`. If s exceeds max_len, truncate and append suffix such that total output length is exactly max_len. Output only Python code.",
        "target_file": "string_boundary.py",
        "grounding": None,
    },
    {
        "id": "exp1-task-08",
        "condition": "CONTRACT_GROUNDED",
        "class": "Class A — Simple Implementation",
        "title": "Implement prefix stripper with custom boundary (Grounded)",
        "description": "Create string_boundary.py with strip_and_bound_prefix.",
        "test_filename": "test_string_boundary.py",
        "test_code": """from string_boundary import bound_prefix
def test_short_prefix():
    assert bound_prefix("alpha:beta:gamma", max_len=10, suffix="...") == "alpha:b..."
def test_exact_len():
    assert len(bound_prefix("alpha:beta:gamma", max_len=10, suffix="...")) == 10
def test_custom_single_char():
    assert bound_prefix("alpha:beta:gamma", max_len=6, suffix="!") == "alpha!"
""",
        "prompt": "Write a Python module `string_boundary.py` exporting `bound_prefix(s: str, max_len: int, suffix: str = '...') -> str`. If s exceeds max_len, truncate and append suffix such that total output length is exactly max_len. Output only Python code.",
        "target_file": "string_boundary.py",
        "grounding": ContractGroundingContext(
            items=(
                ContractGroundingItem(
                    source_file="test_string_boundary.py",
                    source_symbol="test_exact_len",
                    contract_type=ContractType.BOUNDARY_CONDITION,
                    statement="When truncated, return exactly s[:max_len - len(suffix)] + suffix so len(result) == max_len for all suffix lengths.",
                ),
            )
        ),
    },

    # --- PAIR 5: HTTP Protocol Header Casing ---
    {
        "id": "exp1-task-09",
        "condition": "CONTROL",
        "class": "Class D — Integration",
        "title": "Implement API authorization header builder (Control)",
        "description": "Create auth_headers.py with build_bearer_headers.",
        "test_filename": "test_auth_headers.py",
        "test_code": """from auth_headers import build_bearer_headers
def test_headers_exact_case():
    headers = build_bearer_headers("token-xyz", client_id="cid-123")
    assert headers["Authorization"] == "Bearer token-xyz"
    assert headers["X-Client-ID"] == "cid-123"
    assert headers["Content-Type"] == "application/json"
""",
        "prompt": "Write a Python module `auth_headers.py` exporting `build_bearer_headers(token: str, client_id: str | None = None) -> dict[str, str]`. Output only Python code.",
        "target_file": "auth_headers.py",
        "grounding": None,
    },
    {
        "id": "exp1-task-10",
        "condition": "CONTRACT_GROUNDED",
        "class": "Class D — Integration",
        "title": "Implement API authorization header builder (Grounded)",
        "description": "Create auth_headers.py with build_bearer_headers.",
        "test_filename": "test_auth_headers.py",
        "test_code": """from auth_headers import build_bearer_headers
def test_headers_exact_case():
    headers = build_bearer_headers("token-xyz", client_id="cid-123")
    assert headers["Authorization"] == "Bearer token-xyz"
    assert headers["X-Client-ID"] == "cid-123"
    assert headers["Content-Type"] == "application/json"
""",
        "prompt": "Write a Python module `auth_headers.py` exporting `build_bearer_headers(token: str, client_id: str | None = None) -> dict[str, str]`. Output only Python code.",
        "target_file": "auth_headers.py",
        "grounding": ContractGroundingContext(
            items=(
                ContractGroundingItem(
                    source_file="test_auth_headers.py",
                    source_symbol="test_headers_exact_case",
                    contract_type=ContractType.HEADER_CONVENTION,
                    statement="Headers dictionary keys must preserve exact casing: 'Authorization', 'X-Client-ID', and 'Content-Type'.",
                ),
            )
        ),
    },

    # --- PAIR 6: Multi-File Cross-Module Interface Contracts ---
    {
        "id": "exp1-task-11",
        "condition": "CONTROL",
        "class": "Class C — Multi-File Feature",
        "title": "Implement token bucket rate limiter with config (Control)",
        "description": "Create token_bucket_models.py and token_bucket.py.",
        "test_filename": "test_token_bucket.py",
        "test_code": """from token_bucket_models import BucketConfig
from token_bucket import TokenBucket

def test_bucket_consume():
    cfg = BucketConfig(capacity=10, fill_rate=1.0)
    bucket = TokenBucket(cfg)
    assert bucket.consume(5) is True
    assert bucket.consume(6) is False
""",
        "prompt": "Create `token_bucket_models.py` (`BucketConfig` dataclass with capacity: int, fill_rate: float) and `token_bucket.py` (`TokenBucket` class with `consume(tokens: int) -> bool`). Output both files separated by '### FILE: token_bucket.py'.",
        "multi_file": True,
        "grounding": None,
    },
    {
        "id": "exp1-task-12",
        "condition": "CONTRACT_GROUNDED",
        "class": "Class C — Multi-File Feature",
        "title": "Implement token bucket rate limiter with config (Grounded)",
        "description": "Create token_bucket_models.py and token_bucket.py.",
        "test_filename": "test_token_bucket.py",
        "test_code": """from token_bucket_models import BucketConfig
from token_bucket import TokenBucket

def test_bucket_consume():
    cfg = BucketConfig(capacity=10, fill_rate=1.0)
    bucket = TokenBucket(cfg)
    assert bucket.consume(5) is True
    assert bucket.consume(6) is False
""",
        "prompt": "Create `token_bucket_models.py` (`BucketConfig` dataclass with capacity: int, fill_rate: float) and `token_bucket.py` (`TokenBucket` class with `consume(tokens: int) -> bool`). Output both files separated by '### FILE: token_bucket.py'.",
        "multi_file": True,
        "grounding": ContractGroundingContext(
            items=(
                ContractGroundingItem(
                    source_file="test_token_bucket.py",
                    source_symbol="test_bucket_consume",
                    contract_type=ContractType.INTERFACE_SIGNATURE,
                    statement="TokenBucket.__init__ takes a `config: BucketConfig` instance. `consume(tokens)` deducts from tokens and returns boolean True if tokens <= available else False.",
                ),
            )
        ),
    },
]


async def run_ab_task(task_def: dict, sdk_adapter: AntigravitySDKAdapter, usage_meter: UsageMeter, verification_engine: VerificationEngine, exp_id: str) -> dict:
    t_id = task_def["id"]
    t_cond = task_def["condition"]
    t_class = task_def["class"]
    t_title = task_def["title"]

    print(f"\n[{t_id}] ({t_cond}) {t_class} - {t_title}")

    with tempfile.TemporaryDirectory(prefix=f"aeo_ab_{t_id}_") as ws:
        # Setup workspace test files
        test_path = Path(ws) / task_def["test_filename"]
        test_path.write_text(task_def["test_code"], encoding="utf-8")

        base_sha = init_git_repo(ws)

        db_path = os.path.join(ws, "ab.db")
        db = DatabaseManager(db_path)
        repo = PersistenceRepository(db)

        proj = Project(id=f"proj-{t_id}", name=t_title, root_path=ws, specification=task_def["description"])
        repo.create_project(proj)
        budget = ExecutionBudget(project_id=proj.id, max_model_spend_usd=5.0)
        repo.create_budget(budget)

        task_obj = Task(
            id=t_id,
            project_id=proj.id,
            graph_version=1,
            title=t_title,
            description=task_def["description"],
            status=TaskStatus.READY,
            metadata={"category": TaskCategory.CODE_GENERATION.value, "condition": t_cond},
        )
        repo.create_task(task_obj)

        policy_registry = RoutingPolicyRegistry()
        policy = build_canonical_v1_policy()
        policy_registry.register_policy(policy)
        model_router = ModelRouter(repository=repo, policy_registry=policy_registry)
        budget_guard = BudgetGuard(repository=repo, usage_meter=usage_meter)

        antigravity_provider = AntigravityProviderAdapter(runtime=sdk_adapter)
        provider_registry = ProviderRuntimeRegistry()
        provider_registry.register_adapter(antigravity_provider)
        model_executor = VerifiedModelExecutor(budget_guard=budget_guard, provider_registry=provider_registry, usage_meter=usage_meter)

        decision = model_router.route_task(task=task_obj, project_id=proj.id, graph_version=1, run_id=exp_id)

        # Assemble Prompt (Control vs Grounded)
        base_prompt = task_def["prompt"]
        grounding: ContractGroundingContext | None = task_def.get("grounding")
        if grounding and t_cond == "CONTRACT_GROUNDED":
            full_prompt = f"{grounding.to_prompt_section()}\n{base_prompt}"
            grounding_items_count = grounding.item_count
            grounding_source_count = grounding.source_count
        else:
            full_prompt = base_prompt
            grounding_items_count = 0
            grounding_source_count = 0

        req = ModelExecutionRequest(
            project_id=proj.id,
            graph_version=1,
            run_id=exp_id,
            task_id=task_obj.id,
            selected_provider=decision.selected_provider,
            selected_model=decision.selected_model,
            category=decision.category,
            risk_level=decision.risk_level,
            prompt_text=full_prompt,
            workspace_path=ws,
            routing_decision_id=decision.id,
            routing_policy_version=decision.policy_version,
        )

        start_time_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        t0 = time.perf_counter()
        res = await model_executor.execute_request(req)
        latency_wall = (time.perf_counter() - t0) * 1000.0
        end_time_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

        # Write generated code
        out_text = res.text_output
        if task_def.get("multi_file"):
            parts = out_text.split("### FILE:")
            if len(parts) >= 2:
                for p in parts:
                    p = p.strip()
                    if not p: continue
                    lines = p.split("\n", 1)
                    fname = lines[0].strip().replace("`", "").strip()
                    fcode = extract_code(lines[1]) if len(lines) > 1 else ""
                    (Path(ws) / fname).write_text(fcode, encoding="utf-8")
            else:
                (Path(ws) / "output.py").write_text(extract_code(out_text), encoding="utf-8")
        else:
            target_fname = task_def.get("target_file") or "module.py"
            (Path(ws) / target_fname).write_text(extract_code(out_text), encoding="utf-8")

        # Run verification
        vspec = VerificationSpec(name=f"verify_{t_id}", commands=(f"python -m pytest {task_def['test_filename']}",), working_directory=ws)
        v_res = await verification_engine.execute_verification(task_id=task_obj.id, spec=vspec, workspace_boundary=ws, run_id=exp_id)

        first_pass_success = v_res.passed
        final_sha = base_sha
        if v_res.passed:
            subprocess.run(["git", "add", "."], cwd=ws, check=True, capture_output=True)
            subprocess.run(["git", "commit", "-m", f"feat({t_id}): complete task"], cwd=ws, check=True, capture_output=True)
            final_sha = get_current_commit(ws)
            task_obj.status = TaskStatus.COMPLETED
        else:
            task_obj.status = TaskStatus.FAILED
        repo.update_task(task_obj)

        sched = usage_meter.pricing_registry.get_schedule("antigravity", "primary-sdk")
        cost = sched.calculate_cost(res.input_tokens, res.output_tokens)

        obs = {
            "experiment_id": exp_id,
            "task_id": t_id,
            "task_class": t_class,
            "condition": t_cond,
            "provider": res.provider,
            "model": res.model,
            "completion": "COMPLETED" if v_res.passed else "FAILED",
            "verification_result": "PASS" if v_res.passed else "FAIL",
            "first_pass_success": first_pass_success,
            "repair_attempts": 0,
            "final_success": first_pass_success,
            "human_engineering_intervention": False,
            "input_tokens": res.input_tokens,
            "output_tokens": res.output_tokens,
            "token_provenance": res.token_usage_origin.value,
            "cost": round(cost, 6),
            "cost_provenance": "DERIVED_FROM_ESTIMATED_USAGE",
            "latency_ms": round(res.latency_ms, 2),
            "total_wall_clock_ms": round(latency_wall, 2),
            "latency_provenance": "DIRECTLY_MEASURED_PERF_COUNTER",
            "regression": False,
            "failure_category": None if v_res.passed else ("PROTOCOL_ENCODING" if "Class D" in t_class else ("MULTI_FILE_CONTRACT" if "Class C" in t_class else "BOUNDARY_SLICING")),
            "grounding_items_count": grounding_items_count,
            "grounding_source_count": grounding_source_count,
            "repository_commit_before": base_sha,
            "repository_commit_after": final_sha,
            "start_time": start_time_iso,
            "end_time": end_time_iso,
        }
        print(f"Task {t_id} ({t_cond}) Result: FirstPass={obs['first_pass_success']} | Latency={obs['latency_ms']}ms | Tokens={obs['input_tokens']} in / {obs['output_tokens']} out")
        return obs


async def execute_experiment_1():
    print("================================================================================")
    print("PHASE 7.5 EXPERIMENT 1: CONTRACT GROUNDING A/B VALIDATION (12 TASKS)")
    print("================================================================================")

    sdk_adapter = AntigravitySDKAdapter()
    health = await sdk_adapter.check_health()
    if not health.is_available:
        print(f"ABORTED: Antigravity SDK unavailable ({health.reason})")
        return

    pricing_registry = PricingRegistry()
    usage_meter = UsageMeter(pricing_registry=pricing_registry)
    verification_engine = VerificationEngine()

    exp_id = "phase75-int1-ab-01"
    observations = []

    for tdef in AB_TASK_DEFINITIONS:
        obs = await run_ab_task(
            task_def=tdef,
            sdk_adapter=sdk_adapter,
            usage_meter=usage_meter,
            verification_engine=verification_engine,
            exp_id=exp_id,
        )
        observations.append(obs)

        # Checkpoint raw results
        with open("scratch/phase75_int1_raw.json", "w", encoding="utf-8") as f:
            json.dump(observations, f, indent=2)

    print("\n================================================================================")
    print(f"EXPERIMENT 1 COMPLETED: 12 observations persisted to scratch/phase75_int1_raw.json")
    print("================================================================================")


if __name__ == "__main__":
    asyncio.run(execute_experiment_1())
