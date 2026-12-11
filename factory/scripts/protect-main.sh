#!/bin/sh
# Protects the main branch: the check is required, the code owner must approve,
# and both rules also apply to administrators. Needs gh, signed in as an administrator.
# REVIEWS=0 requires only the check (for a repository with a single person).
# CHECK names the required check.

reviews="${REVIEWS:-1}"
check="${CHECK:-factory-check}"

if gh api --method PUT "repos/{owner}/{repo}/branches/main/protection" --input - <<EOF
{
  "required_status_checks": {"strict": true, "contexts": ["$check"]},
  "enforce_admins": true,
  "required_pull_request_reviews": {
    "require_code_owner_reviews": true,
    "required_approving_review_count": $reviews
  },
  "restrictions": null
}
EOF
then
  echo "main is protected: '$check' is required, also for administrators."
else
  echo "main is not protected. GitHub's answer is above." >&2
  echo "On a free plan, branch protection works only for public repositories." >&2
  exit 1
fi
