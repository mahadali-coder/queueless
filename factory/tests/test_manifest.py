import dataclasses
import json
import os
import re
import subprocess
import threading
from pathlib import Path

import pytest

import manifest as mf
import new_project as np
from gate_helpers import gate_brought_its_own_files

ROOT = Path(__file__).resolve().parents[2]
FILES_ANYONE_MAY_HOLD = ("backend/openapi.json", "frontend/lib/api/schema.d.ts", "CHANGELOG.md")


def write(path: Path, text: str = "") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


ALLOWED = ("backend/src/app/modules/demo", "backend/tests/modules/demo", "frontend/app/(demo)",
           "frontend/components/demo", "frontend/tests/modules/demo",
           "frontend/tests/e2e/demo.spec.ts")
REGISTRY = "backend/src/app/modules/registry.py"


def make_root(tmp_path: Path, name: str = "demo", body: str | None = None) -> Path:
    """A small tree with one module `demo`: its six places, a registry, and the files it names."""
    root = tmp_path / "root"
    write(root / REGISTRY,
          "from app.modules.demo import routes as demo\n\n        demo.router,\n")
    for place in ALLOWED:
        if place.endswith(".ts"):
            write(root / place)
        else:
            write(root / place / "x.txt")
    write(root / "backend/pyproject.toml", '[dependency-groups]\ndev = ["pytest"]\ndemo = ["x"]\n')
    write(root / "frontend/package.json", '{"dependencies": {"left-pad": "1"}}')
    write(root / ".env.example", "# a note\nDEMO_SETTING=\n")
    if body is None:
        paths = "\n".join(f"  - '{place}'" for place in ALLOWED)
        body = f"""name: demo
paths:
{paths}
registry:
  file: {REGISTRY}
  lines:
    - "from app.modules.demo import routes as demo"
    - "        demo.router,"
backend_dependency_group: demo
frontend_packages: [left-pad]
settings: [DEMO_SETTING]
"""
    write(root / f"examples/{name}/manifest.yaml", body)
    write(root / ".gitignore", "node_modules/\n")
    track(root)
    return root


def load(root: Path, name: str = "demo") -> mf.Manifest:
    return mf.load(root / f"examples/{name}/manifest.yaml", root)


def test_the_shipped_manifest_loads_and_has_no_problem():
    # A project started with `make new-project` ships none: the loop then has nothing to check.
    for shipped in mf.load_all(ROOT):
        assert shipped.folder == ROOT / "examples" / shipped.name
        assert mf.problems(shipped, ROOT) == []


def test_a_made_up_module_with_everything_present_has_no_problem(tmp_path):
    root = make_root(tmp_path)
    found = load(root)
    assert found.backend_dependency_group == "demo" and found.frontend_packages == ("left-pad",)
    assert mf.problems(found, root) == []
    assert [m.name for m in mf.load_all(root)] == ["demo"]


def test_what_is_missing_is_named(tmp_path):
    root = make_root(tmp_path)
    (root / ".env.example").write_text("OTHER=\n")
    (root / "frontend/package.json").write_text("{}")
    (root / "backend/pyproject.toml").write_text("[project]\n")
    registry = root / "backend/src/app/modules/registry.py"
    registry.write_text("from app.modules.demo import routes as demo\n")
    text = "\n".join(mf.problems(load(root), root))
    for part in ("demo", "left-pad", "DEMO_SETTING", "demo.router"):
        assert part in text


def test_a_registry_line_twice_is_a_problem(tmp_path):
    root = make_root(tmp_path)
    registry = root / "backend/src/app/modules/registry.py"
    registry.write_text("        demo.router,\n        demo.router,\n"
                        "from app.modules.demo import routes as demo\n")
    (problem,) = mf.problems(load(root), root)
    assert "        demo.router," in problem


def manifest_with(path: str, registry: str = "null") -> str:
    return (f"name: demo\npaths:\n  - {json.dumps(path)}\nregistry: {registry}\n"
            "backend_dependency_group: null\nfrontend_packages: []\nsettings: []\n")


