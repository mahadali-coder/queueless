"""The only file that sets or clears a cookie. Every cookie is HttpOnly, SameSite=Lax, Path=/."""
from fastapi import Response

from app.core.settings import Settings


def set_cookie(response: Response, settings: Settings, name: str, value: str, max_age: int) -> None:
    """Set a cookie that script cannot read; `Secure` follows the COOKIE_SECURE setting."""
    response.set_cookie(
        name,
        value,
        max_age=max_age,
        path="/",
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
    )


def clear_cookie(response: Response, settings: Settings, name: str) -> None:
    """Ask the browser to drop a cookie, with the same attributes it was set with."""
    response.delete_cookie(
        name, path="/", httponly=True, secure=settings.cookie_secure, samesite="lax"
    )
