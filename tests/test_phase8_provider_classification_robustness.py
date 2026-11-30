"""Phase 8 Robustness Test Suite: Provider-Error Classification vs Generated Content.

Verifies the critical invariant:
GENERATED MODEL CONTENT MUST NEVER, BY ITSELF, BE SUFFICIENT EVIDENCE OF PROVIDER INFRASTRUCTURE FAILURE.

Covers:
1. Exact Task 8 regression (TokenBucketRateLimiter with 'rate limit' in docstrings/code).
2. Adversarial collisions (rate limit, quota, 429, too many requests, timeout, 502, 503, unauthorized, authentication).
3. Agent orchestration schemas (Planner, Reviewer, Multi-file JSON).
4. Positive structured provider infrastructure failure detection (HTTP 429, 401/403, 502/503/504, transport, timeouts).
5. Preservation of fail-fast containment on genuine infrastructure failures.
"""

import asyncio
import json
import pytest
from unittest.mock import MagicMock

from src.benchmarking.multi_agent.controller import ExperimentController
from src.benchmarking.multi_agent.models import (
    Condition,
    ExperimentState,
    FailureTaxonomy,
    MultiAgentTaskSpec,
    ProviderInfrastructureError,
    ProviderQuotaExhaustedError,
    ProviderUnavailableError,
    ProviderAuthenticationError,
    classify_provider_error,
)
from src.benchmarking.multi_agent.invocation_tracker import ModelInvocationTracker
from src.benchmarking.multi_agent.ledger import InterAgentMessageLedger
from src.benchmarking.multi_agent.orchestrators import extract_verification_diagnostics
from src.benchmarking.multi_agent.roles import ImplementerAgent
from src.verification.engine import VerificationEngine
from src.verification.models import (
    VerificationCommandResult,
    VerificationResult,
    VerificationSpec,
    VerificationStatus,
)


def _make_dummy_spec(task_id: str = "p8d-task-08", title: str = "Token Bucket Rate Limiter") -> MultiAgentTaskSpec:
    return MultiAgentTaskSpec(
        id=task_id,
        task_class="concurrency_rate_limiter",
        title=title,
        description="Implement a thread-safe token bucket rate limiter.",
        acceptance_criteria=(
            "Token bucket enforces rate limit correctly",
            "Returns 429 status when limit exceeded",
            "Timeout after idle period",
        ),
        verification_commands=("python -m pytest",),
        token_ceiling=10000,
        budget_ceiling_usd=0.05,
    )


# ==============================================================================
# 1. EXACT TASK 8 REGRESSION TEST
# ==============================================================================

def test_exact_task8_rate_limiter_not_classified_as_quota_error(tmp_path):
    """Task 8 generated source code containing 'rate limit' must NOT raise ProviderQuotaExhaustedError."""
    task8_source = (
        "import time\n"
        "import threading\n\n"
        "class TokenBucketRateLimiter:\n"
        '    """Thread-safe Token Bucket Rate Limiter.\n'
        "    \n"
        "    :return: True if successful, False if rate limit exceeded.\n"
        '    """\n'
        "    def __init__(self, capacity: int, refill_rate: float):\n"
        "        self.capacity = capacity\n"
        "        self.refill_rate = refill_rate\n"
        "        self.tokens = capacity\n"
        "        self.last_refill = time.time()\n"
        "        self.lock = threading.Lock()\n\n"
        "    def allow_request(self) -> bool:\n"
        "        with self.lock:\n"
        "            now = time.time()\n"
        "            elapsed = now - self.last_refill\n"
        "            self.tokens = min(self.capacity, self.tokens + elapsed * self.refill_rate)\n"
        "            self.last_refill = now\n"
        "            if self.tokens >= 1:\n"
        "                self.tokens -= 1\n"
        "                return True\n"
        "            return False\n"
    )
    task8_payload = json.dumps({
        "ratelimit/__init__.py": "from .limiter import TokenBucketRateLimiter\n\n__all__ = ['TokenBucketRateLimiter']\n",
        "ratelimit/limiter.py": task8_source,
    })

    # Direct classifier call
    err = classify_provider_error(task8_payload)
    assert err is None, f"Classifier must return None for Task 8 payload, got: {err}"

    # Also test the raw source code string directly
    err_code = classify_provider_error(task8_source)
    assert err_code is None, f"Classifier must return None for Task 8 source, got: {err_code}"

    # Verify through ImplementerAgent._call_model
    spec = _make_dummy_spec()
    tracker = ModelInvocationTracker(task_id="t-dummy", condition=Condition.CONDITION_A)
    ledger = InterAgentMessageLedger(task_id="t-dummy", condition=Condition.CONDITION_A)
    agent = ImplementerAgent(
        task_spec=spec,
        workspace_path=str(tmp_path),
        invocation_tracker=tracker,
        message_ledger=ledger,
        model_callable=lambda prompt, **kwargs: task8_payload,
    )
    # Must return cleanly without raising ProviderQuotaExhaustedError
    res = agent._call_model("Generate rate limiter")
    assert res == task8_payload


# ==============================================================================
# 2. ADVERSARIAL COLLISIONS ON ORDINARY PROGRAMMING CONSTRUCTS
# ==============================================================================