REFUSED = [
    "../x", "/etc/passwd", "backend/../../x", "factory/scripts", ".github", ".",
    ".factory/config.env", ".git/config", "", "factory", "./factory/scripts", "backend/../.github",
    "backend", "frontend", "examples", "Makefile", ".gitignore", ".env.example", "AGENTS.md",
    "CHANGELOG.md", "docs", "backend/pyproject.toml", REGISTRY,
    "backend/src/app/modules", "backend/src/app/modules/other",
    "backend/src/app/modules/demo/routes.py", "Backend/src/app/modules/demo",
    "frontend/app/(demo)/..", "frontend/tests/e2e/other.spec.ts", "Factory/scripts", ".GIT",
    "backend/src/app/modules/demo\0x", "frontend/tests/demo", "frontend/tests/e2e",
    "frontend/tests/modules",
    "backend/src/app/modules/DEMO", "frontend/app/demo",
]


@pytest.mark.parametrize("path", REFUSED)
def test_a_path_that_is_not_one_of_the_six_places_is_refused_and_named(tmp_path, path):
    root = make_root(tmp_path, body=manifest_with(path))
    for place in ("factory/scripts", ".github", ".factory", ".git", "Factory/scripts", "docs",
                  "examples", "backend/src/app/modules/other", "frontend/app/demo"):
        (root / place).mkdir(parents=True, exist_ok=True)
    (root / "Makefile").write_text("")
    problems = mf.problems(load(root), root)
    shown = mf._clean(path).replace("\0", "\\x00")  # shown normalised, a NUL escaped
    assert problems and any(shown in p for p in problems)
    assert any("backend/src/app/modules/demo" in p for p in problems if shown in p), problems


@pytest.mark.parametrize("path", ALLOWED)
def test_each_of_the_six_places_is_allowed(tmp_path, path):
    root = make_root(tmp_path, body=manifest_with(path))
    assert mf.problems(load(root), root) == []


@pytest.mark.parametrize("path", ["./backend/src/app/modules/demo/",
                                  "backend//src/app/modules/demo", "frontend/tests/./modules/demo"])
def test_a_path_is_normalised_before_it_is_compared(tmp_path, path):
    root = make_root(tmp_path, body=manifest_with(path))
    assert mf.problems(load(root), root) == []


def test_a_link_at_an_allowed_place_that_points_elsewhere_is_refused(tmp_path):
    root = make_root(tmp_path, body=manifest_with("frontend/components/demo"))
    elsewhere = root / "frontend/lib"
    elsewhere.mkdir()
    (root / "frontend/components/demo").rename(tmp_path / "moved")
    (root / "frontend/components/demo").symlink_to(elsewhere)
    problems = mf.problems(load(root), root)
    assert problems and "frontend/components/demo" in problems[0]


def test_a_link_on_the_way_to_a_place_is_refused(tmp_path):
    root = make_root(tmp_path, body=manifest_with("frontend/tests/modules/demo"))
    real = tmp_path / "real-tests"
    (root / "frontend/tests/modules").rename(real)
    (root / "frontend/tests/modules").symlink_to(real)
    problems = mf.problems(load(root), root)
    assert problems and "frontend/tests/modules/demo" in problems[0]


def test_a_link_that_points_outside_the_tree_is_refused(tmp_path):
    root = make_root(tmp_path, body=manifest_with("frontend/components/demo"))
    outside = tmp_path / "outside"
    outside.mkdir()
    (root / "frontend/components/demo").rename(tmp_path / "moved")
    (root / "frontend/components/demo").symlink_to(outside)
    (problem,) = mf.problems(load(root), root)
    assert "frontend/components/demo" in problem


def test_a_registry_file_that_is_not_the_registry_is_refused(tmp_path):
    root = make_root(tmp_path, body=manifest_with(
        ALLOWED[0], "{file: backend/src/app/main.py, lines: ['x']}"))
    write(root / "backend/src/app/main.py", "x\n")
    problems = mf.problems(load(root), root)
    assert any("backend/src/app/main.py" in p and REGISTRY in p for p in problems)


def test_a_registry_file_that_is_a_link_is_refused(tmp_path):
    root = make_root(tmp_path)
    real = tmp_path / "real-registry.py"
    (root / REGISTRY).rename(real)
    (root / REGISTRY).symlink_to(real)
    assert any(REGISTRY in p for p in mf.problems(load(root), root))


