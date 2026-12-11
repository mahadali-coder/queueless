#!/bin/sh
# Makes the API contract: the description of the backend API and the TypeScript types of the
# frontend client. Run it from the top of the repository.
#   api_client.sh          writes backend/openapi.json and frontend/lib/api/schema.d.ts
#   api_client.sh <folder> writes the same two files below <folder>, and nothing else
# `make api-client` and the gate (product_check.py, contract) both run this one script, so
# the two cannot drift apart.
# Each file is first written beside its place, and moved there only when both generators
# ended well. A run that fails leaves the old files as they were.
set -eu

# The two paths are written here and not looked up: this script must run on a machine that
# has no python of its own. A test holds them equal to product_paths.py.
description_path="backend/openapi.json"
types_path="frontend/lib/api/schema.d.ts"
out=$(cd "${1:-.}" && pwd)
mkdir -p "$out/$(dirname "$description_path")" "$out/$(dirname "$types_path")"
description="$out/$description_path"
types="$out/$types_path"
trap 'rm -f "$description.new" "$types.new"' EXIT

PYTHONPATH=backend/src uv run --frozen --project backend python -m app.openapi \
  > "$description.new"
# --config.ignore-pnpmfile=true: as in product_check.py, no .pnpmfile.cjs is loaded.
pnpm --config.ignore-pnpmfile=true --dir frontend exec openapi-typescript "$description.new" \
  -o "$types.new"
mv "$description.new" "$description"
mv "$types.new" "$types"
