"""ORM 数据模型。"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Registry(Base):
    __tablename__ = "registries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    url: Mapped[str] = mapped_column(String(255), nullable=False)
    namespace: Mapped[str | None] = mapped_column(String(128), nullable=True)
    username: Mapped[str | None] = mapped_column(String(128), nullable=True)
    encrypted_password: Mapped[str | None] = mapped_column(Text, nullable=True)
    insecure_http: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Credential(Base):
    __tablename__ = "credentials"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    type: Mapped[str] = mapped_column(String(32), nullable=False)  # gitlab_token | ssh_key | registry
    username: Mapped[str | None] = mapped_column(String(128), nullable=True)
    encrypted_secret: Mapped[str | None] = mapped_column(Text, nullable=True)
    masked_preview: Mapped[str] = mapped_column(String(128), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    git_url: Mapped[str] = mapped_column(String(512), nullable=False)
    credential_id: Mapped[int | None] = mapped_column(ForeignKey("credentials.id", ondelete="SET NULL"), nullable=True)
    registry_id: Mapped[int | None] = mapped_column(ForeignKey("registries.id", ondelete="SET NULL"), nullable=True)
    default_branch: Mapped[str] = mapped_column(String(128), default="main")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    agents: Mapped[list["AgentTarget"]] = relationship(
        back_populates="project", cascade="all, delete-orphan", order_by="AgentTarget.id"
    )
    credential: Mapped[Credential | None] = relationship()
    registry: Mapped[Registry | None] = relationship()


class AgentTarget(Base):
    __tablename__ = "agent_targets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    image_name: Mapped[str] = mapped_column(String(255), nullable=False)
    build_context: Mapped[str] = mapped_column(String(255), default=".")
    dockerfile_mode: Mapped[str] = mapped_column(String(16), default="custom")  # custom | auto
    dockerfile_path: Mapped[str | None] = mapped_column(String(255), default="Dockerfile")
    python_version: Mapped[str | None] = mapped_column(String(32), default="3.11-slim")
    dependency_file: Mapped[str | None] = mapped_column(String(255), default="requirements.txt")
    pip_index_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    start_command: Mapped[str | None] = mapped_column(String(512), default="python main.py")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    project: Mapped[Project] = relationship(back_populates="agents")


class BuildTask(Base):
    __tablename__ = "build_tasks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id", ondelete="SET NULL"), nullable=True, index=True)
    agent_target_id: Mapped[int | None] = mapped_column(
        ForeignKey("agent_targets.id", ondelete="SET NULL"), nullable=True, index=True
    )
    ref: Mapped[str] = mapped_column(String(255), nullable=False)
    commit_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    platforms: Mapped[list] = mapped_column(JSON, default=list)
    image_tag: Mapped[str] = mapped_column(String(128), nullable=False)
    full_image_uri: Mapped[str] = mapped_column(String(512), nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    digests: Mapped[dict] = mapped_column(JSON, default=dict)
    duration_sec: Mapped[float | None] = mapped_column(Float, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # 快照：Agent / 项目被删除或修改后，历史记录仍可正确展示
    batch_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    retry_of: Mapped[int | None] = mapped_column(Integer, nullable=True)
    snapshot: Mapped[dict] = mapped_column(JSON, default=dict)


class BuildLog(Base):
    __tablename__ = "build_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("build_tasks.id", ondelete="CASCADE"), nullable=False, index=True)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    stage: Mapped[str] = mapped_column(String(16), default="queue")
    content: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