def test_a_registry_file_that_is_a_folder_or_not_utf8_is_a_problem(tmp_path):
    root = make_root(tmp_path)
    (root / REGISTRY).unlink()
    (root / REGISTRY).mkdir()
    assert any(REGISTRY in p for p in mf.problems(load(root), root))
    (root / REGISTRY).rmdir()
    (root / REGISTRY).write_bytes(b"\xff\xfe\x00")
    assert any(REGISTRY in p for p in mf.problems(load(root), root))


def test_an_other_file_that_is_not_utf8_is_a_problem_not_a_traceback(tmp_path):
    root = make_root(tmp_path)
    (root / "backend/pyproject.toml").write_bytes(b"\xff\xfe")
    (root / "frontend/package.json").write_bytes(b"\xff\xfe")
    (root / ".env.example").write_bytes(b"\xff\xfe")
    assert len(mf.problems(load(root), root)) == 3


def test_the_same_path_twice_is_a_problem(tmp_path):
    body = manifest_with(ALLOWED[0]).replace(
        f"  - {json.dumps(ALLOWED[0])}\n",
        f"  - {json.dumps(ALLOWED[0])}\n  - {json.dumps(ALLOWED[0] + '/')}\n")
    root = make_root(tmp_path, body=body)
    (problem,) = mf.problems(load(root), root)
    assert "twice" in problem and ALLOWED[0] in problem


def test_a_place_that_does_not_exist_is_a_problem(tmp_path):
    root = make_root(tmp_path, body=manifest_with("frontend/tests/modules/demo"))
    (root / "frontend/tests/modules/demo/x.txt").unlink()
    (root / "frontend/tests/modules/demo").rmdir()
    (problem,) = mf.problems(load(root), root)
    assert "frontend/tests/modules/demo" in problem and "exist" in problem


GOOD = manifest_with(ALLOWED[0])


@pytest.mark.parametrize("body, words", [
    (GOOD + "surprise: 1\n", "surprise"),
    (GOOD.replace("settings: []\n", ""), "settings"),
    (GOOD.replace("frontend_packages: []", "frontend_packages: left-pad"), "frontend_packages"),
    (GOOD.replace("name: demo", "name: 5"), "name"),
    (GOOD.replace("name: demo", "name: Demo"), "name"),
    (GOOD.replace("name: demo", "name: my-mod"), "a-z"),
    (GOOD + "name: demo\n", "twice"),
    (GOOD.replace("registry: null", "paths: []\nregistry: null"), "twice"),
    (GOOD.replace("name: demo", "name: other"), "other"),
    (GOOD.replace("registry: null", "registry: {file: a.py}"), "registry"),
    (GOOD.replace("registry: null", "registry: {file: a.py, lines: [1], x: 2}"), "registry"),
    (GOOD.replace("settings: []", "settings: [1]"), "settings"),
    ("- a list\n", "mapping"),
    ("name: [unclosed\n", "manifest.yaml"),
])
def test_a_manifest_that_is_wrong_does_not_load(tmp_path, body, words):
    root = make_root(tmp_path, body=body)
    with pytest.raises(mf.ManifestError) as caught:
        load(root)
    assert words in str(caught.value)


def test_a_manifest_without_a_registry_loads_with_none(tmp_path):
    found = load(make_root(tmp_path, body=GOOD))
    assert found.registry_file is None and found.registry_lines == ()


def tracked_hits(word: str) -> list[str]:
    done = subprocess.run(["git", "-C", str(ROOT), "grep", "-il", word], capture_output=True,
                          text=True)
    assert done.returncode in (0, 1), done.stderr
    return done.stdout.splitlines()


def lines_elsewhere(found: mf.Manifest) -> tuple[str, ...]:
    """The shared files in which the manifest itself says the module has a line. A setting
    must start with the module's name, so `.env.example` holds the word whenever there is one."""
    files: tuple[str, ...] = ()
    if found.registry_file:
        files += (found.registry_file,)
    if found.backend_dependency_group:
        files += ("backend/pyproject.toml", "backend/uv.lock")
    if found.frontend_packages:
        files += ("frontend/package.json", "frontend/pnpm-lock.yaml")
    if found.settings:
        files += (".env.example",)
    return files


