"""Official Antigravity Python SDK and CLI runtime adapters."""

import asyncio
import json
import os
import shutil
import subprocess
import time
import uuid
from typing import Any, Callable

# Disable incompatible protobuf gencode/runtime version check across environments
os.environ.setdefault("TEMPORARILY_DISABLE_PROTOBUF_VERSION_CHECK", "true")

try:
    from google.antigravity import (
        Agent,
        AgentBehavior,
        CapabilitiesConfig,
        LocalAgentConfig,
        LocalOpenAIAgentConfig,
        BuiltinTools,
    )
    _ANTIGRAVITY_SDK_AVAILABLE = True
except Exception:
    Agent = None
    AgentBehavior = None
    CapabilitiesConfig = None
    LocalAgentConfig = None
    LocalOpenAIAgentConfig = None
    BuiltinTools = None
    _ANTIGRAVITY_SDK_AVAILABLE = False
from src.runtime.interface import AgentRuntime
from src.runtime.models import (
    RuntimeConfig,
    RuntimeStatus,
    AgentExecutionResult,
    RuntimeTimeoutError,
    RuntimeCancelledError,
    AuthenticationError,
)
from src.runtime.noninferential_guard import check_noninferential_guard
from src.runtime.events import (
    AgentEvent,
    AgentStarted,
    AgentMessage,
    ToolCallStarted,
    ToolCallCompleted,
    PolicyDecision,
    UsageUpdated,
    AgentCompleted,
    AgentFailed,
    AgentCancelled,
)
from src.policies.sandbox import create_sandbox_policies
from src.policies.confinement import canonicalize_path, is_path_inside_workspace
from src.verification.engine import kill_process_tree, sanitize_environment
from src.diagnostics.redaction import SecretRedactor
from src.routing.models import ProviderHealth


