"""
Authentication & authorisation for CivicRelay.

Roles
-----
  public       – no token required; sees fuzzed locations
  agency_staff – JWT, bound to one agency; can update that agency's work orders
  dispatcher   – JWT; can review held reports, see all work orders
  admin        – JWT; superuser, all permissions

Token lifecycle
---------------
  POST /auth/register  → create agency user (admin only in prod; open in dev)
  POST /auth/token     → returns {access_token, token_type}
  Every protected route → Bearer token in Authorization header

The JWT carries:  sub (username), role, agency (nullable).
"""
import os
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from jose import JWTError, jwt
from passlib.context import CryptContext
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import AgencyUser

# ── Config ────────────────────────────────────────────────────────────────────
SECRET_KEY = os.getenv("JWT_SECRET_KEY", "CHANGE_ME_IN_PRODUCTION_use_openssl_rand")
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("JWT_EXPIRE_MINUTES", "480"))  # 8 hours

pwd_ctx = CryptContext(schemes=["bcrypt"], deprecated="auto")
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/token", auto_error=False)

ROLES = ("public", "agency_staff", "dispatcher", "admin")


# ── Password helpers ──────────────────────────────────────────────────────────

def hash_password(plain: str) -> str:
    return pwd_ctx.hash(plain)


def verify_password(plain: str, hashed: str) -> bool:
    return pwd_ctx.verify(plain, hashed)


# ── Token helpers ─────────────────────────────────────────────────────────────

def create_access_token(username: str, role: str, agency: Optional[str] = None) -> str:
    expire = datetime.now(timezone.utc) + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    payload = {"sub": username, "role": role, "agency": agency, "exp": expire}
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def _decode_token(token: str) -> dict:
    try:
        return jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )


# ── FastAPI dependencies ──────────────────────────────────────────────────────

def get_current_user(
    token: Optional[str] = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
) -> Optional[AgencyUser]:
    """
    Returns the AgencyUser if a valid JWT is supplied, else None (public access).
    """
    if not token:
        return None
    payload = _decode_token(token)
    username = payload.get("sub")
    if not username:
        return None
    user = db.query(AgencyUser).filter(AgencyUser.username == username).first()
    if not user or not user.is_active:
        raise HTTPException(status_code=401, detail="User not found or inactive")
    return user


def require_role(*roles: str):
    """
    Dependency factory: raise 403 unless the caller has one of the given roles.
    Pass no roles to simply require any authenticated user.
    """
    def _dep(user: Optional[AgencyUser] = Depends(get_current_user)) -> AgencyUser:
        if user is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        if roles and user.role not in roles:
            raise HTTPException(
                status_code=403,
                detail=f"Requires role: {' or '.join(roles)}. Your role: {user.role}",
            )
        return user
    return _dep


def require_agency_access(agency_key: str):
    """
    Dependency factory: agency_staff may only act on their own agency.
    dispatcher and admin may act on any.
    Pass the agency value from the route (string query/path param).
    """
    def _dep(user: AgencyUser = Depends(require_role("agency_staff", "dispatcher", "admin"))) -> AgencyUser:
        if user.role == "agency_staff" and user.agency != agency_key:
            raise HTTPException(
                status_code=403,
                detail=f"Your account is bound to agency '{user.agency}', not '{agency_key}'",
            )
        return user
    return _dep