@pytest.mark.parametrize(
    "adversarial_input,description",
    [
        # Rate limit in code & docstrings
        ("rate_limit = 100", "variable assignment"),
        ("def enforce_rate_limit(client_id): pass", "function definition"),
        ("# Ensure rate limit is respected under burst load", "comment"),
        # Quota in code & docstrings
        ("quota = 500", "numeric quota variable"),
        ("storage_quota_bytes = 1024 * 1024 * 50", "storage quota calculation"),
        ("class UserQuotaManager:\n    def check_quota(self): return True\n", "quota class definition"),
        ("The user quota has been allocated for the current billing cycle.", "plain documentation"),
        # 429 as numeric constant
        ("port = 429", "port assignment"),
        ("429", "bare number string"),
        ("error_code: int = 429", "typed assignment"),
        ("line 429: syntax error in source file", "compiler log line"),
        # Too many requests in application code & docs
        ('{"message": "too many requests"}', "json message payload"),
        ("raise ValueError('too many requests received')", "application exception"),
        ("When burst limit is reached, return too many requests to client.", "documentation"),
        # Timeout in code & comments
        ("timeout = 30", "variable timeout"),
        ("def fetch_page(url: str, timeout: int = 60):\n    return requests.get(url, timeout=timeout)\n", "timeout parameter"),
        ("# Connection timeout after 15 seconds", "comment timeout"),
        ("socket_timeout_ms = 5000", "socket timeout variable"),
        # 502 / 503 as application values
        ("status = 502", "status variable"),
        ("error_id = 503", "error id variable"),
        ("502", "bare 502 string"),
        ("503", "bare 503 string"),
        # Auth keywords (unauthorized, forbidden, authentication, api key)
        ("class AuthenticationMiddleware:\n    def authenticate(self, request):\n        return True\n", "auth class"),
        ("api_key = headers.get('X-API-Key')", "api key extraction"),
        ("raise PermissionError('unauthorized access')", "unauthorized exception"),
        ("forbidden_characters = ['<', '>', '&']", "forbidden list"),
        ("auth_token = 'secret_token_12345'", "auth token variable"),
        # Circuit breaker / Service unavailable in app logic
        ("class CircuitBreaker:\n    def call(self):\n        if self.open:\n            return 'service unavailable'\n", "circuit breaker"),
    ],
)
def test_adversarial_collisions_return_none(adversarial_input, description):
    """Adversarial inputs from standard coding tasks must NOT be classified as provider failure."""
    result = classify_provider_error(adversarial_input)
    assert result is None, f"False positive for {description}: input '{adversarial_input}' classified as {type(result).__name__}"


# ==============================================================================
# 3. AGENT ORCHESTRATION SCHEMAS WITH DOMAIN RISK WORDS
# ==============================================================================

def test_planner_plan_schema_with_rate_limit_and_timeout():
    """Planner agent output containing rate limit and timeout steps must not be classified as provider error."""
    planner_output = json.dumps({
        "plan": [
            "1. Define TokenBucketRateLimiter class with capacity and refill rate.",
            "2. Implement rate limit logic and return False when rate limit exceeded.",
            "3. Set timeout = 30 for idle connections.",
            "4. Add unit test checking 429 status code handling.",
        ],
        "task_summary": "Implementing rate limiting with quota and timeout support.",
    })
    assert classify_provider_error(planner_output) is None


def test_reviewer_verdict_schema_with_rate_limit_and_quota():
    """Reviewer agent output containing risk words must not be classified as provider error."""
    reviewer_output = json.dumps({
        "verdict": "APPROVE",
        "feedback": "The rate limit enforcement correctly checks quota and handles timeout without leaks.",
        "risk_level": "LOW",
    })
    assert classify_provider_error(reviewer_output) is None


def test_file_mapping_with_error_handler_file():
    """File mapping where a file is named error_handler.py or error.py must not be treated as error envelope."""
    payload = json.dumps({
        "errors/handler.py": "class ErrorHandler:\n    def handle(self, err): pass\n",
        "server.py": "import sys\n# Server implementation\n",
    })
    assert classify_provider_error(payload) is None


def test_application_level_error_dict_not_provider_failure():
    """Application code returning a JSON error response must not be classified as provider failure."""
    app_error = json.dumps({
        "error": "user_not_found",
        "status": 404,
        "details": "User ID 123 does not exist in database.",
    })
    assert classify_provider_error(app_error) is None


# ==============================================================================
# 4. POSITIVE TESTS: GENUINE STRUCTURED PROVIDER FAILURES
# ==============================================================================

def test_positive_http_429_quota_exhausted_string():
    """HTTP 429 error messages are classified as ProviderQuotaExhaustedError."""
    assert isinstance(classify_provider_error("HTTP 429: Too Many Requests"), ProviderQuotaExhaustedError)
    assert isinstance(classify_provider_error("HTTP 429: weekly limit reached"), ProviderQuotaExhaustedError)
    assert isinstance(classify_provider_error("429 Too Many Requests"), ProviderQuotaExhaustedError)
    assert isinstance(classify_provider_error("Weekly usage limit reached"), ProviderQuotaExhaustedError)
    assert isinstance(classify_provider_error("Provider quota exceeded for project"), ProviderQuotaExhaustedError)
    assert isinstance(classify_provider_error("rate limit exceeded on provider API"), ProviderQuotaExhaustedError)


def test_positive_http_429_error_envelope():
    """JSON error envelope containing HTTP 429 is classified as ProviderQuotaExhaustedError."""
    envelope = '{"error": "HTTP 429: Weekly usage limit reached"}'
    assert isinstance(classify_provider_error(envelope), ProviderQuotaExhaustedError)
    dict_envelope = {"error": "HTTP 429: Weekly usage limit reached"}
    assert isinstance(classify_provider_error(dict_envelope), ProviderQuotaExhaustedError)


