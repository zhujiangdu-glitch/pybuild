"""基础配置：镜像仓库与凭证。响应中永不返回明文密钥。"""
from __future__ import annotations

import re

import httpx
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import schemas
from app.config import settings
from app.crypto import decrypt_secret, encrypt_secret, mask_secret
from app.database import get_db
from app.models import Credential, Project, Registry

router = APIRouter(prefix="/api", tags=["config"])


def registry_out(r: Registry) -> schemas.RegistryOut:
    out = schemas.RegistryOut.model_validate(r)
    out.has_password = bool(r.encrypted_password)
    return out


def _password_from(db: Session, password: str | None, credential_id: int | None) -> tuple[str | None, str | None]:
    """返回 (username, password)。可直接传密码，或引用 registry 类型凭证。"""
    if password:
        return None, password
    if credential_id:
        c = db.get(Credential, credential_id)
        if not c:
            raise HTTPException(400, "凭证不存在")
        return c.username, decrypt_secret(c.encrypted_secret)
    return None, None


@router.get("/registries", response_model=list[schemas.RegistryOut])
def list_registries(db: Session = Depends(get_db)):
    return [registry_out(r) for r in db.scalars(select(Registry).order_by(Registry.id)).all()]


@router.post("/registries", response_model=schemas.RegistryOut, status_code=201)
def create_registry(data: schemas.RegistryCreate, db: Session = Depends(get_db)):
    user, pw = _password_from(db, data.password, data.credential_id)
    r = Registry(name=data.name.strip(), url=data.url.strip(), namespace=data.namespace,
                 username=data.username or user, encrypted_password=encrypt_secret(pw),
                 insecure_http=data.insecure_http or data.url.strip().startswith("http://"))
    db.add(r)
    db.commit()
    db.refresh(r)
    return registry_out(r)


@router.post("/registries/test", response_model=schemas.ConnTestResult)
async def test_registry_adhoc(data: schemas.RegistryTestRequest, db: Session = Depends(get_db)):
    _, pw = _password_from(db, data.password, data.credential_id)
    return await _probe(data.url, data.username, pw, data.insecure_http)


@router.get("/registries/{registry_id}", response_model=schemas.RegistryOut)
def get_registry(registry_id: int, db: Session = Depends(get_db)):
    r = db.get(Registry, registry_id)
    if not r:
        raise HTTPException(404, "镜像仓库不存在")
    return registry_out(r)


@router.put("/registries/{registry_id}", response_model=schemas.RegistryOut)
def update_registry(registry_id: int, data: schemas.RegistryUpdate, db: Session = Depends(get_db)):
    r = db.get(Registry, registry_id)
    if not r:
        raise HTTPException(404, "镜像仓库不存在")
    fields = data.model_dump(exclude_unset=True)
    pw = fields.pop("password", None)
    cid = fields.pop("credential_id", None)
    if pw or cid:
        user, secret = _password_from(db, pw, cid)
        r.encrypted_password = encrypt_secret(secret)
        if user and not fields.get("username"):
            r.username = user
    for k, v in fields.items():
        if v is not None or k in ("namespace", "username"):
            setattr(r, k, v)
    db.commit()
    db.refresh(r)
    return registry_out(r)


@router.delete("/registries/{registry_id}", status_code=204)
def delete_registry(registry_id: int, db: Session = Depends(get_db)):
    r = db.get(Registry, registry_id)
    if not r:
        raise HTTPException(404, "镜像仓库不存在")
    db.delete(r)
    db.commit()


