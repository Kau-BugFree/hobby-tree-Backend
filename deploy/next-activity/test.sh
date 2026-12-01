#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
tag=${1:?Local candidate tag}
shift
temp=$(mktemp -d)
container=""
cleanup() {
  if [[ -n "$container" ]]; then docker rm -f "$container" >/dev/null; fi
  rm -rf -- "$temp"
}
trap cleanup EXIT
# Synthetic for this network-isolated container only.
echo test-only-next-activity-token-00000000000000 > "$temp/token"
chmod 444 "$temp/token"
NEXT_ACTIVITY_IMAGE="$tag" NEXT_ACTIVITY_TOKEN_FILE="$temp/token" docker compose -f "$here/compose.yml" config -q
container=$(docker run -d --network none --read-only --cap-drop ALL --security-opt no-new-privileges \
  --memory 256m --cpus 0.5 --pids-limit 64 \
  --mount "type=bind,src=$temp/token,dst=/run/secrets/next_activity_token,readonly" "$tag")
# Check the installed APK in the final image, including the Alpine security revision.
docker exec "$container" apk --no-network info --exists 'zlib>=1.4-r0'
for attempt in {1..20}; do
  if docker exec "$container" python -c 'import urllib.request; urllib.request.urlopen("http://127.0.0.1:8010/healthz",timeout=1)' 2>/dev/null; then break; fi
  sleep 1
done
docker exec -i "$container" python - "$@" < "$here/probe.py"