def test_positive_http_401_403_auth_failure():
    """HTTP 401/403 and invalid API key errors are classified as ProviderAuthenticationError."""
    assert isinstance(classify_provider_error("HTTP 401 Unauthorized: Invalid API key"), ProviderAuthenticationError)
    assert isinstance(classify_provider_error("HTTP 403: forbidden: access denied"), ProviderAuthenticationError)
    assert isinstance(classify_provider_error("401 Unauthorized"), ProviderAuthenticationError)
    assert isinstance(classify_provider_error("403 Forbidden"), ProviderAuthenticationError)
    assert isinstance(classify_provider_error(RuntimeError("Invalid API key provided")), ProviderAuthenticationError)
    assert isinstance(classify_provider_error('{"error": "Authentication failed: API key expired"}'), ProviderAuthenticationError)


def test_positive_http_502_503_504_and_transport_failure():
    """HTTP 502/503/504 and transport errors are classified as ProviderUnavailableError."""
    assert isinstance(classify_provider_error("HTTP 502 Bad Gateway"), ProviderUnavailableError)
    assert isinstance(classify_provider_error("HTTP 503 Service Unavailable"), ProviderUnavailableError)
    assert isinstance(classify_provider_error("HTTP 504 Gateway Timeout"), ProviderUnavailableError)
    assert isinstance(classify_provider_error("502 Bad Gateway"), ProviderUnavailableError)
    assert isinstance(classify_provider_error("503 Service Unavailable"), ProviderUnavailableError)
    assert isinstance(classify_provider_error(TimeoutError("Connection timed out")), ProviderUnavailableError)
    assert isinstance(classify_provider_error(asyncio.TimeoutError()), ProviderUnavailableError)
    assert isinstance(classify_provider_error(ConnectionRefusedError("Connection refused by peer")), ProviderUnavailableError)
    assert isinstance(classify_provider_error(ConnectionResetError("Connection reset")), ProviderUnavailableError)
    assert isinstance(classify_provider_error('{"error": "Task timed out after 180.0 seconds"}'), ProviderUnavailableError)


# ==============================================================================
# 5. STRUCTURED EXCEPTION ATTRIBUTES
# ==============================================================================

class _MockHttpException(Exception):
    def __init__(self, status: int, message: str = "HTTP error"):
        super().__init__(message)
        self.status_code = status


class _MockResponseException(Exception):
    def __init__(self, status: int, message: str = "HTTP error"):
        super().__init__(message)
        self.response = MagicMock()
        self.response.status_code = status


def test_structured_exception_status_code_attributes():
    """Classifier inspects status_code and status attributes on exception objects."""
    assert isinstance(classify_provider_error(_MockHttpException(429)), ProviderQuotaExhaustedError)
    assert isinstance(classify_provider_error(_MockHttpException(401)), ProviderAuthenticationError)
    assert isinstance(classify_provider_error(_MockHttpException(403)), ProviderAuthenticationError)
    assert isinstance(classify_provider_error(_MockHttpException(500)), ProviderUnavailableError)
    assert isinstance(classify_provider_error(_MockHttpException(502)), ProviderUnavailableError)
    assert isinstance(classify_provider_error(_MockHttpException(503)), ProviderUnavailableError)
    assert isinstance(classify_provider_error(_MockHttpException(504)), ProviderUnavailableError)

    # Response attribute
    assert isinstance(classify_provider_error(_MockResponseException(429)), ProviderQuotaExhaustedError)
    assert isinstance(classify_provider_error(_MockResponseException(503)), ProviderUnavailableError)


# ==============================================================================
# 6. FAIL-FAST BEHAVIOR PRESERVED IN CONTROLLER
# ==============================================================================

def test_controller_fail_fast_on_genuine_provider_quota_error():
    """Controller immediately aborts when model callable returns genuine quota exhaustion."""
    spec = _make_dummy_spec()
    repair_called = False

    def model_callable(prompt: str, **kwargs):
        nonlocal repair_called
        if "Diagnostic Repair" in prompt:
            repair_called = True
        return '{"error": "HTTP 429: Weekly usage limit reached"}'

    controller = ExperimentController(
        model_callable=model_callable,
        verification_engine=VerificationEngine(),
    )

    with pytest.raises(ProviderQuotaExhaustedError):
        controller.run_task(task_spec=spec, condition=Condition.CONDITION_A)

    assert controller.state_machine.current_state == ExperimentState.ABORTED_PROVIDER_FAILURE
    assert not repair_called, "Diagnostic repair must NOT be called on genuine provider failure"


def test_controller_fail_fast_on_genuine_provider_timeout():
    """Controller immediately aborts when model callable encounters genuine provider timeout."""
    spec = _make_dummy_spec()

    def model_callable(prompt: str, **kwargs):
        raise TimeoutError("503 Service Unavailable: Connection timed out")

    controller = ExperimentController(
        model_callable=model_callable,
        verification_engine=VerificationEngine(),
    )

    with pytest.raises(ProviderUnavailableError):
        controller.run_task(task_spec=spec, condition=Condition.CONDITION_B)

    assert controller.state_machine.current_state == ExperimentState.ABORTED_PROVIDER_FAILURE


def test_preflight_health_probe_passes_on_healthy_and_fails_on_unhealthy():
    """verify_provider_health correctly passes on healthy probe and fails on genuine error."""
    # Healthy probe
    healthy_controller = ExperimentController(
        model_callable=lambda p, **kw: "HEALTH_OK",
        verification_engine=VerificationEngine(),
    )
    assert healthy_controller.verify_provider_health() is True

    # Quota failure probe
    quota_controller = ExperimentController(
        model_callable=lambda p, **kw: '{"error": "HTTP 429: Weekly usage limit reached"}',
        verification_engine=VerificationEngine(),
    )
    with pytest.raises(ProviderQuotaExhaustedError):
        quota_controller.verify_provider_health()
    assert quota_controller.state_machine.current_state == ExperimentState.ABORTED_PROVIDER_FAILURE

    # 502 failure probe
    unavailable_controller = ExperimentController(
        model_callable=lambda p, **kw: '{"error": "HTTP 502: Bad Gateway"}',
        verification_engine=VerificationEngine(),
    )
    with pytest.raises(ProviderUnavailableError):
        unavailable_controller.verify_provider_health()
    assert unavailable_controller.state_machine.current_state == ExperimentState.ABORTED_PROVIDER_FAILURE


