Recorded GitHub answers for `test_next_gh_read.py`, cut to the fields the reader uses. Shapes
read from a real repository with `gh api` on 2026-10-23 (evidence P9-S62 `api-facts.md`);
accounts are `approver-a` and the repository `owner-a/project`. `renamed`, open blockers and open
sub-issues follow GitHub's documented shapes (not seen on the real repository). `.jsonl` files
are what `gh api --paginate --jq '.[]'` prints: one JSON value per line.
