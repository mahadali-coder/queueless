"""The manifest of a module: the list of everything that belongs to it.

Each example module has `examples/<name>/manifest.yaml`. It names the module's paths, its lines
in the registry, and what it added to the backend dependencies, the frontend packages and
`.env.example`. The manifest is the only list: the command that removes a module reads it.

  manifest.py check   reads every manifest and prints each problem; exit 2 if there is one

`load` reads one file and refuses a file of the wrong shape. `problems` checks the manifest
against a tree: it never changes anything.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import stat
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

import yaml

# A module name is a Python package and a folder, so it is a Python name: no "-".
NAME = re.compile(r"[a-z][a-z0-9_]*")
KEYS = ("name", "paths", "registry", "backend_dependency_group", "frontend_packages", "settings")
REGISTRY_KEYS = ("file", "lines")
# A module may never list these: removing them would break the project itself.
PROTECTED = ("factory", ".github", ".factory", ".git")
# The only places a module may own, with the manifest's own name in place of {name}. They are
# compared as exact text, case and all, so the check does not depend on the disk.
ALLOWED_PLACES = (
    "backend/src/app/modules/{name}",
    "backend/tests/modules/{name}",
    "frontend/app/({name})",
    "frontend/components/{name}",
    "frontend/tests/modules/{name}",
    "frontend/tests/e2e/{name}.spec.ts",
)
REGISTRY_FILE = "backend/src/app/modules/registry.py"
# Names that are a shared folder or file: with one of them, an allowed place would be the shared
# folder itself (`frontend/tests/e2e/<name>.spec.ts` is a file, but `e2e` is a folder name).
# `home` is the browser test of the shared home page (`frontend/tests/e2e/home.spec.ts`), and
# `dev` is the shared dependency group.
RESERVED_NAMES = ("e2e", "registry", "modules", "home", "dev")


class _NoDuplicateKeys(yaml.SafeLoader):
    """A YAML loader that refuses a key given twice in one mapping."""


def _mapping(loader: yaml.SafeLoader, node: yaml.MappingNode, deep: bool = False):
    seen = set()
    for key_node, _ in node.value:
        key = loader.construct_object(key_node, deep=True)
        try:
            hash(key)
        except TypeError:
            raise yaml.YAMLError("a key must be text, not a list or a mapping") from None
        if key in seen:
            raise yaml.YAMLError(f"the key '{key}' is given twice")
        seen.add(key)
    return yaml.SafeLoader.construct_mapping(loader, node, deep)


_NoDuplicateKeys.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _mapping)


class ManifestError(Exception):
    """The manifest file does not have the shape described above."""


@dataclass(frozen=True)
class Manifest:
    name: str
    folder: Path
    paths: tuple[str, ...]
    registry_file: str | None
    registry_lines: tuple[str, ...]
    backend_dependency_group: str | None
    frontend_packages: tuple[str, ...]
    settings: tuple[str, ...]


def _strings(file: Path, key: str, value: object) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ManifestError(f"{file}: '{key}' must be a list of text.")
    return tuple(value)


def load(file: Path, root: Path) -> Manifest:
    """Read one manifest. `root` is not used to read; the name must match the folder's."""
    try:
        text = file.read_text(encoding="utf-8")
        data = yaml.load(text, Loader=_NoDuplicateKeys)  # noqa: S506
    except (OSError, ValueError, yaml.YAMLError) as error:
        raise ManifestError(f"{file}: cannot be read as YAML ({error}).") from None
    if not isinstance(data, dict):
        raise ManifestError(f"{file}: must be a mapping of keys.")
    for key in data:
        if key not in KEYS:
            raise ManifestError(f"{file}: the key '{key}' is not known.")
    for key in KEYS:
        if key not in data:
            raise ManifestError(f"{file}: the key '{key}' is missing.")
    name = data["name"]
    if not isinstance(name, str) or not NAME.fullmatch(name):
        raise ManifestError(f"{file}: 'name' must be text like 'my_module': the letters a-z, "
                            "digits and _, starting with a letter.")
    if name in RESERVED_NAMES:
        raise ManifestError(f"{file}: the name '{name}' is taken by a shared folder or file "
                            f"({', '.join(RESERVED_NAMES)} are not allowed as names).")
    if name != file.parent.name:
        raise ManifestError(f"{file}: 'name' is '{name}' but its folder is "
                            f"'{file.parent.name}'.")
    registry = data["registry"]
    registry_file: str | None = None
    registry_lines: tuple[str, ...] = ()
    if registry is not None:
        if not isinstance(registry, dict) or set(registry) != set(REGISTRY_KEYS):
            raise ManifestError(f"{file}: 'registry' must be null or hold 'file' and 'lines'.")
        if not isinstance(registry["file"], str):
            raise ManifestError(f"{file}: 'registry.file' must be text.")
        registry_file = registry["file"]
        registry_lines = _strings(file, "registry.lines", registry["lines"])
    group = data["backend_dependency_group"]
    if group is not None and not isinstance(group, str):
        raise ManifestError(f"{file}: 'backend_dependency_group' must be text or null.")
    return Manifest(
        name=name,
        folder=file.parent,
        paths=tuple(_clean(path) for path in _strings(file, "paths", data["paths"])),
        registry_file=registry_file,
        registry_lines=registry_lines,
        backend_dependency_group=group,
        frontend_packages=_strings(file, "frontend_packages", data["frontend_packages"]),
        settings=_strings(file, "settings", data["settings"]),
    )