def test_a_shared_file_may_hold_the_word_only_when_the_manifest_names_a_line_in_it():
    # built here, not read from a shipped manifest: after `make new-project` there is none
    bare = mf.Manifest(name="x", folder=Path("examples/x"), paths=(), registry_file=None,
                       registry_lines=(), backend_dependency_group=None, frontend_packages=(),
                       settings=())
    assert lines_elsewhere(bare) == ()
    assert lines_elsewhere(dataclasses.replace(bare, backend_dependency_group="x")) == (
        "backend/pyproject.toml", "backend/uv.lock")
    assert lines_elsewhere(dataclasses.replace(bare, frontend_packages=("x",))) == (
        "frontend/package.json", "frontend/pnpm-lock.yaml")
    assert lines_elsewhere(dataclasses.replace(bare, settings=("X_Y",))) == (".env.example",)
    assert lines_elsewhere(dataclasses.replace(bare, registry_file="r.py")) == ("r.py",)


def test_the_word_of_a_module_is_only_in_its_own_files():
    for found in mf.load_all(ROOT):
        own = (*found.paths, f"examples/{found.name}/", np.spec_file(found.name),
               *FILES_ANYONE_MAY_HOLD, *lines_elsewhere(found))
        stray = [hit for hit in tracked_hits(found.name)
                 if not any(hit == o or hit.startswith(o.rstrip("/") + "/") for o in own)]
        assert stray == [], f"the word '{found.name}' stands outside the files of its module"


def test_every_key_of_a_manifest_is_named_in_the_guide():
    guide = (ROOT / "docs/guides/code-skeleton.md").read_text(encoding="utf-8")
    for key in (*mf.KEYS, *mf.REGISTRY_KEYS):
        assert f"`{key}`" in guide, key


def test_a_manifest_that_is_not_utf8_does_not_load(tmp_path):
    root = make_root(tmp_path)
    (root / "examples/demo/manifest.yaml").write_bytes(b"name: \xff\xfe\n")
    with pytest.raises(mf.ManifestError) as caught:
        load(root)
    assert "manifest.yaml" in str(caught.value)


def test_a_nul_in_a_manifest_does_not_end_in_a_traceback(tmp_path):
    root = make_root(tmp_path, body="name: demo\x00\n")
    with pytest.raises(mf.ManifestError):
        load(root)


def test_the_name_of_a_file_does_not_hold_the_word_of_a_module_either():
    for found in mf.load_all(ROOT):
        own = (*found.paths, f"examples/{found.name}/", np.spec_file(found.name),
               *FILES_ANYONE_MAY_HOLD)
        names = subprocess.run(["git", "-C", str(ROOT), "ls-files"], capture_output=True,
                               text=True, check=True).stdout.splitlines()
        stray = [n for n in names if found.name in n.lower()
                 and not any(n == o or n.startswith(o.rstrip("/") + "/") for o in own)]
        assert stray == [], stray


def test_a_gate_file_on_disk_is_this_change_s_own_only_when_the_gate_is_this_folder(monkeypatch):
    monkeypatch.delenv("FACTORY_GATE", raising=False)
    assert gate_brought_its_own_files(ROOT) is False        # run by hand, no gate at all
    monkeypatch.setenv("FACTORY_GATE", str(ROOT))
    assert gate_brought_its_own_files(ROOT) is False        # the gate is this repository
    monkeypatch.setenv("FACTORY_GATE", str(ROOT.parent / "gate"))
    assert gate_brought_its_own_files(ROOT) is True         # CI: the gate is main, beside it


def test_every_route_group_gets_the_import_rule_whatever_its_name():
    if gate_brought_its_own_files(ROOT):
        pytest.skip("frontend/eslint.config.mjs is a gate file: the gate put the copy of the "
                    "main branch in its place, so this change's copy is not on disk")
    config = (ROOT / "frontend/eslint.config.mjs").read_text(encoding="utf-8")
    assert "a-z][a-z0-9-]" not in config and "(.+)" in config


