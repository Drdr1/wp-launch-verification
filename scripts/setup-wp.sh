#!/usr/bin/env bash
# Builds a disposable WordPress site plus a separate "CRM" database for the tests.
#
#   WP_DIR        where the site is built            (default: .wp)
#   WP_CORE_SRC   local WordPress checkout to copy   (default: download with wp-cli)
#   REDIRECTION_SRC local Redirection plugin source  (default: clone from GitHub)
#   WP_CLI        how to call wp-cli                 (default: wp)
#   DB_HOST       MySQL/MariaDB host:port            (default: 127.0.0.1:3306)
#   DB_ROOT_PW    root password                      (default: empty)
#   SITE_URL      (default: http://127.0.0.1:8088)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
WP_DIR="${WP_DIR:-$ROOT/.wp}"
WP_CLI="${WP_CLI:-wp}"
DB_HOST="${DB_HOST:-127.0.0.1:3306}"
DB_ROOT_PW="${DB_ROOT_PW:-}"
SITE_URL="${SITE_URL:-http://127.0.0.1:8088}"
HOST="${DB_HOST%%:*}"; PORT="${DB_HOST##*:}"

sql() { mysql -h"$HOST" -P"$PORT" -uroot ${DB_ROOT_PW:+-p"$DB_ROOT_PW"} "$@"; }
# Not named "wp": with the default WP_CLI=wp the function would call itself.
wpc() { $WP_CLI --allow-root --path="$WP_DIR" "$@"; }

# 1. Two databases, as on the real project: the site's own, and the CRM on "another server".
sql <<SQL
DROP DATABASE IF EXISTS wp_site;  CREATE DATABASE wp_site  CHARACTER SET utf8mb4;
DROP DATABASE IF EXISTS crm;      CREATE DATABASE crm      CHARACTER SET utf8mb4;
DROP USER IF EXISTS 'wp_site'@'%';    CREATE USER 'wp_site'@'%'    IDENTIFIED BY 'wp_site_pw';
DROP USER IF EXISTS 'crm_writer'@'%'; CREATE USER 'crm_writer'@'%' IDENTIFIED BY 'crm_writer_pw';
GRANT ALL ON wp_site.* TO 'wp_site'@'%';
SQL
sql crm < "$ROOT/tests/e2e/crm-schema.sql"
# The website's CRM login can add and update inquiries. It cannot read other
# inquiries back, delete anything, or touch any other CRM table.
sql <<SQL
GRANT INSERT, UPDATE ON crm.inquiries TO 'crm_writer'@'%';
GRANT SELECT (id) ON crm.inquiries TO 'crm_writer'@'%';
FLUSH PRIVILEGES;
SQL

# 2. WordPress core.
rm -rf "$WP_DIR"; mkdir -p "$WP_DIR"
if [ -n "${WP_CORE_SRC:-}" ]; then
  cp -r "$WP_CORE_SRC"/. "$WP_DIR"/; rm -rf "$WP_DIR/.git"
else
  wpc core download --version="${WP_VERSION:-latest}" --quiet
fi
wpc config create --dbname=wp_site --dbuser=wp_site --dbpass=wp_site_pw --dbhost="$DB_HOST" --skip-check --quiet --extra-php <<PHP
define( 'LEAD_BRIDGE_CRM_HOST', '$DB_HOST' );
define( 'LEAD_BRIDGE_CRM_NAME', 'crm' );
define( 'LEAD_BRIDGE_CRM_USER', 'crm_writer' );
define( 'LEAD_BRIDGE_CRM_PASSWORD', 'crm_writer_pw' );
define( 'LEAD_BRIDGE_ADMIN_EMAIL', 'inquiries@example.test' );
define( 'DISABLE_WP_CRON', true );
define( 'WP_ENVIRONMENT_TYPE', 'local' );
PHP
wpc core install --url="$SITE_URL" --title="Launch lab" --admin_user=admin --admin_password=admin_pw --admin_email=admin@example.test --skip-email --quiet
wpc rewrite structure '/%postname%/' --quiet

# 3. Plugins: ours (symlinked, so edits are live) and Redirection.
ln -sfn "$ROOT/plugin/lead-bridge" "$WP_DIR/wp-content/plugins/lead-bridge"
if [ -n "${REDIRECTION_SRC:-}" ]; then
  cp -r "$REDIRECTION_SRC" "$WP_DIR/wp-content/plugins/redirection"; rm -rf "$WP_DIR/wp-content/plugins/redirection/.git"
else
  git clone -q --depth 1 https://github.com/johngodley/redirection.git "$WP_DIR/wp-content/plugins/redirection"
fi
mkdir -p "$WP_DIR/wp-content/mu-plugins"
cp "$ROOT/tests/e2e/mu-plugins/"*.php "$WP_DIR/wp-content/mu-plugins/"
wpc plugin activate lead-bridge redirection --quiet
wpc redirection database install >/dev/null
# Redirection's default matches the query string exactly, so an old URL that
# arrives with a tracking parameter (?utm_source=...) misses its rule and 404s.
# "pass" ignores extra parameters and carries them to the target.
wpc option patch update redirection_options flag_query pass --quiet

# 4. Pages the tests need.
wpc post create --post_type=page --post_status=publish --post_title="Contact"   --post_name=contact   --post_content='[lead_bridge_form form="contact"]' --quiet
wpc post create --post_type=page --post_status=publish --post_title="Thank you" --post_name=thank-you --post_content='[lead_bridge_thanks]' --quiet
echo "site ready at $SITE_URL ($WP_DIR)"
