from fastapi import Response

from app.core.cookies import clear_cookie, set_cookie
from app.core.settings import load_settings


def attributes(response: Response) -> tuple[str, set[str], dict[str, str]]:
    """The one Set-Cookie header: its name=value, its flags (lower case), its key=value parts."""
    headers = response.headers.getlist("set-cookie")
    assert len(headers) == 1
    first, *rest = [part.strip() for part in headers[0].split(";")]
    flags = {part.lower() for part in rest if "=" not in part}
    pairs = {
        key.lower(): value for key, _, value in (part.partition("=") for part in rest) if value
    }
    return first, flags, pairs


# spec: PLAT-19
def test_set_cookie_attributes() -> None:
    response = Response()
    set_cookie(response, load_settings({}), "session", "abc", 3600)
    first, flags, pairs = attributes(response)
    assert first == "session=abc"
    assert flags == {"httponly", "secure"}
    assert pairs == {"max-age": "3600", "path": "/", "samesite": "lax"}


# spec: PLAT-19
def test_set_cookie_without_secure_when_the_setting_is_false() -> None:
    response = Response()
    set_cookie(response, load_settings({"COOKIE_SECURE": "false"}), "session", "abc", 60)
    assert attributes(response)[1] == {"httponly"}


# spec: PLAT-19
def test_clear_cookie_attributes() -> None:
    response = Response()
    clear_cookie(response, load_settings({}), "session")
    first, flags, pairs = attributes(response)
    assert first.startswith("session=")
    assert flags == {"httponly", "secure"}
    assert pairs["max-age"] == "0"
    assert pairs["path"] == "/" and pairs["samesite"] == "lax"