def test_a_manifest_holds_the_normalised_paths(tmp_path):
    body = manifest_with("./backend//src/app/modules/demo/")
    found = load(make_root(tmp_path, body=body))
    assert found.paths == ("backend/src/app/modules/demo",)


@pytest.mark.parametrize("name", ["e2e", "registry", "modules", "home", "dev"])
def test_a_name_taken_by_a_shared_folder_or_file_is_refused(tmp_path, name):
    root = make_root(tmp_path, name=name, body=GOOD.replace("name: demo", f"name: {name}"))
    with pytest.raises(mf.ManifestError) as caught:
        load(root, name)
    assert name in str(caught.value) and "shared" in str(caught.value)


def test_the_folder_of_all_browser_tests_is_refused_as_a_place(tmp_path):
    root = make_root(tmp_path, name="e2e",
                     body=manifest_with("frontend/tests/e2e").replace("name: demo", "name: e2e"))
    with pytest.raises(mf.ManifestError):
        load(root, "e2e")
    root = make_root(tmp_path / "b", body=manifest_with("frontend/tests/e2e"))
    assert mf.problems(load(root), root)


def with_lines(*lines: str) -> str:
    items = "".join(f"    - {json.dumps(line)}\n" for line in lines)
    return GOOD.replace("registry: null", f"registry:\n  file: {REGISTRY}\n  lines:\n{items}"
                        if lines else f"registry:\n  file: {REGISTRY}\n  lines: []")


OWN = ("from app.modules.demo import routes as demo", "        demo.router,")


@pytest.mark.parametrize("lines", [
    (),
    OWN[:1],
    OWN[1:],
    (*OWN, "from fastapi import APIRouter"),
    (OWN[0], "    return ["),
    (OWN[0], "        other.router,"),
    ("from app.modules.other import routes as other", "        other.router,"),
    (OWN[0], OWN[0]),
    (OWN[0], " " * 4 + "demo.router,"),
])
def test_registry_lines_must_be_exactly_the_two_lines_of_the_module(tmp_path, lines):
    root = make_root(tmp_path, body=with_lines(*lines))
    registry = root / REGISTRY
    registry.write_text("\n".join([*OWN, "from fastapi import APIRouter", "    return [",
                                    "        other.router,", "from app.modules.other import "
                                    "routes as other", ""]), encoding="utf-8")
    problems = mf.problems(load(root), root)
    assert problems and any("registry" in p for p in problems)


def test_the_two_registry_lines_of_the_module_are_accepted(tmp_path):
    root = make_root(tmp_path, body=with_lines(*OWN))
    assert mf.problems(load(root), root) == []


def test_a_module_without_a_registry_entry_is_not_asked_for_lines(tmp_path):
    root = make_root(tmp_path, body=GOOD)
    assert mf.problems(load(root), root) == []


def changed(body_key: str, value: str) -> str:
    return make_default_body().replace(body_key, value)


def make_default_body() -> str:
    return "\n".join([
        "name: demo", "paths:", *(f"  - '{p}'" for p in ALLOWED), "registry: null",
        "backend_dependency_group: demo", "frontend_packages: [left-pad]",
        "settings: [DEMO_SETTING]", ""])


@pytest.mark.parametrize("group", ["dev", "extra"])
def test_a_dependency_group_that_is_not_the_name_of_the_module_is_refused(tmp_path, group):
    root = make_root(tmp_path, body=changed("backend_dependency_group: demo",
                                            f"backend_dependency_group: {group}"))
    (root / "backend/pyproject.toml").write_text(f'[dependency-groups]\n{group} = ["x"]\n')
    (problem,) = mf.problems(load(root), root)
    assert group in problem and "demo" in problem


@pytest.mark.parametrize("setting", ["API_URL", "APP_ENV", "DEMOS_X", "DEMO"])
def test_a_setting_without_the_prefix_of_the_module_is_refused(tmp_path, setting):
    root = make_root(tmp_path, body=changed("settings: [DEMO_SETTING]", f"settings: [{setting}]"))
    (root / ".env.example").write_text(f"{setting}=\n")
    (problem,) = mf.problems(load(root), root)
    assert setting in problem and "DEMO_" in problem


