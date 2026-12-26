"""Authentication, password hashing, JWT, and RBAC package."""

from app.security.dependencies import get_current_user, get_optional_user, require_admin
from app.security.jwt_handler import TokenError, create_access_token, decode_access_token
from app.security.passwords import hash_password, verify_password

__all__ = [
    "TokenError",
    "create_access_token",
    "decode_access_token",
    "get_current_user",
    "get_optional_user",
    "hash_password",
    "require_admin",
    "verify_password",
]