async def _probe(url: str, username: str | None, password: str | None, insecure: bool) -> schemas.ConnTestResult:
    if settings.pybuild_dry_run:
        return schemas.ConnTestResult(ok=True, message="连接成功，认证通过", detail={"dry_run": True})
    host = url.strip().rstrip("/")
    scheme = "https"
    if host.startswith("http://"):
        scheme, host = "http", host[7:]
    elif host.startswith("https://"):
        host = host[8:]
    elif insecure:
        scheme = "http"
    auth = (username, password) if username and password else None
    try:
        async with httpx.AsyncClient(timeout=8, verify=False, follow_redirects=True) as client:
            resp = await client.get(f"{scheme}://{host}/v2/", auth=auth)
    except httpx.HTTPError as e:
        return schemas.ConnTestResult(ok=False, message=f"连接失败：{e.__class__.__name__}")
    if resp.status_code == 200:
        return schemas.ConnTestResult(ok=True, message="连接成功，认证通过")
    if resp.status_code == 401:
        # Harbor 可能返回 Bearer challenge；尝试 token 认证
        challenge = resp.headers.get("www-authenticate", "")
        m = re.search(r'realm="([^"]+)"', challenge)
        if m and auth:
            params = dict(re.findall(r'(\w+)="([^"]*)"', challenge))
            try:
                async with httpx.AsyncClient(timeout=8, verify=False) as client:
                    tok = await client.get(m.group(1), params={k: v for k, v in params.items() if k != "realm"}, auth=auth)
                if tok.status_code == 200:
                    return schemas.ConnTestResult(ok=True, message="连接成功，认证通过")
            except httpx.HTTPError:
                pass
        return schemas.ConnTestResult(ok=False, message="仓库可达，但认证失败（请检查账号密码）")
    return schemas.ConnTestResult(ok=False, message=f"仓库返回异常状态码 {resp.status_code}")


@router.post("/registries/{registry_id}/test", response_model=schemas.ConnTestResult)
async def test_registry(registry_id: int, db: Session = Depends(get_db)):
    r = db.get(Registry, registry_id)
    if not r:
        raise HTTPException(404, "镜像仓库不存在")
    pw = decrypt_secret(r.encrypted_password) if r.encrypted_password else None
    return await _probe(r.url, r.username, pw, r.insecure_http)


# ---------------- Credentials ----------------
@router.get("/credentials", response_model=list[schemas.CredentialOut])
def list_credentials(db: Session = Depends(get_db)):
    return db.scalars(select(Credential).order_by(Credential.id)).all()


@router.post("/credentials", response_model=schemas.CredentialOut, status_code=201)
def create_credential(data: schemas.CredentialCreate, db: Session = Depends(get_db)):
    c = Credential(name=data.name.strip(), type=data.type, username=data.username,
                   encrypted_secret=encrypt_secret(data.secret), masked_preview=mask_secret(data.secret, data.type))
    db.add(c)
    db.commit()
    db.refresh(c)
    return c


@router.get("/credentials/{credential_id}", response_model=schemas.CredentialOut)
def get_credential(credential_id: int, db: Session = Depends(get_db)):
    c = db.get(Credential, credential_id)
    if not c:
        raise HTTPException(404, "凭证不存在")
    return c


@router.put("/credentials/{credential_id}", response_model=schemas.CredentialOut)
def update_credential(credential_id: int, data: schemas.CredentialUpdate, db: Session = Depends(get_db)):
    c = db.get(Credential, credential_id)
    if not c:
        raise HTTPException(404, "凭证不存在")
    fields = data.model_dump(exclude_unset=True)
    secret = fields.pop("secret", None)
    for k, v in fields.items():
        if v is not None:
            setattr(c, k, v)
    if secret:
        c.encrypted_secret = encrypt_secret(secret)
        c.masked_preview = mask_secret(secret, c.type)
    db.commit()
    db.refresh(c)
    return c


@router.delete("/credentials/{credential_id}", status_code=204)
def delete_credential(credential_id: int, db: Session = Depends(get_db)):
    c = db.get(Credential, credential_id)
    if not c:
        raise HTTPException(404, "凭证不存在")
    for p in db.scalars(select(Project).where(Project.credential_id == c.id)).all():
        p.credential_id = None
    db.delete(c)
    db.commit()