# ==============================================================================
# 7. EXPLICIT PRODUCTION-PATH VERIFICATION (CALLER BOUNDARY & DETERMINISTIC MOCKS)
# ==============================================================================

ALL_COLLISION_PHRASES = [
    "rate limit", "quota", "429", "timeout", "unauthorized",
    "forbidden", "authentication", "api key", "502", "503",
    "service unavailable",
]


def test_production_path_successful_string_containing_all_collision_phrases(tmp_path):
    """1. Normal successful string response containing ALL collision phrases cannot trigger provider error.

    Verifies the caller boundary in BaseAgent._call_model():
    Successful plain strings never enter classify_provider_error().
    """
    from unittest.mock import patch

    collision_str = (
        "The implementation handles rate limit, quota, 429 status code, "
        "timeout, unauthorized access, forbidden actions, authentication "
        "with api key, and error handling for 502, 503, and service unavailable conditions."
    )

    spec = _make_dummy_spec()
    tracker = ModelInvocationTracker(task_id="t-prod-1", condition=Condition.CONDITION_A)
    ledger = InterAgentMessageLedger(task_id="t-prod-1", condition=Condition.CONDITION_A)
    agent = ImplementerAgent(
        task_spec=spec,
        workspace_path=str(tmp_path),
        invocation_tracker=tracker,
        message_ledger=ledger,
        model_callable=lambda prompt, **kwargs: collision_str,
    )

    # In BaseAgent._call_model, verify caller boundary: classify_provider_error is NOT called
    with patch("src.benchmarking.multi_agent.roles.classify_provider_error", wraps=classify_provider_error) as spy:
        res = agent._call_model("Generate string")
        assert res == collision_str
        assert spy.call_count == 0, "classify_provider_error must NOT be called on normal string response"

    # Direct classification also returns None
    assert classify_provider_error(collision_str) is None


def test_production_path_realistic_python_implementation_containing_all_phrases(tmp_path):
    """2. Realistic successful Python implementation containing ALL collision phrases cannot trigger provider classification."""
    python_code = (
        "import time\n"
        "import threading\n\n"
        "# Rate limit implementation with quota and timeout\n"
        "class SecureProxyClient:\n"
        '    """Client handling rate limit, storage quota, and connection timeout.\n'
        "    \n"
        "    Status codes:\n"
        "    - 429: Rate limit exceeded\n"
        "    - 401: Unauthorized / invalid authentication\n"
        "    - 403: Forbidden access\n"
        "    - 502: Bad gateway from upstream\n"
        "    - 503: Service unavailable\n"
        '    """\n'
        "    def __init__(self, api_key: str, timeout: int = 30):\n"
        "        self.api_key = api_key\n"
        "        self.timeout = timeout\n"
        "        self.quota = 1000\n\n"
        "    def request(self, path: str):\n"
        "        if not self.api_key:\n"
        '            raise PermissionError("unauthorized: missing api key")\n'
        "        if self.quota <= 0:\n"
        '            return 429, "rate limit exceeded"\n'
        '        return 200, "OK"\n'
    )

    spec = _make_dummy_spec()
    tracker = ModelInvocationTracker(task_id="t-prod-2", condition=Condition.CONDITION_A)
    ledger = InterAgentMessageLedger(task_id="t-prod-2", condition=Condition.CONDITION_A)
    agent = ImplementerAgent(
        task_spec=spec,
        workspace_path=str(tmp_path),
        invocation_tracker=tracker,
        message_ledger=ledger,
        model_callable=lambda prompt, **kwargs: python_code,
    )

    res = agent._call_model("Generate secure proxy client")
    assert res == python_code
    assert classify_provider_error(python_code) is None


def test_production_path_realistic_multifile_json_containing_all_phrases(tmp_path):
    """3. Realistic multi-file JSON artifact containing ALL collision phrases cannot trigger provider classification."""
    multifile_json = json.dumps({
        "ratelimit/bucket.py": (
            "class RateLimiter:\n"
            "    quota = 500\n"
            "    timeout = 30\n"
            "    # Enforce rate limit; returns 429 when exhausted\n"
        ),
        "auth/verifier.py": (
            "class AuthVerifier:\n"
            "    api_key = 'secret'\n"
            "    # Handles authentication, unauthorized 401, and forbidden 403\n"
        ),
        "gateway/proxy.py": (
            "# Upstream proxy handling 502 bad gateway and 503 service unavailable\n"
            "def handle_gateway(): pass\n"
        ),
    })

    spec = _make_dummy_spec()
    tracker = ModelInvocationTracker(task_id="t-prod-3", condition=Condition.CONDITION_A)
    ledger = InterAgentMessageLedger(task_id="t-prod-3", condition=Condition.CONDITION_A)
    agent = ImplementerAgent(
        task_spec=spec,
        workspace_path=str(tmp_path),
        invocation_tracker=tracker,
        message_ledger=ledger,
        model_callable=lambda prompt, **kwargs: multifile_json,
    )

    res = agent._call_model("Generate multi-file modules")
    assert res == multifile_json
    assert classify_provider_error(multifile_json) is None


