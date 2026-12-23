"""项目、Agent 构建目标、Git 连通性 / 分支、Dockerfile 预览。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app import schemas
from app.crypto import decrypt_secret
from app.database import get_db
from app.models import AgentTarget, Credential, Project, Registry
from app.services import git_service
from app.services.dockerfile_gen import generate_dockerfile, generated_filename, repository_dockerfile_preview

router = APIRouter(prefix="/api", tags=["projects"])


def project_out(p: Project) -> schemas.ProjectOut:
    out = schemas.ProjectOut.model_validate(p)
    if p.registry:
        out.registry_url = p.registry.url
        out.registry_name = p.registry.name
    return out


def _load_project(db: Session, project_id: int) -> Project:
    p = db.scalar(select(Project).where(Project.id == project_id).options(
        selectinload(Project.agents), selectinload(Project.registry)))
    if not p:
        raise HTTPException(404, "项目不存在")
    return p


def _check_refs(db: Session, credential_id: int | None, registry_id: int | None) -> None:
    if credential_id is not None and not db.get(Credential, credential_id):
        raise HTTPException(400, "Git 凭证不存在")
    if registry_id is not None and not db.get(Registry, registry_id):
        raise HTTPException(400, "镜像仓库不存在")


def git_auth_for(db: Session, credential_id: int | None) -> git_service.GitAuth:
    if not credential_id:
        return git_service.GitAuth()
    c = db.get(Credential, credential_id)
    if not c:
        return git_service.GitAuth()
    return git_service.GitAuth(kind=c.type, username=c.username, secret=decrypt_secret(c.encrypted_secret))


def _agent_from(data: schemas.AgentTargetCreate, project: Project) -> AgentTarget:
    image = (data.image_name or "").strip() or f"ai-platform/{data.name}"
    return AgentTarget(
        project_id=project.id, name=data.name.strip(), image_name=image,
        build_context=(data.build_context or ".").strip() or ".",
        dockerfile_mode=data.dockerfile_mode, dockerfile_path=(data.dockerfile_path or "Dockerfile").strip(),
        python_version=data.python_version or "3.11-slim",
        dependency_file=(data.dependency_file or "requirements.txt").strip(),
        pip_index_url=data.pip_index_url, start_command=(data.start_command or "python main.py").strip(),
    )


@router.get("/projects", response_model=list[schemas.ProjectOut])
def list_projects(db: Session = Depends(get_db)):
    rows = db.scalars(select(Project).options(selectinload(Project.agents), selectinload(Project.registry))
                      .order_by(Project.id)).all()
    return [project_out(p) for p in rows]


@router.post("/projects", response_model=schemas.ProjectOut, status_code=201)
def create_project(data: schemas.ProjectCreate, db: Session = Depends(get_db)):
    if db.scalar(select(Project).where(Project.name == data.name.strip())):
        raise HTTPException(409, "项目名称已存在")
    _check_refs(db, data.credential_id, data.registry_id)
    p = Project(name=data.name.strip(), git_url=data.git_url.strip(), credential_id=data.credential_id,
                registry_id=data.registry_id, default_branch=data.default_branch or "main")
    db.add(p)
    db.flush()
    if data.agents:
        for a in data.agents:
            db.add(_agent_from(a, p))
    elif data.create_default_agent:
        db.add(_agent_from(schemas.AgentTargetCreate(name=p.name), p))
    db.commit()
    return project_out(_load_project(db, p.id))


@router.post("/projects/test-git", response_model=schemas.ConnTestResult)
async def test_git(data: schemas.GitTestRequest, db: Session = Depends(get_db)):
    if not data.git_url.strip():
        raise HTTPException(400, "请输入 Git 地址")
    res = await git_service.test_connection(data.git_url, git_auth_for(db, data.credential_id))
    return schemas.ConnTestResult(**res)


@router.get("/projects/{project_id}", response_model=schemas.ProjectOut)
def get_project(project_id: int, db: Session = Depends(get_db)):
    return project_out(_load_project(db, project_id))


@router.put("/projects/{project_id}", response_model=schemas.ProjectOut)
def update_project(project_id: int, data: schemas.ProjectUpdate, db: Session = Depends(get_db)):
    p = _load_project(db, project_id)
    fields = data.model_dump(exclude_unset=True)
    _check_refs(db, fields.get("credential_id"), fields.get("registry_id"))
    if "name" in fields and fields["name"]:
        dup = db.scalar(select(Project).where(Project.name == fields["name"].strip(), Project.id != p.id))
        if dup:
            raise HTTPException(409, "项目名称已存在")
        fields["name"] = fields["name"].strip()
    for k, v in fields.items():
        setattr(p, k, v)
    db.commit()
    return project_out(_load_project(db, p.id))


@router.delete("/projects/{project_id}", status_code=204)
def delete_project(project_id: int, db: Session = Depends(get_db)):
    p = _load_project(db, project_id)
    db.delete(p)
    db.commit()


@router.get("/projects/{project_id}/refs", response_model=schemas.RefsOut)
async def project_refs(project_id: int, db: Session = Depends(get_db)):
    p = _load_project(db, project_id)
    try:
        res = await git_service.list_refs(p.git_url, git_auth_for(db, p.credential_id), p.default_branch)
    except git_service.GitError as e:
        raise HTTPException(502, f"读取分支失败：{e}")
    return schemas.RefsOut(**res)


# ---------------- Agent targets ----------------
@router.get("/projects/{project_id}/agents", response_model=list[schemas.AgentTargetOut])
def list_agents(project_id: int, db: Session = Depends(get_db)):
    return _load_project(db, project_id).agents


@router.post("/projects/{project_id}/agents", response_model=schemas.AgentTargetOut, status_code=201)
def create_agent(project_id: int, data: schemas.AgentTargetCreate, db: Session = Depends(get_db)):
    p = _load_project(db, project_id)
    if any(a.name == data.name.strip() for a in p.agents):
        raise HTTPException(409, "该项目下已存在同名 Agent")
    a = _agent_from(data, p)
    db.add(a)
    db.commit()
    db.refresh(a)
    return a


def _load_agent(db: Session, project_id: int, agent_id: int) -> AgentTarget:
    a = db.get(AgentTarget, agent_id)
    if not a or a.project_id != project_id:
        raise HTTPException(404, "Agent 不存在")
    return a


@router.put("/projects/{project_id}/agents/{agent_id}", response_model=schemas.AgentTargetOut)
def update_agent(project_id: int, agent_id: int, data: schemas.AgentTargetUpdate, db: Session = Depends(get_db)):
    a = _load_agent(db, project_id, agent_id)
    fields = data.model_dump(exclude_unset=True)
    if fields.get("name"):
        name = fields["name"].strip()
        dup = db.scalar(select(AgentTarget).where(AgentTarget.project_id == project_id, AgentTarget.name == name,
                                                  AgentTarget.id != a.id))
        if dup:
            raise HTTPException(409, "该项目下已存在同名 Agent")
        fields["name"] = name
    for k, v in fields.items():
        if v is not None or k == "pip_index_url":
            setattr(a, k, v)
    db.commit()
    db.refresh(a)
    return a


@router.delete("/projects/{project_id}/agents/{agent_id}", status_code=204)
def delete_agent(project_id: int, agent_id: int, db: Session = Depends(get_db)):
    a = _load_agent(db, project_id, agent_id)
    db.delete(a)
    db.commit()


@router.post("/dockerfile/preview", response_model=schemas.DockerfilePreviewOut)
def dockerfile_preview(data: schemas.DockerfilePreviewRequest):
    if data.dockerfile_mode == "custom":
        return schemas.DockerfilePreviewOut(
            filename=data.dockerfile_path or "Dockerfile", source="repository",
            content=repository_dockerfile_preview(data.dockerfile_path, data.start_command))
    return schemas.DockerfilePreviewOut(
        filename=generated_filename(data.name or "agent"), source="generated",
        content=generate_dockerfile(name=data.name or "agent", python_version=data.python_version,
                                    dependency_file=data.dependency_file, pip_index_url=data.pip_index_url,
                                    start_command=data.start_command, build_context=data.build_context))
