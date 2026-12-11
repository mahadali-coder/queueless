"""Download one tool, check its SHA-256, and put it in ~/.local/bin."""
from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path


class FetchError(Exception):
    """The download failed or was not the file we expected."""


def fetch(url: str, sha256: str, name: str, member: str | None, bin_dir: Path) -> Path:
    with tempfile.TemporaryDirectory() as tmp:
        download = Path(tmp) / "download"
        with urllib.request.urlopen(url, timeout=120) as response, download.open("wb") as out:
            shutil.copyfileobj(response, out)
        found = hashlib.sha256(download.read_bytes()).hexdigest()
        if found != sha256.lower():
            raise FetchError(f"checksum of {url} is {found}, expected {sha256}. "
                             "Nothing was installed.")
        source = download
        if member:
            with tarfile.open(download) as tar:
                tar.extract(member, tmp, filter="data")
            source = Path(tmp) / member
        bin_dir.mkdir(parents=True, exist_ok=True)
        target = bin_dir / name
        shutil.copyfile(source, target)
        target.chmod(0o755)
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True)
    parser.add_argument("--name", required=True)
    parser.add_argument("--member", default=None, help="file to take out of a .tar.gz download")
    parser.add_argument("--sha256", default=os.environ.get("TOOL_CHECKSUM", ""))
    args = parser.parse_args(argv)
    if not args.sha256:
        print("no checksum given: set one for this tool in factory/tools.yaml", file=sys.stderr)
        return 2
    try:
        bin_dir = Path.home() / ".local" / "bin"
        target = fetch(args.url, args.sha256, args.name, args.member, bin_dir)
    except (FetchError, OSError, tarfile.TarError) as error:
        print(error, file=sys.stderr)
        return 2
    print(f"installed {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
