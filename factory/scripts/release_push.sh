#!/bin/sh
# Push one checked release to its private mirror. The owner runs it.
# Usage: release_push.sh <release-check log> <mirror url>
#
# Run it inside a repository that holds the commit: it uses the git repository of the folder it
# runs in, not of its own location. It reads the log of `make release-check` (line 1
# `commit <id>`, line 2 `tag: <name>`, line 3 `date: <YYYY-MM-DD>`, last line `result: ...`)
# and refuses, with one line and nothing pushed, unless the result is pass, the log is from
# today (UTC), the commit is tagged, the tag still points at it, and the mirror's main is empty
# or an ancestor of it. Then it pushes that commit as the mirror's main, and that tag, and
# nothing else. Never with force: a project that copied the release upgrades by merge.
# See docs/guides/releasing.md.

refuse() {
  echo "release-push: refused: $1" >&2
  exit 1
}

if [ "$#" -ne 2 ]; then
  echo "usage: release_push.sh <release-check log> <mirror url>" >&2
  exit 2
fi
log=$1
mirror=$2
case "$mirror" in -*) refuse "the mirror url starts with '-'" ;; esac
[ -f "$log" ] || refuse "no log at $log"

commit=$(sed -n '1s/^commit \([0-9a-f]\{40\}\)$/\1/p' "$log")
tag=$(sed -n '2s/^tag: \(.*\)$/\1/p' "$log")
date=$(sed -n '3s/^date: \(.*\)$/\1/p' "$log")
result=$(sed -n '$p' "$log")

[ "$result" = "result: pass" ] || refuse "the log's result is not pass"
[ -n "$commit" ] || refuse "the log's first line is not 'commit <full id>'"
[ "$date" = "$(date -u +%Y-%m-%d)" ] || refuse "the log is not from today (UTC): ${date:-no date}"
case "$tag" in
  ''|none) refuse "the commit has no v* tag; tag the release, then run the check again" ;;
  ambiguous) refuse "more than one v* tag points at the commit" ;;
  v*) ;;
  *) refuse "the log's tag $tag does not start with v" ;;
esac
git check-ref-format "refs/tags/$tag" || refuse "the log's tag is not a tag name"

git rev-parse --is-inside-work-tree >/dev/null 2>&1 || refuse "this folder is not a git repository"
git cat-file -e "$commit^{commit}" 2>/dev/null || refuse "commit $commit is not in this repository"
tagged=$(git rev-parse -q --verify "refs/tags/$tag^{commit}") || refuse "no tag $tag here"
[ "$tagged" = "$commit" ] || refuse "tag $tag no longer points at $commit"

current=$(git ls-remote "$mirror" refs/heads/main) || refuse "cannot read the mirror"
current=${current%%[[:space:]]*}
if [ -n "$current" ]; then
  if ! git cat-file -e "$current^{commit}" 2>/dev/null; then
    git fetch -q "$mirror" refs/heads/main 2>/dev/null || refuse "cannot fetch the mirror's main"
  fi
  git merge-base --is-ancestor "$current" "$commit" ||
    refuse "the mirror's main is not an ancestor of $commit (not a fast-forward)"
fi

git push -q --atomic --no-follow-tags --no-recurse-submodules \
  "$mirror" "$commit:refs/heads/main" "refs/tags/$tag:refs/tags/$tag" ||
  refuse "git push failed"
echo "pushed $commit $tag"
