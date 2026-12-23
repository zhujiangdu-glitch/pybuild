"""多阶段 Python Dockerfile 自动生成。"""
from __future__ import annotations

import json
import shlex

DEFAULT_PIP_INDEX = "https://pypi.internal.corp/simple"


def _cmd_json(cmd: str | None) -> str:
    cmd = (cmd or "python main.py").strip()
    try:
        parts = shlex.split(cmd)
    except ValueError:
        parts = cmd.split()
    return json.dumps(parts or ["python", "main.py"])


def is_pyproject(dependency_file: str | None) -> bool:
    return bool(dependency_file) and dependency_file.strip().endswith("pyproject.toml")


def generate_dockerfile(
    *,
    name: str = "agent",
    python_version: str | None = "3.11-slim",
    dependency_file: str | None = "requirements.txt",
    pip_index_url: str | None = None,
    start_command: str | None = "python main.py",
    build_context: str | None = ".",
) -> str:
    py = (python_version or "3.11-slim").strip()
    if py.startswith("python:"):
        py = py[len("python:"):]
    dep = (dependency_file or "requirements.txt").strip().lstrip("./") or "requirements.txt"
    index = (pip_index_url or DEFAULT_PIP_INDEX).strip()

    lines = [
        "# syntax=docker/dockerfile:1.6",
        f"# 由 PyBuild 自动生成 · {name}",
        "",
        "ARG PYTHON_VERSION=" + py,
        "ARG PIP_INDEX_URL=" + index,
        "",
        "FROM python:${PYTHON_VERSION} AS builder",
        "ENV PIP_NO_CACHE_DIR=1 \\",
        "    PIP_DISABLE_PIP_VERSION_CHECK=1",
        "WORKDIR /build",
        "",
    ]
    if is_pyproject(dep):
        dep_dir = dep.rsplit("/", 1)[0] + "/" if "/" in dep else ""
        lines += [
            f"COPY {dep_dir}pyproject.toml ./",
            "COPY . ./",
            "RUN pip install --prefix=/install -i ${PIP_INDEX_URL} .",
        ]
    else:
        lines += [
            f"COPY {dep} ./requirements.txt",
            "RUN pip install --prefix=/install -i ${PIP_INDEX_URL} -r requirements.txt",
        ]
    lines += [
        "",
        "FROM python:${PYTHON_VERSION} AS runtime",
        "ENV PYTHONDONTWRITEBYTECODE=1 \\",
        "    PYTHONUNBUFFERED=1",
        "WORKDIR /app",
        "COPY --from=builder /install /usr/local",
        "COPY . /app",
        "",
        "CMD " + _cmd_json(start_command),
        "",
    ]
    return "\n".join(lines)


def repository_dockerfile_preview(dockerfile_path: str | None, start_command: str | None = None) -> str:
    """自带 Dockerfile 在构建时从仓库读取；配置阶段给出说明性预览。"""
    path = dockerfile_path or "Dockerfile"
    return (
        f"# {path} · 来自仓库\n"
        "# 该 Agent 使用项目自带的 Dockerfile，\n"
        "# 构建时将直接使用仓库中的文件内容。\n"
    )


def generated_filename(name: str) -> str:
    safe = "".join(c if c.isalnum() or c in "-_." else "-" for c in (name or "agent"))
    return f".pybuild/Dockerfile.{safe}"
