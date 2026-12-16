import base64
import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta, timezone

from cryptography.fernet import Fernet, InvalidToken
from fastapi import Depends, HTTPException, Request

from .config import SECRET_FILE
from .db import SessionLocal
from .models import SessionToken, User


def _fernet() -> Fernet:
    if not SECRET_FILE.exists():
        SECRET_FILE.write_bytes(Fernet.generate_key())
        try:
            os.chmod(SECRET_FILE, 0o600)
        except OSError:
            pass
    return Fernet(SECRET_FILE.read_bytes().strip())


def encrypt(value: str) -> str:
    if not value:
        return ""
    return _fernet().encrypt(value.encode()).decode()


def decrypt(value: str) -> str:
    if not value:
        return ""
    try:
        return _fernet().decrypt(value.encode()).decode()
    except (InvalidToken, ValueError):
        return ""


def hash_password(password: str, salt: str | None = None) -> tuple[str, str]:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 310_000)
    return salt, base64.b64encode(digest).decode()


def verify_password(password: str, salt: str, expected: str) -> bool:
    _, digest = hash_password(password, salt)
    return hmac.compare_digest(digest, expected)


def create_session(username: str) -> str:
    token = secrets.token_urlsafe(36)
    with SessionLocal() as s:
        s.add(
            SessionToken(
                token=token,
                username=username,
                expires_at=datetime.now(timezone.utc).replace(tzinfo=None)
                + timedelta(days=7),
            )
        )
        s.commit()
    return token


def users_exist() -> bool:
    with SessionLocal() as s:
        return s.query(User).count() > 0


def _token_from(request: Request) -> str:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return request.cookies.get("nmai_token", "")


def require_auth(request: Request) -> str:
    """Auth is enforced as soon as one user account exists."""
    if not users_exist():
        return "anonymous"
    token = _token_from(request)
    if not token:
        raise HTTPException(status_code=401, detail="Authentication required")
    with SessionLocal() as s:
        row = s.query(SessionToken).filter(SessionToken.token == token).first()
        if not row:
            raise HTTPException(status_code=401, detail="Invalid session")
        if row.expires_at < datetime.now(timezone.utc).replace(tzinfo=None):
            s.delete(row)
            s.commit()
            raise HTTPException(status_code=401, detail="Session expired")
        return row.username


Auth = Depends(require_auth)