def track(root: Path) -> None:
    """Make the tree a git repository with every file added: the package check reads git."""
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)


@pytest.mark.parametrize("package", ["next", "react"])
def test_a_package_that_a_shared_file_uses_is_refused_and_the_file_is_named(tmp_path, package):
    root = make_root(tmp_path, body=changed("frontend_packages: [left-pad]",
                                            f"frontend_packages: [{package}]"))
    (root / "frontend/package.json").write_text(f'{{"dependencies": {{"{package}": "1"}}}}')
    write(root / "frontend/lib/shared.ts", f'import x from "{package}";\n')
    track(root)
    (problem,) = mf.problems(load(root), root)
    assert package in problem and "frontend/lib/shared.ts" in problem


@pytest.mark.parametrize("text", ["import x from 'left-pad/sub';", 'import "left-pad/sub";',
                                  "require('left-pad')"])
def test_every_quoted_form_of_a_package_name_counts(tmp_path, text):
    root = make_root(tmp_path)
    write(root / "frontend/lib/shared.ts", text)
    track(root)
    (problem,) = mf.problems(load(root), root)
    assert "left-pad" in problem and "frontend/lib/shared.ts" in problem


def test_a_package_used_only_by_the_module_and_the_lock_file_passes(tmp_path):
    root = make_root(tmp_path)
    write(root / "frontend/components/demo/a.ts", 'import x from "left-pad";')
    write(root / "frontend/pnpm-lock.yaml", '"left-pad": 1')
    write(root / "frontend/lib/other.ts", "const leftpad = 'left-padded';")
    write(root / "frontend/node_modules/left-pad/index.js", '"left-pad"')
    track(root)
    assert mf.problems(load(root), root) == []


def test_an_unhashable_yaml_key_is_a_manifest_error_not_a_traceback(tmp_path):
    root = make_root(tmp_path, body="? [a]\n: 1\n")
    with pytest.raises(mf.ManifestError):
        load(root)


def small_root(tmp_path: Path, name: str, setting: str) -> Path:
    """A module `name` with its six places, no registry, group or package, and one setting."""
    root = tmp_path / "small"
    places = [p.format(name=name) for p in mf.ALLOWED_PLACES]
    for place in places:
        write(root / place / "x.txt") if not place.endswith(".ts") else write(root / place)
    write(root / ".env.example", f"{setting}=\n")
    paths = "\n".join(f"  - '{place}'" for place in places)
    write(root / f"examples/{name}/manifest.yaml",
          f"name: {name}\npaths:\n{paths}\nregistry: null\nbackend_dependency_group: null\n"
          f"frontend_packages: []\nsettings: [{setting}]\n")
    write(root / f"examples/{name}/README.md", f"It reads {setting}.\n")
    return root


@pytest.mark.parametrize("name, setting", [("app", "APP_ENV"), ("api", "API_URL"),
                                           ("demo", "DEMO_SETTING")])
def test_a_setting_that_a_shared_file_names_is_refused_and_the_file_is_named(
        tmp_path, name, setting):
    root = small_root(tmp_path, name, setting)
    write(root / "backend/src/app/core/settings.py", f'x = env.get("{setting}")\n')
    track(root)
    (problem,) = mf.problems(load(root, name), root)
    assert setting in problem and "backend/src/app/core/settings.py" in problem


def test_a_setting_inside_a_longer_name_is_not_found(tmp_path):
    root = small_root(tmp_path, "api", "API_URL")
    write(root / "backend/a.py", "MY_API_URL_2 = 1\nAPI_URLS = 2\n")
    track(root)
    assert mf.problems(load(root, "api"), root) == []


def test_a_setting_only_the_module_and_the_example_file_name_passes(tmp_path):
    root = small_root(tmp_path, "api", "API_URL")
    write(root / "frontend/components/api/a.ts", "process.env.API_URL")
    write(root / "backend/src/app/modules/api/a.py", "API_URL")
    track(root)
    assert mf.problems(load(root, "api"), root) == []