class AntigravitySDKAdapter(AgentRuntime):
    """Adapter encapsulating the official google-antigravity SDK."""

    def __init__(self, default_config: RuntimeConfig | None = None):
        self.config = default_config or RuntimeConfig()
        self._active_agent: Agent | None = None
        self._is_cancelled = False

    async def initialize(self, config: RuntimeConfig) -> None:
        """Configures the runtime settings."""
        self.config = config

    async def check_health(self, model: str | None = None) -> ProviderHealth:
        """Verifies SDK endpoint configuration and availability."""
        if not _ANTIGRAVITY_SDK_AVAILABLE:
            return ProviderHealth(
                provider="antigravity",
                model=model or self.config.model,
                is_available=False,
                reason="google.antigravity SDK is not available or failed to load.",
            )
        if self.config.endpoint_type == "gemini" and not (self.config.api_key or os.environ.get("GEMINI_API_KEY")):
            return ProviderHealth(
                provider="antigravity",
                model=model or self.config.model,
                is_available=False,
                reason="GEMINI_API_KEY is missing for endpoint_type='gemini'.",
            )
        elif self.config.endpoint_type == "vertex" and not (
            (self.config.project or os.environ.get("GOOGLE_CLOUD_PROJECT"))
            and (self.config.location or os.environ.get("GOOGLE_CLOUD_LOCATION"))
        ) and not self.config.api_key:
            return ProviderHealth(
                provider="antigravity",
                model=model or self.config.model,
                is_available=False,
                reason="Vertex AI requires project and location or api_key.",
            )
        return ProviderHealth(
            provider="antigravity",
            model=model or self.config.model,
            is_available=True,
            reason="Antigravity SDK runtime configured and available.",
        )

    def _build_agent_config(
        self,
        workspace_path: str,
        on_violation: Callable[[str, dict, str], None],
    ) -> LocalAgentConfig | LocalOpenAIAgentConfig:
        """Constructs a validated Antigravity AgentConfig instance."""
        policies = create_sandbox_policies(
            workspace_path=workspace_path,
            allowed_commands=self.config.allowed_commands,
            on_violation_callback=on_violation,
        )

        capabilities = CapabilitiesConfig(
            agent_behavior=AgentBehavior.AUTONOMOUS,
            enabled_tools=[
                BuiltinTools.CREATE_FILE,
                BuiltinTools.EDIT_FILE,
                BuiltinTools.VIEW_FILE,
                BuiltinTools.LIST_DIR,
                BuiltinTools.SEARCH_DIR,
                BuiltinTools.RUN_COMMAND,
                BuiltinTools.FINISH,
            ],
        )

        workspaces = [os.path.abspath(workspace_path).replace("\\", "/")]

        if self.config.endpoint_type == "local":
            return LocalOpenAIAgentConfig(
                model=self.config.model,
                base_url=self.config.base_url or "http://127.0.0.1:11434/v1",
                capabilities=capabilities,
                policies=policies,
                workspaces=workspaces,
            )
        elif self.config.endpoint_type == "gemini":
            api_key = self.config.api_key or os.environ.get("GEMINI_API_KEY")
            if not api_key:
                raise AuthenticationError(
                    "A Gemini API key is required for endpoint_type='gemini'. Set GEMINI_API_KEY environment variable or RuntimeConfig(api_key=...)."
                )
            return LocalAgentConfig(
                model=self.config.model,
                api_key=api_key,
                capabilities=capabilities,
                policies=policies,
                workspaces=workspaces,
            )
        elif self.config.endpoint_type == "vertex":
            project = self.config.project or os.environ.get("GOOGLE_CLOUD_PROJECT")
            location = self.config.location or os.environ.get("GOOGLE_CLOUD_LOCATION")
            if not (project and location) and not self.config.api_key:
                raise AuthenticationError(
                    "Vertex AI requires (project and location) or api_key. Configure RuntimeConfig(project=..., location=...)."
                )
            return LocalAgentConfig(
                model=self.config.model,
                vertex=True,
                project=project,
                location=location,
                api_key=self.config.api_key,
                capabilities=capabilities,
                policies=policies,
                workspaces=workspaces,
            )
        else:
            raise ValueError(f"Unsupported endpoint_type: '{self.config.endpoint_type}'")

    async def execute_task(
        self,
        prompt: str,
        workspace_path: str,
        timeout_seconds: float | None = None,
        event_callback: Callable[[AgentEvent], None] | None = None,
    ) -> AgentExecutionResult:
        """Executes a task prompt within the target workspace with streaming events and timeout enforcement."""
        check_noninferential_guard("AntigravitySDKAdapter.execute_task")
        self._is_cancelled = False
        start_time = time.time()
        timeout = timeout_seconds or self.config.timeout_seconds
        events: list[AgentEvent] = []
        violations: list[dict] = []

        def dispatch_event(event: AgentEvent) -> None:
            events.append(event)
            if event_callback:
                try:
                    event_callback(event)
                except Exception:
                    pass

        def on_policy_violation(tool_name: str, args: dict, reason: str) -> None:
            violation_record = {"tool_name": tool_name, "args": args, "reason": reason, "timestamp": time.time()}
            violations.append(violation_record)
            dispatch_event(
                PolicyDecision(
                    tool_name=tool_name,
                    decision="DENY",
                    rule_name="sandbox_boundary",
                    reason=reason,
                )
            )

        if not _ANTIGRAVITY_SDK_AVAILABLE or Agent is None:
            err_msg = "google.antigravity SDK is not available or failed to load."
            dispatch_event(AgentFailed(error_type="SDKUnavailableError", error_message=err_msg))
            return AgentExecutionResult(
                status=RuntimeStatus.FAILED,
                text_output="",
                conversation_id="",
                duration_seconds=0.0,
                events=events,
                error_message=err_msg,
            )

        agent_config = self._build_agent_config(workspace_path, on_policy_violation)

        try:
            async with Agent(config=agent_config) as agent:
                self._active_agent = agent
                dispatch_event(
                    AgentStarted(
                        conversation_id=agent.conversation_id,
                        workspace_path=workspace_path,
                    )
                )

                # Execute with timeout wrapper
                async def _run_loop():
                    resp = await agent.chat(prompt)
                    text_output = await resp.text()

                    # Record usage if present
                    if resp.usage_metadata:
                        p_tok = getattr(resp.usage_metadata, "prompt_token_count", 0) or 0
                        c_tok = getattr(resp.usage_metadata, "candidates_token_count", 0) or 0
                        t_tok = getattr(resp.usage_metadata, "total_token_count", 0) or (p_tok + c_tok)
                        dispatch_event(
                            UsageUpdated(
                                prompt_tokens=p_tok,
                                candidates_tokens=c_tok,
                                total_tokens=t_tok,
                            )
                        )

                    return text_output

                try:
                    text_output = await asyncio.wait_for(_run_loop(), timeout=timeout)
                except asyncio.TimeoutError:
                    await self._cancel_active_agent()
                    duration = time.time() - start_time
                    dispatch_event(AgentCancelled(reason=f"Execution timed out after {timeout:.1f}s"))
                    return AgentExecutionResult(
                        status=RuntimeStatus.TIMEOUT,
                        text_output="",
                        conversation_id=agent.conversation_id,
                        duration_seconds=duration,
                        events=events,
                        policy_violations=violations,
                        error_message=f"Task timed out after {timeout} seconds",
                    )
                except asyncio.CancelledError:
                    await self._cancel_active_agent()
                    duration = time.time() - start_time
                    dispatch_event(AgentCancelled(reason="Execution explicitly cancelled"))
                    return AgentExecutionResult(
                        status=RuntimeStatus.CANCELLED,
                        text_output="",
                        conversation_id=agent.conversation_id,
                        duration_seconds=duration,
                        events=events,
                        policy_violations=violations,
                        error_message="Execution was cancelled",
                    )

                duration = time.time() - start_time
                dispatch_event(AgentCompleted(text_output=text_output, duration_seconds=duration))

                return AgentExecutionResult(
                    status=RuntimeStatus.COMPLETED,
                    text_output=text_output,
                    conversation_id=agent.conversation_id,
                    duration_seconds=duration,
                    events=events,
                    policy_violations=violations,
                )

        except Exception as e:
            duration = time.time() - start_time
            dispatch_event(AgentFailed(error_type=type(e).__name__, error_message=str(e)))
            if isinstance(e, (AuthenticationError, RuntimeTimeoutError, RuntimeCancelledError)):
                raise
            return AgentExecutionResult(
                status=RuntimeStatus.FAILED,
                text_output="",
                conversation_id=getattr(self._active_agent, "conversation_id", ""),
                duration_seconds=duration,
                events=events,
                policy_violations=violations,
                error_message=str(e),
            )
        finally:
            self._active_agent = None

    async def _cancel_active_agent(self) -> None:
        """Cancels in-flight conversation turns on the active agent."""
        if self._active_agent and hasattr(self._active_agent, "conversation"):
            try:
                await self._active_agent.conversation.cancel()
            except Exception:
                pass

    async def cancel(self) -> None:
        """Explicitly cancels the active agent session."""
        self._is_cancelled = True
        await self._cancel_active_agent()

    async def close(self) -> None:
        """Closes any active sessions."""
        await self.cancel()
        self._active_agent = None