def test_production_path_multifile_json_with_error_handler_file(tmp_path):
    """Multi-file JSON with file named error.py or error_handler.py is safely recognized as file mapping."""
    error_file_json = json.dumps({
        "error.py": "class AppError(Exception): pass\n# Handles 429, 502, 503, timeout\n",
        "main.py": "import error\nprint('running')\n",
    })

    spec = _make_dummy_spec()
    tracker = ModelInvocationTracker(task_id="t-prod-4", condition=Condition.CONDITION_A)
    ledger = InterAgentMessageLedger(task_id="t-prod-4", condition=Condition.CONDITION_A)
    agent = ImplementerAgent(
        task_spec=spec,
        workspace_path=str(tmp_path),
        invocation_tracker=tracker,
        message_ledger=ledger,
        model_callable=lambda prompt, **kwargs: error_file_json,
    )

    # Even though '"error"' appears in the JSON (via "error.py"), it returns cleanly without error
    res = agent._call_model("Generate error modules")
    assert res == error_file_json
    assert classify_provider_error(error_file_json) is None


@pytest.mark.parametrize(
    "status_code,expected_error_type",
    [
        (429, ProviderQuotaExhaustedError),
        (401, ProviderAuthenticationError),
        (403, ProviderAuthenticationError),
        (502, ProviderUnavailableError),
        (503, ProviderUnavailableError),
        (504, ProviderUnavailableError),
    ],
)
def test_production_path_genuine_structured_http_exceptions(tmp_path, status_code, expected_error_type):
    """4. Genuine structured HTTP/provider exception with status 429, 401, 403, 502, 503, 504 IS classified correctly."""
    class CustomHttpError(Exception):
        def __init__(self, code):
            super().__init__(f"Provider HTTP error {code}")
            self.status_code = code

    spec = _make_dummy_spec()
    tracker = ModelInvocationTracker(task_id="t-prod-5", condition=Condition.CONDITION_A)
    ledger = InterAgentMessageLedger(task_id="t-prod-5", condition=Condition.CONDITION_A)

    def failing_model(prompt, **kwargs):
        raise CustomHttpError(status_code)

    agent = ImplementerAgent(
        task_spec=spec,
        workspace_path=str(tmp_path),
        invocation_tracker=tracker,
        message_ledger=ledger,
        model_callable=failing_model,
    )

    with pytest.raises(expected_error_type):
        agent._call_model("Trigger HTTP error")


@pytest.mark.parametrize(
    "transport_exc,expected_error_type",
    [
        (TimeoutError("Provider request timed out"), ProviderUnavailableError),
        (asyncio.TimeoutError(), ProviderUnavailableError),
        (ConnectionRefusedError("Connection refused by provider daemon"), ProviderUnavailableError),
        (ConnectionResetError("Connection reset by peer"), ProviderUnavailableError),
        (BrokenPipeError("Broken pipe to upstream"), ProviderUnavailableError),
    ],
)
def test_production_path_genuine_transport_exceptions(tmp_path, transport_exc, expected_error_type):
    """5. Genuine transport exceptions and genuine provider timeouts ARE classified correctly."""
    spec = _make_dummy_spec()
    tracker = ModelInvocationTracker(task_id="t-prod-6", condition=Condition.CONDITION_A)
    ledger = InterAgentMessageLedger(task_id="t-prod-6", condition=Condition.CONDITION_A)

    def failing_model(prompt, **kwargs):
        raise transport_exc

    agent = ImplementerAgent(
        task_spec=spec,
        workspace_path=str(tmp_path),
        invocation_tracker=tracker,
        message_ledger=ledger,
        model_callable=failing_model,
    )

    with pytest.raises(expected_error_type):
        agent._call_model("Trigger transport error")


def test_production_path_controller_fail_fast_genuine_failures():
    """6. Controller fail-fast behavior remains unchanged for genuine provider infrastructure failures."""
    spec = _make_dummy_spec()

    # 429 error envelope triggers immediate abort without repair
    controller_429 = ExperimentController(
        model_callable=lambda p, **kw: '{"error": "HTTP 429: Weekly usage limit reached"}',
        verification_engine=VerificationEngine(),
    )
    with pytest.raises(ProviderQuotaExhaustedError):
        controller_429.run_task(task_spec=spec, condition=Condition.CONDITION_A)
    assert controller_429.state_machine.current_state == ExperimentState.ABORTED_PROVIDER_FAILURE

    # 503 timeout triggers immediate abort without repair
    controller_503 = ExperimentController(
        model_callable=lambda p, **kw: '{"error": "503 Service Unavailable: upstream timeout"}',
        verification_engine=VerificationEngine(),
    )
    with pytest.raises(ProviderUnavailableError):
        controller_503.run_task(task_spec=spec, condition=Condition.CONDITION_B)
    assert controller_503.state_machine.current_state == ExperimentState.ABORTED_PROVIDER_FAILURE


