import time

from sqlalchemy import select

from app.crypto import decrypt_secret, encrypt_secret, mask_secret, redact_text
from app.database import SessionLocal
from app.models import Credential, Registry
from app.services.dockerfile_gen import generate_dockerfile


def wait_done(client, task_id, timeout=15):
    end = time.time() + timeout
    while time.time() < end:
        t = client.get(f"/api/builds/{task_id}").json()
        if t["status"] in ("succeeded", "failed", "canceled"):
            return t
        time.sleep(0.05)
    raise AssertionError(f"task {task_id} did not finish: {t}")


def project_by_name(client, name):
    return next(p for p in client.get("/api/projects").json() if p["name"] == name)


def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json()["dry_run"] is True


def test_seed_projects_and_agents(client):
    projects = client.get("/api/projects").json()
    names = {p["name"]: p for p in projects}
    assert {"enterprise-agent-hub", "rag-gateway", "nlp-inference-api"} <= set(names)
    assert len(names["enterprise-agent-hub"]["agents"]) == 4
    assert len(names["rag-gateway"]["agents"]) == 2
    assert len(names["nlp-inference-api"]["agents"]) == 1
    modes = {a["name"]: a["dockerfile_mode"] for a in names["enterprise-agent-hub"]["agents"]}
    assert modes["sales-agent"] == "custom" and modes["rag-analyst-agent"] == "auto"
    assert len(client.get("/api/builds").json()) >= 7


def test_project_crud(client):
    r = client.post("/api/projects", json={"name": "crud-demo", "git_url": "git.internal.corp/x/crud-demo.git"})
    assert r.status_code == 201, r.text
    p = r.json()
    assert len(p["agents"]) == 1  # 默认构建目标
    assert client.post("/api/projects", json={"name": "crud-demo", "git_url": "x"}).status_code == 409
    r = client.put(f"/api/projects/{p['id']}", json={"default_branch": "develop"})
    assert r.status_code == 200 and r.json()["default_branch"] == "develop"
    assert client.get(f"/api/projects/{p['id']}").json()["name"] == "crud-demo"
    assert client.delete(f"/api/projects/{p['id']}").status_code == 204
    assert client.get(f"/api/projects/{p['id']}").status_code == 404


def test_multi_agent_targets_crud(client):
    p = client.post("/api/projects", json={"name": "multi-agent", "git_url": "git.internal.corp/x/multi.git",
                                           "create_default_agent": False}).json()
    pid = p["id"]
    assert p["agents"] == []
    a1 = client.post(f"/api/projects/{pid}/agents", json={
        "name": "alpha", "image_name": "team/alpha", "build_context": ".", "dockerfile_mode": "custom",
        "dockerfile_path": "agents/alpha/Dockerfile"})
    assert a1.status_code == 201, a1.text
    a2 = client.post(f"/api/projects/{pid}/agents", json={
        "name": "beta", "build_context": "agents/beta", "dockerfile_mode": "auto", "python_version": "3.12-slim",
        "dependency_file": "pyproject.toml", "start_command": "uvicorn app:app"})
    assert a2.status_code == 201
    assert a2.json()["image_name"] == "ai-platform/beta"
    dup = client.post(f"/api/projects/{pid}/agents", json={"name": "alpha"})
    assert dup.status_code == 409
    agents = client.get(f"/api/projects/{pid}/agents").json()
    assert [a["name"] for a in agents] == ["alpha", "beta"]
    upd = client.put(f"/api/projects/{pid}/agents/{a2.json()['id']}", json={"python_version": "3.10-slim"})
    assert upd.status_code == 200 and upd.json()["python_version"] == "3.10-slim"
    assert client.delete(f"/api/projects/{pid}/agents/{a1.json()['id']}").status_code == 204
    assert len(client.get(f"/api/projects/{pid}/agents").json()) == 1


def test_credential_encryption_and_masking(client):
    secret = "glpat-super-secret-value-77zz"
    r = client.post("/api/credentials", json={"name": "测试 Token", "type": "gitlab_token", "secret": secret})
    assert r.status_code == 201, r.text
    body = r.json()
    assert secret not in r.text
    assert "secret" not in body and "encrypted_secret" not in body
    assert body["masked_preview"].startswith("glpat-") and body["masked_preview"].endswith("77zz")
    assert "•" in body["masked_preview"]
    for resp in (client.get("/api/credentials"), client.get(f"/api/credentials/{body['id']}")):
        assert secret not in resp.text
    with SessionLocal() as db:
        c = db.get(Credential, body["id"])
        assert c.encrypted_secret and secret not in c.encrypted_secret
        assert c.encrypted_secret.startswith("enc:v1:")
        assert decrypt_secret(c.encrypted_secret) == secret
    upd = client.put(f"/api/credentials/{body['id']}", json={"secret": "glpat-another-secret-1234"})
    assert upd.status_code == 200 and "glpat-another-secret-1234" not in upd.text


