#!/bin/bash
# Only use an ephemeral loopback port. Never touch another container.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p .local
root=$PWD
temp=$(mktemp -d "$PWD/.local/nginx.XXXXXXXX")
export NAME="b31-test-$$" RESTART=no BIND=127.0.0.1:
id=
finish() {
    if [ -n "$id" ]; then docker rm -f "$id" >/dev/null; fi
    rm -f "$temp/nginx.conf"
    rmdir "$temp"
}
trap finish EXIT
start() {
    id=$(cd "$1" && bash "$root/web/run.sh")
    addr=$(docker port "$id" 8080/tcp) || { docker logs "$id"; exit 1; }
    [[ $addr = 127.0.0.1:* ]]
    for i in {1..30}; do
        if curl --noproxy '*' -fsS --max-time 2 "http://$addr/" >/dev/null 2>&1; then return; fi
        sleep 0.2
    done
    docker logs "$id"
    exit 1
}
check() {
    local got
    got=$(curl --noproxy '*' -sS --max-time 4 -w '%{http_code}' "http://$addr$1")
    printf 'GET %s -> %s\n' "$1" "$got"
    [[ "$got" = "$3"$'\n'"$2" ]]
}
echo 'LOCAL ONLY | intentional route mismatch'
sed 's|location = /health |location = /healthz |' web/nginx.conf > "$temp/nginx.conf"
start "$temp"
check / 200 'Hello Cloud'
check /health 404 'Not Found'
check /healthz 200 'OK'
docker logs "$id" 2>&1 | grep 'GET /health'
docker rm -f "$id" >/dev/null
id=
echo 'LOCAL ONLY | project configuration'
start "$root/web"
docker exec "$id" nginx -t
docker ps --filter "id=$id" --format '{{.Names}}  {{.Status}}  {{.Ports}}'
check / 200 'Hello Cloud'
check /health 200 'OK'
check /healthz 404 'Not Found'
check /missing 404 'Not Found'
docker logs "$id" 2>&1 | grep 'GET /health'
