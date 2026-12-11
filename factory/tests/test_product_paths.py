"""factory/scripts/product_paths.py: which paths are the product, in one place."""
import re
import subprocess
from fnmatch import fnmatch
from pathlib import Path

import pytest

import product_paths as pp

ROOT = Path(__file__).resolve().parents[2]

PRODUCT = ["backend/src/app/main.py", "backend/src/other/x.py", "frontend/app/page.tsx",
           "frontend/components/a/B.tsx", "frontend/lib/health.ts", "frontend/hooks/useX.ts",
           "frontend/proxy.ts", "frontend/app/(greet)/greet/page.tsx", "frontend/lib/x.mts",
           "deploy/deploy.py", "deploy/tools/x.py"]
NOT_PRODUCT = ["backend/tests/test_x.py", "backend/pyproject.toml", "frontend/tests/x.test.ts",
               "frontend/tests/e2e/home.spec.ts", "frontend/next.config.ts",
               "frontend/vitest.config.ts", "frontend/eslint.config.mjs",
               "frontend/playwright.config.ts", "frontend/vitest.setup.ts",
               "frontend/next-env.d.ts", "frontend/lib/api/schema.d.ts",
               "frontend/node_modules/a/b.js", "frontend/.next/x.js", "frontend/coverage/x.js",
               "factory/scripts/check.py", "docs/guides/the-gate.md", "frontend/app/globals.css",
               "deploy/tests/test_x.py", "deploy/tests/conftest.py", "deploy/compose.yaml",
               "deploy/README.md"]


@pytest.mark.parametrize("path", PRODUCT)
def test_a_product_path_is_product(path):
    assert pp.is_product(path)


@pytest.mark.parametrize("path", NOT_PRODUCT)
def test_other_paths_are_not_product(path):
    assert not pp.is_product(path)


def covered(path):
    """What diff-cover would do with the path, if it matched with fnmatch."""
    return (any(fnmatch(path, pattern) for pattern in pp.COVER_INCLUDE)
            and not any(fnmatch(path, pattern) for pattern in pp.COVER_EXCLUDE))


@pytest.mark.parametrize("path", PRODUCT + NOT_PRODUCT)
def test_the_cover_patterns_agree_with_is_product(path):
    # diff-cover reads --include as a glob of the disk and --exclude with fnmatch on the base
    # name or the absolute path. The real run of the gate is the proof for that.
    assert covered(path) == pp.is_product(path)


@pytest.mark.parametrize("path", PRODUCT + NOT_PRODUCT)
def test_the_exclusions_hold_for_the_absolute_path_under_a_root(path):
    # The patterns handed to diff-cover start with the root of the change.
    excluded = any(fnmatch("/work/" + path, pattern) for pattern in pp.cover_exclude("/work"))
    included = any(fnmatch(path, pattern) for pattern in pp.COVER_INCLUDE)
    assert (included and not excluded) == pp.is_product(path)


def test_an_exclusion_is_anchored_at_the_root():
    for path in ("backend/src/app/frontend/tests/x.py", "frontend/lib/frontend/tests/x.ts",
                 "frontend/app/frontend/coverage/z.tsx",
                 "backend/src/app/frontend/lib/api/schema.d.ts"):
        assert not any(fnmatch("/work/" + path, p) for p in pp.cover_exclude("/work")), path
    # A root that itself holds a folder of the exclusions.
    top = "/home/frontend/tests/repo"
    assert not any(fnmatch(f"{top}/frontend/lib/y.ts", p) for p in pp.cover_exclude(top))


@pytest.mark.parametrize("path", ["frontend/lib/x.MTS", "frontend/lib/X.TS",
                                  "frontend/lib/y.Tsx", "frontend/proxy.TS"])
def test_an_ending_is_compared_without_regard_to_case(path):
    assert pp.is_product(path)


@pytest.mark.parametrize("path", [
    "frontend/app/globals.css", "frontend/lib/messages.json", "frontend/public/logo.svg",
    "frontend/components/a/B.tsx", "frontend/proxy.ts", "backend/src/app/data.json",
    "deploy/deploy.py", "deploy/compose.yaml", "deploy/proxy/README.md"])
def test_these_paths_need_a_changelog_line(path):
    assert pp.needs_changelog(path)


@pytest.mark.parametrize("path", [
    "frontend/package.json", "frontend/README.md", "frontend/tests/x.test.ts",
    "frontend/next.config.ts", "frontend/lib/api/schema.d.ts", "frontend/coverage/x.html",
    "docs/x.md", "frontend/test-results/a.json", "frontend/playwright-report/index.html",
    "deploy/tests/test_x.py", "deploy/tests/conftest.py"])
def test_these_paths_need_no_changelog_line(path):
    assert not pp.needs_changelog(path)


@pytest.mark.parametrize("path", ["frontend/test-results/a.js", "frontend/playwright-report/a.js"])
def test_the_folders_of_the_browser_test_are_not_product(path):
    assert not pp.is_product(path)


def test_every_file_at_the_top_of_the_frontend_is_judged_the_same_by_both():
    names = subprocess.run(["git", "-C", str(ROOT), "ls-files", "frontend"], check=True,
                           capture_output=True, text=True).stdout.splitlines()
    assert names
    for path in names:
        assert covered(path) == pp.is_product(path), path



# final fix wave, M2: a settings file at the top of the frontend is one of six, by name

NEW_AT_THE_TOP = ["frontend/billing.config.ts", "frontend/x.config.mjs", "frontend/next.config.mjs"]


@pytest.mark.parametrize("path", NEW_AT_THE_TOP)
def test_a_new_file_at_the_top_that_ends_like_a_settings_file_is_product(path):
    assert pp.is_product(path) and pp.needs_changelog(path)
    assert covered(path)
    assert not any(fnmatch("/work/" + path, pattern) for pattern in pp.cover_exclude("/work"))


def test_the_six_settings_files_are_not_product_and_need_no_changelog_line():
    assert set(pp.SETTINGS_FILES) == {"next.config.ts", "vitest.config.ts", "eslint.config.mjs",
                                      "playwright.config.ts", "vitest.setup.ts", "next-env.d.ts"}
    for name in pp.SETTINGS_FILES:
        assert not pp.is_product("frontend/" + name), name
        assert not pp.needs_changelog("frontend/" + name), name
        assert pp.is_product("frontend/lib/" + name), name      # only at the top


def test_the_coverage_settings_of_the_frontend_leave_out_the_same_files():
    # frontend/vitest.config.ts says which files are in the coverage report. A file that
    # is_product counts and the report leaves out fails the coverage rule for every change.
    text = (ROOT / "frontend/vitest.config.ts").read_text(encoding="utf-8")
    body = text.split("coverage:", 1)[1].split("exclude: [", 1)[1].split("]", 1)[0]
    excluded = set(re.findall(r'"([^"]+)"', body))
    expected = ({f"{name}/**" for name in pp.NOT_FRONTEND_FOLDERS} | set(pp.SETTINGS_FILES)
                | {name[len(pp.FRONTEND):] for name in pp.GENERATED})
    assert excluded == expected


@pytest.mark.parametrize("guide", ["docs/guides/the-gate.md", "docs/guides/code-skeleton.md"])
def test_the_guides_name_the_six_settings_files(guide):
    text = (ROOT / guide).read_text(encoding="utf-8")
    assert "*.config.ts" not in text and "*.config.mjs" not in text
    (line,) = [row for row in text.splitlines() if "these six files" in row]
    for name in pp.SETTINGS_FILES:
        assert f"`{name}`" in line, name
