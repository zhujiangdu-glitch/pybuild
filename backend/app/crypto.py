"""凭证加密（AES-256-GCM）、掩码与日志脱敏。"""
from __future__ import annotations

import base64
import hashlib
import os
from collections.abc import Iterable

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.config import settings

_PREFIX = "enc:v1:"


def _key() -> bytes:
    return hashlib.sha256(settings.pybuild_secret_key.encode("utf-8")).digest()


def encrypt_secret(plaintext: str | None) -> str | None:
    if plaintext is None or plaintext == "":
        return None
    nonce = os.urandom(12)
    ct = AESGCM(_key()).encrypt(nonce, plaintext.encode("utf-8"), None)
    return _PREFIX + base64.b64encode(nonce + ct).decode("ascii")


def decrypt_secret(token: str | None) -> str | None:
    if not token:
        return None
    if not token.startswith(_PREFIX):
        raise ValueError("invalid encrypted secret format")
    raw = base64.b64decode(token[len(_PREFIX):])
    nonce, ct = raw[:12], raw[12:]
    return AESGCM(_key()).decrypt(nonce, ct, None).decode("utf-8")


def mask_secret(secret: str | None, kind: str | None = None) -> str:
    """生成不可还原的掩码预览，例如 glpat-••••••••••3f9a。"""
    if not secret:
        return ""
    s = secret.strip()
    if kind == "ssh_key" or "PRIVATE KEY" in s:
        tail = hashlib.sha256(s.encode("utf-8")).hexdigest()[:4]
        algo = "ssh-ed25519" if "OPENSSH" in s and len(s) < 600 else "ssh-rsa" if "RSA" in s else "ssh-key"
        return f"{algo} ••••••••{tail}"
    if len(s) <= 8:
        return "•" * max(6, len(s))
    prefix = ""
    for p in ("glpat-", "ghp_", "robot$"):
        if s.startswith(p):
            prefix = p
            break
    if not prefix and "-" in s[:10]:
        prefix = s[: s.index("-") + 1]
    return f"{prefix}{'•' * 10}{s[-4:]}"


def redact_text(text: str, secrets: Iterable[str | None]) -> str:
    """把日志中出现的明文密钥替换为 ***。"""
    out = text
    for s in secrets:
        if not s:
            continue
        s = s.strip()
        if len(s) < 4:
            continue
        if s in out:
            out = out.replace(s, "***")
        # 多行私钥：逐行脱敏
        if "\n" in s:
            for line in s.splitlines():
                line = line.strip()
                if len(line) >= 16 and "PRIVATE KEY" not in line and line in out:
                    out = out.replace(line, "***")
    return out
