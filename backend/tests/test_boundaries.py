"""The module rule and rules 5 and 6 of docs/guides/architecture-rules.md, read from the imports.

Every helper takes the folder `app` (the root) and gives back one text per breach: the file and
the line. An import is read with `ast`: `import a.b`, `from a import b`, and the relative forms.
"""

import ast
from collections.abc import Callable
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "src" / "app"
Check = Callable[[Path], list[str]]


def imports(path: Path, root: Path) -> list[tuple[int, list[str]]]:
    """Each import of a file: its line and the full dotted names it can reach."""
    parts = list(path.relative_to(root.parent).with_suffix("").parts)
    package = parts if path.name == "__init__.py" else parts[:-1]
    found: list[tuple[int, list[str]]] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found.append((node.lineno, [alias.name for alias in node.names]))
        elif isinstance(node, ast.ImportFrom):
            base = package[: len(package) - (node.level - 1)] if node.level else []
            name = ".".join([*base, *([node.module] if node.module else [])])
            # `from app.modules import one` also reaches the module `app.modules.one`.
            found.append((node.lineno, [name, *(f"{name}.{alias.name}" for alias in node.names)]))
    return found


def first(names: list[str], reaches: Callable[[str], object]) -> str | None:
    return next((name for name in names if reaches(name)), None)


def files(root: Path) -> list[Path]:
    return sorted(path for path in root.rglob("*.py") if "__pycache__" not in path.parts)


def module_of(path: Path, root: Path) -> str | None:
    """The module a file belongs to: the folder under modules/, but not the registry."""
    parts = path.relative_to(root).parts
    return parts[1] if len(parts) > 2 and parts[0] == "modules" else None


def target_module(name: str) -> str | None:
    """The module an import reaches: app.modules.<name>[...], but not the registry."""
    parts = name.split(".")
    if len(parts) > 2 and parts[:2] == ["app", "modules"] and parts[2] != "registry":
        return parts[2]
    return None


def breach(path: Path, root: Path, line: int, text: str) -> str:
    return f"{path.relative_to(root.parent)}:{line}: {text}"


def outside_problems(root: Path) -> list[str]:
    found: list[str] = []
    for path in files(root):
        if module_of(path, root) or path == root / "modules" / "registry.py":
            continue
        for line, names in imports(path, root):
            name = first(names, target_module)
            if name:
                found.append(breach(path, root, line, f"imports the module {name}"))
    return found


def other_module_problems(root: Path) -> list[str]:
    found: list[str] = []
    for path in files(root):
        own = module_of(path, root)
        if not own:
            continue
        for line, names in imports(path, root):
            name = first(names, lambda n, own=own: target_module(n) not in (None, own))
            if name:
                other = target_module(name)
                found.append(breach(path, root, line, f"module {own} imports module {other}"))
    return found


def is_route(name: str, own: str | None) -> bool:
    if name == "app.api" or name.startswith("app.api."):
        return True
    return own is not None and name == f"app.modules.{own}.routes"


def layer_problems(root: Path) -> list[str]:
    """Services and models import no route and no FastAPI (rule 6); a route is not imported."""
    found: list[str] = []
    for path in files(root):
        parts = path.relative_to(root).parts
        own = module_of(path, root)
        if own:
            low = path.name in ("service.py", "models.py")
        else:
            low = parts[0] in ("services", "models")
        if not low:
            continue
        for line, names in imports(path, root):
            route = first(names, lambda n, own=own: is_route(n, own))
            if route:
                found.append(breach(path, root, line, f"imports a route: {route}"))
            fast = first(names, lambda n: n == "fastapi" or n.startswith("fastapi."))
            if fast:
                found.append(breach(path, root, line, f"imports FastAPI: {fast}"))
    return found


# spec: PLAT-21
def test_nothing_outside_a_module_imports_it() -> None:
    assert outside_problems(SOURCE) == []


# spec: PLAT-21
def test_a_module_imports_no_other_module() -> None:
    assert other_module_problems(SOURCE) == []


# spec: PLAT-21
def test_services_and_models_import_no_route_and_no_fastapi() -> None:
    assert layer_problems(SOURCE) == []


def plant(root: Path, files_: dict[str, str]) -> Path:
    """A small tree: app/modules/{registry.py, one/, two/}, app/api, app/services."""
    base = root / "app"
    for name, text in files_.items():
        path = base / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return base


def test_a_planted_import_of_a_module_from_outside_is_named(tmp_path: Path) -> None:
    root = plant(
        tmp_path,
        {
            "modules/registry.py": "from app.modules.one import routes as one\n",
            "modules/one/routes.py": "",
            "api/a.py": "\nfrom app.modules.one.service import greeting\n",
            "api/b.py": "import app.modules.one\n",
            "api/c.py": "from app.modules import one\n",
            "main.py": "from . import modules\nfrom .modules.one import routes\n",
        },
    )
    assert outside_problems(root) == [
        "app/api/a.py:2: imports the module app.modules.one.service",
        "app/api/b.py:1: imports the module app.modules.one",
        "app/api/c.py:1: imports the module app.modules.one",
        "app/main.py:2: imports the module app.modules.one",
    ]


def test_a_planted_import_of_another_module_is_named(tmp_path: Path) -> None:
    root = plant(
        tmp_path,
        {
            "modules/one/service.py": "from app.modules.two.service import x\n",
            "modules/one/routes.py": "from ..two import models\n",
            "modules/one/models.py": "import app.modules.two.models\n",
            "modules/one/own.py": "from . import models\nfrom app.modules.one import routes\n",
            "modules/two/service.py": "\nfrom app.modules.registry import routers\n",
        },
    )
    assert other_module_problems(root) == [
        "app/modules/one/models.py:1: module one imports module two",
        "app/modules/one/routes.py:1: module one imports module two",
        "app/modules/one/service.py:1: module one imports module two",
    ]


def test_a_planted_service_that_imports_a_route_or_fastapi_is_named(tmp_path: Path) -> None:
    root = plant(
        tmp_path,
        {
            "api/a.py": "from app.services import x\n",
            "services/a.py": "from app.api.a import router\n",
            "services/b.py": "\nfrom fastapi import APIRouter\n",
            "models/a.py": "from ..api import a\n",
            "modules/one/routes.py": "from fastapi import APIRouter\nfrom . import service\n",
            "modules/one/service.py": "from . import routes\n",
            "modules/one/models.py": "import fastapi\nfrom app.modules.one.routes import router\n",
        },
    )
    assert layer_problems(root) == [
        "app/models/a.py:1: imports a route: app.api",
        "app/modules/one/models.py:1: imports FastAPI: fastapi",
        "app/modules/one/models.py:2: imports a route: app.modules.one.routes",
        "app/modules/one/service.py:1: imports a route: app.modules.one.routes",
        "app/services/a.py:1: imports a route: app.api.a",
        "app/services/b.py:2: imports FastAPI: fastapi",
    ]


# spec: PLAT-19
def test_set_cookie_only_in_core_cookies() -> None:
    allowed = SOURCE / "core" / "cookies.py"
    found = [
        str(path.relative_to(SOURCE))
        for path in SOURCE.rglob("*.py")
        if path != allowed
        and (
            ".set_cookie(" in path.read_text(encoding="utf-8")
            or ".delete_cookie(" in path.read_text(encoding="utf-8")
        )
    ]
    assert found == []
