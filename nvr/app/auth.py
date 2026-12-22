from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, Request, Response

from . import config, db

SESSION_COOKIE = "nvr_session"
SESSION_DAYS = 14
PBKDF2_ROUNDS = 200_000


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ROUNDS)
    return f"{salt.hex()}:{digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        salt_hex, digest_hex = stored.split(":", 1)
    except ValueError:
        return False
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        bytes.fromhex(salt_hex),
        PBKDF2_ROUNDS,
    )
    return hmac.compare_digest(digest.hex(), digest_hex)


def ensure_admin() -> str | None:
    """Create the admin user on first start. Returns the generated password once."""
    with db.cursor() as cur:
        cur.execute("SELECT id FROM users WHERE username = ?", ("admin",))
        if cur.fetchone():
            return None

    password = config.ADMIN_PASSWORD or secrets.token_urlsafe(9)
    with db.cursor() as cur:
        cur.execute(
            "INSERT INTO users(username, password_hash, created_at) VALUES (?, ?, ?)",
            ("admin", hash_password(password), db.utcnow()),
        )

    credentials = config.DATA_DIR / "credentials.txt"
    credentials.write_text(
        "Логин: admin\n"
        f"Пароль: {password}\n"
        "Смените пароль после первого входа в разделе Настройки.\n",
        encoding="utf-8",
    )
    return password


def authenticate(username: str, password: str) -> dict | None:
    with db.cursor() as cur:
        cur.execute("SELECT * FROM users WHERE username = ?", (username,))
        user = db.row_to_dict(cur.fetchone())
    if not user or not verify_password(password, user["password_hash"]):
        return None
    return user


def create_session(user_id: int) -> str:
    token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    expires = now + timedelta(days=SESSION_DAYS)
    with db.cursor() as cur:
        cur.execute(
            "INSERT INTO sessions(token, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
            (token, user_id, now.isoformat(), expires.isoformat()),
        )
    return token


def delete_session(token: str | None) -> None:
    if not token:
        return
    with db.cursor() as cur:
        cur.execute("DELETE FROM sessions WHERE token = ?", (token,))


def user_from_token(token: str | None) -> dict | None:
    if not token:
        return None
    now = datetime.now(timezone.utc).isoformat()
    with db.cursor() as cur:
        cur.execute(
            """
            SELECT users.id, users.username
            FROM sessions
            JOIN users ON users.id = sessions.user_id
            WHERE sessions.token = ? AND sessions.expires_at > ?
            """,
            (token, now),
        )
        return db.row_to_dict(cur.fetchone())


def current_user(request: Request) -> dict | None:
    return user_from_token(request.cookies.get(SESSION_COOKIE))


def require_user(request: Request) -> dict:
    user = current_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="Нужно войти в систему")
    return user


def set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        token,
        httponly=True,
        samesite="lax",
        max_age=SESSION_DAYS * 24 * 3600,
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/")


def change_password(user_id: int, current: str, new_password: str) -> None:
    if len(new_password) < 6:
        raise HTTPException(status_code=400, detail="Новый пароль должен быть не короче 6 символов")
    with db.cursor() as cur:
        cur.execute("SELECT password_hash FROM users WHERE id = ?", (user_id,))
        row = cur.fetchone()
    if not row or not verify_password(current, row["password_hash"]):
        raise HTTPException(status_code=400, detail="Текущий пароль указан неверно")
    with db.cursor() as cur:
        cur.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (hash_password(new_password), user_id),
        )
        cur.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
    credentials = config.DATA_DIR / "credentials.txt"
    if credentials.exists():
        credentials.unlink()
