#!/usr/bin/env bash
set -euo pipefail
BASE_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
exec bash "$BASE_DIR/../../deploy/setup_sftp_inbox.sh" cloud "$BASE_DIR" "$@"
