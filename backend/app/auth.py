"""Login, signed session tokens and the FastAPI dependencies that identify the caller.

The employee id used by every tool comes from here (the verified token), never from the
request body and never from the LLM.
"""
import base64
import hashlib
import hmac
import json
import secrets
import time

from fastapi import Depends, Header, HTTPException

from . import config, db


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"{salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        salt = bytes.fromhex(stored.split("$")[0])
    except ValueError:
        return False
    return hmac.compare_digest(hash_password(password, salt), stored)


def _sign(body: str) -> str:
    return hmac.new(config.SECRET_KEY.encode(), body.encode(), hashlib.sha256).hexdigest()


def make_token(employee_id: int, ttl: int = config.TOKEN_TTL_SECONDS) -> str:
    payload = json.dumps({"id": employee_id, "exp": int(time.time()) + ttl})
    body = base64.urlsafe_b64encode(payload.encode()).decode()
    return f"{body}.{_sign(body)}"


def read_token(token: str) -> int | None:
    """Returns the employee id, or None if the token is malformed, tampered with or expired."""
    try:
        body, signature = token.split(".")
        if not hmac.compare_digest(_sign(body), signature):
            return None
        payload = json.loads(base64.urlsafe_b64decode(body))
        if payload["exp"] < time.time():
            return None
        return int(payload["id"])
    except (ValueError, KeyError, TypeError):
        return None


# ponytail: employee rows are remembered for a minute per process, so a role change takes up to a minute to
# apply. Drop the cache (or shorten the time) if employees become editable in the app.
USER_CACHE_SECONDS = 60
_users: dict[int, tuple[float, dict]] = {}


def current_user(authorization: str | None = Header(default=None)) -> dict:
    token = (authorization or "").removeprefix("Bearer ").strip()
    employee_id = read_token(token) if token else None
    if employee_id is not None:
        hit = _users.get(employee_id)
        if hit and hit[0] > time.monotonic():
            return dict(hit[1])
        with db.connect(read_only=True) as conn:
            row = conn.execute(
                "SELECT id, name, email, department, role, manager_id, is_admin, joined_on "
                "FROM employees WHERE id = ?", (employee_id,)).fetchone()
        if row:
            _users[employee_id] = (time.monotonic() + USER_CACHE_SECONDS, dict(row))
            return dict(row)
    raise HTTPException(401, "Not signed in or session expired. Please sign in again.")


def require_admin(user: dict = Depends(current_user)) -> dict:
    if not user["is_admin"]:
        raise HTTPException(403, "This page is for administrators only.")
    return user
