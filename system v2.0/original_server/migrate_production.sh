#!/usr/bin/env bash
set -euo pipefail
BASE_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
exec python3 "$BASE_DIR/../../deploy/migrate_production.py" --role cloud --new-dir "$BASE_DIR" "$@"