_AUTH_ERROR_MARKERS = (
    "not logged into",
    "ineligibletiererror",
    "unsupported_client",
    "error authenticating",
    "authentication",
    "unauthorized",
    "api key is required",
    "api key missing",
    "please migrate to the antigravity",
    "permission_denied",
)
_VERSION_PROBE_CACHE: dict[tuple[str, float], tuple[bool, str, float]] = {}
_VERSION_PROBE_TTL_SECONDS = 60.0


def _resolve_cli_binary(
    candidates: tuple[str, ...] | list[str],
    *,
    explicit_path: str | None = None,
    env_var: str | None = None,
    fallback_paths: tuple[str, ...] = (),
) -> str | None:
    """Resolves a CLI executable cleanly on Windows/POSIX, avoiding raw .ps1 and extensionless npm shims."""
    win_mode = os.name == "nt"
    probe_names: list[str] = []
    if explicit_path and explicit_path.strip():
        probe_names.append(explicit_path.strip())
    if env_var and os.environ.get(env_var, "").strip():
        env_val = os.environ[env_var].strip()
        if env_val not in probe_names:
            probe_names.append(env_val)
    for c in candidates:
        if c not in probe_names:
            probe_names.append(c)

    def _prefer_windows_ext(path_str: str) -> str | None:
        if not win_mode:
            return os.path.abspath(path_str) if os.path.isfile(path_str) else None
        lower = path_str.lower()
        base, ext = os.path.splitext(path_str)
        if ext.lower() in (".exe", ".cmd", ".bat"):
            return os.path.abspath(path_str) if os.path.isfile(path_str) else None
        # Never execute raw .ps1 or extensionless shell script directly if .exe/.cmd/.bat sibling exists
        for valid_ext in (".exe", ".cmd", ".bat"):
            cand = (base if ext.lower() == ".ps1" else path_str) + valid_ext
            if os.path.isfile(cand):
                return os.path.abspath(cand)
        return None

    # 1. Explicit paths & filesystem fallbacks
    for entry in [*probe_names, *fallback_paths]:
        if os.path.isabs(entry) or os.sep in entry or "/" in entry:
            resolved = _prefer_windows_ext(entry)
            if resolved:
                return resolved

    # 2. Scan PATH directories deterministically prioritizing runnable binary extensions on Windows
    path_dirs = [d for d in os.environ.get("PATH", "").split(os.pathsep) if d.strip()]
    for name in probe_names:
        if os.path.isabs(name) or os.sep in name or "/" in name:
            continue
        if win_mode:
            stem, ext = os.path.splitext(name)
            ext_order = [ext] if ext.lower() in (".exe", ".cmd", ".bat") else [".exe", ".cmd", ".bat"]
            for pdir in path_dirs:
                for check_ext in ext_order:
                    candidate = os.path.join(pdir, f"{stem}{check_ext}")
                    if os.path.isfile(candidate):
                        return os.path.abspath(candidate)
        else:
            found = shutil.which(name)
            if found and os.path.isfile(found):
                return os.path.abspath(found)

    return None


def _wrap_command_for_platform(cli_path: str, args: list[str]) -> list[str]:
    """Wraps .cmd/.bat batch shims safely through cmd.exe /d /c on Windows without shell interpolation."""
    str_args = [str(a) for a in args]
    if os.name == "nt" and cli_path.lower().endswith((".cmd", ".bat")):
        comspec = os.environ.get("COMSPEC", "cmd.exe")
        return [comspec, "/d", "/c", cli_path, *str_args]
    return [cli_path, *str_args]


