#!/bin/sh
# Use only the local Compose project and its own development secrets.
set -eu
cd "$(dirname "$0")"
umask 077
if [ ! -f .env ]; then
    python3 init.py
fi
lab_compose() {
    docker compose --env-file .env -f compose.yaml -p flygram16-lab "$@"
}
lab_compose --profile check config --quiet
lab_compose up --build -d postgres redis mtproto web
python3 smoke.py
lab_compose run --rm --no-deps gifts
lab_compose --profile check run --rm --no-deps --build check
