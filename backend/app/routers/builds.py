"""构建任务：批量触发、列表、详情、取消、重试、日志与 SSE 实时日志。"""
from __future__ import annotations

import asyncio
import json
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import schemas
from app.database import SessionLocal, get_db
from app.models import AgentTarget, BuildLog, BuildTask, Project
from app.services import git_service
from app.services.builder import ACTIVE, broker, build_image_uri, default_tag, worker
from app.routers.projects import git_auth_for

router = APIRouter(prefix="/api/builds", tags=["builds"])


def task_out(t: BuildTask) -> schemas.BuildTaskOut:
    out = schemas.BuildTaskOut.model_validate(t)
    snap = t.snapshot or {}
    out.project_name = snap.get("project_name")
    out.agent_name = snap.get("agent_name")
    out.build_context = snap.get("build_context")
    out.dockerfile_mode = snap.get("dockerfile_mode")
    out.dockerfile_path = snap.get("dockerfile_path")
    out.python_version = snap.get("python_version")
    out.dependency_file = snap.get("dependency_file")
    out.platforms = list(t.platforms or [])
    out.digests = dict(t.digests or {})
    return out


async def _resolve_sha(db: Session, project: Project, ref: str) -> str | None:
    try:
        res = await git_service.list_refs(project.git_url, git_auth_for(db, project.credential_id), project.default_branch)
    except git_service.GitError:
        return None
    for r in res["refs"]:
        if r["name"] == ref:
            return r["sha"]
    return None


def _snapshot(project: Project, agent: AgentTarget) -> dict:
    return {"project_name": project.name, "git_url": project.git_url, "agent_name": agent.name,
            "build_context": agent.build_context, "dockerfile_mode": agent.dockerfile_mode,
            "dockerfile_path": agent.dockerfile_path, "python_version": agent.python_version,
            "dependency_file": agent.dependency_file}


def _new_task(db: Session, project: Project, agent: AgentTarget, ref: str, sha: str | None, platforms: list[str],
              tag: str, batch_id: str | None, retry_of: int | None = None, uri: str | None = None) -> BuildTask:
    t = BuildTask(project_id=project.id, agent_target_id=agent.id, ref=ref, commit_sha=sha, platforms=list(platforms),
                  image_tag=tag, full_image_uri=uri or build_image_uri(project.registry, agent.image_name, tag),
                  status="pending", digests={}, batch_id=batch_id, retry_of=retry_of,
                  snapshot=_snapshot(project, agent))
    db.add(t)
    return t


@router.post("", response_model=list[schemas.BuildTaskOut], status_code=201)
async def create_builds(data: schemas.BuildCreate, db: Session = Depends(get_db)):
    project = db.get(Project, data.project_id)
    if not project:
        raise HTTPException(404, "项目不存在")
    ids = list(data.agent_target_ids or [])
    if data.agent_target_id and data.agent_target_id not in ids:
        ids.append(data.agent_target_id)
    if not ids:
        raise HTTPException(400, "请至少勾选一个 Agent")
    agents: list[AgentTarget] = []
    for aid in dict.fromkeys(ids):
        a = db.get(AgentTarget, aid)
        if not a or a.project_id != project.id:
            raise HTTPException(400, f"Agent {aid} 不属于该项目")
        agents.append(a)
    ref = (data.ref or project.default_branch or "main").strip()
    sha = await _resolve_sha(db, project, ref)
    tag = (data.image_tag or "").strip() or default_tag(ref, sha)
    batch_id = uuid.uuid4().hex[:12]
    tasks = [_new_task(db, project, a, ref, sha, data.platforms, tag, batch_id) for a in agents]
    db.commit()
    for t in tasks:
        db.refresh(t)
        db.add(BuildLog(task_id=t.id, seq=1, stage="queue", content=f"[pybuild] 任务 #{t.id} 已创建，状态 pending"))
    db.commit()
    for t in tasks:
        worker.enqueue(t.id)
    return [task_out(t) for t in tasks]


@router.get("", response_model=list[schemas.BuildTaskOut])
def list_builds(project_id: int | None = None, status: str | None = None, limit: int = Query(200, le=1000),
                db: Session = Depends(get_db)):
    q = select(BuildTask).order_by(BuildTask.id.desc()).limit(limit)
    if project_id:
        q = q.where(BuildTask.project_id == project_id)
    if status:
        q = q.where(BuildTask.status == status)
    return [task_out(t) for t in db.scalars(q).all()]


def _get(db: Session, task_id: int) -> BuildTask:
    t = db.get(BuildTask, task_id)
    if not t:
        raise HTTPException(404, "任务不存在")
    return t


@router.get("/{task_id}", response_model=schemas.BuildTaskOut)
def get_build(task_id: int, db: Session = Depends(get_db)):
    return task_out(_get(db, task_id))


