"""Who may open the page: the browser checks and the sign-in, in front of every route."""

from collections.abc import Callable
from html import escape
from pathlib import Path
from typing import Annotated
from urllib.parse import parse_qs

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from starlette.concurrency import run_in_threadpool

from .login import COOKIE, STAY_SECONDS, Login, LoginBroken, TooManyTries, WrongPassword

_PAGE = Path(__file__).parent / "static/sign-in.html"
_MAX_FORM = 8 * 1024
_HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
        "form-action 'self'; base-uri 'none'; frame-ancestors 'none'"),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
}


def _is_private(host: str | None) -> bool:
    """This machine, or its Tailscale name, which only the owner's devices can reach."""
    return host in ("localhost", "127.0.0.1") or (host or "").endswith(".ts.net")


def _from_elsewhere(request: Request) -> bool:
    """Other sites may link to the page, but not send requests to it."""
    if request.headers.get("sec-fetch-site") not in ("cross-site", "same-site"):
        return False
    opened = request.method == "GET" and request.headers.get("sec-fetch-mode") == "navigate"
    return not (opened and request.url.path == "/")


def _sign_in_page(message: str = "", status: int = 200) -> HTMLResponse:
    return HTMLResponse(_PAGE.read_text(encoding="utf-8").replace("{{message}}", escape(message)), status)


def _refusal(request: Request, login: Login) -> Response | None:
    """Closed by default: without a password only the owner's devices get in."""
    if _from_elsewhere(request):
        return JSONResponse({"detail": "Use the practice page"}, 403)
    try:
        if not login.required():
            return None if _is_private(request.url.hostname) else JSONResponse({"detail": "Not open yet"}, 403)
        if login.allows(request.cookies.get(COOKIE)):
            return None
    except LoginBroken:
        return JSONResponse({"detail": "The login file cannot be read. Run stc web-password again."}, 503)
    if (request.method, request.url.path) == ("POST", "/sign-in"):
        return None
    if request.url.path == "/" and request.method in ("GET", "HEAD"):
        return _sign_in_page()
    return JSONResponse({"detail": "You are signed out. Copy your text, then reload the page to sign in."}, 401)


async def _password(request: Request) -> str:
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > _MAX_FORM:
            raise HTTPException(413, "Too long")
    return parse_qs(data.decode("utf-8", "replace")).get("password", [""])[0]


def add_gate(app: FastAPI, login: Login) -> None:
    @app.middleware("http")
    async def gate(request: Request, call_next: Callable) -> Response:
        response = await run_in_threadpool(_refusal, request, login) or await call_next(request)
        response.headers.update(_HEADERS)
        return response

    @app.post("/sign-in")
    def sign_in(request: Request, password: Annotated[str, Depends(_password)]) -> Response:
        try:
            # uvicorn takes the address from the local proxy, so a visitor can't choose it.
            cookie = login.sign_in(password, request.client.host if request.client else "")
        except WrongPassword:
            return _sign_in_page("Wrong password. Try again.", 401)
        except TooManyTries:
            return _sign_in_page("Too many wrong tries. Wait 15 minutes.", 429)
        response = RedirectResponse("/", 303)
        response.set_cookie(COOKIE, cookie, max_age=STAY_SECONDS, secure=True, httponly=True, samesite="lax")
        return response

    @app.post("/sign-out")
    def sign_out() -> Response:
        response = RedirectResponse("/", 303)
        response.delete_cookie(COOKIE, secure=True, httponly=True, samesite="lax")
        return response