def _extract_tokens_from_dict(data: dict[str, Any]) -> tuple[int, int, int]:
    """Extracts (input_tokens, output_tokens, total_tokens) from known CLI JSON usage schemas."""
    p_tok = 0
    c_tok = 0
    t_tok = 0

    usage = data.get("usage")
    if isinstance(usage, dict):
        p_tok = int(usage.get("input_tokens") or usage.get("prompt_tokens") or 0)
        c_tok = int(usage.get("output_tokens") or usage.get("candidates_tokens") or 0)
        t_tok = int(usage.get("total_tokens") or 0)

    if p_tok == 0 and c_tok == 0:
        if "prompt_tokens" in data or "candidates_tokens" in data or "input_tokens" in data or "output_tokens" in data:
            p_tok = int(data.get("input_tokens") or data.get("prompt_tokens") or 0)
            c_tok = int(data.get("output_tokens") or data.get("candidates_tokens") or 0)
            t_tok = int(data.get("total_tokens") or 0)

    # gemini-cli `-o json` statistics structure: stats.models.<model>.tokens.{prompt,candidates,total}
    stats = data.get("stats")
    if (p_tok == 0 and c_tok == 0) and isinstance(stats, dict):
        models_stats = stats.get("models")
        if isinstance(models_stats, dict):
            for m_info in models_stats.values():
                if isinstance(m_info, dict) and isinstance(m_info.get("tokens"), dict):
                    tk = m_info["tokens"]
                    p_tok += int(tk.get("prompt") or tk.get("input") or 0)
                    c_tok += int(tk.get("candidates") or tk.get("output") or 0)
                    t_tok += int(tk.get("total") or 0)
        elif isinstance(stats.get("tokens"), dict):
            tk = stats["tokens"]
            p_tok = int(tk.get("prompt") or tk.get("input") or 0)
            c_tok = int(tk.get("candidates") or tk.get("output") or 0)
            t_tok = int(tk.get("total") or 0)

    if t_tok == 0 and (p_tok > 0 or c_tok > 0):
        t_tok = p_tok + c_tok
    return p_tok, c_tok, t_tok


def _parse_cli_json_payload(raw_stdout: str) -> dict[str, Any] | None:
    """Parses single-object JSON or NDJSON stream-json CLI output into a normalized envelope."""
    text = (raw_stdout or "").strip()
    if not text:
        return None

    # 1. Try single full JSON document first (common for --output-format json / -o json)
    try:
        whole = json.loads(text)
        if isinstance(whole, dict):
            # Support wrapped `{"event": "result", "result": {...}}` OR flat result dict
            res_obj = whole.get("result") if whole.get("event") == "result" and isinstance(whole.get("result"), dict) else whole
            p_tok, c_tok, t_tok = _extract_tokens_from_dict(res_obj)
            err_val = res_obj.get("error")
            if isinstance(err_val, dict):
                err_str = str(err_val.get("message") or json.dumps(err_val))
            elif err_val:
                err_str = str(err_val)
            else:
                err_str = None
            resp_text = res_obj.get("response")
            if resp_text is None:
                resp_text = res_obj.get("content") or res_obj.get("text") or res_obj.get("output") or ""
            return {
                "text": str(resp_text),
                "error": err_str,
                "status": str(res_obj.get("status") or ""),
                "conversation_id": str(res_obj.get("conversation_id") or res_obj.get("session_id") or whole.get("conversation_id") or ""),
                "prompt_tokens": p_tok,
                "candidates_tokens": c_tok,
                "total_tokens": t_tok,
            }
    except Exception:
        pass

    # 2. Fallback: scan lines for NDJSON events (`init`, `message`/`content`, `result`) or trailing JSON block
    conv_id = ""
    parts: list[str] = []
    final_text: str | None = None
    final_error: str | None = None
    final_status = ""
    p_tok = 0
    c_tok = 0
    t_tok = 0
    found_json = False

    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    for line in lines:
        if not (line.startswith("{") and line.endswith("}")):
            continue
        try:
            obj = json.loads(line)
        except Exception:
            continue
        if not isinstance(obj, dict):
            continue
        found_json = True

        if obj.get("conversation_id") and not conv_id:
            conv_id = str(obj["conversation_id"])
        if obj.get("session_id") and not conv_id:
            conv_id = str(obj["session_id"])

        ev_name = str(obj.get("event") or obj.get("type") or "").lower()
        if ev_name == "result" and isinstance(obj.get("result"), dict):
            r = obj["result"]
            if r.get("conversation_id"):
                conv_id = str(r["conversation_id"])
            final_status = str(r.get("status") or "")
            if r.get("response") is not None and str(r.get("response")):
                final_text = str(r["response"])
            if r.get("error"):
                final_error = str(r["error"])
            rp, rc, rt = _extract_tokens_from_dict(r)
            if rp or rc or rt:
                p_tok, c_tok, t_tok = rp, rc, rt
            continue

        # Final flat JSON line printed after log banners
        if "response" in obj or "stats" in obj:
            if obj.get("response") is not None:
                final_text = str(obj["response"])
            if obj.get("error"):
                err_v = obj["error"]
                final_error = str(err_v.get("message") if isinstance(err_v, dict) else err_v)
            rp, rc, rt = _extract_tokens_from_dict(obj)
            if rp or rc or rt:
                p_tok, c_tok, t_tok = rp, rc, rt
            continue

        rp, rc, rt = _extract_tokens_from_dict(obj)
        if rp or rc or rt:
            p_tok, c_tok, t_tok = rp, rc, rt

        # Streaming assistant text/delta chunks
        if ev_name in ("assistant", "message", "delta", "content") or "content" in obj or "delta" in obj:
            chunk = obj.get("delta") if isinstance(obj.get("delta"), str) else obj.get("content")
            if isinstance(obj.get("message"), dict):
                chunk = obj["message"].get("content") or chunk
            if isinstance(chunk, str) and chunk:
                parts.append(chunk)

    if not found_json:
        # Handle pretty-printed multi-line JSON block preceded by warnings
        first_brace = text.find("{")
        if first_brace > 0:
            return _parse_cli_json_payload(text[first_brace:])
        return None

    return {
        "text": final_text if final_text is not None else "".join(parts),
        "error": final_error,
        "status": final_status,
        "conversation_id": conv_id,
        "prompt_tokens": p_tok,
        "candidates_tokens": c_tok,
        "total_tokens": t_tok,
    }


