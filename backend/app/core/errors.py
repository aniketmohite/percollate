"""Structured errors: every failure leaves the API as an ApiError envelope; no stack traces to clients."""
import errno
import logging
import uuid

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.contracts.models import ApiError, ErrorCode

log = logging.getLogger('percollate.errors')


class AppError(Exception):
    def __init__(self, code: ErrorCode, message: str, status: int = 400, details: dict | None = None, headers: dict | None = None):
        super().__init__(message)
        self.code, self.message, self.status, self.details, self.headers = code, message, status, details or {}, headers or {}


def not_found(what: str = 'Resource') -> AppError:
    # Same response for "does not exist" and "belongs to someone else": no information leak.
    return AppError(ErrorCode.NOT_FOUND, f'{what} not found.', 404)


def request_id(request: Request) -> str:
    return getattr(request.state, 'request_id', None) or uuid.uuid4().hex[:12]


def _resp(request: Request, code: ErrorCode, message: str, status: int, details: dict | None = None) -> JSONResponse:
    body = ApiError(code=code, message=message, details=details or {}, request_id=request_id(request))
    return JSONResponse({'error': body.model_dump(mode='json')}, status_code=status)


def storage_error(exc: Exception) -> tuple[int, ErrorCode, str]:
    """User-facing mapping of database failures (no SQL, no parameters)."""
    t = str(getattr(exc, 'orig', exc)).lower()
    if 'no such table' in t:
        return 503, ErrorCode.STORAGE_UNAVAILABLE, ('The database is not initialised. The administrator must run '
                                                    '"uv run alembic upgrade head" in backend/ and restart the server.')
    if 'full' in t:
        return 507, ErrorCode.STORAGE_FULL, 'The server has run out of storage space. Nothing was saved; free disk space, then retry.'
    return 503, ErrorCode.STORAGE_UNAVAILABLE, 'The database is temporarily busy. Nothing was saved; please retry in a moment.'


def install_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(request: Request, exc: AppError):
        r = _resp(request, exc.code, exc.message, exc.status, exc.details)
        for k, v in exc.headers.items(): r.headers[k] = v
        return r

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError):
        errs = [{'loc': list(e.get('loc', [])), 'msg': e.get('msg')} for e in exc.errors()]
        return _resp(request, ErrorCode.INVALID_REQUEST, 'The request is invalid.', 422, {'errors': errs})

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException):
        code = {400: ErrorCode.INVALID_REQUEST, 401: ErrorCode.UNAUTHENTICATED, 404: ErrorCode.NOT_FOUND,
                405: ErrorCode.INVALID_REQUEST, 413: ErrorCode.FILE_TOO_LARGE}.get(exc.status_code, ErrorCode.INTERNAL)
        msg = str(exc.detail) if exc.status_code < 500 else 'Something went wrong.'
        if exc.status_code == 400 and 'parsing the body' in msg:
            # multipart limits of the request parser (e.g. an over-long part header such as a very long file name)
            msg = 'The upload could not be read. Check that the file name is not unusually long and try again.'
        return _resp(request, code, msg, exc.status_code)

    from sqlalchemy.exc import OperationalError

    @app.exception_handler(OperationalError)
    async def _storage(request: Request, exc: OperationalError):
        status, code, msg = storage_error(exc)
        log.warning('storage error request_id=%s: %s', request_id(request), str(getattr(exc, 'orig', exc))[:200])
        r = _resp(request, code, msg, status); r.headers['Retry-After'] = '2'
        return r

    @app.exception_handler(OSError)
    async def _os(request: Request, exc: OSError):
        if exc.errno in (errno.ENOSPC, errno.EDQUOT):
            log.warning('storage full request_id=%s', request_id(request))
            return _resp(request, ErrorCode.STORAGE_FULL, 'The server has run out of storage space. Nothing was saved; ask the administrator '
                         'to free disk space, then retry.', 507)
        log.error('file system error request_id=%s: %s', request_id(request), type(exc).__name__)
        return _resp(request, ErrorCode.INTERNAL, f'Something went wrong (ref {request_id(request)}).', 500)

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception):
        log.exception('unhandled error request_id=%s', request_id(request))
        return _resp(request, ErrorCode.INTERNAL, f'Something went wrong (ref {request_id(request)}).', 500)