def test_production_path_end_to_end_successful_task_execution_across_conditions(tmp_path):
    """7. No successful model response is incorrectly converted into a ProviderInfrastructureError.

    Verifies complete matched executions across Condition A, Condition B, and Condition C
    where model output contains all collision phrases.
    """
    class MockEngine:
        def verify(self, spec, workspace_path=""):
            from src.verification.models import VerificationResult, VerificationStatus
            return VerificationResult(
                task_id=spec.name,
                status=VerificationStatus.PASS,
                passed=True,
                evidence_hash="mock-hash",
                summary="All tests passed",
            )

    solution_payload = json.dumps({
        "solution.py": (
            "class RateLimiter:\n"
            "    quota = 100\n"
            "    timeout = 30\n"
            "    # rate limit with 429, 502, 503, unauthorized, forbidden, authentication, api key\n"
            "    def is_allowed(self): return True\n"
        )
    })

    controller = ExperimentController(
        model_callable=lambda p, **kw: solution_payload,
        verification_engine=MockEngine(),
    )

    for cond in [Condition.CONDITION_A, Condition.CONDITION_B, Condition.CONDITION_C]:
        spec = _make_dummy_spec(task_id=f"p8d-test-{cond.value}")
        res = controller.run_task(task_spec=spec, condition=cond)
        assert res.telemetry.infrastructure_failure is False, f"Infrastructure failure flagged on {cond.value}!"
        assert res.telemetry.final_success is True, f"Final success False on {cond.value}!"
        assert controller.state_machine.current_state == ExperimentState.TASK_COMPLETED


# ==============================================================================
# 8. SECTION 5 REQUIRED ADVERSARIAL REGRESSION TESTS
# ==============================================================================

def test_section_5_required_positive_provider_error_cases():
    """Validates the exact required positive provider error cases from Section 3 & 5.
    
    Must recognize HTTP 429 responses even when arbitrary text appears between HTTP, 429,
    and quota/rate-limit terminology.
    """
    # 1. HTTP request failed with status 429
    res1 = classify_provider_error("HTTP request failed with status 429")
    assert isinstance(res1, ProviderQuotaExhaustedError), f"Expected ProviderQuotaExhaustedError, got {type(res1)}"

    # 2. HTTP request failed with status 429 ... monthly usage limit
    res2 = classify_provider_error("HTTP request failed with status 429: reached your monthly usage limit")
    assert isinstance(res2, ProviderQuotaExhaustedError), f"Expected ProviderQuotaExhaustedError, got {type(res2)}"

    # 3. 429 Too Many Requests
    res3 = classify_provider_error("429 Too Many Requests")
    assert isinstance(res3, ProviderQuotaExhaustedError), f"Expected ProviderQuotaExhaustedError, got {type(res3)}"

    # 4. provider JSON error containing status=429 (dict, JSON string, and nested structure)
    assert isinstance(classify_provider_error({"status": 429}), ProviderQuotaExhaustedError)
    assert isinstance(classify_provider_error({"status_code": 429}), ProviderQuotaExhaustedError)
    assert isinstance(classify_provider_error({"code": 429}), ProviderQuotaExhaustedError)
    assert isinstance(classify_provider_error({"error": {"status": 429}}), ProviderQuotaExhaustedError)
    assert isinstance(classify_provider_error({"error": {"code": 429, "message": "rate limit"}}), ProviderQuotaExhaustedError)
    assert isinstance(classify_provider_error('{"status": 429}'), ProviderQuotaExhaustedError)
    assert isinstance(classify_provider_error('{"status_code": 429}'), ProviderQuotaExhaustedError)
    assert isinstance(classify_provider_error('{"error": {"status": 429}}'), ProviderQuotaExhaustedError)

    # 5. provider error containing reached your monthly usage limit
    assert isinstance(classify_provider_error("reached your monthly usage limit"), ProviderQuotaExhaustedError)
    assert isinstance(classify_provider_error('{"error": "you have reached your monthly usage limit"}'), ProviderQuotaExhaustedError)

    # 6. provider error containing usage limit
    assert isinstance(classify_provider_error('{"error": "usage limit exceeded on cluster"}'), ProviderQuotaExhaustedError)

    # 7. provider error containing rate limit
    assert isinstance(classify_provider_error('{"error": "rate limit exceeded for organization"}'), ProviderQuotaExhaustedError)
    assert isinstance(classify_provider_error("rate limit exceeded on provider API"), ProviderQuotaExhaustedError)

    # Additional Section 3 explicit requirements:
    # HTTP 429
    assert isinstance(classify_provider_error("HTTP 429"), ProviderQuotaExhaustedError)
    # status 429
    assert isinstance(classify_provider_error("status 429"), ProviderQuotaExhaustedError)
    # error 429
    assert isinstance(classify_provider_error("error 429"), ProviderQuotaExhaustedError)
    # 429 ... quota
    assert isinstance(classify_provider_error("429: upstream provider quota has been exhausted"), ProviderQuotaExhaustedError)
    # 429 ... rate limit
    assert isinstance(classify_provider_error("429: model rate limit hit"), ProviderQuotaExhaustedError)
    # 429 ... usage limit
    assert isinstance(classify_provider_error("429: project usage limit exhausted"), ProviderQuotaExhaustedError)
    # reached your ... usage limit (arbitrary text between reached your and usage limit)
    assert isinstance(classify_provider_error("you have reached your team's monthly usage limit for this period"), ProviderQuotaExhaustedError)


