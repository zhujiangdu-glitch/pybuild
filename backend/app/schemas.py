"""Pydantic v2 请求 / 响应模型。任何响应都不包含明文密钥。"""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

CredentialType = Literal["gitlab_token", "ssh_key", "registry"]
DockerfileMode = Literal["custom", "auto"]
ALLOWED_PLATFORMS = ("linux/amd64", "linux/arm64")


# ---------------- Registry ----------------
class RegistryBase(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    url: str = Field(min_length=1, max_length=255)
    namespace: str | None = None
    username: str | None = None
    insecure_http: bool = False


class RegistryCreate(RegistryBase):
    password: str | None = None
    credential_id: int | None = None  # 可选：引用一个 registry 类型凭证的密码


class RegistryUpdate(BaseModel):
    name: str | None = None
    url: str | None = None
    namespace: str | None = None
    username: str | None = None
    password: str | None = None
    credential_id: int | None = None
    insecure_http: bool | None = None


class RegistryOut(RegistryBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    has_password: bool = False
    created_at: datetime


class ConnTestResult(BaseModel):
    ok: bool
    message: str
    detail: dict | None = None


class RegistryTestRequest(BaseModel):
    url: str
    username: str | None = None
    password: str | None = None
    credential_id: int | None = None
    insecure_http: bool = False


# ---------------- Credential ----------------
class CredentialCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    type: CredentialType
    username: str | None = None
    secret: str = Field(min_length=1)


class CredentialUpdate(BaseModel):
    name: str | None = None
    type: CredentialType | None = None
    username: str | None = None
    secret: str | None = None


class CredentialOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    type: CredentialType
    username: str | None
    masked_preview: str
    created_at: datetime


# ---------------- AgentTarget ----------------
class AgentTargetBase(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    image_name: str | None = None
    build_context: str = "."
    dockerfile_mode: DockerfileMode = "custom"
    dockerfile_path: str | None = "Dockerfile"
    python_version: str | None = "3.11-slim"
    dependency_file: str | None = "requirements.txt"
    pip_index_url: str | None = None
    start_command: str | None = "python main.py"


class AgentTargetCreate(AgentTargetBase):
    pass


class AgentTargetUpdate(BaseModel):
    name: str | None = None
    image_name: str | None = None
    build_context: str | None = None
    dockerfile_mode: DockerfileMode | None = None
    dockerfile_path: str | None = None
    python_version: str | None = None
    dependency_file: str | None = None
    pip_index_url: str | None = None
    start_command: str | None = None


class AgentTargetOut(AgentTargetBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    project_id: int
    image_name: str
    created_at: datetime


# ---------------- Project ----------------
class ProjectBase(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    git_url: str = Field(min_length=1, max_length=512)
    credential_id: int | None = None
    registry_id: int | None = None
    default_branch: str = "main"


class ProjectCreate(ProjectBase):
    agents: list[AgentTargetCreate] | None = None
    create_default_agent: bool = True


class ProjectUpdate(BaseModel):
    name: str | None = None
    git_url: str | None = None
    credential_id: int | None = None
    registry_id: int | None = None
    default_branch: str | None = None


class ProjectOut(ProjectBase):
    model_config = ConfigDict(from_attributes=True)
    id: int
    created_at: datetime
    agents: list[AgentTargetOut] = []
    registry_url: str | None = None
    registry_name: str | None = None


class GitTestRequest(BaseModel):
    git_url: str
    credential_id: int | None = None


class RefOut(BaseModel):
    name: str
    kind: Literal["branch", "tag"]
    sha: str


class RefsOut(BaseModel):
    default_branch: str
    refs: list[RefOut]
    dry_run: bool = False


class DockerfilePreviewRequest(BaseModel):
    name: str | None = "agent"
    dockerfile_mode: DockerfileMode = "auto"
    dockerfile_path: str | None = "Dockerfile"
    python_version: str | None = "3.11-slim"
    dependency_file: str | None = "requirements.txt"
    pip_index_url: str | None = None
    start_command: str | None = "python main.py"
    build_context: str | None = "."


class DockerfilePreviewOut(BaseModel):
    filename: str
    source: Literal["generated", "repository"]
    content: str


# ---------------- Build ----------------
class BuildCreate(BaseModel):
    project_id: int
    agent_target_ids: list[int] | None = None
    agent_target_id: int | None = None
    ref: str = "main"
    platforms: list[str] = Field(default_factory=lambda: ["linux/amd64", "linux/arm64"])
    image_tag: str | None = None

    @field_validator("platforms")
    @classmethod
    def _platforms(cls, v: list[str]) -> list[str]:
        norm: list[str] = []
        for p in v:
            p = p.strip()
            if "/" not in p:
                p = f"linux/{p}"
            if p not in ALLOWED_PLATFORMS:
                raise ValueError(f"不支持的架构：{p}")
            if p not in norm:
                norm.append(p)
        if not norm:
            raise ValueError("请至少选择一个架构")
        return norm


class BuildLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    seq: int
    stage: str
    content: str
    created_at: datetime


class BuildTaskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    project_id: int | None
    agent_target_id: int | None
    ref: str
    commit_sha: str | None
    platforms: list[str]
    image_tag: str
    full_image_uri: str
    status: str
    digests: dict
    duration_sec: float | None
    error_message: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    batch_id: str | None = None
    retry_of: int | None = None
    project_name: str | None = None
    agent_name: str | None = None
    build_context: str | None = None
    dockerfile_mode: str | None = None
    dockerfile_path: str | None = None
    python_version: str | None = None
    dependency_file: str | None = None
