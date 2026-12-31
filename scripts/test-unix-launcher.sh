#!/bin/sh
set -eu
project=$(mktemp -d)
trap 'rm -rf "$project"' EXIT
dir="$project/Private files"
mkdir "$dir"
cp converter.sh .env.example .env.essentials compose.yaml compose.url-access.yaml Dockerfile "$dir/"
touch "$dir/.git"
export PATH="$project:$PATH" ILOC_NO_BROWSER=1 APP_BIND_ADDRESS=0.0.0.0
export LOG="$project/log"
unset DOCKER_HOST DOCKER_CONTEXT
cat > "$project/docker" <<'MOCK'
#!/bin/sh
set -eu
echo "$*" >> "$LOG"
case "$*" in
  'context inspect '*) echo unix:///var/run/docker.sock ;;
  'info '*) echo linux ;;
  'compose version') ;;
  'compose -f compose.yaml config --environment') echo "ALLOW_URL_CAPTURE=${CAPTURE:-0}" ;;
  'compose -f compose.yaml config --images') echo "${MOCK_IMAGE:-ghcr.io/paladini/i-love-open-converter:local-essentials}" ;;
  'compose -f compose.yaml -f compose.url-access.yaml config --images') echo "${MOCK_IMAGE:-ghcr.io/paladini/i-love-open-converter:local-essentials}" ;;
  'image inspect '*) exit 1 ;;
  'build --build-arg PROFILE=essentials '*) ;;
  'compose -f compose.yaml up -d --pull missing --wait --wait-timeout 180')
    [ "$APP_BIND_ADDRESS" = 127.0.0.1 ] && [ -z "${BUSY:-}" ] ;;
  'compose -f compose.yaml -f compose.url-access.yaml up -d --pull missing --wait --wait-timeout 180')
    [ "$APP_BIND_ADDRESS" = 127.0.0.1 ] ;;
  'compose -f compose.yaml port gateway 8080') echo 127.0.0.1:18088 ;;
  'compose -f compose.yaml -f compose.url-access.yaml port gateway 8080') echo 127.0.0.1:18088 ;;
  'compose -f compose.yaml stop') ;;
  *) exit 2 ;;
esac
MOCK
chmod +x "$project/docker"
run() { sh "$dir/converter.sh" "$@"; }
if DOCKER_HOST=ssh://remote sh "$dir/converter.sh"; then exit 1; fi
test ! -e "$dir/.env"
mv "$dir/.env.essentials" "$dir/hidden"
if run; then exit 1; fi
test ! -e "$dir/.env"
touch "$dir/.env.essentials"
if run; then exit 1; fi
test ! -e "$dir/.env"
mv "$dir/hidden" "$dir/.env.essentials"
run | grep -F 'http://127.0.0.1:18088/'
grep -Fx "PUID=$(id -u)" "$dir/.env"
grep -Fx "PGID=$(id -g)" "$dir/.env"
grep -F 'build --build-arg PROFILE=essentials' "$LOG"
grep -Fx 'IMAGE_TAG=local-essentials' "$dir/.env"
echo 'MANUAL=true' >> "$dir/.env"
echo preserved > "$dir/data/local"
if BUSY=1 sh "$dir/converter.sh"; then exit 1; fi
run stop
grep -Fx MANUAL=true "$dir/.env"
grep -Fx preserved "$dir/data/local"
mv "$dir/.env" "$dir/saved"
touch "$dir/data/i-love-open-converter.sqlite3"
run
grep -F 'IMAGE_TAG=' "$dir/.env.example" | grep -Fxf - "$dir/.env"
CAPTURE=1 run | grep -F 'web service can access public sites'
grep -F 'compose -f compose.yaml -f compose.url-access.yaml up -d' "$LOG"

# A release source archive has Dockerfile but no .git, so retain its versioned tag.
rm -f "$dir/.git" "$dir/.env" "$dir/data/i-love-open-converter.sqlite3"
MOCK_IMAGE=ghcr.io/paladini/i-love-open-converter:versioned-essentials run
grep -F 'IMAGE_TAG=' "$dir/.env.essentials" | grep -Fxf - "$dir/.env"