def load_all(root: Path) -> list[Manifest]:
    """Every `examples/*/manifest.yaml`, sorted by name."""
    found = [load(file, root) for file in sorted((root / "examples").glob("*/manifest.yaml"))]
    return sorted(found, key=lambda manifest: manifest.name)


def _clean(path: str) -> str:
    """The path without `./`, doubled and trailing slashes. `..` stays, so it is refused.

    A leading `/` stays too (the path is absolute), and a path that is only `./` is `.`.
    `Manifest.paths` holds this text: whoever deletes a module's paths deletes these.
    """
    kept = "/".join(part for part in path.split("/") if part not in ("", "."))
    if path.startswith("/"):
        return "/" + kept
    return kept or ("." if path.strip() else "")


def _allowed(name: str) -> str:
    return ", ".join(place.format(name=name) for place in ALLOWED_PLACES)


def _resolves_to_itself(clean: str, root: Path) -> bool:
    """False if a link on the way (or the path itself) leads anywhere else."""
    try:
        return (root / clean).resolve() == root.resolve() / clean
    except (OSError, ValueError, RuntimeError):
        return False


def _path_problem(path: str, root: Path, name: str) -> str | None:
    """Why a path may not be removed with its module, or None."""
    if not path.strip():
        return "a path is empty"
    if "\0" in path:
        return f"path {path!r} holds a NUL character"
    if path.startswith("/") or Path(path).is_absolute():
        return f"path '{path}' is absolute"
    clean = _clean(path)
    if ".." in clean.split("/"):
        return f"path '{path}' holds '..'"
    first = clean.split("/")[0].lower()
    if clean == ".":
        return f"path '{path}' is the top folder itself"
    if first in PROTECTED:
        return f"path '{path}' is under {first}/, which a module may not own"
    if clean not in [place.format(name=name) for place in ALLOWED_PLACES]:
        return f"path '{path}' is not a place of module {name}"
    if not _resolves_to_itself(clean, root):
        return f"path '{path}' is, or is reached by, a link; links are not allowed"
    if not os.path.lexists(root / clean):
        return f"path '{path}' does not exist"
    return None


def _tracked(root: Path, folder: str = ".") -> list[str] | None:
    """The tracked files under a folder, from `git ls-files` (so never node_modules)."""
    done = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "--", folder],
                          capture_output=True, check=False)
    if done.returncode != 0:
        return None
    # A file name is bytes and need not be UTF-8. `surrogateescape` keeps such a name, and
    # Python finds the file with it.
    names = done.stdout.decode("utf-8", errors="surrogateescape")
    return [name for name in names.split("\0") if name]


def _shown(name: str) -> str:
    """The name as it can be printed: as it is, or quoted when it is not UTF-8."""
    try:
        name.encode("utf-8")
    except UnicodeEncodeError:
        return repr(name)
    return name


def _outside_the_module(manifest: Manifest, names: list[str]) -> list[str]:
    """The files that are not the module's: not under its paths or its `examples/<name>/`."""
    own = (*manifest.paths, f"examples/{manifest.name}")
    return [n for n in names if not any(n == o or n.startswith(o + "/") for o in own)]


def _first_user(files: list[str], root: Path, pattern: re.Pattern[str]) -> str | None:
    """The first of the files that holds the pattern. Only a plain file is read: a link may
    lead to a pipe, to a device or out of the repository."""
    for name in files:
        try:
            if not stat.S_ISREG(os.lstat(root / name).st_mode):
                continue
            text = (root / name).read_text(encoding="utf-8")
        except (OSError, ValueError):
            continue
        if pattern.search(text):
            return _shown(name)
    return None


def _shared_package_problems(manifest: Manifest, root: Path) -> list[str]:
    """A package is the module's only if no tracked file outside the module's paths names it."""
    names = _tracked(root, "frontend")
    if names is None:
        return ["frontend packages cannot be checked: git ls-files failed"]
    skip = ("frontend/package.json", "frontend/pnpm-lock.yaml")
    files = [n for n in _outside_the_module(manifest, names) if n not in skip]
    found: list[str] = []
    for package in manifest.frontend_packages:
        user = _first_user(files, root, re.compile("[\"']" + re.escape(package) + "(?:/|[\"'])"))
        if user:
            found.append(f"package '{package}' is used by {user}, which is not a file of the "
                         "module; it would be removed with the module")
    return found


