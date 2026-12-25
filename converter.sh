#!/bin/sh
# Run from an extracted release or a clone. Never evaluate .env as shell code.
set -eu
cd "$(dirname "$0")"
fail() { printf '%s\n' "$*" >&2; exit 1; }

case "${1:-start}" in
  start|stop) ;;
  *) fail 'Usage: sh converter.sh [start|stop]' ;;
esac
command -v docker >/dev/null || fail 'Install Docker with Compose v2 first.'
endpoint=${DOCKER_HOST:-}
if [ -z "$endpoint" ] || [ -n "${DOCKER_CONTEXT:-}" ]; then
  endpoint=$(docker context inspect --format '{{.Endpoints.docker.Host}}') ||
    fail 'Could not identify the Docker context.'
fi
case "$endpoint" in
  unix:///*) ;;
  *) fail 'Select a local Docker context with a Unix socket first.' ;;
esac
[ "$(docker info --format '{{.OSType}}')" = linux ] ||
  fail 'Start Docker with Linux containers first.'
docker compose version >/dev/null || fail 'Install the Docker Compose v2 plugin.'
export APP_BIND_ADDRESS=127.0.0.1
compose() { docker compose -f compose.yaml "$@"; }
if [ "${1:-}" = stop ]; then
  compose stop
  exit
fi

umask 077
if [ ! -e .env ]; then
  template=.env.essentials
  if [ -f data/i-love-open-converter.sqlite3 ]; then
    template=.env.example
    echo 'Keeping the full compatibility profile for existing data.'
  fi
  uid=$(id -u)
  gid=$(id -g)
  [ "$uid" != 0 ] || fail 'Run this personal launcher as your regular user without sudo.'
  [ -r "$template" ] && grep -Eq '^IMAGE_TAG=[^[:space:]]+' "$template" ||
    fail "Missing or incomplete $template. Extract all release files, including hidden files."
  temp=$(mktemp ./.env.XXXXXXXX)
  trap 'rm -f "$temp"' EXIT
  sed -e "s/^PUID=.*/PUID=$uid/" -e "s/^PGID=.*/PGID=$gid/" "$template" > "$temp"
  mv -n "$temp" .env
  [ ! -e "$temp" ] || fail 'Another installation is configuring this folder. Try again.'
  trap - EXIT
fi
mkdir -p data
images=$(compose config --images)
pull=missing
local_image=ghcr.io/paladini/i-love-open-converter:local-essentials
if printf '%s\n' "$images" | grep -Fxq "$local_image"; then
  pull=never
  if ! docker image inspect "$local_image" >/dev/null 2>&1; then
    echo 'Building Essentials locally. Docker will download base images and dependencies.'
    docker build --build-arg PROFILE=essentials -t "$local_image" .
  fi
fi
echo 'Waiting for the web app and worker. The first download may take several minutes.'
compose up -d --pull "$pull" --wait --wait-timeout 180 ||
  fail 'Check Docker, free space, data permissions and APP_PORT in .env. Run sh converter.sh stop to stop partial startup.'
address=$(compose port web 8080)
case "$address" in
  127.0.0.1:*) ;;
  *) fail 'Cannot verify the local URL. Check the published port.' ;;
esac
port=${address#*:}
case "$port" in ''|*[!0-9]*) fail 'Invalid published port.' ;; esac
url="http://127.0.0.1:$port/"
echo "Ready at $url"
if [ "${ILOC_NO_BROWSER:-}" != 1 ]; then
  case "$(uname -s)" in
    Darwin) open "$url" || true ;;
    Linux) if command -v xdg-open >/dev/null; then xdg-open "$url" || true; fi ;;
  esac
fi
