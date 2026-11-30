"""Resilient multi-provider agent runtime supporting automatic fallback across inference backends."""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from typing import Any, Callable, List, Optional

from src.diagnostics.redaction import SecretRedactor
from src.runtime.events import (
    AgentCompleted,
    AgentEvent,
    AgentFailed,
    AgentMessage,
    AgentStarted,
    EventType,
)
from src.runtime.interface import AgentRuntime
from src.runtime.local_action_runtime import LocalWorkspaceActionRuntime
from src.runtime.models import (
    AgentExecutionResult,
    AuthenticationError,
    RuntimeConfig,
    RuntimeStatus,
)
from src.runtime.provider_adapter import (
    ModelExecutionRequest,
    ProviderAuthenticationError,
    ProviderExecutionError,
    ProviderRuntimeAdapter,
    ProviderRuntimeError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)

logger = logging.getLogger(__name__)


class LLMDrivenActionRuntime(AgentRuntime):
    """Bridges any ModelExecutionProvider (Gemini, Dahl, OpenAI-compatible) with sandboxed workspace actions."""

    SYSTEM_PROMPT = (
        "You are an autonomous engineering orchestrator agent modifying a local repository.\n"
        "Emit structured JSON `{\"actions\": [...]}` inside ```json ... ``` OR fenced tool blocks.\n\n"
        "Rules:\n"
        "- NEVER call `run_command` with `mkdir`, `ls`, `cat`, or shell builtins (`write_file` auto-creates parent directories; use `list_dir`/`read_file` instead).\n"
        "- Create/update ALL required implementation files AND test files named in Verification Requirements before finishing.\n\n"
        "Supported actions:\n"
        "- `list_dir` (path): ```list_dir: .\\n```\n"
        "- `grep_search` (pattern): ```grep_search: def verify_jwt\\n```\n"
        "- `read_file` (path): ```read_file: <relative_path>\\n```\n"
        "- `write_file` (path, content): ```write_file: <relative_path>\\n<content>\\n```\n"
        "- `edit_file` (path, search, replace): ```edit_file: <relative_path>\\n<<<<<<< SEARCH\\n<old>\\n=======\\n<new>\\n>>>>>>> REPLACE\\n```\n"
        "- `run_command` (command): ```run_command\\n<command>\\n```\n"
    )

    def __init__(
        self,
        provider_adapter: ProviderRuntimeAdapter,
        model_name: Optional[str] = None,
        workspace_action_runtime: Optional[LocalWorkspaceActionRuntime] = None,
        runtime_name: Optional[str] = None,
        max_turns: int = 8,
    ):
        self.provider_adapter = provider_adapter
        self.model_name = model_name
        self.action_runtime = workspace_action_runtime or LocalWorkspaceActionRuntime()
        self.runtime_name = runtime_name or f"llm-{provider_adapter.provider_name}"
        self.max_turns = max(1, max_turns)
        self.config = RuntimeConfig()
        self._is_cancelled = False

    def _resolve_model_name(self) -> str:
        """Resolves the target model ID without substituting invalid literals like 'default'."""
        if self.model_name and self.model_name.strip():
            return self.model_name.strip()
        cfg = getattr(self.provider_adapter, "config", None)
        if cfg is not None and getattr(cfg, "model_id", None):
            return str(cfg.model_id)
        if getattr(self.provider_adapter, "default_model", None):
            return str(self.provider_adapter.default_model)
        if getattr(self.config, "model", None):
            return str(self.config.model)
        return ""

    @staticmethod
    def _gather_workspace_snapshot(workspace_path: str, max_files: int = 60) -> str:
        """Builds a bounded, secret-free file inventory of the workspace."""
        import os
        from src.policies.confinement import is_sensitive_path

        if not workspace_path or not os.path.isdir(workspace_path):
            return ""
        ignore_dirs = {".git", ".aeo", "__pycache__", ".pytest_cache", "venv", ".venv", "node_modules"}
        files: list[str] = []
        for dp, dns, fns in os.walk(workspace_path):
            dns[:] = sorted(d for d in dns if d not in ignore_dirs and not d.startswith(".worktree_aeo_"))
            for fn in sorted(fns):
                rel = os.path.relpath(os.path.join(dp, fn), workspace_path).replace("\\", "/")
                if is_sensitive_path(rel):
                    continue
                files.append(rel)
                if len(files) >= max_files:
                    files.append("... [truncated]")
                    return "\n".join(files)
        return "\n".join(files)

    async def initialize(self, config: RuntimeConfig) -> None:
        self.config = config
        await self.action_runtime.initialize(config)

    async def cancel(self) -> None:
        self._is_cancelled = True
        await self.action_runtime.cancel()

    async def close(self) -> None:
        await self.cancel()
        await self.action_runtime.close()

    async def execute_task(
        self,
        prompt: str,
        workspace_path: str,
        timeout_seconds: Optional[float] = None,
        event_callback: Optional[Callable[[AgentEvent], None]] = None,
    ) -> AgentExecutionResult:
        if self._is_cancelled:
            raise asyncio.CancelledError("Runtime execution was cancelled")

        start_time = time.monotonic()
        conv_id = f"llm-{uuid.uuid4().hex[:8]}"

        if event_callback:
            event_callback(
                AgentStarted(
                    conversation_id=conv_id,
                    workspace_path=workspace_path,
                )
            )

        # 1. Check if the prompt already contains explicit structured workspace actions
        direct_actions = self.action_runtime.parse_actions_from_prompt(prompt)
        if direct_actions:
            return await self.action_runtime.execute_task(
                prompt=prompt,
                workspace_path=workspace_path,
                timeout_seconds=timeout_seconds,
                event_callback=event_callback,
            )

        resolved_model = self._resolve_model_name()
        is_planning_prompt = "JSON SCHEMA" in prompt and "ProposedPlan" in prompt or (
            "System Constraints & JSON Schema" in prompt and '"tasks"' in prompt
        )

        # 2. Planning prompts return raw JSON directly in one turn
        if is_planning_prompt:
            req = ModelExecutionRequest(
                project_id=self.config.project or "project",
                graph_version=1,
                run_id=conv_id,
                selected_provider=self.provider_adapter.provider_name,
                selected_model=resolved_model,
                category="planning",
                prompt_text=prompt,
                timeout_seconds=timeout_seconds or 120.0,
                workspace_path=workspace_path,
            )
            if event_callback:
                event_callback(
                    AgentEvent(
                        event_type=EventType.AGENT_MESSAGE,
                        details={
                            "io_direction": "input",
                            "channel": "prompt",
                            "provider": self.provider_adapter.provider_name,
                            "model": resolved_model,
                            "turn": 0,
                            "text": SecretRedactor.redact(prompt[:4000]),
                        },
                    )
                )
            try:
                llm_result = await self.provider_adapter.execute(req)
            except (ProviderRuntimeError, Exception) as err:
                if event_callback:
                    event_callback(
                        AgentFailed(
                            error_type=type(err).__name__,
                            error_message=SecretRedactor.redact(str(err)),
                        )
                    )
                raise

            llm_text = llm_result.text_output or ""
            if event_callback:
                event_callback(
                    AgentEvent(
                        event_type=EventType.AGENT_MESSAGE,
                        details={
                            "io_direction": "output",
                            "channel": "model_response",
                            "provider": self.provider_adapter.provider_name,
                            "model": resolved_model,
                            "turn": 0,
                            "text": SecretRedactor.redact(llm_text[:6000]),
                        },
                    )
                )
            p_tok = llm_result.input_tokens or 0
            c_tok = llm_result.output_tokens or 0
            return AgentExecutionResult(
                status=RuntimeStatus.COMPLETED,
                text_output=llm_text,
                conversation_id=conv_id,
                duration_seconds=time.monotonic() - start_time,
                prompt_tokens=p_tok,
                candidates_tokens=c_tok,
                total_tokens=p_tok + c_tok,
            )

        # 3. Coding tasks: bounded multi-turn tool-use loop with workspace awareness
        snapshot = self._gather_workspace_snapshot(workspace_path)
        snapshot_section = f"\n\nWorkspace Files:\n{snapshot}" if snapshot else ""
        conversation = (
            f"{self.SYSTEM_PROMPT}\n\nTask Specification:\n{prompt}{snapshot_section}\n\n"
            "Inspect relevant files if needed, then output the required file edits and/or commands."
        )

        total_prompt_tokens = 0
        total_output_tokens = 0
        total_tool_calls = 0
        total_mutations = 0
        last_exec_result: Optional[AgentExecutionResult] = None
        last_llm_text = ""
        awaiting_fix_turn = False

        for turn in range(1, self.max_turns + 1):
            if self._is_cancelled:
                raise asyncio.CancelledError("Runtime execution was cancelled")

            req = ModelExecutionRequest(
                project_id=self.config.project or "project",
                graph_version=1,
                run_id=conv_id,
                selected_provider=self.provider_adapter.provider_name,
                selected_model=resolved_model,
                category="coding",
                prompt_text=conversation,
                timeout_seconds=timeout_seconds or 120.0,
                workspace_path=workspace_path,
            )

            if event_callback:
                event_callback(
                    AgentEvent(
                        event_type=EventType.AGENT_MESSAGE,
                        details={
                            "io_direction": "input",
                            "channel": "prompt",
                            "provider": self.provider_adapter.provider_name,
                            "model": resolved_model,
                            "turn": turn,
                            "text": SecretRedactor.redact((prompt if turn == 1 else conversation[-2500:])[:4000]),
                        },
                    )
                )
            try:
                llm_result = await self.provider_adapter.execute(req)
            except (ProviderRuntimeError, Exception) as err:
                if event_callback:
                    event_callback(
                        AgentFailed(
                            error_type=type(err).__name__,
                            error_message=SecretRedactor.redact(str(err)),
                        )
                    )
                raise

            if llm_result.input_tokens is not None:
                total_prompt_tokens += llm_result.input_tokens
            if llm_result.output_tokens is not None:
                total_output_tokens += llm_result.output_tokens

            llm_text = llm_result.text_output or ""
            last_llm_text = llm_text
            if event_callback:
                msg_ev = AgentMessage(
                    content=SecretRedactor.redact(llm_text[:2000]),
                )
                msg_ev.details.update(
                    {
                        "io_direction": "output",
                        "channel": "model_response",
                        "provider": self.provider_adapter.provider_name,
                        "model": resolved_model,
                        "turn": turn,
                        "text": SecretRedactor.redact(llm_text[:6000]),
                    }
                )
                event_callback(msg_ev)

            parsed_actions = self.action_runtime.parse_actions_from_prompt(llm_text)
            if not parsed_actions:
                if total_mutations > 0 and last_exec_result is not None and not awaiting_fix_turn:
                    break
                if turn < self.max_turns:
                    awaiting_fix_turn = False
                    conversation += (
                        f"\n\nAssistant:\n{llm_text}\n\nSystem Feedback:\n"
                        'No valid structured action blocks were parsed (ensure valid JSON with "search" and "replace" string fields, '
                        "not SEARCH/REPLACE markers inside JSON). Emit valid ```json {\"actions\": [...]} ``` OR "
                        "```read_file: <path>```, ```write_file: <path>```, or ```edit_file: <path>``` blocks."
                    )
                    continue
                return AgentExecutionResult(
                    status=RuntimeStatus.FAILED,
                    text_output=llm_text,
                    conversation_id=conv_id,
                    duration_seconds=time.monotonic() - start_time,
                    tool_calls_count=total_tool_calls,
                    prompt_tokens=total_prompt_tokens,
                    candidates_tokens=total_output_tokens,
                    total_tokens=total_prompt_tokens + total_output_tokens,
                    error_message="LLM response contained no executable workspace actions.",
                )

            exec_result = await self.action_runtime.execute_task(
                prompt=llm_text,
                workspace_path=workspace_path,
                timeout_seconds=timeout_seconds,
                event_callback=event_callback,
            )
            last_exec_result = exec_result
            total_tool_calls += exec_result.tool_calls_count

            # Never retry policy/confinement violations
            if exec_result.policy_violations:
                exec_result.prompt_tokens = total_prompt_tokens
                exec_result.candidates_tokens = total_output_tokens
                exec_result.total_tokens = total_prompt_tokens + total_output_tokens
                return exec_result

            if exec_result.status == RuntimeStatus.FAILED:
                if turn < self.max_turns:
                    obs_section = (
                        f"\n\nTool Partial Outputs Before Error:\n{exec_result.text_output}"
                        if (exec_result.text_output or "").strip()
                        else ""
                    )
                    conversation += (
                        f"\n\nAssistant:\n{llm_text}{obs_section}\n\nTool Execution Error:\n"
                        f"{exec_result.error_message}\nPlease inspect the observations above and fix the action."
                    )
                    continue
                exec_result.prompt_tokens = total_prompt_tokens
                exec_result.candidates_tokens = total_output_tokens
                exec_result.total_tokens = total_prompt_tokens + total_output_tokens
                return exec_result

            if exec_result.tool_calls_count == 0 and total_mutations == 0:
                if turn < self.max_turns:
                    conversation += (
                        f"\n\nAssistant:\n{llm_text}\n\nSystem Feedback:\n"
                        'Unrecognized or empty action payload (0 tools executed). Emit valid actions like {"actions": [{"action": "write_file", "path": "pkg/mod.py", "content": "..."}]}.'
                    )
                    continue
                return AgentExecutionResult(
                    status=RuntimeStatus.FAILED,
                    text_output=llm_text,
                    conversation_id=conv_id,
                    duration_seconds=time.monotonic() - start_time,
                    tool_calls_count=total_tool_calls,
                    prompt_tokens=total_prompt_tokens,
                    candidates_tokens=total_output_tokens,
                    total_tokens=total_prompt_tokens + total_output_tokens,
                    error_message="LLM actions produced 0 executable tool calls.",
                )

            mutation_count = sum(
                1 for a in parsed_actions if a.get("action") in ("write_file", "create_file", "edit_file", "run_command")
            )
            file_mutation_count = sum(
                1 for a in parsed_actions if a.get("action") in ("write_file", "create_file", "edit_file")
            )
            run_cmd_count = sum(1 for a in parsed_actions if a.get("action") == "run_command")
            read_only_count = sum(
                1 for a in parsed_actions if a.get("action") in ("read_file", "list_dir", "grep_search")
            )
            total_mutations += mutation_count

            cmd_out_text = exec_result.text_output or ""
            has_failed_cmd = run_cmd_count > 0 and any(
                marker in cmd_out_text
                for marker in (
                    "FAILED ",
                    "== FAILURES ==",
                    "== ERRORS ==",
                    "ERROR collecting",
                    "AssertionError:",
                    "AttributeError:",
                    "KeyError:",
                    "ValueError:",
                    "TypeError:",
                    "NameError:",
                    "ZeroDivisionError:",
                    "SyntaxError:",
                    "ImportError:",
                    "IndentationError:",
                    "ModuleNotFoundError:",
                )
            )

            # Give the LLM another turn when it only inspected files OR a run_command test run reported failures
            if turn < self.max_turns and (
                (file_mutation_count == 0 and (read_only_count > 0 or run_cmd_count > 0))
                or has_failed_cmd
            ):
                awaiting_fix_turn = bool(has_failed_cmd)
                nudge = (
                    "The command output above reported test or syntax errors; fix the affected files and re-verify."
                    if has_failed_cmd
                    else "Now apply the necessary edits or file writes."
                )
                conversation += (
                    f"\n\nAssistant:\n{llm_text}\n\nTool Observations:\n"
                    f"{exec_result.text_output}\n\n{nudge}"
                )
                continue

            awaiting_fix_turn = False
            break

        if last_exec_result is None:
            return AgentExecutionResult(
                status=RuntimeStatus.FAILED,
                text_output=last_llm_text,
                conversation_id=conv_id,
                duration_seconds=time.monotonic() - start_time,
                tool_calls_count=total_tool_calls,
                prompt_tokens=total_prompt_tokens,
                candidates_tokens=total_output_tokens,
                total_tokens=total_prompt_tokens + total_output_tokens,
                error_message="Execution loop ended without producing workspace actions.",
            )

        last_exec_result.tool_calls_count = total_tool_calls
        last_exec_result.prompt_tokens = total_prompt_tokens
        last_exec_result.candidates_tokens = total_output_tokens
        last_exec_result.total_tokens = total_prompt_tokens + total_output_tokens
        return last_exec_result