def _shared_setting_problems(manifest: Manifest, root: Path) -> list[str]:
    """A setting is the module's only if no other tracked file names it as a whole word."""
    names = _tracked(root)
    if names is None:
        return ["settings cannot be checked: git ls-files failed"]
    files = [n for n in _outside_the_module(manifest, names) if n != ".env.example"]
    found: list[str] = []
    for setting in manifest.settings:
        user = _first_user(files, root,
                           re.compile(r"(?<![A-Za-z0-9_])" + re.escape(setting)
                                      + r"(?![A-Za-z0-9_])"))
        if user:
            found.append(f"setting '{setting}' is used by {user}, which is not a file of the "
                         "module; it would be removed with the module")
    return found


def problems(manifest: Manifest, root: Path) -> list[str]:
    """One line for each thing the manifest names that is wrong or not there.

    Paths are compared after normalising (`./x`, `x/` and `x//y` are accepted as `x`), and
    `Manifest.paths` holds the normalised text. Whoever deletes the paths of a module must delete
    those, never the raw text of the file.
    """
    found: list[str] = []
    seen: set[str] = set()
    for path in manifest.paths:
        key = _clean(path)
        if key in seen:
            found.append(f"path '{path}' is listed twice")
            continue
        seen.add(key)
        problem = _path_problem(path, root, manifest.name)
        if problem:
            found.append(f"{problem}; the allowed paths are: {_allowed(manifest.name)}")
    if manifest.registry_file is not None:
        clean = _clean(manifest.registry_file)
        if clean != REGISTRY_FILE:
            found.append(f"registry file '{manifest.registry_file}' must be exactly "
                         f"{REGISTRY_FILE}")
        elif not _resolves_to_itself(clean, root):
            found.append(f"registry file '{manifest.registry_file}' is, or is reached by, a link")
        else:
            try:
                lines = (root / clean).read_text(encoding="utf-8").splitlines()
            except (OSError, ValueError) as error:
                found.append(f"registry file '{clean}' cannot be read ({type(error).__name__})")
            else:
                for line in manifest.registry_lines:
                    count = lines.count(line)
                    if count != 1:
                        found.append(f"registry line '{line}' is {count} times in "
                                     f"{clean}, not once")
        mine = (f"from app.modules.{manifest.name} import routes as {manifest.name}",
                f"        {manifest.name}.router,")
        if len(manifest.registry_lines) != 2 or set(manifest.registry_lines) != set(mine):
            found.append(f"registry lines must be exactly these two lines, each once: "
                         f"{mine[0]!r} and {mine[1]!r}; found {list(manifest.registry_lines)!r}")
    if manifest.backend_dependency_group is not None:
        groups: dict[str, object] = {}
        try:
            groups = tomllib.loads((root / "backend/pyproject.toml").read_text(encoding="utf-8")
                                   ).get("dependency-groups", {})
        except (OSError, ValueError):
            pass
        if manifest.backend_dependency_group != manifest.name:
            found.append(f"dependency group '{manifest.backend_dependency_group}' is not the "
                         f"name of the module ('{manifest.name}'); a shared group would be "
                         "removed with the module")
        elif manifest.backend_dependency_group not in groups:
            found.append(f"dependency group '{manifest.backend_dependency_group}' is not in "
                         "backend/pyproject.toml")
    if manifest.frontend_packages:
        names: set[str] = set()
        try:
            package = json.loads((root / "frontend/package.json").read_text(encoding="utf-8"))
            for section in ("dependencies", "devDependencies"):
                names |= set(package.get(section, {}))
        except (OSError, ValueError):
            pass
        found += [f"package '{name}' is not in frontend/package.json"
                  for name in manifest.frontend_packages if name not in names]
        found += _shared_package_problems(manifest, root)
    if manifest.settings:
        try:
            text = (root / ".env.example").read_text(encoding="utf-8").splitlines()
        except (OSError, ValueError):
            text = []
        have = {line.split("=", 1)[0].strip() for line in text if "=" in line
                and not line.lstrip().startswith("#")}
        prefix = manifest.name.upper() + "_"
        found += [f"setting '{name}' does not start with '{prefix}'; a setting without the "
                  "prefix of the module would be removed with it"
                  for name in manifest.settings if not name.startswith(prefix)]
        found += [f"setting '{name}' is not in .env.example"
                  for name in manifest.settings if name not in have]
        found += _shared_setting_problems(manifest, root)
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["check"])
    parser.add_argument("--root", type=Path, default=Path.cwd())
    args = parser.parse_args(argv)
    try:
        manifests = load_all(args.root)
    except ManifestError as error:
        print(error)
        return 2
    bad = 0
    for manifest in manifests:
        for line in problems(manifest, args.root):
            print(f"{manifest.name}: {line}")
            bad += 1
    return 2 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
