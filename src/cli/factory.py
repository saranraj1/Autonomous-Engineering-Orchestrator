"""Factory for building fully configured OrchestratorService instances for CLI usage."""

import os
from typing import Callable, Any
from src.persistence.database import DatabaseManager, create_database_backend, BaseDatabaseBackend
from src.persistence.repository import PersistenceRepository
from src.planner.interface import PlannerProvider
from src.planner.antigravity_provider import AntigravityPlannerProvider
from src.planner.engine import PlanningEngine
from src.review.identity import LocalOperatorIdentityProvider
from src.review.service import PlanReviewService
from src.runtime.interface import AgentRuntime
from src.runtime.adapter import (
    AntigravitySDKAdapter,
    AgyCLIAdapter,
    GeminiCLIAdapter,
)
from src.runtime.local_action_runtime import LocalWorkspaceActionRuntime
from src.checkpoints.manager import CheckpointManager
from src.verification.engine import VerificationEngine
from src.scheduler.single_task_loop import SingleTaskExecutionLoop
from src.scheduler.graph_scheduler import GraphExecutionScheduler
from src.service.orchestrator import OrchestratorService
from src.observability.events import OrchestrationEvent
from src.constitution.loader import ConstitutionLoader
from src.documentation.engine import LivingDocumentationEngine
from src.documentation.verifier import DocumentationVerifier
from src.economics.pricing import PricingRegistry
from src.economics.meter import UsageMeter
from src.economics.budget_guard import BudgetGuard
from src.routing.policy import RoutingPolicyRegistry, build_canonical_v1_policy
from src.routing.router import ModelRouter
from src.routing.dynamic_router import DynamicModelRouter
from src.distributed.gate import DistributedExecutionGate, evaluate_distributed_readiness
from src.distributed.lease_manager import LeaseManager
from src.distributed.node_registry import NodeRegistry
from src.distributed.dispatcher import DistributedTaskDispatcher
from src.runtime.custom_models import GLOBAL_MODEL_REGISTRY, ModelEndpointConfig
from src.runtime.provider_adapter import (
    ProviderRuntimeRegistry,
    AntigravityProviderAdapter,
    OllamaProviderAdapter,
    OpenAICompatibleProviderAdapter,
    MockProviderRuntimeAdapter,
    GeminiProviderAdapter,
    DahlInferenceProviderAdapter,
    CustomModelProviderAdapter,
    FallbackProviderAdapter,
    AgyCLIProviderAdapter,
    GeminiCLIProviderAdapter,
    probe_ollama_daemon,
    select_preferred_ollama_model,
)
from src.runtime.resilient_runtime import ResilientAgentRuntime, LLMDrivenActionRuntime
from src.runtime.executor import VerifiedModelExecutor
from src.intelligence.analyzer import ExecutionIntelligenceEngine
from src.worktree.manager import WorktreeManager
from src.worktree.models import IntegrationPolicy, CleanupPolicy


def _load_dotenv_safe(env_path: str = ".env") -> None:
    """Loads environment defaults from .env without overriding explicit shell/test variables."""
    if not os.path.exists(env_path):
        return
    try:
        from dotenv import load_dotenv
        load_dotenv(dotenv_path=env_path, override=False)
        return
    except Exception:
        pass
    try:
        with open(env_path, "r", encoding="utf-8", errors="ignore") as f:
            for raw_line in f:
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, val = line.split("=", 1)
                key = key.strip()
                val = val.strip()
                if len(val) >= 2 and ((val[0] == val[-1] == '"') or (val[0] == val[-1] == "'")):
                    val = val[1:-1]
                if key:
                    os.environ.setdefault(key, val)
    except OSError:
        pass


