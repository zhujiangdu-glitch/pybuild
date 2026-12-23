"""演示数据：数据库为空且 PYBUILD_SEED_DEMO=true 时写入。"""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import func, select

from app.crypto import encrypt_secret, mask_secret
from app.database import SessionLocal
from app.models import AgentTarget, BuildLog, BuildTask, Credential, Project, Registry, utcnow
from app.services.builder import _digest


def _agent(name, image, ctx=".", mode="custom", df="Dockerfile", py="3.11-slim", dep="requirements.txt",
           cmd="python main.py"):
    return AgentTarget(name=name, image_name=image, build_context=ctx, dockerfile_mode=mode, dockerfile_path=df,
                       python_version=py, dependency_file=dep, start_command=cmd,
                       pip_index_url="https://pypi.internal.corp/simple")


def seed_demo() -> bool:
    with SessionLocal() as db:
        if (db.scalar(select(func.count()).select_from(Project)) or 0) > 0:
            return False
        c1 = Credential(name="GitLab 团队只读 Token", type="gitlab_token", username="oauth2",
                        encrypted_secret=encrypt_secret("glpat-demo-readonly-token-3f9a"),
                        masked_preview=mask_secret("glpat-demo-readonly-token-3f9a", "gitlab_token"))
        c2 = Credential(name="GitLab Deploy Key", type="ssh_key", username="git",
                        encrypted_secret=encrypt_secret("DEMO-SSH-PRIVATE-KEY-PLACEHOLDER-a1c7"),
                        masked_preview="ssh-ed25519 ••••••••a1c7")
        c3 = Credential(name="Harbor Robot 推送账号", type="registry", username="robot$pybuild+pusher",
                        encrypted_secret=encrypt_secret("demo-harbor-robot-secret"),
                        masked_preview="robot$pybuild+••••••••")
        db.add_all([c1, c2, c3])
        db.flush()
        r1 = Registry(name="Harbor 主仓库", url="harbor.internal.corp", namespace=None,
                      username="robot$pybuild+pusher", encrypted_password=encrypt_secret("demo-harbor-robot-secret"))
        r2 = Registry(name="边缘节点 Registry", url="registry-edge.internal.corp:5000", insecure_http=True)
        db.add_all([r1, r2])
        db.flush()

        p1 = Project(name="enterprise-agent-hub", git_url="git.internal.corp/ai/enterprise-agent-hub.git",
                     credential_id=c1.id, registry_id=r1.id, default_branch="main")
        p1.agents = [
            _agent("sales-agent", "ai-platform/sales-agent", ".", "custom", "agents/sales/Dockerfile",
                   cmd="python -m agents.sales.main"),
            _agent("rag-analyst-agent", "ai-platform/rag-analyst-agent", ".", "auto", dep="agents/rag/requirements.txt",
                   cmd="python -m agents.rag.server"),
            _agent("support-agent", "ai-platform/support-agent", "agents/support", "auto", py="3.12-slim",
                   dep="pyproject.toml", cmd="uvicorn app:app --host 0.0.0.0 --port 8000"),
            _agent("ops-copilot-agent", "ai-platform/ops-copilot-agent", "agents/ops", "custom", "agents/ops/Dockerfile",
                   cmd="python -m ops.main"),
        ]
        p2 = Project(name="rag-gateway", git_url="git.internal.corp/ai-platform/rag-gateway.git",
                     credential_id=c1.id, registry_id=r1.id, default_branch="main")
        p2.agents = [
            _agent("router-agent", "ai-platform/rag-gateway/router-agent", "agents/router", "custom",
                   "agents/router/Dockerfile"),
            _agent("retriever-agent", "ai-platform/rag-gateway/retriever-agent", "agents/retriever", "auto",
                   cmd="python -m retriever.serve"),
        ]
        p3 = Project(name="nlp-inference-api", git_url="git.internal.corp/ai-platform/nlp-inference-api.git",
                     credential_id=c2.id, registry_id=r1.id, default_branch="main")
        p3.agents = [_agent("nlp-inference-api", "ai-platform/nlp-inference-api")]
        db.add_all([p1, p2, p3])
        db.flush()

        now = utcnow()
        history = [
            (p1, 0, "main", "5f2c8d1", ["linux/amd64", "linux/arm64"], "main-5f2c8d1", "succeeded", 220, timedelta(hours=2)),
            (p1, 1, "main", "5f2c8d1", ["linux/amd64", "linux/arm64"], "main-5f2c8d1", "succeeded", 248, timedelta(hours=2)),
            (p1, 2, "develop", "a71e0b4", ["linux/amd64"], "develop-a71e0b4", "failed", 88, timedelta(days=1, hours=3)),
            (p2, 0, "main", "77b2e90", ["linux/amd64", "linux/arm64"], "main-77b2e90", "succeeded", 175, timedelta(days=1, hours=6)),
            (p3, 0, "main", "a83f21c", ["linux/amd64", "linux/arm64"], "main-a83f21c", "succeeded", 214, timedelta(days=1, hours=7)),
            (p1, 3, "release/1.4", "9c02d77", ["linux/arm64"], "release-1.4-9c02d77", "canceled", 42, timedelta(days=1, hours=11)),
            (p2, 1, "v2.0.1", "e90f113", ["linux/amd64", "linux/arm64"], "v2.0.1", "succeeded", 192, timedelta(days=3)),
        ]
        for proj, idx, ref, sha, plats, tag, status, dur, ago in history:
            agent = proj.agents[idx]
            uri = f"{r1.url}/{agent.image_name}:{tag}"
            created = now - ago
            digests = {}
            if status == "succeeded":
                for p in plats:
                    digests[p] = _digest(f"seed-{agent.name}-{tag}-{p}")
                if len(plats) > 1:
                    digests["index"] = _digest(f"seed-{agent.name}-{tag}-index")
            t = BuildTask(
                project_id=proj.id, agent_target_id=agent.id, ref=ref, commit_sha=sha, platforms=plats,
                image_tag=tag, full_image_uri=uri, status=status, digests=digests, duration_sec=float(dur),
                error_message="pip install 失败：找不到依赖版本" if status == "failed" else
                ("用户取消" if status == "canceled" else None),
                created_at=created, started_at=created, finished_at=created + timedelta(seconds=dur),
                snapshot={"project_name": proj.name, "git_url": proj.git_url, "agent_name": agent.name,
                          "build_context": agent.build_context, "dockerfile_mode": agent.dockerfile_mode,
                          "dockerfile_path": agent.dockerfile_path, "python_version": agent.python_version,
                          "dependency_file": agent.dependency_file},
            )
            db.add(t)
            db.flush()
            lines = _history_logs(t, agent, status, digests)
            for i, (stage, content) in enumerate(lines, start=1):
                db.add(BuildLog(task_id=t.id, seq=i, stage=stage, content=content, created_at=created))
        db.commit()
        return True


