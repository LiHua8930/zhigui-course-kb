"""账号体系：注册、登录、游客身份，以及令牌的签发与校验。

设计要点
--------
* 只用标准库（hashlib / hmac / secrets / base64 / json），不引入额外依赖；
* 口令以 PBKDF2-HMAC-SHA256 加盐哈希存储，任何情况下都不落明文；
* 令牌为自签的 HMAC-SHA256 紧凑结构（类似 JWT），无状态、可离线校验；
* 签名密钥首次运行时随机生成并保存在数据目录的 ``.secret``（权限 0600）；
* 用户数据统一存在全局库（示例课程的 ``app.db``），与课程数据分离。
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
import sqlite3
import time
from typing import Dict, Optional, Tuple
from uuid import uuid4

from . import database as db
from .config import get_settings

TOKEN_TTL = 30 * 24 * 3600  # 令牌有效期：30 天
_PBKDF2_ROUNDS = 200_000
PASSWORD_MIN = 6
PASSWORD_MAX = 128
_USERNAME_RE = re.compile(r"^[A-Za-z0-9_\u4e00-\u9fa5]{3,32}$")

_secret_cache: Optional[bytes] = None


def secret_key() -> bytes:
    """返回签名密钥：优先读取数据目录的 .secret，不存在则随机生成。"""
    global _secret_cache
    if _secret_cache:
        return _secret_cache
    path = get_settings().data_dir / ".secret"
    data: Optional[bytes] = None
    try:
        if path.exists():
            raw = path.read_bytes()
            if len(raw) >= 32:
                data = raw
        if data is None:
            path.parent.mkdir(parents=True, exist_ok=True)
            data = secrets.token_bytes(32)
            path.write_bytes(data)
            try:
                path.chmod(0o600)
            except OSError:
                pass
    except OSError:
        data = secrets.token_bytes(32)  # 磁盘不可写时退化为进程内密钥（重启后旧令牌失效）
    _secret_cache = data
    return data


# --------------------------------------------------------------------------
# 口令
# --------------------------------------------------------------------------
def hash_password(password: str, salt: Optional[str] = None) -> Tuple[str, str]:
    """返回 (哈希, 盐)。同一口令加同一盐结果一致，便于校验。"""
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), bytes.fromhex(salt), _PBKDF2_ROUNDS
    )
    return digest.hex(), salt


def validate_credentials(username: str, password: str) -> None:
    if not _USERNAME_RE.match(username or ""):
        raise ValueError("用户名需为 3–32 位字母、数字、下划线或中文")
    if len(password or "") < PASSWORD_MIN:
        raise ValueError(f"密码至少 {PASSWORD_MIN} 位")
    if len(password) > PASSWORD_MAX:
        raise ValueError("密码过长")


# --------------------------------------------------------------------------
# 令牌
# --------------------------------------------------------------------------
def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _sign(body: str) -> str:
    return _b64(hmac.new(secret_key(), body.encode("ascii"), hashlib.sha256).digest())


def make_token(user_id: str, is_guest: bool = False) -> str:
    payload = {"sub": user_id, "g": bool(is_guest), "exp": int(time.time()) + TOKEN_TTL}
    body = _b64(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    return f"{body}.{_sign(body)}"


def parse_token(token: str) -> Optional[Dict]:
    """校验令牌签名与有效期，成功返回负载，否则 None。"""
    if not token or token.count(".") != 1:
        return None
    body, signature = token.split(".")
    if not hmac.compare_digest(signature, _sign(body)):
        return None
    try:
        payload = json.loads(_unb64(body))
    except (ValueError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict) or not payload.get("sub"):
        return None
    try:
        if int(payload.get("exp", 0)) < time.time():
            return None
    except (TypeError, ValueError):
        return None
    return payload


# --------------------------------------------------------------------------
# 用户
# --------------------------------------------------------------------------
def _global_conn():
    """用户数据始终落在全局库，避免随课程切换而丢失。"""
    return db.get_conn(get_settings().db_path)


def public(user: Dict) -> Dict:
    """去掉口令字段，只返回可安全下发给前端的用户信息。"""
    return {
        "id": user["id"],
        "username": user.get("username"),
        "is_guest": bool(user.get("is_guest")),
        "created_at": user.get("created_at"),
    }


def get_user(user_id: Optional[str]) -> Optional[Dict]:
    if not user_id:
        return None
    with _global_conn() as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    return public(dict(row)) if row else None


def create_user(username: Optional[str], password: Optional[str], is_guest: bool = False) -> Dict:
    user_id = uuid4().hex
    pwd_hash: Optional[str] = None
    salt: Optional[str] = None
    if not is_guest:
        pwd_hash, salt = hash_password(password or "")
    with _global_conn() as conn:
        try:
            conn.execute(
                "INSERT INTO users(id,username,password_hash,salt,is_guest,created_at,last_seen_at)"
                " VALUES (?,?,?,?,?,datetime('now'),datetime('now'))",
                (user_id, username, pwd_hash, salt, 1 if is_guest else 0),
            )
        except sqlite3.IntegrityError:
            raise ValueError("该用户名已被注册")
    return get_user(user_id)


def authenticate(username: str, password: str) -> Optional[Dict]:
    with _global_conn() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE username = ? COLLATE NOCASE", (username,)
        ).fetchone()
    if not row or row["is_guest"] or not row["password_hash"]:
        return None
    digest, _ = hash_password(password, row["salt"])
    if not hmac.compare_digest(digest, row["password_hash"]):
        return None
    return public(dict(row))


def upgrade_guest(user_id: str, username: str, password: str) -> Dict:
    """把游客账号原地升级为正式账号：资料与课程全部保留。"""
    pwd_hash, salt = hash_password(password)
    with _global_conn() as conn:
        row = conn.execute("SELECT is_guest FROM users WHERE id = ?", (user_id,)).fetchone()
        if not row or not row["is_guest"]:
            raise ValueError("仅游客账号可升级，请改用注册或登录")
        try:
            conn.execute(
                "UPDATE users SET username = ?, password_hash = ?, salt = ?, is_guest = 0"
                " WHERE id = ?",
                (username, pwd_hash, salt, user_id),
            )
        except sqlite3.IntegrityError:
            raise ValueError("该用户名已被注册")
    return get_user(user_id)
