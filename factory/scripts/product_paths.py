"""Which paths are the product. The one place that says it.

The changelog rule, the coverage rule and the file length rule read this file. The API
contract script holds its two paths as its own text (it is plain sh); a test keeps them
equal to the two here. Two questions:
  is_product(path)        the code that the tests must cover (coverage rule, file length)
  needs_changelog(path)   a change that needs a changelog entry (a new file in changelog.d/,
                          or a new line under `Unreleased` in CHANGELOG.md)
The backend's product code is everything under `backend/src/`. The frontend's is every source
file under `frontend/` except tests, installed or built folders, six settings files at the top
of `frontend/` (SETTINGS_FILES, by name) and the generated client. The production kit's is every
source file under `deploy/` except its tests (`deploy/tests/`). The changelog rule is wider:
any file under a folder of the frontend, and any file of `deploy/` outside its tests, whatever
its ending. The file length rule reads only the backend and the frontend (file_length.py).
"""
from __future__ import annotations

import glob

SOURCE_KINDS = (".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".mts", ".cts", ".cjs")
GENERATED = ("frontend/lib/api/schema.d.ts",)
API_DESCRIPTION = "backend/openapi.json"
API_CLIENT = "frontend/lib/api/schema.d.ts"

BACKEND = "backend/src/"
FRONTEND = "frontend/"
DEPLOY = "deploy/"
DEPLOY_TESTS = "deploy/tests/"
# Folders of the frontend that are not the product, and the settings files at its top. The
# settings files are these six, by name. An ending such as `.config.ts` is not enough: a new
# file `billing.config.ts` would then be judged by no rule.
NOT_FRONTEND_FOLDERS = ("tests", "node_modules", ".next", "coverage", "test-results",
                        "playwright-report")
SETTINGS_FILES = ("next.config.ts", "vitest.config.ts", "playwright.config.ts",
                  "eslint.config.mjs", "vitest.setup.ts", "next-env.d.ts")


def is_product(path: str) -> bool:
    """True for a path (from the top of the repository, with `/`) that is product code."""
    if path.startswith(BACKEND):
        return True
    if path.startswith(DEPLOY):
        return not path.startswith(DEPLOY_TESTS) and path.lower().endswith(SOURCE_KINDS)
    if (not path.startswith(FRONTEND) or not path.lower().endswith(SOURCE_KINDS)
            or path in GENERATED):
        return False
    inside = path[len(FRONTEND):]
    first, slash, _ = inside.partition("/")
    if slash:
        return first not in NOT_FRONTEND_FOLDERS
    return inside not in SETTINGS_FILES


def needs_changelog(path: str) -> bool:
    """True for a path whose change needs a changelog entry: a new entry file in `changelog.d/`
    (or a new line under `Unreleased` in CHANGELOG.md).

    Judged by folder, whatever the ending: a `.css`, `.json` or `.svg` file of the frontend's
    folders counts. The files at the top of `frontend/` count when they are source files.
    """
    if path.startswith(BACKEND):
        return True
    if path.startswith(DEPLOY):
        return not path.startswith(DEPLOY_TESTS)
    if not path.startswith(FRONTEND) or path in GENERATED:
        return False
    first, slash, _ = path[len(FRONTEND):].partition("/")
    if slash:
        return first not in NOT_FRONTEND_FOLDERS
    return is_product(path)


# The same rule for diff-cover. It reads --include as a glob of the files on disk (`**` also
# matches no folder), and --exclude with fnmatch on the base name or on the absolute path.
# So an exclusion has two forms: from the top, and after a `/`. The settings files are named
# one by one, as in is_product; a test compares every file of the frontend with is_product.
COVER_INCLUDE = (BACKEND + "**",
                 *(f"{top}{deep}*{kind}" for top in (FRONTEND, DEPLOY) for kind in SOURCE_KINDS
                   for deep in ("", "**/")))
_NOT_COVERED = (*(f"{FRONTEND}{name}/*" for name in NOT_FRONTEND_FOLDERS),
                *(FRONTEND + name for name in SETTINGS_FILES), *GENERATED, DEPLOY_TESTS + "*")
# From the top of the repository, for a test that compares them with is_product.
COVER_EXCLUDE = _NOT_COVERED


def cover_exclude(root: str) -> tuple[str, ...]:
    """The exclusions as given to diff-cover: each starts with the real root of the change.

    fnmatch lets `*` match `/`, so a pattern like `*/frontend/tests/*` would also hide
    `backend/src/app/frontend/tests/x.py`. A pattern that starts with the root cannot.
    """
    top = glob.escape(root.rstrip("/"))
    return tuple(f"{top}/{pattern}" for pattern in _NOT_COVERED)