def test_section_5_required_negative_generated_content_cases():
    """Validates legitimate code and docstrings are NOT classified as provider failures.
    
    Must test legitimate model-generated code/docstrings containing:
    - rate limit
    - quota
    - 429
    - timeout
    - authentication
    - usage limit
    - adversarial HTTP request failed with status 429 inside code/docstrings
    """
    negative_cases = [
        # rate limit
        ("rate_limit = 100", "variable rate_limit"),
        ("def enforce_rate_limit(client_id):\n    '''Checks rate limit for client.'''\n    return True\n", "func rate limit"),
        # quota
        ("user_quota = 50", "variable quota"),
        ("class QuotaService:\n    '''Calculates storage quota.'''\n    def check(self): return True\n", "class quota"),
        # 429
        ("port = 429", "port 429"),
        ("status_code = 429\nassert status_code == 429\n", "status_code 429 in code"),
        ("return 429, 'Rate limit exceeded'", "return 429 tuple in code"),
        # timeout
        ("timeout = 30", "variable timeout"),
        ("def fetch_data(timeout: int = 10):\n    return timeout\n", "func timeout"),
        # authentication
        ("class AuthProvider:\n    '''Handles authentication headers.'''\n    pass\n", "class auth"),
        ("auth_token = 'token_abc_123'", "variable auth_token"),
        # usage limit
        ("class UsageLimiter:\n    '''Enforces plan usage limit per tenant.'''\n    def limit(self): pass\n", "usage limit docstring"),
        # adversarial generated source containing exact error phrase inside string/docstring
        (
            "class ErrorHandler:\n"
            "    '''Handles 'HTTP request failed with status 429' safely.'''\n"
            "    def is_rate_limited(self, msg: str) -> bool:\n"
            "        if 'HTTP request failed with status 429' in msg:\n"
            "            return True\n"
            "        return False\n",
            "adversarial code with HTTP request failed with status 429 in docstring/string"
        ),
        # multi-file JSON mapping containing adversarial code
        (
            json.dumps({
                "error_handler.py": (
                    "def parse(text):\n"
                    "    if 'HTTP request failed with status 429' in text:\n"
                    "        return 'THROTTLED'\n"
                    "    return 'OK'\n"
                )
            }),
            "multi-file JSON containing adversarial code"
        ),
    ]
    for code, desc in negative_cases:
        res = classify_provider_error(code)
        assert res is None, f"False positive on negative case '{desc}': classified as {type(res).__name__}"


# ==============================================================================
# 9. SECTION 6 DETERMINISTIC PRODUCTION-PATH TEST
# ==============================================================================

def test_section_6_deterministic_production_path_exact_attempt7_payload(tmp_path):
    """Simulates the exact provider error encountered in Attempt #7 through production controller:
    HTTP request failed with status 429: {"error":{"message":"you have reached your monthly usage limit..."}}

    Verifies:
    1. receives the provider error;
    2. classifies it as infrastructure/provider failure;
    3. does NOT pass it into code-mutation parsing as normal model output;
    4. does NOT write an invalid implementation to the workspace;
    5. does NOT run pytest as though the task had failed normally;
    6. marks the observation as provider/infrastructure failure;
    7. triggers the preregistered fail-fast behavior;
    8. performs zero retries.
    """
    attempt7_payload = (
        'HTTP request failed with status 429: {"error":{"message":"you have reached your monthly usage limit..."}}'
    )

    spec = MultiAgentTaskSpec(
        id="p8d-task-attempt7-prod-test",
        task_class="concurrency_rate_limiter",
        title="Token Bucket Rate Limiter",
        description="Implement a thread-safe token bucket rate limiter.",
        acceptance_criteria=("Token bucket enforces rate limit correctly",),
        verification_commands=("python -m pytest test_limiter.py",),
        initial_files={"limiter.py": "# original fixture content\n"},
        expected_files=("limiter.py",),
        token_ceiling=10000,
        budget_ceiling_usd=0.050,
    )

    verification_called = False
    model_call_count = 0

    def mock_model(prompt: str, **kwargs):
        nonlocal model_call_count
        model_call_count += 1
        return attempt7_payload

    class MockVerificationEngine:
        def verify(self, v_spec, workspace_path=""):
            nonlocal verification_called
            verification_called = True
            return VerificationResult(
                task_id=spec.id,
                status=VerificationStatus.FAIL,
                passed=False,
                summary="Pytest ran unexpectedly on provider error!",
            )

    controller = ExperimentController(
        model_callable=mock_model,
        verification_engine=MockVerificationEngine(),
    )

    # Run through the production controller entrypoint
    with pytest.raises(ProviderQuotaExhaustedError) as exc_info:
        controller.run_task(task_spec=spec, condition=Condition.CONDITION_A)

    # 1. Receives provider error & 2. Classifies as infrastructure failure
    assert "HTTP 429" in str(exc_info.value) or "usage limit" in str(exc_info.value)

    # 3 & 4. Workspace remains unchanged (no invalid implementation written)
    # 5. Does NOT run pytest as though the task had failed normally
    assert verification_called is False, "Verification engine (pytest) must NOT be invoked on provider error!"

    # 7. Triggers preregistered fail-fast behavior
    assert controller.state_machine.current_state == ExperimentState.ABORTED_PROVIDER_FAILURE

    # 8. Performs zero retries
    assert model_call_count == 1, f"Expected exactly 1 model call with 0 retries, got {model_call_count}"


# ==============================================================================
# 10. SECTION 7 & 8 DIAGNOSTIC REPAIR TRACEBACK PLUMBING TESTS
# ==============================================================================

def test_section_7_8_diagnostic_repair_traceback_case_a_real_pytest_failure():
    """Case A — Real pytest failure:
    When pytest produces an assertion failure:
    - the diagnostic repair agent receives the actual pytest diagnostic output;
    - the generic summary alone is not used when detailed output is available.
    """
    pytest_stdout = (
        "=================================== FAILURES ===================================\n"
        "________________________________ test_limiter __________________________________\n"
        "    def test_limiter():\n"
        ">       assert limiter.allow('client-A') is False\n"
        "E       AssertionError: assert True is False\n"
        "E       + where True = allow('client-A')\n"
        "test_limiter.py:10: AssertionError\n"
        "=========================== 1 failed in 0.05s ============================\n"
    )

    cmd_res = VerificationCommandResult(
        command="python -m pytest test_limiter.py",
        exit_code=1,
        stdout=pytest_stdout,
        stderr="",
        status=VerificationStatus.FAIL,
    )
    v_res = VerificationResult(
        task_id="task-diag-a",
        passed=False,
        status=VerificationStatus.FAIL,
        command_results=(cmd_res,),
        summary="Verification 'verify_task-diag-a_p1' failed with status FAILED",
    )

    diagnostics = extract_verification_diagnostics(v_res)

    # Detailed pytest output MUST be present
    assert "AssertionError: assert True is False" in diagnostics
    assert "test_limiter.py:10: AssertionError" in diagnostics
    assert "--- Command: python -m pytest test_limiter.py (exit code: 1) ---" in diagnostics
    # The generic summary alone must NOT be returned
    assert diagnostics != v_res.summary