def _history_logs(t: BuildTask, agent: AgentTarget, status: str, digests: dict) -> list[tuple[str, str]]:
    arches = [p.split("/")[-1] for p in t.platforms]
    lines = [
        ("queue", f"[pybuild] 任务 #{t.id} 已创建，状态 pending"),
        ("clone", "━━ 1/4 拉取代码 ━━"),
        ("clone", f"$ git clone --depth 1 --branch {t.ref} ."),
        ("clone", f"HEAD is now at {t.commit_sha} checkout ok"),
        ("clone", f"[target] Agent：{agent.name} · 代码目录：{agent.build_context}"),
        ("build", "━━ 2/4 多架构构建 ━━"),
        ("build", f"[dockerfile] {'使用项目自带 ' + (agent.dockerfile_path or 'Dockerfile') if agent.dockerfile_mode == 'custom' else '平台自动生成（python:' + (agent.python_version or '') + '）'}"),
        ("build", f"$ docker buildx build --platform {','.join(t.platforms)} -t {t.full_image_uri} --push {agent.build_context}"),
    ]
    for a in arches:
        lines.append(("build", f"[{a}] [3/6] RUN pip install -r requirements.txt"))
    if status == "failed":
        lines += [
            ("build", "[amd64] ERROR: Could not find a version that satisfies the requirement cryptography==44.0.0"),
            ("build", "ERROR: failed to solve: process \"pip install\" did not complete successfully: exit code: 1"),
            ("build", f"[pybuild] 任务 #{t.id} 构建失败"),
        ]
        return lines
    if status == "canceled":
        lines += [("build", "[pybuild] 收到取消请求，正在停止构建…"), ("build", f"[pybuild] 任务 #{t.id} 已取消")]
        return lines
    lines.append(("push", "━━ 3/4 推送仓库 ━━"))
    if len(arches) > 1:
        lines.append(("push", f"[manifest] 合并 Multi-Arch Manifest List（{','.join(t.platforms)}）"))
    lines.append(("push", f"pushed {t.full_image_uri}"))
    for k, v in digests.items():
        lines.append(("push", f"[{k}] digest: {v}"))
    lines += [("done", "━━ 4/4 完成 ━━"), ("done", f"[pybuild] 任务 #{t.id} 构建成功，镜像 {t.full_image_uri}")]
    return lines