def _looks_like_auth_failure(text: str) -> bool:
    low = (text or "").lower()
    return any(marker in low for marker in _AUTH_ERROR_MARKERS)


class AntigravityCLIAdapter(AgentRuntime):
    """Adapter encapsulating official CLI subprocess execution engines."""

    provider_id: str = "antigravity"
    default_model_label: str = "primary-cli"
    cli_env_var: str = "ANTIGRAVITY_CLI_PATH"
    cli_candidates: tuple[str, ...] = ("antigravity",)
    cli_fallback_paths: tuple[str, ...] = ()

    def __init__(
        self,
        default_config: RuntimeConfig | None = None,
        cli_executable: str | None = None,
    ):
        self.config = default_config or RuntimeConfig()
        if cli_executable:
            self.cli_executable = cli_executable
        elif self.config.extra_options and "cli_path" in self.config.extra_options:
            self.cli_executable = str(self.config.extra_options["cli_path"])
        else:
            env_val = os.environ.get(self.cli_env_var, "").strip()
            self.cli_executable = env_val or self.cli_candidates[0]
        self._explicit_executable = bool(cli_executable or (self.config.extra_options and "cli_path" in self.config.extra_options))
        self._active_process: asyncio.subprocess.Process | None = None
        self._active_pid: int | None = None
        self._is_cancelled: bool = False

    async def initialize(self, config: RuntimeConfig) -> None:
        """Configures the runtime settings."""
        self.config = config
        if config.extra_options and "cli_path" in config.extra_options:
            self.cli_executable = str(config.extra_options["cli_path"])
            self._explicit_executable = True

    def resolve_cli_path(self) -> str | None:
        """Resolves the CLI executable path cleanly (preferring .exe/.cmd over .ps1 on Windows)."""
        explicit = None
        if self.config.extra_options and "cli_path" in self.config.extra_options:
            explicit = str(self.config.extra_options["cli_path"])
            self.cli_executable = explicit
        elif self._explicit_executable:
            explicit = self.cli_executable

        if explicit:
            # Direct explicit path/binary override
            return _resolve_cli_binary(
                (explicit,),
                explicit_path=explicit if (os.path.isabs(explicit) or os.sep in explicit or "/" in explicit) else None,
            ) or (os.path.abspath(explicit) if os.path.exists(explicit) else shutil.which(explicit))

        return _resolve_cli_binary(
            self.cli_candidates,
            env_var=self.cli_env_var,
            fallback_paths=self.cli_fallback_paths,
        )

    def _default_cli_args(self, canon_workspace: str, prompt: str, timeout: float) -> list[str] | None:
        """Subclasses override to supply curated headless CLI flags; base class fails closed without cli_args."""
        return None

    def _encode_stdin_payload(self, prompt: str) -> bytes | None:
        """Returns UTF-8 bytes to pipe via stdin (None skips writing stdin)."""
        if self.config.extra_options and self.config.extra_options.get("pipe_stdin"):
            return prompt.encode("utf-8")
        return None

    def _probe_version(self, resolved_path: str) -> tuple[bool, str]:
        """Runs a cached non-generative `<cli> --version` check to verify runnable binary."""
        now = time.monotonic()
        try:
            mtime = os.path.getmtime(resolved_path)
        except OSError:
            mtime = 0.0
        cache_key = (resolved_path, mtime)
        cached = _VERSION_PROBE_CACHE.get(cache_key)
        if cached is not None and (now - cached[2]) < _VERSION_PROBE_TTL_SECONDS:
            return cached[0], cached[1]
        try:
            argv = _wrap_command_for_platform(resolved_path, ["--version"])
            proc = subprocess.run(
                argv,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=8.0,
                check=False,
            )
            ver = (proc.stdout or proc.stderr or "").strip().splitlines()
            ver_line = SecretRedactor.redact(ver[0][:80]) if ver else ""
            if proc.returncode == 0:
                res = (True, ver_line or "version check ok")
            else:
                res = (False, ver_line or f"--version exited with code {proc.returncode}")
        except Exception as exc:
            res = (False, SecretRedactor.redact(str(exc)))
        _VERSION_PROBE_CACHE[cache_key] = (res[0], res[1], time.monotonic())
        return res

    async def check_health(self, model: str | None = None) -> ProviderHealth:
        """Verifies CLI executable availability and `--version` responsiveness without running an LLM turn."""
        resolved = self.resolve_cli_path()
        if not resolved:
            return ProviderHealth(
                provider=self.provider_id,
                model=model or self.default_model_label,
                is_available=False,
                reason=f"{self.provider_id} CLI executable '{self.cli_executable}' not found.",
            )
        ver_ok, ver_detail = await asyncio.to_thread(self._probe_version, resolved)
        if not ver_ok:
            return ProviderHealth(
                provider=self.provider_id,
                model=model or self.default_model_label,
                is_available=False,
                reason=f"{self.provider_id} CLI health check failed at '{resolved}': {ver_detail}",
            )
        return ProviderHealth(
            provider=self.provider_id,
            model=model or self.default_model_label,
            is_available=True,
            reason=f"{self.provider_id} CLI executable located at '{resolved}' ({ver_detail}).",
        )

    async def execute_task(
        self,
        prompt: str,
        workspace_path: str,
        timeout_seconds: float | None = None,
        event_callback: Callable[[AgentEvent], None] | None = None,
    ) -> AgentExecutionResult:
        """Executes a coding task prompt inside the target workspace boundary via subprocess CLI."""
        check_noninferential_guard(f"{type(self).__name__}.execute_task")
        self._is_cancelled = False
        start_time = time.time()
        timeout = timeout_seconds or self.config.timeout_seconds
        events: list[AgentEvent] = []
        conversation_id = str(uuid.uuid4())

        def dispatch_event(event: AgentEvent) -> None:
            events.append(event)
            if event_callback:
                try:
                    event_callback(event)
                except Exception:
                    pass

        # 1. Enforce strict workspace confinement
        canon_workspace = canonicalize_path(workspace_path)
        if not canon_workspace or not os.path.exists(canon_workspace):
            err_msg = f"Invalid or non-existent workspace path: '{workspace_path}'."
            dispatch_event(AgentFailed(error_type="WorkspaceConfinementError", error_message=err_msg))
            return AgentExecutionResult(
                status=RuntimeStatus.FAILED,
                text_output="",
                conversation_id=conversation_id,
                duration_seconds=0.0,
                events=events,
                error_message=err_msg,
            )

        # 2. Validate CLI executable presence
        cli_path = self.resolve_cli_path()
        if not cli_path:
            err_msg = f"{self.provider_id} CLI executable '{self.cli_executable}' not found."
            dispatch_event(AgentFailed(error_type="CLINotFoundError", error_message=err_msg))
            return AgentExecutionResult(
                status=RuntimeStatus.FAILED,
                text_output="",
                conversation_id=conversation_id,
                duration_seconds=0.0,
                events=events,
                error_message=err_msg,
            )

        dispatch_event(AgentStarted(conversation_id=conversation_id, workspace_path=canon_workspace))

        # 3. Construct invocation arguments (fail-closed if plain base adapter lacks cli_args)
        if self.config.extra_options and "cli_args" in self.config.extra_options:
            raw_args = self.config.extra_options["cli_args"]
            extra_args = [
                str(a).replace("{workspace}", canon_workspace).replace("{prompt}", prompt) if isinstance(a, str) else str(a)
                for a in raw_args
            ]
        else:
            extra_args = self._default_cli_args(canon_workspace, prompt, timeout)
            if extra_args is None:
                err_msg = (
                    "Antigravity CLI invocation arguments must be explicitly configured via "
                    "RuntimeConfig.extra_options['cli_args']. No unverified default command is assumed."
                )
                dispatch_event(AgentFailed(error_type="CLIConfigurationError", error_message=err_msg))
                return AgentExecutionResult(
                    status=RuntimeStatus.FAILED,
                    text_output="",
                    conversation_id=conversation_id,
                    duration_seconds=0.0,
                    events=events,
                    error_message=err_msg,
                )

        cmd = _wrap_command_for_platform(cli_path, extra_args)
        stdin_bytes = self._encode_stdin_payload(prompt)
        env = sanitize_environment(extra_env=self.config.extra_options.get("env"))

        prompt_tokens = 0
        candidates_tokens = 0
        total_tokens = 0
        accumulated_stdout_chunks: list[str] = []
        accumulated_stderr_chunks: list[str] = []

        try:
            process = await asyncio.create_subprocess_exec(
                *cmd,
                cwd=canon_workspace,
                stdin=asyncio.subprocess.PIPE if stdin_bytes is not None else asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=env,
            )
            self._active_process = process
            self._active_pid = process.pid

            if stdin_bytes is not None and process.stdin is not None:
                try:
                    process.stdin.write(stdin_bytes)
                    await process.stdin.drain()
                    process.stdin.close()
                except Exception:
                    pass

            async def _stream_reader():
                nonlocal prompt_tokens, candidates_tokens, total_tokens
                while True:
                    line_bytes = await process.stdout.readline()
                    if not line_bytes:
                        break
                    raw_line = line_bytes.decode("utf-8", errors="replace").rstrip("\r\n")
                    redacted_line = SecretRedactor.redact(raw_line)
                    accumulated_stdout_chunks.append(redacted_line)

                    stripped = raw_line.strip()
                    if stripped.startswith("{") and stripped.endswith("}"):
                        try:
                            payload = json.loads(stripped)
                            p_tok, c_tok, t_tok = _extract_tokens_from_dict(payload)
                            if p_tok or c_tok or t_tok:
                                prompt_tokens = p_tok
                                candidates_tokens = c_tok
                                total_tokens = t_tok
                                dispatch_event(
                                    UsageUpdated(
                                        prompt_tokens=prompt_tokens,
                                        candidates_tokens=candidates_tokens,
                                        total_tokens=total_tokens,
                                    )
                                )
                            if payload.get("event") == "result" and isinstance(payload.get("result"), dict):
                                rp, rc, rt = _extract_tokens_from_dict(payload["result"])
                                if rp or rc or rt:
                                    prompt_tokens, candidates_tokens, total_tokens = rp, rc, rt
                                    dispatch_event(
                                        UsageUpdated(
                                            prompt_tokens=prompt_tokens,
                                            candidates_tokens=candidates_tokens,
                                            total_tokens=total_tokens,
                                        )
                                    )
                                if payload["result"].get("response"):
                                    dispatch_event(AgentMessage(content=SecretRedactor.redact(str(payload["result"]["response"]))))
                            elif "content" in payload:
                                dispatch_event(AgentMessage(content=SecretRedactor.redact(str(payload["content"]))))
                        except Exception:
                            pass
                    elif redacted_line:
                        dispatch_event(AgentMessage(content=redacted_line))

                stderr_bytes = await process.stderr.read()
                if stderr_bytes:
                    raw_err = stderr_bytes.decode("utf-8", errors="replace")
                    accumulated_stderr_chunks.append(SecretRedactor.redact(raw_err))

                await process.wait()

            async def _cleanup_terminated_process() -> None:
                if self._active_pid:
                    kill_process_tree(self._active_pid)
                try:
                    if process.returncode is None:
                        await asyncio.wait_for(process.wait(), timeout=2.0)
                except Exception:
                    pass
                transport = getattr(process, "_transport", None)
                if transport is not None:
                    try:
                        transport.close()
                    except Exception:
                        pass

            try:
                await asyncio.wait_for(_stream_reader(), timeout=timeout)
            except asyncio.TimeoutError:
                await _cleanup_terminated_process()
                duration = time.time() - start_time
                dispatch_event(AgentCancelled(reason=f"Execution timed out after {timeout:.1f}s"))
                return AgentExecutionResult(
                    status=RuntimeStatus.TIMEOUT,
                    text_output="\n".join(accumulated_stdout_chunks),
                    conversation_id=conversation_id,
                    duration_seconds=duration,
                    events=events,
                    prompt_tokens=prompt_tokens,
                    candidates_tokens=candidates_tokens,
                    total_tokens=total_tokens,
                    error_message=f"Task timed out after {timeout} seconds",
                )
            except asyncio.CancelledError:
                await _cleanup_terminated_process()
                duration = time.time() - start_time
                dispatch_event(AgentCancelled(reason="Execution explicitly cancelled"))
                return AgentExecutionResult(
                    status=RuntimeStatus.CANCELLED,
                    text_output="\n".join(accumulated_stdout_chunks),
                    conversation_id=conversation_id,
                    duration_seconds=duration,
                    events=events,
                    prompt_tokens=prompt_tokens,
                    candidates_tokens=candidates_tokens,
                    total_tokens=total_tokens,
                    error_message="Execution was cancelled",
                )

            duration = time.time() - start_time
            full_stdout = "\n".join(accumulated_stdout_chunks)
            full_stderr = "\n".join(accumulated_stderr_chunks).strip()
            parsed = _parse_cli_json_payload(full_stdout)

            if parsed is not None:
                if parsed["conversation_id"]:
                    conversation_id = parsed["conversation_id"]
                if parsed["prompt_tokens"] or parsed["candidates_tokens"] or parsed["total_tokens"]:
                    prompt_tokens = parsed["prompt_tokens"]
                    candidates_tokens = parsed["candidates_tokens"]
                    total_tokens = parsed["total_tokens"]
                final_text = SecretRedactor.redact(parsed["text"])
                parsed_err = SecretRedactor.redact(parsed["error"]) if parsed["error"] else None
                parsed_status = parsed["status"].upper()
            else:
                final_text = full_stdout
                parsed_err = None
                parsed_status = ""

            has_error_envelope = bool(parsed_err) or parsed_status == "ERROR"
            if process.returncode == 0 and not has_error_envelope:
                dispatch_event(AgentCompleted(text_output=final_text, duration_seconds=duration))
                return AgentExecutionResult(
                    status=RuntimeStatus.COMPLETED,
                    text_output=final_text,
                    conversation_id=conversation_id,
                    duration_seconds=duration,
                    events=events,
                    prompt_tokens=prompt_tokens,
                    candidates_tokens=candidates_tokens,
                    total_tokens=total_tokens,
                )

            err_msg = parsed_err or full_stderr or f"{self.provider_id} CLI process exited with code {process.returncode}"
            err_msg = SecretRedactor.redact(err_msg)
            err_type = "AuthenticationError" if _looks_like_auth_failure(err_msg + "\n" + full_stderr) else "CLIProcessError"
            dispatch_event(AgentFailed(error_type=err_type, error_message=err_msg))
            return AgentExecutionResult(
                status=RuntimeStatus.FAILED,
                text_output=final_text,
                conversation_id=conversation_id,
                duration_seconds=duration,
                events=events,
                prompt_tokens=prompt_tokens,
                candidates_tokens=candidates_tokens,
                total_tokens=total_tokens,
                error_message=err_msg,
            )

        except Exception as e:
            if self._active_pid:
                kill_process_tree(self._active_pid)
            duration = time.time() - start_time
            redacted_err = SecretRedactor.redact(str(e))
            dispatch_event(AgentFailed(error_type=type(e).__name__, error_message=redacted_err))
            return AgentExecutionResult(
                status=RuntimeStatus.FAILED,
                text_output="",
                conversation_id=conversation_id,
                duration_seconds=duration,
                events=events,
                error_message=redacted_err,
            )
        finally:
            self._active_process = None
            self._active_pid = None

    async def cancel(self) -> None:
        """Explicitly cancels the active CLI subprocess and process tree."""
        self._is_cancelled = True
        if self._active_pid:
            kill_process_tree(self._active_pid)

    async def close(self) -> None:
        """Closes any active subprocesses."""
        await self.cancel()
        self._active_process = None
        self._active_pid = None