def test_the_reserved_names_of_the_guide_are_those_of_the_code():
    guide = (ROOT / "docs/guides/code-skeleton.md").read_text(encoding="utf-8")
    (line,) = [row for row in guide.splitlines() if row.startswith("Reserved names:")]
    assert set(re.findall(r"`(\w+)`", line)) == set(mf.RESERVED_NAMES)


# final fix wave: file names and files that are not plain

def odd_name(folder: Path, text: str) -> str:
    """A file whose name is not UTF-8 (the byte 0xff), or a skip where the disk refuses it."""
    folder.mkdir(parents=True, exist_ok=True)
    name = os.fsencode(folder) + b"/odd\xff.ts"
    try:
        with open(name, "wb") as file:
            file.write(text.encode())
    except OSError:
        pytest.skip("this disk does not take a file name that is not UTF-8")
    return os.fsdecode(name)


def test_a_tracked_file_whose_name_is_not_utf8_does_not_stop_the_check(tmp_path, capsys):
    root = make_root(tmp_path)
    odd_name(root / "frontend/lib", 'import x from "left-pad";\n')
    track(root)
    (problem,) = mf.problems(load(root), root)
    assert "left-pad" in problem and "odd" in problem
    problem.encode("utf-8")                     # it can be printed
    assert mf.main(["check", "--root", str(root)]) == 2
    assert "odd" in capsys.readouterr().out


def test_a_setting_is_looked_for_past_a_file_whose_name_is_not_utf8(tmp_path):
    root = small_root(tmp_path, "api", "API_URL")
    odd_name(root, "nothing here\n")
    write(root / "zz.py", "API_URL\n")
    track(root)
    (problem,) = mf.problems(load(root, "api"), root)
    assert "zz.py" in problem


def problems_within(seconds: float, manifest: mf.Manifest, root: Path, pipe: Path) -> list[str]:
    """`problems` in a thread, so a read that waits for ever fails the test instead of hanging
    it. If the thread is still waiting after the time, the pipe is opened for writing: that
    ends the read, and the thread ends too."""
    found: list[list[str]] = []
    thread = threading.Thread(target=lambda: found.append(mf.problems(manifest, root)),
                              daemon=True)
    thread.start()
    thread.join(seconds)
    waited = thread.is_alive()
    if waited:
        os.close(os.open(pipe, os.O_WRONLY | os.O_NONBLOCK))
        thread.join(seconds)
    assert not waited, "the check read a pipe and waited"
    return found[0]


def test_a_tracked_link_to_a_pipe_is_not_read(tmp_path):
    root = small_root(tmp_path, "api", "API_URL")
    pipe = tmp_path / "pipe"
    os.mkfifo(pipe)
    (root / "a-link").symlink_to(pipe)
    write(root / "zz.py", "API_URL\n")
    track(root)
    (problem,) = problems_within(10, load(root, "api"), root, pipe)
    assert "zz.py" in problem


def test_a_tracked_link_to_a_file_outside_the_repository_is_not_read(tmp_path):
    root = small_root(tmp_path, "api", "API_URL")
    write(tmp_path / "outside.txt", "API_URL\n")
    (root / "a-link").symlink_to(tmp_path / "outside.txt")
    (root / "frontend").mkdir(exist_ok=True)
    (root / "frontend/zero").symlink_to("/dev/zero")
    track(root)
    assert mf.problems(load(root, "api"), root) == []


def test_the_steps_to_remove_a_shipped_module_by_hand_name_everything_of_its_manifest():
    # Deleting the paths and keeping `examples/<name>/` leaves a manifest that lists paths
    # that are gone: the steps must name the folder too.
    for shipped in mf.load_all(ROOT):
        readme = (shipped.folder / "README.md").read_text(encoding="utf-8")
        part = readme.split("## Remove it by hand", 1)[1].split("\n## ", 1)[0]
        steps = "\n".join(re.findall(r"^\d+\. .*$", part, re.MULTILINE))
        for path in (*shipped.paths, f"examples/{shipped.name}"):
            assert f"`{path}" in steps, path
        for line in shipped.registry_lines:
            assert f"`{line.strip()}`" in steps, line
        for words in (mf.REGISTRY_FILE, "make api-client", "Unreleased", "CHANGELOG.md",
                      "make check"):
            assert words in steps, words
