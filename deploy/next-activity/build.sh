#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
source_repo=${1:?Path to AI git repository}
tag=${2:?Local candidate tag}
revision=279ea74ed9d54cd5d6f2548b9779b628dbc43350
context=$(mktemp -d)
trap 'rm -rf -- "$context"' EXIT
git -C "$source_repo" archive "$revision:src/next-activity-recommender" requirements.txt next_activity | tar -xf - -C "$context"
cp "$here/server.py" "$here/constraints.txt" "$context/"
docker buildx build --platform linux/amd64 --load --build-arg "AI_REVISION=$revision" \
  -f "$here/Dockerfile" -t "$tag" "$context"