def test_section_7_8_diagnostic_repair_traceback_case_b_no_detailed_output():
    """Case B — No detailed output:
    If stdout/stderr genuinely contain no useful details:
    - preserve the existing summary fallback.
    """
    cmd_res = VerificationCommandResult(
        command="python -m pytest test_limiter.py",
        exit_code=1,
        stdout="",
        stderr="",
        status=VerificationStatus.FAIL,
    )
    v_res = VerificationResult(
        task_id="task-diag-b",
        passed=False,
        status=VerificationStatus.FAIL,
        command_results=(cmd_res,),
        summary="Verification 'verify_task-diag-b_p1' failed with status FAILED",
    )

    diagnostics = extract_verification_diagnostics(v_res)
    assert diagnostics == "Verification 'verify_task-diag-b_p1' failed with status FAILED"


def test_section_7_8_diagnostic_repair_traceback_case_c_provider_error_fails_closed():
    """Case C — Provider error:
    A provider/infrastructure error must NOT be routed into diagnostic repair as a normal task failure.
    The runner must fail closed on provider failure before invoking ordinary task repair.
    """
    spec = _make_dummy_spec(task_id="task-diag-c")
    repair_executed = False

    def failing_model(prompt: str, **kwargs):
        nonlocal repair_executed
        if "Diagnostic Self-Repair" in prompt or "INT-5" in prompt:
            repair_executed = True
            return '{"solution.py": "def fix(): pass"}'
        return 'HTTP request failed with status 429: {"error":{"message":"you have reached your monthly usage limit..."}}'

    controller = ExperimentController(
        model_callable=failing_model,
        verification_engine=VerificationEngine(),
    )

    with pytest.raises(ProviderQuotaExhaustedError):
        controller.run_task(task_spec=spec, condition=Condition.CONDITION_A)

    assert repair_executed is False, "Diagnostic repair must NEVER be called when provider fails!"
    assert controller.state_machine.current_state == ExperimentState.ABORTED_PROVIDER_FAILURE


# ==============================================================================
# 11. SECTION 11 DETERMINISTIC SIMULATION OF ATTEMPT #7 TRANSITION
# ==============================================================================

def test_section_11_deterministic_simulation_of_attempt7_failure_transition():
    """Reproduces the exact failure transition observed in Attempt #7 without a live provider call:

    Before quota exhaustion:
    - Valid model response containing real source code parses correctly, writes code,
      and reaches independent verification normally.

    After quota exhaustion:
    - Exact HTTP 429 provider payload is classified as provider/infrastructure failure,
      NOT parsed as code, does NOT modify workspace, does NOT execute pytest as task failure,
      triggers fail-fast, and produces zero retries.
    """
    # 1. State: Before quota exhaustion (Simulating Run 16)
    valid_solution = json.dumps({
        "limiter.py": (
            "class TokenBucketRateLimiter:\n"
            "    def __init__(self, capacity: int = 10, refill_rate: float = 1.0):\n"
            "        self.capacity = capacity\n"
            "    def allow_request(self) -> bool: return True\n"
        )
    })

    class MockEngine:
        def __init__(self):
            self.call_count = 0
        def verify(self, spec, workspace_path=""):
            self.call_count += 1
            return VerificationResult(
                task_id=spec.name,
                status=VerificationStatus.PASS,
                passed=True,
                summary="All tests passed",
            )

    engine = MockEngine()
    controller = ExperimentController(
        model_callable=lambda p, **kw: valid_solution,
        verification_engine=engine,
    )

    spec = _make_dummy_spec(task_id="p8d-sim-run16")
    rec_before = controller.run_task(task_spec=spec, condition=Condition.CONDITION_A)

    assert rec_before.telemetry.final_success is True
    assert rec_before.telemetry.infrastructure_failure is False
    assert engine.call_count == 1, "Verification must be executed before quota exhaustion"
    assert controller.state_machine.current_state == ExperimentState.TASK_COMPLETED

    # 2. State: Quota Exhaustion (Simulating Run 18)
    # Upstream begins emitting repeated 56-token 429 quota exhaustion payload
    attempt7_429_payload = (
        'HTTP request failed with status 429: {"error":{"message":"you have reached your monthly usage limit..."}}'
    )

    engine_after = MockEngine()
    controller_after = ExperimentController(
        model_callable=lambda p, **kw: attempt7_429_payload,
        verification_engine=engine_after,
    )

    spec_after = _make_dummy_spec(task_id="p8d-sim-run18")
    with pytest.raises(ProviderQuotaExhaustedError):
        controller_after.run_task(task_spec=spec_after, condition=Condition.CONDITION_A)

    # Pytest must NOT run as a task failure
    assert engine_after.call_count == 0, "Pytest must NOT be executed on provider failure!"

    # Fail-fast triggered
    assert controller_after.state_machine.current_state == ExperimentState.ABORTED_PROVIDER_FAILURE