def test_crypto_helpers():
    token = encrypt_secret("hello-world")
    assert token != encrypt_secret("hello-world")  # 随机 nonce
    assert decrypt_secret(token) == "hello-world"
    assert mask_secret("short") == "•••••" or "•" in mask_secret("short")
    assert "abc123" not in mask_secret("abc123")
    assert redact_text("token=abcdef123", ["abcdef123"]) == "token=***"


def test_registry_password_never_returned(client):
    r = client.post("/api/registries", json={"name": "测试仓库", "url": "registry.test.local:5000",
                                             "username": "robot", "password": "reg-pass-xyz-9988"})
    assert r.status_code == 201
    assert "reg-pass-xyz-9988" not in r.text
    assert r.json()["has_password"] is True
    assert "reg-pass-xyz-9988" not in client.get("/api/registries").text
    with SessionLocal() as db:
        reg = db.get(Registry, r.json()["id"])
        assert decrypt_secret(reg.encrypted_password) == "reg-pass-xyz-9988"
    t = client.post(f"/api/registries/{r.json()['id']}/test")
    assert t.status_code == 200 and t.json()["ok"] is True


def test_git_test_and_refs(client):
    r = client.post("/api/projects/test-git", json={"git_url": "git.internal.corp/ai/enterprise-agent-hub.git"})
    assert r.status_code == 200 and r.json()["ok"] is True
    p = project_by_name(client, "enterprise-agent-hub")
    refs = client.get(f"/api/projects/{p['id']}/refs").json()
    names = [x["name"] for x in refs["refs"]]
    assert "main" in names and "v1.3.0" in names
    assert any(x["kind"] == "tag" for x in refs["refs"])


def test_dockerfile_preview(client):
    r = client.post("/api/dockerfile/preview", json={
        "name": "support-agent", "dockerfile_mode": "auto", "python_version": "3.12-slim",
        "dependency_file": "requirements.txt", "start_command": "python -m support.main",
        "pip_index_url": "https://pypi.example.corp/simple"})
    assert r.status_code == 200
    body = r.json()
    assert body["source"] == "generated"
    c = body["content"]
    assert "AS builder" in c and "AS runtime" in c
    assert "ARG PYTHON_VERSION=3.12-slim" in c
    assert "requirements.txt" in c and "https://pypi.example.corp/simple" in c
    assert 'CMD ["python", "-m", "support.main"]' in c

    r2 = client.post("/api/dockerfile/preview", json={"dockerfile_mode": "auto", "dependency_file": "pyproject.toml"})
    assert "pyproject.toml" in r2.json()["content"] and "pip install --prefix=/install" in r2.json()["content"]

    r3 = client.post("/api/dockerfile/preview", json={"dockerfile_mode": "custom", "dockerfile_path": "agents/sales/Dockerfile"})
    assert r3.json()["source"] == "repository" and r3.json()["filename"] == "agents/sales/Dockerfile"

    gen = generate_dockerfile(dependency_file="pyproject.toml", start_command='uvicorn app:app --host 0.0.0.0')
    assert 'CMD ["uvicorn", "app:app", "--host", "0.0.0.0"]' in gen