@router.post("/{task_id}/cancel", response_model=schemas.BuildTaskOut)
async def cancel_build(task_id: int, db: Session = Depends(get_db)):
    t = _get(db, task_id)
    if t.status not in ACTIVE:
        raise HTTPException(400, "任务已结束，无法取消")
    worker.cancel(task_id)
    for _ in range(50):
        db.expire_all()
        t = _get(db, task_id)
        if t.status not in ACTIVE:
            break
        await asyncio.sleep(0.1)
    return task_out(_get(db, task_id))


@router.post("/{task_id}/retry", response_model=schemas.BuildTaskOut, status_code=201)
def retry_build(task_id: int, db: Session = Depends(get_db)):
    old = _get(db, task_id)
    project = db.get(Project, old.project_id) if old.project_id else None
    agent = db.get(AgentTarget, old.agent_target_id) if old.agent_target_id else None
    if not project or not agent:
        raise HTTPException(400, "原项目或 Agent 已删除，无法重试")
    t = _new_task(db, project, agent, old.ref, old.commit_sha, list(old.platforms or []), old.image_tag,
                  uuid.uuid4().hex[:12], retry_of=old.id)
    db.commit()
    db.refresh(t)
    db.add(BuildLog(task_id=t.id, seq=1, stage="queue",
                    content=f"[pybuild] 任务 #{t.id} 已创建（重试自 #{old.id}），状态 pending"))
    db.commit()
    worker.enqueue(t.id)
    return task_out(t)


@router.get("/{task_id}/logs", response_model=list[schemas.BuildLogOut])
def get_logs(task_id: int, after_seq: int = 0, db: Session = Depends(get_db)):
    _get(db, task_id)
    rows = db.scalars(select(BuildLog).where(BuildLog.task_id == task_id, BuildLog.seq > after_seq)
                      .order_by(BuildLog.seq)).all()
    return rows


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@router.get("/{task_id}/logs/stream")
async def stream_logs(task_id: int, after_seq: int = 0):
    with SessionLocal() as db:
        if not db.get(BuildTask, task_id):
            raise HTTPException(404, "任务不存在")

    async def gen():
        q = broker.subscribe(task_id)
        try:
            last = after_seq
            with SessionLocal() as db:
                t = db.get(BuildTask, task_id)
                rows = db.scalars(select(BuildLog).where(BuildLog.task_id == task_id, BuildLog.seq > after_seq)
                                  .order_by(BuildLog.seq)).all()
                status = t.status if t else "failed"
                snapshot = task_out(t).model_dump(mode="json") if t else {}
            yield _sse("task", snapshot)
            for r in rows:
                last = max(last, r.seq)
                yield _sse("log", {"type": "log", "seq": r.seq, "stage": r.stage, "content": r.content,
                                   "created_at": r.created_at.isoformat()})
            if status not in ACTIVE:
                yield _sse("status", {"type": "status", "status": status})
                yield _sse("end", {"type": "end", "status": status})
                return
            while True:
                try:
                    ev = await asyncio.wait_for(q.get(), timeout=15)
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
                    with SessionLocal() as db:
                        t = db.get(BuildTask, task_id)
                        if t and t.status not in ACTIVE:
                            rows = db.scalars(select(BuildLog).where(BuildLog.task_id == task_id, BuildLog.seq > last)
                                              .order_by(BuildLog.seq)).all()
                            for r in rows:
                                last = r.seq
                                yield _sse("log", {"type": "log", "seq": r.seq, "stage": r.stage, "content": r.content,
                                                   "created_at": r.created_at.isoformat()})
                            yield _sse("end", {"type": "end", "status": t.status,
                                               "task": task_out(t).model_dump(mode="json")})
                            return
                    continue
                if ev.get("type") == "log":
                    if ev["seq"] <= last:
                        continue
                    last = ev["seq"]
                    yield _sse("log", ev)
                elif ev.get("type") == "status":
                    yield _sse("status", ev)
                elif ev.get("type") == "end":
                    with SessionLocal() as db:
                        t = db.get(BuildTask, task_id)
                        rows = db.scalars(select(BuildLog).where(BuildLog.task_id == task_id, BuildLog.seq > last)
                                          .order_by(BuildLog.seq)).all()
                        for r in rows:
                            last = r.seq
                            yield _sse("log", {"type": "log", "seq": r.seq, "stage": r.stage, "content": r.content,
                                               "created_at": r.created_at.isoformat()})
                        final = task_out(t).model_dump(mode="json") if t else {}
                    yield _sse("end", {"type": "end", "status": final.get("status"), "task": final})
                    return
        finally:
            broker.unsubscribe(task_id, q)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"})