class AgyCLIAdapter(AntigravityCLIAdapter):
    """Native adapter invoking signed-in Antigravity CLI (`agy`) via NDJSON stdin + stream-json output."""

    provider_id = "agy-cli"
    default_model_label = "agy-subscription"
    cli_env_var = "ANTIGRAVITY_CLI_PATH"
    cli_candidates = ("agy.exe", "agy")
    cli_fallback_paths = (
        os.path.join(os.path.expanduser("~"), "AppData", "Local", "agy", "bin", "agy.exe"),
        r"C:\Users\tamil\AppData\Local\agy\bin\agy.exe",
    )

    def _effective_model(self) -> str | None:
        env_m = os.environ.get("AGY_MODEL", "").strip()
        if env_m:
            return env_m
        cfg_m = (self.config.model or "").strip()
        if cfg_m and cfg_m not in ("gemma4:31b-cloud", "primary-sdk", "primary-cli", "default"):
            return cfg_m
        return None

    def _default_cli_args(self, canon_workspace: str, prompt: str, timeout: float) -> list[str]:
        args = [
            "--input-format",
            "stream-json",
            "--output-format",
            "stream-json",
            "--print-timeout",
            f"{max(5, int(timeout))}s",
            "--disable-slash-commands",
            "--dangerously-skip-permissions",
            "--add-dir",
            canon_workspace,
        ]
        model = self._effective_model()
        if model:
            args.extend(["--model", model])
        return args

    def _encode_stdin_payload(self, prompt: str) -> bytes:
        msg = {
            "event": "user",
            "message": {
                "role": "user",
                "content": prompt,
            },
        }
        return (json.dumps(msg) + "\n").encode("utf-8")