def build_orchestrator_service(
    db_path: str | None = None,
    planner_provider: PlannerProvider | None = None,
    runtime: AgentRuntime | None = None,
    event_sink: Callable[[OrchestrationEvent], None] | None = None,
    override_operator_id: str | None = None,
    enable_int5_recovery: bool | None = None,
    max_repair_attempts: int | None = None,
    worktree_manager: WorktreeManager | None = None,
    integration_policy: IntegrationPolicy | None = None,
    cleanup_policy: CleanupPolicy | None = None,
    worker_bridge: Any | None = None,
    distributed_coordinator: Any | None = None,
) -> tuple[OrchestratorService, Any]:
    """Constructs an authoritative OrchestratorService and its supporting database manager."""
    _load_dotenv_safe()

    resolved_db_path = (
        db_path
        or os.environ.get("AEO_DATABASE_URL")
        or os.environ.get("DATABASE_URL")
        or os.environ.get("AEO_DB_PATH", "orchestrator.db")
    )
    db_manager = create_database_backend(target=resolved_db_path)
    repository = PersistenceRepository(db_manager)

    effective_int5 = (
        enable_int5_recovery
        if enable_int5_recovery is not None
        else (os.environ.get("AEO_INT5_RECOVERY_ENABLED", "").lower() in ("true", "1", "yes"))
    )
    effective_max_repair = max_repair_attempts if max_repair_attempts is not None else 1

    effective_worktree_mgr = worktree_manager or WorktreeManager(repository=repository, require_direct_merge_authorization=True)
    raw_integ = os.environ.get("AEO_INTEGRATION_POLICY", "").strip().upper()
    if integration_policy is not None:
        effective_integ_policy = integration_policy
    elif raw_integ in ("DIRECT_MERGE", "DIRECT"):
        effective_integ_policy = IntegrationPolicy.DIRECT_MERGE
    elif raw_integ in ("MANUAL_REVIEW", "MANUAL"):
        effective_integ_policy = IntegrationPolicy.MANUAL_REVIEW
    else:
        effective_integ_policy = IntegrationPolicy.MANUAL_REVIEW

    effective_cleanup_policy = cleanup_policy or CleanupPolicy.PRUNE_COMPLETED

    GLOBAL_MODEL_REGISTRY.load_from_environment()

    gemini_ep = GLOBAL_MODEL_REGISTRY.get_endpoint("gemini")
    gemini_model_id = (gemini_ep.model_id if gemini_ep else None) or os.environ.get("GEMINI_MODEL", "gemini-3.1-pro-preview")
    gemini_adapter = GeminiProviderAdapter(endpoint_config=gemini_ep, default_model=gemini_model_id) if gemini_ep else GeminiProviderAdapter(default_model=gemini_model_id)

    dahl_ep = GLOBAL_MODEL_REGISTRY.get_endpoint("dahl")
    dahl_model_id = (dahl_ep.model_id if dahl_ep else None) or os.environ.get("DAHL_MODEL", "deepseek-ai/DeepSeek-V4-Flash-0731")
    dahl_adapter = DahlInferenceProviderAdapter(endpoint_config=dahl_ep, default_model=dahl_model_id) if dahl_ep else DahlInferenceProviderAdapter(default_model=dahl_model_id)

    custom_adapter = CustomModelProviderAdapter(registry=GLOBAL_MODEL_REGISTRY)

    ollama_ep = GLOBAL_MODEL_REGISTRY.get_endpoint("ollama")
    ollama_base_url = (ollama_ep.base_url if ollama_ep and ollama_ep.base_url else None) or os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
    ollama_cfg_model = os.environ.get("OLLAMA_MODEL", "").strip() or (ollama_ep.model_id if ollama_ep else None) or "qwen2.5-coder:7b"
    runtime_mode_precheck = os.environ.get("AEO_RUNTIME", "").strip().lower()
    if runtime is None and runtime_mode_precheck not in ("local", "action", "workspace"):
        ollama_ok, ollama_models, _ = probe_ollama_daemon(ollama_base_url, timeout_seconds=0.8)
    else:
        ollama_ok, ollama_models = False, []
    ollama_model_id = select_preferred_ollama_model(ollama_models, configured=ollama_cfg_model)
    ollama_adapter = OllamaProviderAdapter(
        base_url=ollama_base_url,
        is_available=ollama_ok,
        use_live_http=True,
        default_model=ollama_model_id,
        auto_probe=(runtime_mode_precheck not in ("local", "action", "workspace")),
    )

    if runtime is not None:
        effective_runtime = runtime
    else:
        runtime_mode = runtime_mode_precheck
        if runtime_mode in ("sdk", "antigravity"):
            effective_runtime = AntigravitySDKAdapter()
        elif runtime_mode in ("agy-cli", "agy", "antigravity-cli", "cli"):
            effective_runtime = AgyCLIAdapter()
        elif runtime_mode in ("gemini-cli",):
            effective_runtime = GeminiCLIAdapter()
        elif runtime_mode in ("ollama",):
            effective_runtime = LLMDrivenActionRuntime(
                provider_adapter=ollama_adapter,
                model_name=ollama_model_id,
                runtime_name="ollama",
            )
        elif runtime_mode in ("local", "action", "workspace"):
            effective_runtime = LocalWorkspaceActionRuntime()
        elif runtime_mode == "gemini":
            effective_runtime = LLMDrivenActionRuntime(
                provider_adapter=gemini_adapter,
                model_name=gemini_model_id,
                runtime_name="gemini",
            )
        elif runtime_mode == "dahl":
            effective_runtime = LLMDrivenActionRuntime(
                provider_adapter=dahl_adapter,
                model_name=dahl_model_id,
                runtime_name="dahl",
            )
        elif runtime_mode == "custom":
            custom_name = os.environ.get("CUSTOM_MODEL_NAME")
            effective_runtime = LLMDrivenActionRuntime(
                provider_adapter=custom_adapter,
                model_name=custom_name,
                runtime_name="custom",
            )
        else:
            # Resilient fallback chain: SDK -> API-key pools -> signed-in CLI subscriptions -> local Ollama -> local workspace
            tiers = [AntigravitySDKAdapter()]
            tier_names = ["antigravity-sdk"]

            if gemini_ep or os.environ.get("GEMINI_API_KEY") or os.environ.get("GEMINI_API_KEYS"):
                tiers.append(
                    LLMDrivenActionRuntime(
                        provider_adapter=gemini_adapter,
                        model_name=gemini_model_id,
                        runtime_name="gemini",
                    )
                )
                tier_names.append("gemini-direct")

            if dahl_ep or os.environ.get("DAHL_API_KEY") or os.environ.get("DAHL_API_KEYS"):
                tiers.append(
                    LLMDrivenActionRuntime(
                        provider_adapter=dahl_adapter,
                        model_name=dahl_model_id,
                        runtime_name="dahl-inference",
                    )
                )
                tier_names.append("dahl-inference")

            agy_cli = AgyCLIAdapter()
            if agy_cli.resolve_cli_path():
                tiers.append(agy_cli)
                tier_names.append("agy-cli")

            gemini_cli = GeminiCLIAdapter()
            if gemini_cli.resolve_cli_path():
                tiers.append(gemini_cli)
                tier_names.append("gemini-cli")

            if ollama_ok:
                tiers.append(
                    LLMDrivenActionRuntime(
                        provider_adapter=ollama_adapter,
                        model_name=ollama_model_id,
                        runtime_name="ollama",
                    )
                )
                tier_names.append("ollama")

            tiers.append(LocalWorkspaceActionRuntime())
            tier_names.append("local-action")

            effective_runtime = ResilientAgentRuntime(runtimes=tiers, tier_names=tier_names)

    planner_pid = getattr(effective_runtime, "runtime_name", None) or (
        runtime_mode_precheck if runtime_mode_precheck not in ("", "auto") else "antigravity-sdk"
    )
    planner_model = (
        getattr(effective_runtime, "model_name", None)
        or (os.environ.get("GEMINI_MODEL") if planner_pid == "gemini" else None)
        or os.environ.get("ANTIGRAVITY_MODEL", "gemini-3.1-pro-preview")
    )
    effective_provider = planner_provider or AntigravityPlannerProvider(
        runtime=effective_runtime,
        provider_id=planner_pid,
        model_name=planner_model,
    )
    planning_engine = PlanningEngine(repo=repository, provider=effective_provider)

    identity_provider = LocalOperatorIdentityProvider(override_operator_id=override_operator_id)
    review_service = PlanReviewService(repo=repository, identity_provider=identity_provider)

    checkpoint_manager = CheckpointManager(repository=repository)
    verification_engine = VerificationEngine()

    # Phase 4 Subsystems Initialization
    from src.economics.models import PricingSchedule, UnboundedPricingError

    pricing_registry = PricingRegistry()
    for ep in GLOBAL_MODEL_REGISTRY.list_endpoints():
        try:
            pricing_registry.get_schedule(ep.provider, ep.model_id)
        except UnboundedPricingError:
            is_local_url = bool(
                ep.base_url and ("127.0.0.1" in ep.base_url or "localhost" in ep.base_url.lower())
            )
            pricing_registry.register_schedule(
                PricingSchedule(
                    version=pricing_registry.default_version,
                    provider=ep.provider,
                    model=ep.model_id,
                    input_cost_per_1k_tokens=0.0 if is_local_url else 0.002,
                    output_cost_per_1k_tokens=0.0 if is_local_url else 0.006,
                    base_request_cost=0.0,
                )
            )
    usage_meter = UsageMeter(pricing_registry=pricing_registry)
    budget_guard = BudgetGuard(repository=repository, usage_meter=usage_meter)

    policy_registry = RoutingPolicyRegistry()
    canonical_policy = build_canonical_v1_policy()
    policy_registry.register_policy(canonical_policy)
    policy_registry.load_from_directory(".agent/policies", fail_closed=False)

    use_dynamic_routing = os.environ.get("AEO_DYNAMIC_ROUTING", "true").strip().lower() in ("1", "true", "yes")
    runtime_mode_env = os.environ.get("AEO_RUNTIME", "").strip().lower()
    if use_dynamic_routing:
        agy_model_cand = os.environ.get("AGY_MODEL", "").strip() or "agy-subscription"
        gem_cli_model_cand = os.environ.get("GEMINI_CLI_MODEL", "").strip() or "gemini-cli-subscription"
        if runtime is not None or runtime_mode_env in ("local", "action", "workspace", "sdk", "antigravity"):
            candidate_pool: list[tuple[str, str]] = [("antigravity", os.environ.get("ANTIGRAVITY_MODEL", "primary-sdk"))]
        elif runtime_mode_env in ("agy-cli", "agy", "antigravity-cli", "cli"):
            candidate_pool = [("agy-cli", agy_model_cand), ("antigravity", os.environ.get("ANTIGRAVITY_MODEL", "primary-sdk"))]
        elif runtime_mode_env == "gemini-cli":
            candidate_pool = [("gemini-cli", gem_cli_model_cand), ("antigravity", os.environ.get("ANTIGRAVITY_MODEL", "primary-sdk"))]
        elif runtime_mode_env == "gemini":
            candidate_pool = [("gemini", gemini_model_id), ("antigravity", os.environ.get("ANTIGRAVITY_MODEL", "primary-sdk"))]
        elif runtime_mode_env == "dahl":
            candidate_pool = [("dahl", dahl_model_id), ("antigravity", os.environ.get("ANTIGRAVITY_MODEL", "primary-sdk"))]
        elif runtime_mode_env == "ollama":
            candidate_pool = [("ollama", ollama_model_id), ("antigravity", os.environ.get("ANTIGRAVITY_MODEL", "primary-sdk"))]
        elif runtime_mode_env == "custom" and os.environ.get("CUSTOM_MODEL_NAME"):
            candidate_pool = [
                (os.environ.get("CUSTOM_MODEL_PROVIDER", "openai_compatible"), os.environ["CUSTOM_MODEL_NAME"]),
                ("antigravity", os.environ.get("ANTIGRAVITY_MODEL", "primary-sdk")),
            ]
        else:
            candidate_pool = [("antigravity", os.environ.get("ANTIGRAVITY_MODEL", "primary-sdk"))]
            if gemini_ep or os.environ.get("GEMINI_API_KEY") or os.environ.get("GEMINI_API_KEYS"):
                candidate_pool.append(("gemini", gemini_model_id))
            if dahl_ep or os.environ.get("DAHL_API_KEY") or os.environ.get("DAHL_API_KEYS"):
                candidate_pool.append(("dahl", dahl_model_id))
            if AgyCLIAdapter().resolve_cli_path():
                candidate_pool.append(("agy-cli", agy_model_cand))
            if GeminiCLIAdapter().resolve_cli_path():
                candidate_pool.append(("gemini-cli", gem_cli_model_cand))
            if ollama_ok:
                candidate_pool.append(("ollama", ollama_model_id))
            for ep in GLOBAL_MODEL_REGISTRY.list_endpoints():
                if ep.name in ("gemini", "dahl", "ollama"):
                    continue
                if ep.key_count() > 0 or ep.base_url:
                    candidate_pool.append((ep.provider, ep.model_id))
        model_router: ModelRouter | DynamicModelRouter = DynamicModelRouter(
            repository=repository,
            policy_registry=policy_registry,
            default_candidate_pool=candidate_pool,
        )
    else:
        model_router = ModelRouter(
            repository=repository,
            policy_registry=policy_registry,
        )

    db_backend = getattr(db_manager, "backend", db_manager)
    node_registry = NodeRegistry()
    lease_manager = LeaseManager(default_duration_seconds=60)
    distributed_dispatcher = DistributedTaskDispatcher(
        node_registry=node_registry,
        lease_manager=lease_manager,
    )
    req_mtls = os.environ.get("AEO_DISTRIBUTED_REQUIRE_MTLS", "false").strip().lower() in ("1", "true", "yes")
    distributed_gate_obj = DistributedExecutionGate(
        db_backend=db_backend,
        node_registry=node_registry,
        require_mtls=req_mtls,
    )
    distributed_gate = distributed_gate_obj.evaluate(require_distributed=False)

    agy_cli_adapter = AgyCLIProviderAdapter()
    gemini_cli_adapter = GeminiCLIProviderAdapter()
    agy_model_label = os.environ.get("AGY_MODEL", "").strip() or "agy-subscription"
    gem_cli_model_label = os.environ.get("GEMINI_CLI_MODEL", "").strip() or "gemini-cli-subscription"

    for cli_prov, cli_mod in (("agy-cli", agy_model_label), ("gemini-cli", gem_cli_model_label), ("ollama", ollama_model_id)):
        try:
            pricing_registry.get_schedule(cli_prov, cli_mod)
        except UnboundedPricingError:
            pricing_registry.register_schedule(
                PricingSchedule(
                    version=pricing_registry.default_version,
                    provider=cli_prov,
                    model=cli_mod,
                    input_cost_per_1k_tokens=0.0,
                    output_cost_per_1k_tokens=0.0,
                    base_request_cost=0.0,
                )
            )

    provider_registry = ProviderRuntimeRegistry()
    primary_adapter = AntigravityProviderAdapter(runtime=effective_runtime)
    provider_registry.register_adapter(primary_adapter)
    provider_registry.register_adapter(agy_cli_adapter)
    provider_registry.register_adapter(gemini_cli_adapter)
    provider_registry.register_adapter(gemini_adapter)
    provider_registry.register_adapter(dahl_adapter)
    provider_registry.register_adapter(custom_adapter)
    known_providers = {"antigravity", "agy-cli", "gemini-cli", "gemini", "dahl", "custom", "ollama", "anthropic", "google", "mock", "fallback"}
    for ep in GLOBAL_MODEL_REGISTRY.list_endpoints():
        if ep.provider not in known_providers:
            known_providers.add(ep.provider)
            if ep.provider == "gemini":
                provider_registry.register_adapter(GeminiProviderAdapter(endpoint_config=ep, provider_name=ep.provider))
            else:
                provider_registry.register_adapter(DahlInferenceProviderAdapter(endpoint_config=ep, provider_name=ep.provider))

    # Composite fallback adapter across providers
    fallback_chain = [primary_adapter, gemini_adapter, dahl_adapter, agy_cli_adapter, gemini_cli_adapter, ollama_adapter, custom_adapter]
    fallback_adapter = FallbackProviderAdapter(adapters=fallback_chain)
    provider_registry.register_adapter(fallback_adapter)

    provider_registry.register_adapter(ollama_adapter)
    anthropic_key = os.environ.get("ANTHROPIC_API_KEY")
    anthropic_url = os.environ.get("ANTHROPIC_BASE_URL")
    provider_registry.register_adapter(
        OpenAICompatibleProviderAdapter(
            provider_name="anthropic",
            api_key=anthropic_key,
            base_url=anthropic_url,
            is_healthy=bool(anthropic_key and anthropic_url),
        )
    )
    if gemini_adapter.config.key_count() > 0:
        provider_registry.register_adapter(
            GeminiProviderAdapter(
                endpoint_config=gemini_ep,
                default_model=gemini_model_id,
                provider_name="google",
            )
            if gemini_ep
            else GeminiProviderAdapter(default_model=gemini_model_id, provider_name="google")
        )
    else:
        provider_registry.register_adapter(
            OpenAICompatibleProviderAdapter(provider_name="google", is_healthy=False)
        )
    provider_registry.register_adapter(MockProviderRuntimeAdapter())

    model_executor = VerifiedModelExecutor(
        budget_guard=budget_guard,
        provider_registry=provider_registry,
        usage_meter=usage_meter,
    )

    intelligence_engine = ExecutionIntelligenceEngine(repository=repository)
    constitution_loader = ConstitutionLoader()

    single_task_loop = SingleTaskExecutionLoop(
        repository=repository,
        runtime=effective_runtime,
        verification_engine=verification_engine,
        checkpoint_manager=checkpoint_manager,
        event_listener=event_sink,
        model_router=model_router,
        model_executor=model_executor,
        constitution_loader=constitution_loader,
        enable_int5_recovery=effective_int5,
        max_repair_attempts=effective_max_repair,
        worktree_manager=effective_worktree_mgr,
        integration_policy=effective_integ_policy,
        cleanup_policy=effective_cleanup_policy,
        worker_bridge=worker_bridge,
    )

    doc_verifier = DocumentationVerifier(verification_engine=verification_engine)
    doc_engine = LivingDocumentationEngine(
        repository=repository,
        verifier=doc_verifier,
        event_listener=event_sink,
    )

    scheduler = GraphExecutionScheduler(
        repository=repository,
        runtime=effective_runtime,
        verification_engine=verification_engine,
        checkpoint_manager=checkpoint_manager,
        single_task_loop=single_task_loop,
        event_listener=event_sink,
        model_router=model_router,
        model_executor=model_executor,
        constitution_loader=constitution_loader,
        enable_int5_recovery=effective_int5,
        max_repair_attempts=effective_max_repair,
        worktree_manager=effective_worktree_mgr,
        integration_policy=effective_integ_policy,
        cleanup_policy=effective_cleanup_policy,
        worker_bridge=worker_bridge,
        distributed_gate=distributed_gate_obj,
        distributed_coordinator=distributed_coordinator,
        budget_guard=budget_guard,
        doc_engine=doc_engine,
    )

    service = OrchestratorService(
        repository=repository,
        planning_engine=planning_engine,
        review_service=review_service,
        scheduler=scheduler,
        doc_engine=doc_engine,
        constitution_loader=constitution_loader,
        event_sink=event_sink,
        budget_guard=budget_guard,
        model_router=model_router,
        model_executor=model_executor,
        intelligence_engine=intelligence_engine,
        worktree_manager=effective_worktree_mgr,
        integration_policy=effective_integ_policy,
        cleanup_policy=effective_cleanup_policy,
        worker_bridge=worker_bridge,
        distributed_gate=distributed_gate_obj,
        node_registry=node_registry,
        lease_manager=lease_manager,
        distributed_dispatcher=distributed_dispatcher,
        distributed_coordinator=distributed_coordinator,
    )
    service.distributed_gate = distributed_gate  # type: ignore[attr-defined]

    return service, db_manager
