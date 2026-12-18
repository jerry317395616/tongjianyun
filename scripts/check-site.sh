#!/usr/bin/env bash
set -euo pipefail

bench_root="$(realpath "${1:?Usage: bash scripts/check-site.sh /path/to/test-bench}")"
site=tjy-demo.test
db_port="${TJY_DB_PORT:-3306}"
redis_url="${TJY_REDIS_URL:-redis://127.0.0.1:6379}"
: "${TJY_DB_PASSWORD:?Set a root password for the disposable database instance}"
cd "$bench_root/sites"
if [[ -e "$site" ]]; then
  echo "The disposable site already exists in $bench_root" >&2
  exit 1
fi

bench() {
  "$bench_root/env/bin/python" -m frappe.utils.bench_helper frappe "$@"
}

check_food_groups() {
  bench --site "$site" execute tongjianyun.food_group_catalog.available_catalog_leaves |
    "$bench_root/env/bin/python" -c '
import json, sys
from tongjianyun.food_group_catalog import CATALOG_LEAVES
if tuple(json.load(sys.stdin)) != CATALOG_LEAVES:
    sys.exit("The installed item groups do not match the packaged food catalog.")
'
}

bench set-config -g redis_cache "$redis_url"
bench set-config -g redis_queue "$redis_url"
bench set-config -g redis_socketio "$redis_url"
bench new-site "$site" --db-host 127.0.0.1 --db-port "$db_port" \
  --db-root-password "$TJY_DB_PASSWORD" --admin-password "$(openssl rand -hex 20)"
bench --site "$site" install-app erpnext education tongjianyun
check_food_groups
food_before="$(bench --site "$site" execute tongjianyun.tests.test_food_reference_import.installed_profiles)"
bench --site "$site" set-config tongjianyun_demo 1 --parse
bench --site "$site" execute tongjianyun.demo.seed
before="$(bench --site "$site" execute tongjianyun.demo.verify)"
printf '%s\n' "$before"
bench --site "$site" execute tongjianyun.tests.verify_role_upgrade.verify
bench --site "$site" migrate
bench --site "$site" execute tongjianyun.tests.verify_role_upgrade.verify
bench --site "$site" execute tongjianyun.tests.verify_accounts.verify
bench --site "$site" execute tongjianyun.tests.verify_publications.verify
bench --site "$site" execute tongjianyun.tests.verify_companions.verify
bench --site "$site" execute tongjianyun.tests.verify_vendor_registry.verify
bench --site "$site" execute tongjianyun.tests.verify_regional_receipts.verify
check_food_groups
food_after="$(bench --site "$site" execute tongjianyun.tests.test_food_reference_import.installed_profiles)"
if [[ "$food_before" != "$food_after" ]]; then
  echo "Migration changed the installed ingredient or nutrition profile identities." >&2
  exit 1
fi
bench --site "$site" execute tongjianyun.tests.test_food_reference_import.verify_upgrade_conflicts
bench --site "$site" execute tongjianyun.demo.seed
after="$(bench --site "$site" execute tongjianyun.demo.verify)"
printf '%s\n' "$after"
if [[ "$before" != "$after" ]]; then
  echo "The demo document identifiers changed after migration." >&2
  exit 1
fi
