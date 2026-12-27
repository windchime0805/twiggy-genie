"""Password hashing and JWTs. The REST API and the MCP server both use this."""
import uuid
from datetime import datetime, timedelta, timezone

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import User

ALGORITHM = "HS256"
ISSUER = "twiggy-genie"
AUDIENCE = "twiggy-api"

hasher = PasswordHasher()
# Checked when the email is unknown, so both failures take similar time
DUMMY_HASH = hasher.hash("not-a-real-password")


def hash_password(password: str) -> str:
    return hasher.hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    try:
        hasher.verify(password_hash or DUMMY_HASH, password)
    except (VerificationError, InvalidHashError):
        return False
    return password_hash is not None


def create_token(user_id: uuid.UUID) -> str:
    now = datetime.now(timezone.utc)
    claims = {
        "sub": str(user_id), "iss": ISSUER, "aud": AUDIENCE, "iat": now,
        "exp": now + timedelta(hours=get_settings().jwt_ttl_hours), "jti": uuid.uuid4().hex,
    }
    return jwt.encode(claims, get_settings().jwt_secret.get_secret_value(), algorithm=ALGORITHM)


def user_from_token(db: Session, token: str) -> User | None:
    """The only place a request is turned into a user id."""
    try:
        claims = jwt.decode(
            token, get_settings().jwt_secret.get_secret_value(),
            algorithms=[ALGORITHM],  # never trust the token's own "alg" header
            audience=AUDIENCE, issuer=ISSUER,
            options={"require": ["sub", "exp", "iat", "iss", "aud"]},
        )
        user_id = uuid.UUID(claims["sub"])
    except (jwt.PyJWTError, ValueError):
        return None
    return db.get(User, user_id)
