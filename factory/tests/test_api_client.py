"""factory/scripts/api_client.sh with stand-in generators: a failed run changes no file."""
import os
import subprocess
from pathlib import Path

import product_paths

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "factory" / "scripts" / "api_client.sh"

DESCRIPTION = product_paths.API_DESCRIPTION
TYPES = product_paths.API_CLIENT


def run(tmp_path, *, uv="echo new-description", pnpm=None, folder=None):
    """Runs the script in tmp_path. `uv` and `pnpm` are the bodies of the two stand-ins."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    # The stand-in for openapi-typescript: it copies its input to the file after `-o`.
    pnpm = pnpm or 'for last; do :; done; { echo "// types of"; cat "$6"; } > "$last"'
    # An empty machine has no python3 of its own, only the one uv brings. The stand-in makes
    # any use of it fail here as it fails there.
    no_python = 'echo "python3: not found" >&2; exit 127'
    for name, body in (("uv", uv), ("pnpm", pnpm), ("python3", no_python), ("python", no_python)):
        (bin_dir / name).write_text(f"#!/bin/sh\n{body}\n")
        (bin_dir / name).chmod(0o755)
    env = {**os.environ, "PATH": f"{bin_dir}:/usr/bin:/bin"}
    return subprocess.run(["/bin/sh", str(SCRIPT), *([str(folder)] if folder else [])],
                          cwd=tmp_path, env=env, capture_output=True, text=True, check=False)


def old_files(root):
    (root / "backend").mkdir(parents=True)
    (root / "frontend" / "lib" / "api").mkdir(parents=True)
    (root / DESCRIPTION).write_text("old-description\n")
    (root / TYPES).write_text("old-types\n")


def files(root):
    return sorted(str(p.relative_to(root)) for p in root.rglob("*")
                  if p.is_file() and "bin" not in p.relative_to(root).parts)


def test_a_good_run_writes_both_files_and_leaves_nothing_beside_them(tmp_path):
    old_files(tmp_path)
    done = run(tmp_path)
    assert done.returncode == 0, done.stderr
    assert (tmp_path / DESCRIPTION).read_text() == "new-description\n"
    assert (tmp_path / TYPES).read_text() == "// types of\nnew-description\n"
    assert files(tmp_path) == [DESCRIPTION, TYPES]


def test_a_backend_that_fails_leaves_both_old_files_as_they_were(tmp_path):
    old_files(tmp_path)
    done = run(tmp_path, uv="echo half-a-descr; echo boom >&2; exit 1")
    assert done.returncode != 0 and "boom" in done.stderr
    assert (tmp_path / DESCRIPTION).read_text() == "old-description\n"
    assert (tmp_path / TYPES).read_text() == "old-types\n"
    assert files(tmp_path) == [DESCRIPTION, TYPES]


def test_a_type_generator_that_fails_leaves_both_old_files_as_they_were(tmp_path):
    old_files(tmp_path)
    done = run(tmp_path, pnpm='for last; do :; done; echo half > "$last"; exit 1')
    assert done.returncode != 0
    assert (tmp_path / DESCRIPTION).read_text() == "old-description\n"
    assert (tmp_path / TYPES).read_text() == "old-types\n"
    assert files(tmp_path) == [DESCRIPTION, TYPES]


def test_with_a_folder_the_files_go_there_and_the_repository_is_not_touched(tmp_path):
    old_files(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    assert run(tmp_path, folder=out).returncode == 0
    assert (out / DESCRIPTION).read_text() == "new-description\n"
    assert (tmp_path / DESCRIPTION).read_text() == "old-description\n"
    assert files(out) == [DESCRIPTION, TYPES]


def test_the_type_generator_does_not_load_a_pnpmfile():
    (line,) = [line for line in SCRIPT.read_text().splitlines() if line.startswith("pnpm ")]
    assert line.startswith("pnpm --config.ignore-pnpmfile=true --dir frontend exec ")


def test_the_script_names_the_two_contract_files_of_product_paths():
    # The script is plain sh and must run where there is no python: it holds the two paths as
    # its own text. This test is what keeps them the same as the one list.
    text = SCRIPT.read_text()
    assert f'description_path="{product_paths.API_DESCRIPTION}"\n' in text
    assert f'types_path="{product_paths.API_CLIENT}"\n' in text