class GeminiCLIAdapter(AntigravityCLIAdapter):
    """Native adapter invoking Gemini CLI (`gemini`) via headless `-p \"\" -o json` with stdin piping."""

    provider_id = "gemini-cli"
    default_model_label = "gemini-cli-subscription"
    cli_env_var = "GEMINI_CLI_PATH"
    cli_candidates = ("gemini.cmd", "gemini.exe", "gemini")
    cli_fallback_paths = (
        os.path.join(os.path.expanduser("~"), "AppData", "Roaming", "npm", "gemini.cmd"),
    )

    def _effective_model(self) -> str | None:
        env_m = os.environ.get("GEMINI_CLI_MODEL", "").strip()
        if env_m:
            return env_m
        cfg_m = (self.config.model or "").strip()
        if cfg_m and cfg_m not in ("gemma4:31b-cloud", "primary-sdk", "primary-cli", "default"):
            return cfg_m
        return None

    def _default_cli_args(self, canon_workspace: str, prompt: str, timeout: float) -> list[str]:
        approval_mode = str((self.config.extra_options or {}).get("approval_mode") or "yolo").strip()
        args = [
            "-p",
            "",
            "-o",
            "json",
            "--skip-trust",
            "--include-directories",
            canon_workspace,
            "--approval-mode",
            approval_mode,
        ]
        model = self._effective_model()
        if model:
            args.extend(["-m", model])
        return args

    def _encode_stdin_payload(self, prompt: str) -> bytes:
        return prompt.encode("utf-8")