class ResilientAgentRuntime(AgentRuntime):
    """Chains multiple AgentRuntime tiers in fallback order to guarantee execution continuity."""

    _TRIP_MARKERS = (
        "http 401",
        "http 402",
        "http 403",
        "http 404",
        "status 402",
        "status 404",
        "model_not_found",
        "unsupported_client",
        "ineligibletiererror",
        "add usage credits",
        "authentication",
        "api key",
        "not found",
        "timed out",
    )

    def __init__(
        self,
        runtimes: List[AgentRuntime],
        tier_names: Optional[List[str]] = None,
        cooldown_seconds: float = 120.0,
    ):
        if not runtimes:
            raise ValueError("ResilientAgentRuntime requires at least one runtime.")
        self.runtimes = list(runtimes)
        self.tier_names = tier_names or [type(r).__name__ for r in runtimes]
        self.cooldown_seconds = max(0.0, float(cooldown_seconds))
        self._active_runtime_index = 0
        self._config = RuntimeConfig()
        self._is_cancelled = False
        self._tier_cooldowns: dict[int, float] = {}
        self._tier_last_error: dict[int, str] = {}

    def _should_trip_cooldown(self, runtime: AgentRuntime, detail: str, status: RuntimeStatus | None = None) -> bool:
        if isinstance(runtime, LocalWorkspaceActionRuntime) or self.cooldown_seconds <= 0:
            return False
        if status == RuntimeStatus.TIMEOUT:
            return True
        low = (detail or "").lower()
        return any(m in low for m in self._TRIP_MARKERS)

    @property
    def active_tier_name(self) -> str:
        if 0 <= self._active_runtime_index < len(self.tier_names):
            return self.tier_names[self._active_runtime_index]
        return "unknown"

    async def initialize(self, config: RuntimeConfig) -> None:
        self._config = config
        for r in self.runtimes:
            try:
                await r.initialize(config)
            except Exception as e:
                logger.warning(f"Failed to initialize runtime tier {type(r).__name__}: {e}")

    async def cancel(self) -> None:
        self._is_cancelled = True
        for r in self.runtimes:
            try:
                await r.cancel()
            except Exception:
                pass

    async def close(self) -> None:
        await self.cancel()
        for r in self.runtimes:
            try:
                await r.close()
            except Exception:
                pass

    async def execute_task(
        self,
        prompt: str,
        workspace_path: str,
        timeout_seconds: Optional[float] = None,
        event_callback: Optional[Callable[[AgentEvent], None]] = None,
    ) -> AgentExecutionResult:
        if self._is_cancelled:
            raise asyncio.CancelledError("Runtime execution was cancelled")

        errors: List[str] = []
        now = time.monotonic()
        for i, runtime in enumerate(self.runtimes):
            tier_name = self.tier_names[i] if i < len(self.tier_names) else type(runtime).__name__
            if not isinstance(runtime, LocalWorkspaceActionRuntime):
                trip_until = self._tier_cooldowns.get(i, 0.0)
                if now < trip_until:
                    cached_reason = self._tier_last_error.get(i, "recent failure")
                    errors.append(f"Tier {tier_name}: circuit cooldown ({cached_reason})")
                    continue
            self._active_runtime_index = i
            try:
                logger.info(f"Attempting task execution with tier {i + 1}/{len(self.runtimes)}: {tier_name}")
                result = await runtime.execute_task(
                    prompt=prompt,
                    workspace_path=workspace_path,
                    timeout_seconds=timeout_seconds,
                    event_callback=event_callback,
                )
                if result.is_success:
                    # Never disguise a failed LLM cascade as COMPLETED when final LocalWorkspaceActionRuntime found no actions
                    if (
                        isinstance(runtime, LocalWorkspaceActionRuntime)
                        and errors
                        and result.tool_calls_count == 0
                        and "no executable file actions" in (result.text_output or "").lower()
                    ):
                        errors.append(f"Tier {tier_name}: no explicit action blocks found after LLM tiers failed")
                        continue
                    self._tier_cooldowns.pop(i, None)
                    self._tier_last_error.pop(i, None)
                    return result
                else:
                    msg = result.error_message or result.status.value
                    errors.append(f"Tier {tier_name} executed but reported failure: {msg}")
                    if self._should_trip_cooldown(runtime, msg, status=result.status):
                        self._tier_cooldowns[i] = time.monotonic() + self.cooldown_seconds
                        self._tier_last_error[i] = SecretRedactor.redact(msg)[:160]
            except (
                AuthenticationError,
                ProviderAuthenticationError,
                ProviderUnavailableError,
                ProviderTimeoutError,
                ProviderExecutionError,
                Exception,
            ) as err:
                redacted_err = SecretRedactor.redact(str(err))
                logger.warning(f"Tier {tier_name} failed: {redacted_err}. Falling back to next tier.")
                errors.append(f"Tier {tier_name}: {redacted_err}")
                if self._should_trip_cooldown(runtime, redacted_err) or isinstance(
                    err, (AuthenticationError, ProviderAuthenticationError, ProviderTimeoutError)
                ):
                    self._tier_cooldowns[i] = time.monotonic() + self.cooldown_seconds
                    self._tier_last_error[i] = redacted_err[:160]
                continue

        # If all runtimes failed
        err_summary = "; ".join(errors)
        return AgentExecutionResult(
            conversation_id=str(uuid.uuid4()),
            status=RuntimeStatus.FAILED,
            error_message=f"All {len(self.runtimes)} runtime tiers exhausted: {err_summary}",
        )
