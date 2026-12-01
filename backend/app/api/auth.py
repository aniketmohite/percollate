import re
from datetime import datetime

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.deps import current_user
from app.auth import throttle
from app.auth.security import dummy_verify, hash_password, issue_device, issue_token, read_device, verify_password
from app.contracts.models import ErrorCode
from app.core.config import get_settings
from app.core.errors import AppError
from app.db.models import User
from app.db.session import get_db

router = APIRouter(prefix='/auth', tags=['auth'])
EMAIL = re.compile(r'^[^@\s]{1,64}@[^@\s]+\.[^@\s]{2,}$')


class Credentials(BaseModel):
    model_config = ConfigDict(extra='forbid')
    email: str = Field(max_length=320)
    password: str = Field(min_length=1, max_length=256)

    @field_validator('email')
    @classmethod
    def _norm(cls, v: str) -> str:
        v = v.strip().lower()
        if not EMAIL.match(v): raise ValueError('enter a valid email address')
        return v


class UserOut(BaseModel):
    id: str
    email: str
    created_at: datetime


def _set_cookie(resp: Response, user: User) -> None:
    s = get_settings()
    resp.set_cookie(s.cookie_name, issue_token(user.id, user.session_version), max_age=s.session_ttl_minutes * 60,
                    httponly=True, secure=s.cookie_secure, samesite=s.cookie_samesite, path='/')


@router.post('/register', status_code=201, response_model=UserOut)
def register(body: Credentials, resp: Response, db: Session = Depends(get_db)):
    if len(body.password) < 10:
        raise AppError(ErrorCode.INVALID_REQUEST, 'Use a password of at least 10 characters.', 422)
    u = User(email=body.email, password_hash=hash_password(body.password))
    db.add(u)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise AppError(ErrorCode.CONFLICT, 'An account with this email already exists.', 409)
    _set_cookie(resp, u)
    _set_device(resp, u.email)
    return UserOut(id=u.id, email=u.email, created_at=u.created_at)


def _set_device(resp: Response, email: str) -> None:
    s = get_settings()
    resp.set_cookie(DEVICE_COOKIE, issue_device(email), max_age=180 * 86400, httponly=True, secure=s.cookie_secure,
                    samesite=s.cookie_samesite, path='/api/auth')


DEVICE_COOKIE = 'percollate_device'


def _throttled(email: str, device: str | None) -> None:
    wait = throttle.retry_after(email, device)
    if wait:
        raise AppError(ErrorCode.RATE_LIMITED, f'Too many failed sign-in attempts for this account. Try again in {wait} seconds.', 429,
                       headers={'Retry-After': str(wait)})


@router.post('/login', response_model=UserOut)
def login(body: Credentials, request: Request, resp: Response, db: Session = Depends(get_db)):
    device = read_device(request.cookies.get(DEVICE_COOKIE), body.email)
    _throttled(body.email, device)                 # checked first: a locked account costs no password hashing
    u = db.execute(select(User).where(User.email == body.email)).scalar_one_or_none()
    if u is None:
        dummy_verify(); throttle.failed(body.email, device)
        raise AppError(ErrorCode.UNAUTHENTICATED, 'Incorrect email or password.', 401)
    if not verify_password(body.password, u.password_hash):
        throttle.failed(body.email, device)
        raise AppError(ErrorCode.UNAUTHENTICATED, 'Incorrect email or password.', 401)
    throttle.succeeded(body.email, device)
    _set_cookie(resp, u)
    _set_device(resp, body.email)
    return UserOut(id=u.id, email=u.email, created_at=u.created_at)


@router.post('/logout', status_code=204)
def logout(resp: Response, user: User = Depends(current_user), db: Session = Depends(get_db)):
    u = db.get(User, user.id); u.session_version += 1; db.commit()     # invalidates every outstanding token
    s = get_settings()
    resp.delete_cookie(s.cookie_name, path='/', httponly=True, secure=s.cookie_secure, samesite=s.cookie_samesite)
    resp.status_code = 204
    return resp


@router.get('/me', response_model=UserOut)
def me(user: User = Depends(current_user)):
    return UserOut(id=user.id, email=user.email, created_at=user.created_at)
