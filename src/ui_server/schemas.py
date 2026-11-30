"""Pydantic v2 request and response schemas for the AEO Control-Plane UI API."""

from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field


class CreateProjectRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=160)
    root_path: str = Field(..., min_length=1)
    specification: str = Field(..., min_length=1)
    target_branch: str = Field(default="master", min_length=1)
    integration_policy: Literal["MANUAL_REVIEW", "DIRECT_MERGE"] = "MANUAL_REVIEW"
    execution_strategy: Literal["single", "adaptive", "squad"] = "single"
    budget_strategy: Literal["downgrade_then_pivot", "pivot_only", "strict_halt"] = "downgrade_then_pivot"
    execution_sandbox: Literal[
        "worktree_local",
        "docker_container",
        "enterprise_container_sandbox",
        "windows_multi_sid_pool",
        "qemu_whpx_vm",
        "auto",
    ] = "worktree_local"
    docker_image: str = Field(default="python:3.11-slim", min_length=1)
    docker_network: Literal["none", "bridge"] = "none"


class UpdateProjectSettingsRequest(BaseModel):
    execution_strategy: Literal["single", "adaptive", "squad"] | None = None
    budget_strategy: Literal["downgrade_then_pivot", "pivot_only", "strict_halt"] | None = None
    execution_sandbox: Literal[
        "worktree_local",
        "docker_container",
        "enterprise_container_sandbox",
        "windows_multi_sid_pool",
        "qemu_whpx_vm",
        "auto",
    ] | None = None
    integration_policy: Literal["MANUAL_REVIEW", "DIRECT_MERGE"] | None = None
    docker_image: str | None = None
    docker_network: Literal["none", "bridge"] | None = None
    target_branch: str | None = None
    repo_memory_enabled: bool | None = None


class RetryTaskRequest(BaseModel):
    hint: str | None = None
    override_verification_cmd: str | None = None
    workspace_path: str | None = None
    version: int | None = None


class GitHubIssueRequest(BaseModel):
    issue_ref: str = Field(..., min_length=1)
    repo_path: str | None = None


class OpenPRRequest(BaseModel):
    title: str | None = None
    body: str | None = None
    target_branch: str | None = None
    draft: bool = False


class PlanDecisionRequest(BaseModel):
    expected_content_hash: str = Field(default="")
    notes: str = Field(default="")
    reason: str = Field(default="")
    feedback: str = Field(default="")
    reviewer_name: str | None = None
    version: int | None = None


class ExecuteProjectRequest(BaseModel):
    version: int | None = None
    workspace_path: str | None = None
    verify_documentation_after_run: bool = False
    max_duration_seconds: float | None = None


class IntegrateProjectRequest(BaseModel):
    task_id: str | None = None
    policy: Literal["MANUAL_REVIEW", "DIRECT_MERGE"] | None = None
    target_branch: str | None = None


class DocAuditRequest(BaseModel):
    version: int | None = None
    execute_snippets: bool = False


class ModelDryRunRequest(BaseModel):
    task_title: str = Field(..., min_length=1)
    task_description: str = Field(default="")
    project_id: str | None = None
    estimated_tokens: int = Field(default=4000, ge=1)


class MutateBudgetRequest(BaseModel):
    operator_id: str = Field(default="local-operator", min_length=1)
    new_max_spend_usd: float = Field(..., gt=0)
    new_max_tokens: int | None = Field(default=None, gt=0)
    reason: str = Field(..., min_length=1)


class RunBenchmarkRequest(BaseModel):
    provider: str = Field(..., min_length=1)
    model: str = Field(..., min_length=1)
    category: str | None = None
    dataset_version: str = "v1.0.0"


class ProposePolicyRequest(BaseModel):
    scorecard_ids: list[str] = Field(..., min_length=1)
    rationale: str = Field(..., min_length=1)
    target_version: str | None = None


class PolicyActionRequest(BaseModel):
    expected_hash: str = Field(..., min_length=1)
    reason: str = Field(default="")


class PolicyRollbackRequest(BaseModel):
    target_version: str = Field(..., min_length=1)
    reason: str = Field(..., min_length=1)


class EnvUpdateEntry(BaseModel):
    key: str = Field(..., min_length=1)
    value: str | None = None
    add_keys: list[str] = Field(default_factory=list)
    remove_masked_indices: list[int] = Field(default_factory=list)
    clear: bool = False


class UpdateEnvRequest(BaseModel):
    updates: list[EnvUpdateEntry] = Field(..., min_length=1)


class ModelEndpointUpdate(BaseModel):
    name: str = Field(..., min_length=1)
    provider: str = Field(default="openai_compatible")
    model_id: str = Field(..., min_length=1)
    base_url: str | None = None
    new_api_keys: list[str] = Field(default_factory=list)
    replace_keys: bool = False
    clear_keys: bool = False
    temperature: float = Field(default=0.2, ge=0.0, le=2.0)
    max_tokens: int = Field(default=4096, ge=1)
    timeout_seconds: float = Field(default=60.0, gt=0.0)


class UpdateModelsConfigRequest(BaseModel):
    endpoints: list[ModelEndpointUpdate] = Field(default_factory=list)
    remove_names: list[str] = Field(default_factory=list)


class CreateApiTokenRequest(BaseModel):
    org_id: str | None = None
    label: str = Field(default="cli-token", min_length=1)
    scopes: list[str] = Field(default_factory=lambda: ["read", "write"])


class CreateOrgRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    slug: str = Field(..., min_length=1, max_length=80)
    monthly_spend_limit_usd: float = Field(default=0.0, ge=0.0)


class BindOrgRoleRequest(BaseModel):
    user_id: str = Field(..., min_length=1)
    role: Literal["ADMIN", "REVIEWER", "OPERATOR", "VIEWER"]


class BindOrgMemberRequest(BaseModel):
    user_id: str | None = None
    github_login: str | None = None
    display_name: str | None = None
    role: Literal["ADMIN", "REVIEWER", "OPERATOR", "VIEWER"]


class UpdateOrgBudgetRequest(BaseModel):
    monthly_spend_limit_usd: float = Field(..., ge=0.0)


class GenericMessageResponse(BaseModel):
    ok: bool = True
    message: str = ""
    data: dict[str, Any] = Field(default_factory=dict)
