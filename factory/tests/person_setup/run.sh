#!/bin/sh
# The set-up check of issue #422: `./factory-setup --new` as a person runs it, from a clone of
# a test tag, through the new project's first `make check`, its first push and a second push
# that the pass stamp lets through. GitHub is fake_github.py and the fake ssh beside this file:
# nothing is made on GitHub. setup-check.yml runs it (the job `person`) in an empty Ubuntu
# container, as a person with sudo, after the README's own lines for git, curl and gh.
#
# Usage, from the starter's checkout, as the person, in a person's environment (no CI):
#   sh factory/tests/person_setup/run.sh <an empty work folder> [kit-dropped | kit-kept]
# kit-dropped (the default) presses Enter at the production kit question, as most people do;
# kit-kept answers y there and keeps deploy/ in the project and its gate.
# It writes ~/.local/bin/gh (the fake) and git's core.sshCommand in ~/.gitconfig: run it on a
# throwaway machine only. It stops when ~/.local/bin/gh is another program.
set -eu

top=$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd)
work=${1:?Usage: sh factory/tests/person_setup/run.sh <an empty work folder> [kit-dropped | kit-kept]}
kit=${2:-kit-dropped}
case "$kit" in
  kit-dropped) kit_answer= ;;
  kit-kept) kit_answer=--keep-kit ;;
  *) printf 'person-setup: FAILED: the second word is kit-dropped or kit-kept, not %s\n' "$kit" >&2
     exit 1 ;;
esac
name=demo-shop
starter=demo-org/factory-starter

say() { printf '\n=== %s\n' "$*"; }
fail() { printf 'person-setup: FAILED: %s\n' "$*" >&2; exit 1; }

if [ -n "${CI+set}" ] || [ -n "${GITHUB_ACTIONS+set}" ]; then
  fail "CI or GITHUB_ACTIONS is set; a person's machine has neither (run it under env -i)."
fi
shim="$HOME/.local/bin/gh"
if [ -e "$shim" ] && ! grep -q 'fake_github.py' "$shim"; then
  fail "$shim is a real gh; this check replaces it. Run it on a throwaway machine."
fi
mkdir -p "$work"
work=$(CDPATH= cd -- "$work" && pwd)
FAKE_GITHUB="$work/github"
export FAKE_GITHUB

say "The fake GitHub in $FAKE_GITHUB"
mkdir -p "$FAKE_GITHUB/bin" "$FAKE_GITHUB/repos/demo-org" "$HOME/.local/bin"
cp "$top/factory/tests/person_setup/ssh" "$FAKE_GITHUB/bin/ssh"
chmod +x "$FAKE_GITHUB/bin/ssh"
printf '#!/bin/sh\nexec python3 "%s" "$@"\n' "$top/factory/tests/person_setup/fake_github.py" \
  > "$shim"
chmod +x "$shim"
git config --global core.sshCommand "$FAKE_GITHUB/bin/ssh"
# A person has a git identity; set-up asks for one only when there is none.
git config --global user.name >/dev/null || git config --global user.name "A Person"
git config --global user.email >/dev/null || git config --global user.email "person@example.org"
PATH="$HOME/.local/bin:$PATH"
export PATH
command -v gh | grep -q "^$shim\$" || fail "gh on PATH is not the fake: $(command -v gh)"

version=$(cat "$top/factory/VERSION")
tag="v$version-rc1"
say "The starter $starter, with the release branch's test tag $tag"
upstream="$FAKE_GITHUB/repos/$starter.git"
git init -q --bare -b main "$upstream"
main=HEAD
if git -C "$top" rev-parse -q --verify refs/remotes/origin/main >/dev/null; then
  main=refs/remotes/origin/main
fi
git -C "$top" push -q "$upstream" "$main:refs/heads/main" "HEAD:refs/heads/release-$version"
# The release branch's head is never on main (a release commit is on top), so set-up's check of
# the test tag (git ls-remote on the starter) runs on every run, nightly ones too. The same tree,
# one commit past the checkout, made in the bare repository: the checkout is not the person's.
release=$(git -C "$upstream" commit-tree "refs/heads/release-$version^{tree}" \
  -p "refs/heads/release-$version" -m "Release branch head (the person set-up check)")
git -C "$upstream" update-ref "refs/heads/release-$version" "$release"
git -C "$upstream" tag "$tag" "$release"
if git -C "$upstream" merge-base --is-ancestor "$tag" refs/heads/main; then
  fail "the test tag $tag is on main; the check of the test tag would not run"
fi

say "Clone the test tag, as releasing.md \"2b\" says"
cd "$work"
gh repo clone "$starter" "$name" -- --branch "$tag"
cd "$name"

say "./factory-setup --new $name, as a person who presses Enter ($kit)"
# A terminal, as a person has: the wrapper and the installer ask only on one. answer.py gives
# each question its default (Enter), y to the installer's sudo question, and y to the production
# kit question for kit-kept. An unknown yes/no question stops it. It stops the run after 90
# minutes, before the job's own limit, so the job's logs still show where it hung.
code=0
# shellcheck disable=SC2086 # kit_answer is one word or none
python3 "$top/factory/tests/person_setup/answer.py" $kit_answer "$work/setup.typescript" 5400 \
  ./factory-setup --new "$name" || code=$?
[ "$code" -eq 0 ] || fail "./factory-setup ended with $code (its screen: $work/setup.typescript)"
grep -q "Starting from the test tag $tag" "$work/setup.typescript" \
  || fail "set-up did not say it starts from the test tag $tag"
grep -q "ls-remote --tags starter refs/tags/$tag" "$HOME/.cache/factory-setup/$name.log" \
  || fail "set-up did not check the test tag on the starter (git ls-remote)"
parts=$(sed -n 's/^PRODUCT_PARTS=//p' .factory/config.env | tail -n 1)
case " $parts " in
  *" deploy "*) [ "$kit" = kit-kept ] || fail "kit-dropped: PRODUCT_PARTS still names deploy" ;;
  *) [ "$kit" = kit-dropped ] || fail "kit-kept: PRODUCT_PARTS does not name deploy" ;;
esac

say "The first push reached the new repository"
pushed=$(git -C "$FAKE_GITHUB/repos/dev-0422/$name.git" rev-parse refs/heads/main)
[ "$pushed" = "$(git rev-parse HEAD)" ] || fail "dev-0422/$name main is not this clone's HEAD"
[ "$(git rev-list --count HEAD)" = 1 ] || fail "the first commit is not the root of a new history"

say "A second change: make check keeps a pass stamp, and the push trusts it"
git switch -q -c 1-person-check
printf '\nChecked by the person set-up check.\n' >> README.md
git commit -q -am "Note the person set-up check" -m "Refs #1"
make check
out="$work/second-push.txt"
git push -u origin 1-person-check > "$out" 2>&1 || { cat "$out"; fail "the second push failed"; }
cat "$out"
grep -q "full check not run: this commit passed make check" "$out" \
  || fail "the pre-push hook did not trust the pass stamp of make check"

if [ -s "$FAKE_GITHUB/not-served.log" ]; then
  cat "$FAKE_GITHUB/not-served.log"
  fail "gh calls the fake GitHub does not serve (above)"
fi
say "person-setup: passed"
