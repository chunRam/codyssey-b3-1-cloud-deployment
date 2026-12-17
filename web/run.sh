#!/bin/bash
set -eu
image=nginx@sha256:83cc137be6094da4a311e2882a048eb15d463ff06250f4c05dd611d27468bdce
docker run -d --name "${NAME:-b31-web}" --restart "${RESTART:-unless-stopped}" \
    --user nginx --read-only --tmpfs /tmp:rw,nosuid,nodev,noexec,size=16m \
    --cap-drop ALL --security-opt no-new-privileges \
    --publish "${BIND:-80}:8080" --volume "$PWD/nginx.conf:/etc/nginx/nginx.conf:ro" \
    --entrypoint nginx "$image" -g 'daemon off;'
