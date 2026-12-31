#!/usr/bin/env bash
# Reuse the CI installation files, never the settlement fixture's orders or options.
set -euo pipefail
[[ ${GITHUB_ACTIONS:-} == true && -f store/wp-config.php ]] || exit 2
root=$(mktemp -d)
trap 'rm -rf -- "$root"' EXIT
for storage in legacy hpos; do
    site="$root/$storage"
    cp -R store "$site"
    (
        cd "$site"
        wp config set table_prefix "maza_${storage}_" --type=variable
        wp config set MAZAPAY_DISPOSABLE_STORE true --raw
        mkdir -p wp-content/mu-plugins
        echo "<?php add_filter('pre_wp_mail', '__return_true');" >wp-content/mu-plugins/no-mail.php
        wp core install --url=http://127.0.0.1 --title=Recovery --admin_user=fixture \
            --admin_password="$(openssl rand -hex 20)" --admin_email=fixture@example.invalid --skip-email
        # The PHP worker loads the gateway under test directly.
        wp plugin activate woocommerce
        wp option update woocommerce_custom_orders_table_data_sync_enabled no
        enabled=no
        if [[ $storage == hpos ]]; then enabled=yes; fi
        wp option update woocommerce_custom_orders_table_enabled "$enabled"
        wp option update woocommerce_hpos_datastore_caching_enabled "$enabled"
    )
done
python3 php/tests/order-race.py "$root/legacy" "$root/hpos"
python3 php/tests/checkout-lock.py "$root/legacy" "$root/hpos"
