"""Request-scoped auth: current_user from the signed cookie, and CSRF/origin protection for state-changing requests."""
from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.auth.security import read_token
from app.contracts.models import ErrorCode
from app.core.config import get_settings
from app.core.errors import AppError
from app.db.models import User
from app.db.session import get_db

UNSAFE = {'POST', 'PUT', 'PATCH', 'DELETE'}


def enforce_csrf(request: Request) -> None:
    """Cookie-authenticated state changes need (a) the custom header — which a cross-site page cannot send without a CORS
    preflight that we refuse — and (b) an allowed Origin when the browser supplies one."""
    if request.method not in UNSAFE:
        return
    s = get_settings()
    if request.headers.get(s.csrf_header) != '1':
        raise AppError(ErrorCode.CSRF_REJECTED, 'Missing anti-forgery header.', 403)
    origin = request.headers.get('origin')
    if origin and origin not in s.allowed_origins:
        raise AppError(ErrorCode.CSRF_REJECTED, 'Request origin not allowed.', 403)


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    s = get_settings()
    tok = request.cookies.get(s.cookie_name)
    claims = read_token(tok) if tok else None
    if not claims:
        raise AppError(ErrorCode.UNAUTHENTICATED, 'Please sign in.', 401)
    user = db.get(User, claims['uid'])
    if user is None or user.session_version != claims.get('sv'):
        raise AppError(ErrorCode.UNAUTHENTICATED, 'Your session has ended. Please sign in again.', 401)
    return user
