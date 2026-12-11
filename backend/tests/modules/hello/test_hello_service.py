from hypothesis import given
from hypothesis import strategies as st

from app.modules.hello.service import greeting


# spec: HELLO-3
@given(st.text(max_size=80))
def test_a_greeting_is_one_clean_line_for_any_name(name: str) -> None:
    text = greeting(name)
    assert text.startswith("Hello, ") and text.endswith("!")
    assert text == text.strip() and "\n" not in text


# spec: HELLO-3
@given(st.text(min_size=1, max_size=80).filter(lambda s: bool(s.strip()) and s.isprintable()))
def test_a_greeting_holds_the_name_without_outer_spaces(name: str) -> None:
    assert greeting(name) == f"Hello, {name.strip()}!"


# spec: HELLO-3
def test_a_name_of_only_spaces_greets_the_world() -> None:
    assert greeting("   ") == "Hello, world!" == greeting(None)
