#!/usr/bin/env bash
# Serves the test site. Several workers, so the concurrency tests are real.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
exec env PHP_CLI_SERVER_WORKERS="${WORKERS:-8}" php -S "${LISTEN:-127.0.0.1:8088}" -t "${WP_DIR:-$ROOT/.wp}" "$ROOT/scripts/router.php"
