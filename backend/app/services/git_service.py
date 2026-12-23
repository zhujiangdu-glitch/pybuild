"""Git 访问：ls-remote、浅克隆；支持 HTTP Token 与临时 SSH 私钥。"""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import os
import re
import shutil
import tempfile
from dataclasses import dataclass, field
from urllib.parse import quote, urlsplit, urlunsplit

from app.config import settings
from app.crypto import redact_text


@dataclass
class GitAuth:
    kind: str | None = None  # gitlab_token | ssh_key | None
    username: str | None = None
    secret: str | None = None


@dataclass
class _AuthEnv:
    env: dict = field(default_factory=dict)
    tmpdir: str | None = None


class GitError(Exception):
    pass


def normalize_git_url(url: str) -> str:
    url = url.strip()
    if re.match(r"^(https?|ssh|git)://", url) or re.match(r"^[\w.-]+@[\w.-]+:", url):
        return url
    return "https://" + url


def display_git_url(url: str) -> str:
    u = normalize_git_url(url)
    parts = urlsplit(u)
    if parts.username:
        netloc = parts.hostname or ""
        if parts.port:
            netloc += f":{parts.port}"
        u = urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))
    return u


@contextlib.contextmanager
def auth_env(auth: GitAuth | None):
    ctx = _AuthEnv(env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    try:
        if auth and auth.secret and auth.kind == "ssh_key":
            ctx.tmpdir = tempfile.mkdtemp(prefix="pybuild-ssh-")
            os.chmod(ctx.tmpdir, 0o700)
            key_path = os.path.join(ctx.tmpdir, "id_key")
            fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(auth.secret if auth.secret.endswith("\n") else auth.secret + "\n")
            known = os.path.join(ctx.tmpdir, "known_hosts")
            ctx.env["GIT_SSH_COMMAND"] = (
                f"ssh -i {key_path} -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new "
                f"-o UserKnownHostsFile={known} -o BatchMode=yes"
            )
        yield ctx
    finally:
        if ctx.tmpdir:
            shutil.rmtree(ctx.tmpdir, ignore_errors=True)


def apply_auth_url(url: str, auth: GitAuth | None) -> str:
    u = normalize_git_url(url)
    if not (auth and auth.secret and auth.kind == "gitlab_token"):
        return u
    parts = urlsplit(u)
    if parts.scheme not in ("http", "https"):
        return u
    user = quote(auth.username or "oauth2", safe="")
    token = quote(auth.secret, safe="")
    host = parts.hostname or ""
    if parts.port:
        host += f":{parts.port}"
    return urlunsplit((parts.scheme, f"{user}:{token}@{host}", parts.path, parts.query, parts.fragment))


async def run_git(args: list[str], env: dict, timeout: int | None = None, cwd: str | None = None) -> tuple[int, str]:
    proc = await asyncio.create_subprocess_exec(
        "git", *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT, env=env, cwd=cwd
    )
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout or settings.pybuild_git_timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        return 124, "git 操作超时"
    return proc.returncode or 0, out.decode("utf-8", "replace")


def parse_ls_remote(output: str) -> list[dict]:
    branches: list[dict] = []
    tags: dict[str, str] = {}
    for line in output.splitlines():
        if "\t" not in line:
            continue
        sha, ref = line.split("\t", 1)
        sha = sha.strip()
        ref = ref.strip()
        if ref.endswith("^{}"):
            tags[ref[len("refs/tags/"):-3]] = sha
            continue
        if ref.startswith("refs/heads/"):
            branches.append({"name": ref[len("refs/heads/"):], "kind": "branch", "sha": sha})
        elif ref.startswith("refs/tags/"):
            tags.setdefault(ref[len("refs/tags/"):], sha)
    branches.sort(key=lambda b: (b["name"] != "main", b["name"] != "master", b["name"]))
    tag_list = [{"name": k, "kind": "tag", "sha": v} for k, v in sorted(tags.items(), reverse=True)]
    for r in branches + tag_list:
        r["sha"] = r["sha"][:7]
    return branches + tag_list


def detect_default_branch(output: str, fallback: str = "main") -> str:
    m = re.search(r"^ref:\s+refs/heads/(\S+)\s+HEAD$", output, re.M)
    return m.group(1) if m else fallback


def _fake_sha(*parts: str) -> str:
    return hashlib.sha1("|".join(parts).encode()).hexdigest()[:7]


def dry_run_refs(git_url: str, default_branch: str = "main") -> list[dict]:
    repo = git_url.rstrip("/").removesuffix(".git").rsplit("/", 1)[-1]
    known = {
        "enterprise-agent-hub": [("main", "branch", "5f2c8d1"), ("develop", "branch", "a71e0b4"),
                                 ("release/1.4", "branch", "9c02d77"), ("v1.3.0", "tag", "3be91ac")],
        "rag-gateway": [("main", "branch", "77b2e90"), ("develop", "branch", "c41d8a2"), ("v2.0.1", "tag", "e90f113")],
        "nlp-inference-api": [("main", "branch", "a83f21c"), ("develop", "branch", "0d4e7b9"), ("v0.9.2", "tag", "6f1c3aa")],
    }
    if repo in known:
        rows = known[repo]
    else:
        rows = [(default_branch or "main", "branch", _fake_sha(repo, "main")),
                ("develop", "branch", _fake_sha(repo, "develop")),
                ("v0.1.0", "tag", _fake_sha(repo, "tag"))]
    return [{"name": n, "kind": k, "sha": s} for n, k, s in rows]


async def list_refs(git_url: str, auth: GitAuth | None, default_branch: str = "main") -> dict:
    if settings.pybuild_dry_run:
        await asyncio.sleep(0.2)
        return {"default_branch": default_branch or "main", "refs": dry_run_refs(git_url, default_branch), "dry_run": True}
    with auth_env(auth) as a:
        url = apply_auth_url(git_url, auth)
        code, out = await run_git(["ls-remote", "--symref", url, "HEAD"], a.env)
        default = detect_default_branch(out, default_branch) if code == 0 else default_branch
        code, out = await run_git(["ls-remote", "--heads", "--tags", url], a.env)
        if code != 0:
            raise GitError(redact_text(out.strip() or "无法访问 Git 仓库", [auth.secret if auth else None]))
        return {"default_branch": default, "refs": parse_ls_remote(out), "dry_run": False}


async def test_connection(git_url: str, auth: GitAuth | None) -> dict:
    if settings.pybuild_dry_run:
        await asyncio.sleep(0.3)
        refs = dry_run_refs(git_url)
        return {"ok": True, "message": f"连接成功，可读取仓库分支（默认分支 {refs[0]['name']}）", "detail": {"dry_run": True}}
    try:
        res = await list_refs(git_url, auth)
    except GitError as e:
        return {"ok": False, "message": f"连接失败：{e}"}
    n_b = sum(1 for r in res["refs"] if r["kind"] == "branch")
    n_t = sum(1 for r in res["refs"] if r["kind"] == "tag")
    return {"ok": True, "message": f"连接成功，读取到 {n_b} 个分支、{n_t} 个 Tag（默认分支 {res['default_branch']}）",
            "detail": {"default_branch": res["default_branch"]}}


async def shallow_clone(git_url: str, ref: str, dest: str, auth: GitAuth | None, log) -> str:
    """浅克隆指定分支 / Tag 到 dest，返回完整 commit sha。log 为 async 回调。"""
    os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
    shutil.rmtree(dest, ignore_errors=True)
    with auth_env(auth) as a:
        url = apply_auth_url(git_url, auth)
        secrets = [auth.secret if auth else None]
        code, out = await run_git(["clone", "--depth", "1", "--branch", ref, url, dest], a.env, timeout=600)
        if code != 0:
            # ref 可能是 commit sha
            shutil.rmtree(dest, ignore_errors=True)
            code2, out2 = await run_git(["clone", url, dest], a.env, timeout=900)
            if code2 == 0:
                code3, out3 = await run_git(["checkout", ref], a.env, cwd=dest)
                code, out = (code3, out + out2 + out3)
            else:
                out = out + out2
        for line in out.splitlines():
            await log(redact_text(line, secrets))
        if code != 0:
            raise GitError("git clone 失败")
        _, sha = await run_git(["rev-parse", "HEAD"], a.env, cwd=dest)
        return sha.strip()
