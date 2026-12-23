"""异步后台构建 Worker：并发信号量、取消、真实 Buildx 构建与演示模式。"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import shutil
import signal
from datetime import datetime, timezone

from sqlalchemy import func, select

from app.config import settings
from app.crypto import decrypt_secret, redact_text
from app.database import SessionLocal
from app.models import AgentTarget, BuildLog, BuildTask, Credential, Project, Registry, utcnow
from app.services import git_service
from app.services.dockerfile_gen import generate_dockerfile, generated_filename

log = logging.getLogger("pybuild.builder")

ACTIVE = ("pending", "cloning", "building", "pushing")
TERMINAL = ("succeeded", "failed", "canceled")


def _naive(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.astimezone(timezone.utc).replace(tzinfo=None) if dt.tzinfo else dt


class LogBroker:
    """按任务分发实时日志给 SSE 订阅者。"""

    def __init__(self) -> None:
        self._subs: dict[int, set[asyncio.Queue]] = {}

    def subscribe(self, task_id: int) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=1000)
        self._subs.setdefault(task_id, set()).add(q)
        return q

    def unsubscribe(self, task_id: int, q: asyncio.Queue) -> None:
        subs = self._subs.get(task_id)
        if subs:
            subs.discard(q)
            if not subs:
                self._subs.pop(task_id, None)

    def publish(self, task_id: int, event: dict) -> None:
        for q in list(self._subs.get(task_id, ())):
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                pass


broker = LogBroker()


class BuildWorker:
    def __init__(self) -> None:
        self.queue: asyncio.Queue[int] = asyncio.Queue()
        self.sem: asyncio.Semaphore | None = None
        self.loops: list[asyncio.Task] = []
        self.running: dict[int, asyncio.Task] = {}
        self.procs: dict[int, asyncio.subprocess.Process] = {}
        self.cancel_requested: set[int] = set()
        self.started = False

    async def start(self) -> None:
        if self.started:
            return
        self.started = True
        self.sem = asyncio.Semaphore(settings.pybuild_max_concurrency)
        os.makedirs(settings.pybuild_work_dir, exist_ok=True)
        # 服务重启后，把未完成的任务标记为失败，避免永远停留在构建中
        with SessionLocal() as db:
            stale = db.scalars(select(BuildTask).where(BuildTask.status.in_(ACTIVE))).all()
            for t in stale:
                if t.status == "pending":
                    self.queue.put_nowait(t.id)
                    continue
                t.status = "failed"
                t.error_message = "服务重启，构建中断"
                t.finished_at = utcnow()
            db.commit()
        self.loops = [asyncio.create_task(self._dispatch(), name="pybuild-dispatcher")]

    async def stop(self) -> None:
        for t in self.loops:
            t.cancel()
        for t in list(self.running.values()):
            t.cancel()
        for p in list(self.procs.values()):
            _kill(p)
        self.loops = []
        self.started = False

    def enqueue(self, task_id: int) -> None:
        self.queue.put_nowait(task_id)

    async def _dispatch(self) -> None:
        while True:
            task_id = await self.queue.get()
            assert self.sem is not None
            await self.sem.acquire()
            job = asyncio.create_task(self._run_guarded(task_id))
            self.running[task_id] = job

    async def _run_guarded(self, task_id: int) -> None:
        try:
            await execute_task(task_id, self)
        except asyncio.CancelledError:
            _finish(task_id, "canceled", error="构建已取消")
            raise
        except Exception as exc:  # noqa: BLE001
            log.exception("build %s crashed", task_id)
            _finish(task_id, "failed", error=str(exc))
        finally:
            self.running.pop(task_id, None)
            self.procs.pop(task_id, None)
            self.cancel_requested.discard(task_id)
            if self.sem:
                self.sem.release()
            broker.publish(task_id, {"type": "end"})

    def cancel(self, task_id: int) -> bool:
        with SessionLocal() as db:
            t = db.get(BuildTask, task_id)
            if not t or t.status not in ACTIVE:
                return False
            if t.status == "pending" and task_id not in self.running:
                t.status = "canceled"
                t.finished_at = utcnow()
                t.error_message = "用户取消"
                db.commit()
                _append_log(task_id, "queue", f"[pybuild] 收到取消请求，任务 #{task_id} 已取消")
                broker.publish(task_id, {"type": "status", "status": "canceled"})
                broker.publish(task_id, {"type": "end"})
                return True
        self.cancel_requested.add(task_id)
        proc = self.procs.get(task_id)
        if proc:
            _kill(proc)
        job = self.running.get(task_id)
        if job and not proc:
            job.cancel()
        return True


def _kill(proc: asyncio.subprocess.Process) -> None:
    if proc.returncode is not None:
        return
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
    except (ProcessLookupError, PermissionError, OSError):
        try:
            proc.terminate()
        except ProcessLookupError:
            pass


worker = BuildWorker()


# ---------------------------------------------------------------- helpers
def _append_log(task_id: int, stage: str, content: str, secrets: list[str | None] | None = None) -> dict:
    content = redact_text(content.rstrip("\n"), secrets or [])
    with SessionLocal() as db:
        seq = (db.scalar(select(func.max(BuildLog.seq)).where(BuildLog.task_id == task_id)) or 0) + 1
        row = BuildLog(task_id=task_id, seq=seq, stage=stage, content=content)
        db.add(row)
        db.commit()
        payload = {"type": "log", "seq": seq, "stage": stage, "content": content,
                   "created_at": row.created_at.isoformat()}
    broker.publish(task_id, payload)
    return payload


def _set_status(task_id: int, status: str) -> None:
    with SessionLocal() as db:
        t = db.get(BuildTask, task_id)
        if not t or t.status in TERMINAL:
            return
        t.status = status
        if status == "cloning" and not t.started_at:
            t.started_at = utcnow()
        db.commit()
    broker.publish(task_id, {"type": "status", "status": status})


def _finish(task_id: int, status: str, error: str | None = None, digests: dict | None = None,
            commit_sha: str | None = None) -> None:
    with SessionLocal() as db:
        t = db.get(BuildTask, task_id)
        if not t or t.status in TERMINAL:
            return
        t.status = status
        now = utcnow()
        t.finished_at = now
        start = _naive(t.started_at) or _naive(t.created_at) or now
        t.duration_sec = round(max(0.0, (now - start).total_seconds()), 1)
        if error:
            t.error_message = error[:2000]
        if digests is not None:
            t.digests = digests
        if commit_sha:
            t.commit_sha = commit_sha
        db.commit()
    broker.publish(task_id, {"type": "status", "status": status})


def _digest(seed: str) -> str:
    return "sha256:" + hashlib.sha256(seed.encode()).hexdigest()


def build_image_uri(registry: Registry | None, image_name: str, tag: str) -> str:
    host = (registry.url if registry else "registry.local").strip()
    host = re.sub(r"^https?://", "", host).rstrip("/")
    name = image_name.strip().strip("/")
    ns = (registry.namespace or "").strip("/") if registry else ""
    if ns and not name.startswith(ns + "/"):
        name = f"{ns}/{name}"
    return f"{host}/{name}:{tag}"


def default_tag(ref: str, sha: str | None) -> str:
    base = re.sub(r"[^\w.-]", "-", ref or "latest")
    return f"{base}-{sha[:7]}" if sha else base


# ---------------------------------------------------------------- execution
class _Canceled(Exception):
    pass


async def execute_task(task_id: int, w: BuildWorker) -> None:
    with SessionLocal() as db:
        t = db.get(BuildTask, task_id)
        if not t or t.status != "pending":
            return
        project = db.get(Project, t.project_id) if t.project_id else None
        agent = db.get(AgentTarget, t.agent_target_id) if t.agent_target_id else None
        snap = dict(t.snapshot or {})
        registry = db.get(Registry, project.registry_id) if project and project.registry_id else None
        cred = db.get(Credential, project.credential_id) if project and project.credential_id else None
        git_auth = git_service.GitAuth()
        if cred:
            git_auth = git_service.GitAuth(kind=cred.type, username=cred.username,
                                           secret=decrypt_secret(cred.encrypted_secret))
        reg_user = registry.username if registry else None
        reg_pass = decrypt_secret(registry.encrypted_password) if registry and registry.encrypted_password else None
        info = {
            "git_url": project.git_url if project else snap.get("git_url", ""),
            "project_name": project.name if project else snap.get("project_name", ""),
            "agent_name": agent.name if agent else snap.get("agent_name", "agent"),
            "build_context": agent.build_context if agent else snap.get("build_context", "."),
            "dockerfile_mode": agent.dockerfile_mode if agent else snap.get("dockerfile_mode", "custom"),
            "dockerfile_path": (agent.dockerfile_path if agent else snap.get("dockerfile_path")) or "Dockerfile",
            "python_version": (agent.python_version if agent else snap.get("python_version")) or "3.11-slim",
            "dependency_file": (agent.dependency_file if agent else snap.get("dependency_file")) or "requirements.txt",
            "pip_index_url": agent.pip_index_url if agent else snap.get("pip_index_url"),
            "start_command": (agent.start_command if agent else snap.get("start_command")) or "python main.py",
            "ref": t.ref,
            "sha": t.commit_sha,
            "platforms": list(t.platforms or ["linux/amd64"]),
            "image": t.full_image_uri,
            "registry_host": re.sub(r"^https?://", "", registry.url).rstrip("/") if registry else None,
            "registry_insecure": bool(registry.insecure_http) if registry else False,
            "reg_user": reg_user,
            "reg_pass": reg_pass,
            "cred_name": cred.name if cred else None,
            "cred_mask": cred.masked_preview if cred else None,
        }
    secrets = [git_auth.secret, reg_pass]

    async def L(stage: str, content: str) -> None:
        _append_log(task_id, stage, content, secrets)

    def check_cancel() -> None:
        if task_id in w.cancel_requested:
            raise _Canceled()

    try:
        if settings.pybuild_dry_run:
            await _dry_run(task_id, info, L, check_cancel)
        else:
            await _real_build(task_id, info, git_auth, L, check_cancel, w, secrets)
    except _Canceled:
        await L("build", f"[pybuild] 收到取消请求，任务 #{task_id} 已取消")
        _finish(task_id, "canceled", error="用户取消")
    except asyncio.CancelledError:
        if task_id in w.cancel_requested:
            await L("build", f"[pybuild] 收到取消请求，任务 #{task_id} 已取消")
            _finish(task_id, "canceled", error="用户取消")
            return
        raise
    except Exception as exc:  # noqa: BLE001
        await L("build", f"[pybuild] 任务 #{task_id} 构建失败：{exc}")
        _finish(task_id, "failed", error=redact_text(str(exc), secrets))


async def _dry_run(task_id, info, L, check_cancel) -> None:
    delay = max(0.0, settings.pybuild_dry_run_step_delay)
    arches = [p.split("/")[-1] for p in info["platforms"]]
    plats = ",".join(info["platforms"])
    ctx = info["build_context"] or "."
    if info["dockerfile_mode"] == "custom":
        df_note = f"[dockerfile] 使用项目自带 {info['dockerfile_path']}"
        dff = info["dockerfile_path"]
    else:
        dff = generated_filename(info["agent_name"])
        df_note = (f"[dockerfile] 平台自动生成 {dff}（python:{info['python_version']}，"
                   f"依赖 {info['dependency_file']}）")
    git_disp = git_service.display_git_url(info["git_url"])
    workdir = f"/workspace/BT-{task_id}"
    sha = info["sha"] or "0000000"
    steps: list[tuple[str, str | None, str]] = [
        ("queue", None, f"[pybuild] 任务 #{task_id} 开始执行（演示模式，未调用真实 Docker）"),
        ("clone", "cloning", "━━ 1/4 拉取代码 ━━"),
        ("clone", None, f"$ git clone --depth 1 --branch {info['ref']} {git_disp} {workdir}"),
    ]
    if info["cred_name"]:
        steps.append(("clone", None, f"  使用凭证：{info['cred_name']}（{info['cred_mask']}）"))
    steps += [
        ("clone", None, f"Cloning into '{workdir}'..."),
        ("clone", None, "remote: Enumerating objects: 1284, done."),
        ("clone", None, "remote: Counting objects: 100% (1,284/1,284), done."),
        ("clone", None, f"HEAD is now at {sha} checkout ok"),
        ("clone", None, f"[target] Agent：{info['agent_name']} · 代码目录：{ctx}" + ("（仓库根目录）" if ctx == "." else "")),
        ("build", "building", "━━ 2/4 多架构构建 ━━"),
        ("build", None, df_note),
        ("build", None, f"$ docker buildx build --builder pybuild-builder --platform {plats} -f {dff} -t {info['image']} --push {ctx}"),
        ("build", None, "[+] Building 0.4s"),
        ("build", None, f" => [internal] load build definition from {dff.rsplit('/', 1)[-1]}"),
        ("build", None, f" => transferring context: {'18.6' if ctx == '.' else '6.2'}MB"),
    ]
    for a in arches:
        steps.append(("build", None, f"[{a}] [1/6] FROM docker.io/library/python:{info['python_version'] if info['dockerfile_mode'] == 'auto' else '3.11-slim'}"))
    for a in arches:
        steps.append(("build", None, f"[{a}] [3/6] RUN pip install -r {info['dependency_file'] if info['dockerfile_mode'] == 'auto' else 'requirements.txt'}"))
    for a in arches:
        steps.append(("build", None, f"[{a}] [6/6] exporting layers"))
    steps.append(("push", "pushing", "━━ 3/4 推送仓库 ━━"))
    base = info["image"].rsplit(":", 1)[0]
    tag = info["image"].rsplit(":", 1)[-1]
    for a in arches:
        steps.append(("push", None, f"[{a}] pushing manifest for {base}:{tag}" + (f"-{a}" if len(arches) > 1 else "")))
    if len(arches) > 1:
        steps.append(("push", None, f"[manifest] 合并 Multi-Arch Manifest List（{plats}）"))
        steps.append(("push", None, f"[manifest] writing image {info['image']}"))
    steps.append(("push", None, f"pushed {info['image']}"))
    digests: dict = {}
    for a in arches:
        d = _digest(f"{task_id}-{info['image']}-{a}")
        digests[f"linux/{a}"] = d
        steps.append(("push", None, f"[{a}] digest: {d}"))
    if len(arches) > 1:
        digests["index"] = _digest(f"{task_id}-{info['image']}-index")
    steps += [
        ("done", None, "━━ 4/4 完成 ━━"),
        ("done", None, f"[pybuild] 任务 #{task_id} 构建成功，镜像 {info['image']}"),
    ]
    for stage, status, text in steps:
        check_cancel()
        if status:
            _set_status(task_id, status)
        await L(stage, text)
        if delay:
            await asyncio.sleep(delay)
    check_cancel()
    _finish(task_id, "succeeded", digests=digests)


async def _stream_proc(task_id, w: BuildWorker, args: list[str], stage: str, L, cwd=None, env=None,
                       secrets=None, stdin_data: bytes | None = None) -> tuple[int, list[str]]:
    proc = await asyncio.create_subprocess_exec(
        *args, cwd=cwd, env=env, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
        stdin=asyncio.subprocess.PIPE if stdin_data is not None else asyncio.subprocess.DEVNULL,
        start_new_session=True,
    )
    w.procs[task_id] = proc
    lines: list[str] = []
    if stdin_data is not None and proc.stdin:
        proc.stdin.write(stdin_data)
        await proc.stdin.drain()
        proc.stdin.close()
    assert proc.stdout
    buf = b""
    while True:
        chunk = await proc.stdout.read(4096)
        if not chunk:
            break
        buf += chunk
        parts = re.split(rb"[\r\n]", buf)
        buf = parts.pop()
        for p in parts:
            if p.strip():
                s = p.decode("utf-8", "replace")
                lines.append(s)
                await L(stage, s)
    if buf.strip():
        s = buf.decode("utf-8", "replace")
        lines.append(s)
        await L(stage, s)
    code = await proc.wait()
    w.procs.pop(task_id, None)
    return code, lines


def parse_digests(lines: list[str]) -> dict:
    out: dict = {}
    for line in lines:
        m = re.search(r"digest:\s*(sha256:[0-9a-f]{64})", line)
        if m:
            out["index"] = m.group(1)
    return out


async def _real_build(task_id, info, git_auth, L, check_cancel, w: BuildWorker, secrets) -> None:
    work = os.path.abspath(os.path.join(settings.pybuild_work_dir, f"task-{task_id}"))
    repo = os.path.join(work, "repo")
    os.makedirs(work, exist_ok=True)
    try:
        # 1. clone
        _set_status(task_id, "cloning")
        await L("clone", "━━ 1/4 拉取代码 ━━")
        await L("clone", f"$ git clone --depth 1 --branch {info['ref']} {git_service.display_git_url(info['git_url'])} .")
        sha = await git_service.shallow_clone(info["git_url"], info["ref"], repo, git_auth,
                                              lambda line: L("clone", line))
        check_cancel()
        await L("clone", f"HEAD is now at {sha[:7]} checkout ok")
        ctx_rel = (info["build_context"] or ".").strip() or "."
        ctx = os.path.normpath(os.path.join(repo, ctx_rel))
        if not ctx.startswith(os.path.abspath(repo)):
            raise RuntimeError("代码目录不合法")
        if not os.path.isdir(ctx):
            raise RuntimeError(f"代码目录不存在：{ctx_rel}")

        # 2. dockerfile
        _set_status(task_id, "building")
        await L("build", "━━ 2/4 多架构构建 ━━")
        if info["dockerfile_mode"] == "custom":
            df = os.path.normpath(os.path.join(repo, info["dockerfile_path"] or "Dockerfile"))
            if not df.startswith(os.path.abspath(repo)) or not os.path.isfile(df):
                raise RuntimeError(f"未找到自带 Dockerfile：{info['dockerfile_path']}")
            await L("build", f"[dockerfile] 使用项目自带 {info['dockerfile_path']}")
        else:
            content = generate_dockerfile(
                name=info["agent_name"], python_version=info["python_version"],
                dependency_file=info["dependency_file"], pip_index_url=info["pip_index_url"],
                start_command=info["start_command"], build_context=ctx_rel)
            df = os.path.join(work, "Dockerfile.generated")
            with open(df, "w", encoding="utf-8") as f:
                f.write(content)
            await L("build", f"[dockerfile] 平台自动生成 {generated_filename(info['agent_name'])}"
                             f"（python:{info['python_version']}，依赖 {info['dependency_file']}）")
        check_cancel()

        env = {**os.environ, "DOCKER_BUILDKIT": "1"}
        cfg_dir = os.path.join(work, "docker-config")
        os.makedirs(cfg_dir, exist_ok=True)
        env["DOCKER_CONFIG"] = cfg_dir
        if info["registry_host"] and info["reg_user"] and info["reg_pass"]:
            code, _ = await _stream_proc(task_id, w, ["docker", "login", info["registry_host"], "-u", info["reg_user"],
                                                      "--password-stdin"], "build", L, env=env,
                                         stdin_data=info["reg_pass"].encode())
            if code != 0:
                raise RuntimeError("镜像仓库登录失败")
        check_cancel()

        plats = ",".join(info["platforms"])
        meta = os.path.join(work, "metadata.json")
        args = ["docker", "buildx", "build", "--platform", plats, "-f", df, "-t", info["image"],
                "--push", "--progress", "plain", "--metadata-file", meta, ctx]
        await L("build", "$ docker buildx build --platform " + plats + f" -f {os.path.basename(df)} -t {info['image']} --push {ctx_rel}")
        pushed_stage = {"v": "build"}

        async def L2(stage: str, line: str) -> None:
            if pushed_stage["v"] == "build" and re.search(r"pushing|exporting to image", line):
                pushed_stage["v"] = "push"
                _set_status(task_id, "pushing")
                await L("push", "━━ 3/4 推送仓库 ━━")
            await L(pushed_stage["v"] if stage == "build" else stage, line)

        code, lines = await _stream_proc(task_id, w, args, "build", L2, env=env, secrets=secrets)
        check_cancel()
        if code != 0:
            raise RuntimeError(f"docker buildx build 失败（exit code {code}）")

        digests = parse_digests(lines)
        if os.path.isfile(meta):
            try:
                with open(meta) as f:
                    md = json.load(f)
                if md.get("containerimage.digest"):
                    digests["index"] = md["containerimage.digest"]
            except (OSError, ValueError):
                pass
        if len(info["platforms"]) > 1:
            code, ilines = await _stream_proc(task_id, w, ["docker", "buildx", "imagetools", "inspect", "--raw", info["image"]],
                                             "push", lambda s, x: asyncio.sleep(0), env=env)
            if code == 0:
                try:
                    raw = json.loads("\n".join(ilines))
                    for m in raw.get("manifests", []):
                        plat = m.get("platform") or {}
                        if plat.get("os") in (None, "unknown"):
                            continue
                        key = f"{plat.get('os')}/{plat.get('architecture')}"
                        if plat.get("variant"):
                            key += f"/{plat['variant']}"
                        digests[key] = m.get("digest")
                except ValueError:
                    pass
        elif info["platforms"]:
            if "index" in digests:
                digests[info["platforms"][0]] = digests["index"]
        for k, v in digests.items():
            await L("push", f"[{k}] digest: {v}")
        await L("done", "━━ 4/4 完成 ━━")
        await L("done", f"[pybuild] 任务 #{task_id} 构建成功，镜像 {info['image']}")
        _finish(task_id, "succeeded", digests=digests, commit_sha=sha[:40])
    finally:
        shutil.rmtree(work, ignore_errors=True)
        try:
            if info["registry_host"]:
                pass
        finally:
            pass