def test_batch_multi_agent_build_dry_run_and_logs(client):
    p = project_by_name(client, "enterprise-agent-hub")
    ids = [a["id"] for a in p["agents"]][:3]
    r = client.post("/api/builds", json={"project_id": p["id"], "agent_target_ids": ids, "ref": "main",
                                         "platforms": ["linux/amd64", "linux/arm64"]})
    assert r.status_code == 201, r.text
    tasks = r.json()
    assert len(tasks) == 3
    assert len({t["id"] for t in tasks}) == 3
    assert len({t["batch_id"] for t in tasks}) == 1
    for t in tasks:
        assert t["image_tag"] == "main-5f2c8d1"
        assert t["full_image_uri"].startswith("harbor.internal.corp/ai-platform/")
        assert t["full_image_uri"].endswith(":main-5f2c8d1")
        assert t["platforms"] == ["linux/amd64", "linux/arm64"]
    done = [wait_done(client, t["id"]) for t in tasks]
    for t in done:
        assert t["status"] == "succeeded", t
        assert "linux/amd64" in t["digests"] and "linux/arm64" in t["digests"]
        assert t["digests"]["linux/amd64"].startswith("sha256:")
        assert t["duration_sec"] is not None
        logs = client.get(f"/api/builds/{t['id']}/logs").json()
        stages = {l["stage"] for l in logs}
        assert {"clone", "build", "push", "done"} <= stages
        assert [l["seq"] for l in logs] == list(range(1, len(logs) + 1))
        assert any("构建成功" in l["content"] for l in logs)
    # 单个 Agent
    single = client.post("/api/builds", json={"project_id": p["id"], "agent_target_id": ids[0], "ref": "develop",
                                              "platforms": ["arm64"], "image_tag": "custom-tag"})
    assert single.status_code == 201 and len(single.json()) == 1
    t = wait_done(client, single.json()[0]["id"])
    assert t["image_tag"] == "custom-tag" and t["platforms"] == ["linux/arm64"]
    assert "linux/arm64" in t["digests"] and "linux/amd64" not in t["digests"]


def test_build_validation(client):
    p = project_by_name(client, "rag-gateway")
    other = project_by_name(client, "nlp-inference-api")
    assert client.post("/api/builds", json={"project_id": p["id"], "agent_target_ids": []}).status_code == 400
    assert client.post("/api/builds", json={"project_id": p["id"], "agent_target_ids": [other["agents"][0]["id"]]}).status_code == 400
    assert client.post("/api/builds", json={"project_id": p["id"], "agent_target_ids": [p["agents"][0]["id"]],
                                            "platforms": ["linux/s390x"]}).status_code == 422
    assert client.post("/api/builds", json={"project_id": 99999, "agent_target_ids": [1]}).status_code == 404


def test_sse_log_stream(client):
    p = project_by_name(client, "nlp-inference-api")
    t = client.post("/api/builds", json={"project_id": p["id"], "agent_target_ids": [p["agents"][0]["id"]]}).json()[0]
    with client.stream("GET", f"/api/builds/{t['id']}/logs/stream") as resp:
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("text/event-stream")
        text = "".join(resp.iter_text())
    assert "event: log" in text and "event: end" in text
    assert "构建成功" in text


def test_cancel_build(client):
    p = project_by_name(client, "enterprise-agent-hub")
    ids = [a["id"] for a in p["agents"]]
    tasks = client.post("/api/builds", json={"project_id": p["id"], "agent_target_ids": ids, "ref": "main"}).json()
    target = tasks[-1]["id"]
    r = client.post(f"/api/builds/{target}/cancel")
    assert r.status_code == 200
    t = wait_done(client, target)
    assert t["status"] == "canceled", t
    logs = client.get(f"/api/builds/{target}/logs").json()
    assert any("取消" in l["content"] for l in logs)
    assert client.post(f"/api/builds/{target}/cancel").status_code == 400
    for other in tasks[:-1]:
        wait_done(client, other["id"])


def test_retry_build(client):
    failed = next(t for t in client.get("/api/builds").json() if t["status"] == "failed")
    r = client.post(f"/api/builds/{failed['id']}/retry")
    assert r.status_code == 201, r.text
    new = r.json()
    assert new["id"] != failed["id"]
    assert new["retry_of"] == failed["id"]
    assert new["ref"] == failed["ref"] and new["image_tag"] == failed["image_tag"]
    assert new["agent_target_id"] == failed["agent_target_id"]
    done = wait_done(client, new["id"])
    assert done["status"] == "succeeded"
    logs = client.get(f"/api/builds/{new['id']}/logs").json()
    assert f"重试自 #{failed['id']}" in logs[0]["content"]


def test_history_survives_agent_delete(client):
    p = client.post("/api/projects", json={"name": "history-demo", "git_url": "git.internal.corp/x/h.git"}).json()
    aid = p["agents"][0]["id"]
    t = client.post("/api/builds", json={"project_id": p["id"], "agent_target_ids": [aid]}).json()[0]
    wait_done(client, t["id"])
    assert client.delete(f"/api/projects/{p['id']}/agents/{aid}").status_code == 204
    got = client.get(f"/api/builds/{t['id']}").json()
    assert got["agent_name"] == "history-demo"
