#!/bin/sh
set -eu
cd "$(dirname "$0")"
docker compose config --quiet
if ! docker compose up -d --build --wait --wait-timeout 120 app; then
    docker compose ps -a app
    docker compose logs --tail 50 app
    exit 1
fi
docker compose ps app
